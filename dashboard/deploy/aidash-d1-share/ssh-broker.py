#!/usr/bin/env python3
"""Darja 1 ssh broker (PROTOTYPE, not installed). One broker per Darja 1 project, run by root on the host.

The dashboard's ONE ssh key stays outside the sandbox. Inside the room a tiny `ssh` shim (d1-ssh) hands its stdin/stdout/stderr file descriptors to
this broker over a unix socket (SCM_RIGHTS); the broker checks the request and runs the real `ssh` itself with the key, wired to those descriptors.
So Claude types an ordinary `ssh vps2 'cmd'` (also scp / rsync -e ssh) and never sees the key.
Rules (anything else is refused, exit code 255 and a message on stderr):
  * only the targets given with --target (the project's OWN servers, never the dashboard server itself), by alias or by user@host;
  * the login user and the port are the ones of the server record, whatever the request says;
  * (2026-12-25) a target that logs in as root MUST have a --site (the project's own /home/<domain> folder): every command, scp, rsync and
    sftp then runs as that folder's website user (`runuser`), never as root, so a project can only change its own site on a shared server;
  * ssh options are checked against a short allow-list: no -i -F -J -L -R -D -W -w -S -M -O -E -f -N -A -X -Y, no ProxyCommand, no host-key changes;
  * a command is required (no interactive shell in this prototype);
  * the peer must be the sandbox user (SO_PEERCRED); one log line per call.
Usage: ssh-broker.py --sock PATH --uid UID --key KEYFILE --target alias=user@host:port:KNOWN_HOSTS [--target ...] [--site alias=/home/<domain> ...] [--repo owner/name] [--log FILE]"""
import argparse
import json
import os
import re
import shlex
import socket
import struct
import subprocess
import sys
import threading
import time

NO_VALUE_FLAGS = set("TnqCx46sa")                 # -T -n -q -C -x -4 -6 -s (scp's sftp subsystem flag) -a (agent forwarding off)
OPTION_ALLOW = {                                  # -o key=value, value pattern
    "connecttimeout": r"\d{1,3}", "serveraliveinterval": r"\d{1,3}", "serveralivecountmax": r"\d{1,3}", "batchmode": r"yes|no",
    "loglevel": r"QUIET|FATAL|ERROR|INFO|VERBOSE", "requesttty": r"no", "forwardagent": r"no", "forwardx11": r"no", "clearallforwardings": r"yes",
    "permitlocalcommand": r"no", "remotecommand": r"none", "compression": r"yes|no", "tcpkeepalive": r"yes|no", "numberofpasswordprompts": r"0",
}
FORBIDDEN_NOTE = "this option is not allowed in the sandbox"


class Refuse(Exception):
    pass


SITE_RE = re.compile(r"/home/[a-z0-9][a-z0-9.-]{0,80}")
SFTP_SERVER = "/usr/libexec/openssh/sftp-server"
NOT_A_SITE_USER = ("", "root", "cyberpanel", "docker", "vmail", "nobody")


# Named jobs that need root on a shared server (owner 2026-12-25). The room types `ssh <server> ops restart <service>` and gets a FIXED root script, with the
# site folder taken from the project's data: it can only touch this project's own services, files and repo, never another site's.
ACTIONS = ("ops", "fix-owner", "git-key", "git-setup")
ARG_RE = re.compile(r"[A-Za-z0-9_.@:/-]{1,200}")
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
JOBS_HELP = ("jobs here: `ops units|status|hup|restart <service>` (this project's own services), `fix-owner` (give the site's files back to its website user), "
             "`git-key` (make this site's GitHub deploy key and show the public part), `git-setup [folder]` (switch origin to that key once GitHub has it)")
_PRE = r"""site=$1; shift
u=$(stat -c %U "$site" 2>/dev/null)
case "$u" in ""|root|cyberpanel|docker|vmail|nobody) echo "this project has no website user on this server" >&2; exit 2;; esac
# a real website account: its home IS the site folder and it is an ordinary user (never a system or panel account)
[ "$(getent passwd "$u" | cut -d: -f6)" = "$site" ] && [ "$(id -u "$u")" -ge 1000 ] || { echo "this site folder does not belong to its own website user" >&2; exit 2; }
own() { s="$1"
  [ "$(systemctl show -p User --value "$s" 2>/dev/null)" = "$u" ] && return 0
  wd=$(systemctl show -p WorkingDirectory --value "$s" 2>/dev/null); case "$wd" in "$site"|"$site"/*) return 0;; esac
  systemctl show -p ExecStart --value "$s" 2>/dev/null | grep -qF "path=$site/" && return 0
  return 1; }
"""
_OPS = _PRE + r"""sub=${1:-}; [ $# -gt 0 ] && shift
case "$sub" in
  units) for f in /etc/systemd/system/*.service; do [ -f "$f" ] || continue; grep -qE "^User=$u\$|$site/" "$f" 2>/dev/null || continue; s=$(basename "$f"); own "$s" && echo "${s%.service}"; done; true ;;
  status|hup|restart)
    n=${1:-}; case "$n" in ""|*[!A-Za-z0-9_.@-]*) echo "ops: give one service name" >&2; exit 2;; esac
    s=${n%.service}.service
    own "$s" || { echo "ops: $n is not one of this project's own services (ops units lists them)" >&2; exit 3; }
    su=$(systemctl show -p User --value "$s" 2>/dev/null)
    if [ "$sub" != status ] && { [ -z "$su" ] || [ "$su" = root ]; }; then echo "ops: $n runs as root, so it cannot be restarted from here; ask the owner" >&2; exit 4; fi
    case "$sub" in status) systemctl status --no-pager -n 20 "$s";; hup) systemctl reload-or-restart "$s";; restart) systemctl restart "$s";; esac ;;
  *) echo "usage: ops units | ops status|hup|restart <service>" >&2; exit 2;;
esac
"""
_FIX = _PRE + r"""chown -R -h "$u" "$site" && echo "files of $site now belong to $u"
"""
_KEY = _PRE + r"""runuser -l "$u" -c 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && k=~/.ssh/aidash_deploy && { [ -f "$k" ] || ssh-keygen -q -t ed25519 -N "" -C "aidash-deploy $(hostname) $USER" -f "$k"; } && echo "Public key (GitHub: the repo > Settings > Deploy keys > Add deploy key, tick Allow write access):" && cat "$k.pub"'
"""
_SETUP = _PRE + r"""repo=$1; dir=${2:-$site/public_html}
case "$dir" in "$site"|"$site"/*) ;; *) echo "git-setup: the folder must be inside $site" >&2; exit 2;; esac
case "$dir" in *..*) echo "git-setup: no .." >&2; exit 2;; esac
t=$(mktemp /tmp/aidash-gs.XXXXXX); chmod 644 "$t"
cat > "$t" <<'EOS'
set -e
k=$HOME/.ssh/aidash_deploy
[ -f "$k" ] || { echo "no key yet: run git-key, add it in GitHub, then run git-setup again" >&2; exit 4; }
cfg=$HOME/.ssh/config
grep -q "^Host github-aidash" "$cfg" 2>/dev/null || printf 'Host github-aidash\n  HostName github.com\n  User git\n  IdentityFile %s\n  IdentitiesOnly yes\n  StrictHostKeyChecking accept-new\n' "$k" >> "$cfg"
chmod 600 "$cfg"
cd "$DIR"; [ -d .git ] || { echo "$DIR is not a git folder" >&2; exit 5; }
old=$(git remote get-url origin 2>/dev/null || echo none)
if GIT_TERMINAL_PROMPT=0 timeout 40 git ls-remote "git@github-aidash:$REPO.git" HEAD >/dev/null 2>&1; then
  git remote set-url origin "git@github-aidash:$REPO.git"; echo "origin is now git@github-aidash:$REPO.git (was $old)"
else echo "GitHub does not accept the key for $REPO yet: add it as a deploy key with write access, then run git-setup again. origin NOT changed." >&2; exit 6; fi
EOS
runuser -l "$u" -c "REPO='$repo' DIR='$dir' bash '$t'"; rc=$?; rm -f "$t"; exit $rc
"""
SCRIPTS = {"ops": _OPS, "fix-owner": _FIX, "git-key": _KEY, "git-setup": _SETUP}


def root_job(site, repo, cmd):
    """The ONE remote command (a fixed root script) for a named job, or None when `cmd` is not a named job. Raises Refuse for a bad one."""
    words = " ".join(cmd).split()
    if not words or words[0] not in ACTIONS:
        return None
    if not SITE_RE.fullmatch(site or "") or ".." in site:
        raise Refuse("this server has no website folder for this project")
    args = words[1:]
    if not all(ARG_RE.fullmatch(a) for a in args) or len(args) > 4:
        raise Refuse("a job takes only plain names")
    if words[0] == "git-setup":
        if not REPO_RE.fullmatch(repo or ""):
            raise Refuse("this project has no GitHub repo to set up")
        if len(args) > 1:
            raise Refuse("git-setup takes at most one folder")
        args = [repo] + args
    elif words[0] in ("fix-owner", "git-key") and args:
        raise Refuse(f"{words[0]} takes no arguments")
    return "bash -c " + shlex.quote(SCRIPTS[words[0]]) + " _ " + " ".join(shlex.quote(x) for x in [site] + args)


def as_site_user(site, flags, cmd):
    """(flags, cmd) that ssh sends, changed so the command runs as the owner of `site` and never as root. `site` comes from the project's own data,
    never from the room. The room's command is quoted into ONE word, so it cannot add anything to the part that picks the user."""
    if not SITE_RE.fullmatch(site or "") or ".." in site:
        raise Refuse("this server has no website folder for this project")
    flags = list(flags)
    if "-s" in flags:                                           # scp / sftp use the sftp subsystem, which the server would start as root
        if cmd != ["sftp"]:
            raise Refuse("only the sftp subsystem is available here")
        flags.remove("-s")
        run = f'exec runuser -u "$u" -- {SFTP_SERVER}'
    else:
        run = f'exec runuser -l "$u" -c {shlex.quote(" ".join(cmd))}'
    pick = (f'u=$(stat -c %U {shlex.quote(site)} 2>/dev/null); case "$u" in {"|".join(repr(x) if x else chr(34) * 2 for x in NOT_A_SITE_USER)}) '
            f'echo "ssh (sandbox): this project\'s site folder has no website user" >&2; exit 255;; esac; '
            f'[ "$(getent passwd "$u" | cut -d: -f6)" = {shlex.quote(site)} ] && [ "$(id -u "$u")" -ge 1000 ] || '
            f'{{ echo "ssh (sandbox): this site folder does not belong to its own website user" >&2; exit 255; }}; ')
    return flags, [pick + run]


def parse_request(argv, targets):
    """ssh arguments from the room -> (target, [extra -o options], [remote command words]). Raises Refuse."""
    opts, flags, i, dest = [], [], 0, None
    while i < len(argv):
        a = argv[i]
        if dest is not None:
            break
        if a == "--":
            i += 1
            dest = argv[i] if i < len(argv) else None
            i += 1
            break
        if not a.startswith("-") or a == "-":
            dest = a
            i += 1
            break
        body = a[1:]
        while body:
            c = body[0]
            if c in NO_VALUE_FLAGS:
                if "-" + c not in flags:
                    flags.append("-" + c)           # kept: scp needs -s (the sftp subsystem), the others change nothing dangerous
                body = body[1:]
                continue
            if c == "t":                                    # -t / -tt would need a tty: refused (no interactive shell here)
                raise Refuse("a terminal (-t) is not available here; run a command instead")
            if c in "poly":                                 # options with a value (-l user, -p port are checked against the server record)
                val = body[1:] or (argv[i + 1] if i + 1 < len(argv) else "")
                if not body[1:]:
                    i += 1
                if c == "o":
                    k, _, v = val.partition("=") if "=" in val else val.partition(" ")
                    k, v = k.strip().lower(), v.strip().strip('"')
                    if k not in OPTION_ALLOW or not re.fullmatch(OPTION_ALLOW[k], v, re.I):
                        raise Refuse(f"-o {k or val}: {FORBIDDEN_NOTE}")
                    opts += ["-o", f"{k}={v}"]
                elif c == "l":
                    opts += ["__user__", val]
                elif c == "p":
                    opts += ["__port__", val]
                else:
                    raise Refuse(f"-{c}: {FORBIDDEN_NOTE}")
                body = ""
                continue
            raise Refuse(f"-{c}: {FORBIDDEN_NOTE}")
        i += 1
    if dest is None:
        raise Refuse("no server given")
    user, _, host = dest.rpartition("@")
    want = None
    for alias, t in targets.items():
        if host.lower() in (alias.lower(), t["host"].lower()):
            want = t
            break
    if want is None:
        raise Refuse(f"the server '{host}' is not one of this project's servers")
    if user and user != want["user"]:
        raise Refuse(f"login as '{user}' is not allowed on this server")
    clean, j = [], 0
    while j < len(opts):
        if opts[j] == "__user__":
            if opts[j + 1] != want["user"]:
                raise Refuse(f"login as '{opts[j + 1]}' is not allowed on this server")
            j += 2
        elif opts[j] == "__port__":
            if opts[j + 1] != str(want["port"]):
                raise Refuse(f"port {opts[j + 1]} is not allowed on this server")
            j += 2
        else:
            clean += opts[j:j + 2]
            j += 2
    cmd = argv[i:]
    if not cmd:
        raise Refuse("no command given (an interactive shell is not available here)")
    return want, flags + clean, cmd


def build_ssh(want, key, extra, cmd):
    return (["ssh", "-F", "/dev/null", "-i", key, "-p", str(want["port"]), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
             "-o", "StrictHostKeyChecking=yes", "-o", f'UserKnownHostsFile="{want["known_hosts"]}"', "-o", "ConnectTimeout=15",
             "-o", "ServerAliveInterval=30", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no"]
            + extra + [f'{want["user"]}@{want["host"]}'] + cmd)


class Broker:
    def __init__(self, a):
        self.sock_path, self.uid, self.key, self.logfile = a.sock, a.uid, a.key, a.log
        self.targets = {}
        for t in a.target:
            m = re.fullmatch(r"([A-Za-z0-9_.-]+)=([A-Za-z0-9_.-]+)@([A-Za-z0-9_.:-]+?):(\d{1,5}):(/[^\s]+)", t)
            if not m:
                sys.exit("bad --target: " + t)
            self.targets[m[1]] = {"alias": m[1], "user": m[2], "host": m[3], "port": int(m[4]), "known_hosts": m[5]}
        self.repo = a.repo or ""
        self.sites = {}
        for s in a.site or []:
            alias, _, path = s.partition("=")
            if alias not in self.targets or not SITE_RE.fullmatch(path) or ".." in path:
                sys.exit("bad --site: " + s)
            self.sites[alias] = path
        for t in self.targets.values():                           # a root login without a website folder would be root on the whole server
            if t["user"] == "root" and t["alias"] not in self.sites:
                sys.exit(f"target {t['alias']} logs in as root but has no --site")

    def log(self, msg):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n"
        if self.logfile:
            with open(self.logfile, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)

    def serve(self):
        try:
            os.unlink(self.sock_path)
        except OSError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(self.sock_path)
        os.chmod(self.sock_path, 0o666)                    # the real check is SO_PEERCRED below
        s.listen(16)
        while True:
            c, _ = s.accept()
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def handle(self, c):
        fds = []
        try:
            cred = c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _, uid, _ = struct.unpack("3i", cred)
            msg, fds, _, _ = socket.recv_fds(c, 65536, 3)
            if uid != self.uid:
                self.log(f"REFUSED peer uid {uid}")
                return self.reply(c, 255, "not allowed")
            if len(fds) != 3:
                return self.reply(c, 255, "bad request")
            argv = json.loads(msg.decode())
            if not isinstance(argv, list) or not all(isinstance(x, str) for x in argv) or len(argv) > 200:
                return self.reply(c, 255, "bad request")
            try:
                want, extra, cmd = parse_request(argv, self.targets)
            except Refuse as e:
                self.log(f"REFUSED {argv[:8]!r}: {e}")
                os.write(fds[2], f"ssh (sandbox): {e}\n".encode())
                return self.reply(c, 255, "")
            site = self.sites.get(want["alias"], "")
            if want["user"] == "root":                                  # a root login always runs as the site's owner; any other login already is the site's own user
                try:
                    job = root_job(site, self.repo, cmd) if "-s" not in extra else None
                    if job is not None:
                        cmd = [job]
                    else:
                        extra, cmd = as_site_user(site, extra, cmd)
                except Refuse as e:
                    self.log(f"REFUSED {argv[:8]!r}: {e}")
                    os.write(fds[2], f"ssh (sandbox): {e}\n".encode())
                    return self.reply(c, 255, "")
            self.log(f"RUN {want['user']}@{want['host']}{' as the owner of ' + site if want['user'] == 'root' else ''} {' '.join(cmd)[:200]!r}")
            p = subprocess.Popen(build_ssh(want, self.key, extra, cmd), stdin=fds[0], stdout=fds[1], stderr=fds[2], close_fds=True)
            for fd in fds:
                os.close(fd)
            fds = []
            threading.Thread(target=self.watch, args=(c, p), daemon=True).start()         # the room went away: stop ssh
            rc = p.wait()
            self.log(f"DONE {want['host']} exit {rc}")
            self.reply(c, rc, "")
        except Exception as e:                           # never take the broker down for one bad request
            self.log(f"ERROR {e.__class__.__name__}: {e}")
            try:
                self.reply(c, 255, "broker error")
            except OSError:
                pass
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
            c.close()

    @staticmethod
    def watch(c, p):
        try:
            while p.poll() is None:
                if c.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b"":
                    p.kill()
                    return
                time.sleep(1)
        except (BlockingIOError, OSError):
            pass

    @staticmethod
    def reply(c, rc, text):
        c.sendall((json.dumps({"exit": rc, "msg": text}) + "\n").encode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True)
    ap.add_argument("--uid", type=int, required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--target", action="append", required=True)
    ap.add_argument("--site", action="append", default=[])
    ap.add_argument("--repo", default="")
    ap.add_argument("--log", default="")
    Broker(ap.parse_args()).serve()


if __name__ == "__main__":
    main()
