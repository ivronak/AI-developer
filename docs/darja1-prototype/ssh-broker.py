#!/usr/bin/env python3
"""Darja 1 ssh broker (PROTOTYPE, not installed). One broker per Darja 1 project, run by root on the host.

The dashboard's ONE ssh key stays outside the sandbox. Inside the room a tiny `ssh` shim (d1-ssh) hands its stdin/stdout/stderr file descriptors to
this broker over a unix socket (SCM_RIGHTS); the broker checks the request and runs the real `ssh` itself with the key, wired to those descriptors.
So Claude types an ordinary `ssh vps2 'cmd'` (also scp / rsync -e ssh) and never sees the key.
Rules (anything else is refused, exit code 255 and a message on stderr):
  * only the targets given with --target (the project's OWN servers, never the dashboard server itself), by alias or by user@host;
  * the login user and the port are the ones of the server record, whatever the request says;
  * ssh options are checked against a short allow-list: no -i -F -J -L -R -D -W -w -S -M -O -E -f -N -A -X -Y, no ProxyCommand, no host-key changes;
  * a command is required (no interactive shell in this prototype);
  * the peer must be the sandbox user (SO_PEERCRED); one log line per call.
Usage: ssh-broker.py --sock PATH --uid UID --key KEYFILE --target alias=user@host:port:KNOWN_HOSTS [--target ...] [--log FILE]"""
import argparse
import json
import os
import re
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
            self.targets[m[1]] = {"user": m[2], "host": m[3], "port": int(m[4]), "known_hosts": m[5]}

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
            self.log(f"RUN {want['user']}@{want['host']} {' '.join(cmd)[:200]!r}")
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
    ap.add_argument("--log", default="")
    Broker(ap.parse_args()).serve()


if __name__ == "__main__":
    main()
