"""The owner's Claude terminal (owner's decision 2026-12-12): a real `claude` in a browser terminal on this server, as root, no rules.

Owner's decision 2026-12-12 (second call): no authenticator code. Starting / stopping runs the root helper /usr/local/sbin/aidash-term through one
narrow sudo rule (/etc/sudoers.d/aidash-term: only `start` and `stop`); the helper checks every argument again. What protects it: the owner's
dashboard login, the firewall (the owner's address only, 2 hours), the secret URL, and the activity log. One terminal at a time
(one port, one systemd unit `aidash-term`). While it is open, nothing else starts Claude on that project (jobs.busy_reason)."""
import ipaddress
import json
import re
import secrets
import shlex
import subprocess
import time

from app.models.setting import get_setting, set_setting

HELPER = "/usr/local/sbin/aidash-term"
PORT = 7681                      # first terminal; more terminals use the next ports (several projects at once, owner 2026-12-14)
MAX_TERMINALS = 4
MAX_ADDRESSES = 3                # the owner's recent addresses that stay allowed (two devices, a changed network)
PORTS = list(range(PORT, PORT + MAX_TERMINALS))
KEY = "terminal_sessions"        # {project_id: record}
OLD_KEY = "terminal_session"     # the one-terminal record of before 2026-12-14 (its unit is the first terminal's)
LAST_TMPL = "/var/lib/aidash-term/last-{slug}.json"
SESSION_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class TerminalError(Exception):
    pass


def unit_for(port):
    return "aidash-term" if port == PORT else f"aidash-term-{port}"


def unit_active(port=PORT):
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", unit_for(port)], timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def unit_gone(port=PORT):
    """True only when systemd answers "not active" (exit 3) or "no such unit" (4). A failed / timed-out check is NOT proof that a terminal ended:
    dropping a live terminal's record on a hiccup left a running terminal the dashboard could not see (2026-12-16)."""
    return False if unit_active(port) else systemd_says_gone(port)


def systemd_says_gone(port=PORT):
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", unit_for(port)], timeout=5).returncode in (3, 4)
    except (OSError, subprocess.SubprocessError):
        return False


def _records():
    d = get_setting(KEY)
    d = dict(d) if isinstance(d, dict) else {}
    old = get_setting(OLD_KEY)
    if isinstance(old, dict) and old.get("project_id"):
        old.setdefault("port", PORT)
        d.setdefault(str(old["project_id"]), old)
        set_setting(OLD_KEY, None)
        set_setting(KEY, d)
    return d


def sessions():
    """Every open terminal's record. A record whose unit has ended is closed here (and its session id taken over)."""
    out = []
    changed = False
    for pid, s in list(_records().items()):
        if not isinstance(s, dict) or not s.get("project_id"):
            continue
        if not unit_gone(int(s.get("port") or PORT)) or time.time() - float(s.get("at") or 0) < 20:   # just started: systemd may not show it yet
            out.append(s)
        else:
            finish(s)
            changed = True
    return out


def _save(recs):
    set_setting(KEY, {str(r["project_id"]): r for r in recs})


def state():
    """Kept for callers that only ask "is any terminal open": the newest record, or None."""
    ss = sessions()
    return ss[-1] if ss else None


def finish(s):
    """The terminal ended: forget it and let the project's chat carry on from where the terminal left the session."""
    from app.extensions import db
    from app.models import Project
    d = _records()
    cur = d.get(str(s["project_id"]))
    if cur is not None and cur.get("token") != s.get("token"):
        return                              # a newer terminal of this project was started meanwhile (account switch): its record stays
    d.pop(str(s["project_id"]), None)
    set_setting(KEY, d)
    try:
        p = db.session.get(Project, int(s["project_id"]))
        from app import workspace
        with open(LAST_TMPL.format(slug=workspace.root_for(p).name)) as f:
            last = json.load(f)
        # a sandbox terminal (own_session) keeps its history in its own home: the project's Root session id stays as it is
        if p is not None and not s.get("own_session") and SESSION_RE.match(str(last.get("sid") or "")) and str(last.get("cwd")) == str(workspace.root_for(p)) \
                and int(last.get("at") or 0) >= int(s.get("at") or 0):
            p.cc_session_id = last["sid"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    db.session.commit()


def _unit_info(port):
    """(token, cwd, account slug, started) of a running terminal, read back from its systemd unit — or None."""
    try:
        r = subprocess.run(["systemctl", "show", unit_for(port), "-p", "ExecStart", "-p", "ExecStopPost", "-p", "ActiveEnterTimestampMonotonic", "-p", "ActiveState"],
                           stdout=subprocess.PIPE, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    txt = r.stdout or ""
    if "ActiveState=active" not in txt:
        return None
    m = re.search(r"-b /term/([0-9a-f]{48})\b", txt)
    c = re.search(r"aidash-term run (/\S+) \S+ \S+", txt)
    a = re.search(r"claude-accounts/(a[0-9]+)\b", txt)
    if not m or not c:
        return None
    return m.group(1), c.group(1), (a.group(1) if a else None)


_adopt_checked = {}


def adopt(project, ip=""):
    """A terminal of this project is running but the dashboard lost its record (a race at an account switch did it once): rebuild the record
    from the unit itself (token, folder, account). Returns the record or None."""
    from app import workspace
    from app.extensions import db
    from app.models import ClaudeAccount
    if time.time() - _adopt_checked.get(project.id, 0) < 4:
        return None
    _adopt_checked[project.id] = time.time()
    taken = {int(x.get("port") or PORT) for x in _records().values() if isinstance(x, dict)}
    for port in PORTS:
        if port in taken or unit_gone(port) or not unit_active(port):
            continue
        info = _unit_info(port)
        if not info or info[1] != str(workspace.root_for(project)):
            continue
        acc = ClaudeAccount.query.filter_by(slug=info[2]).first() if info[2] else None
        try:
            from flask_login import current_user
            uid = current_user.id if current_user and current_user.is_authenticated else None
        except Exception:
            uid = None
        s = {"project_id": project.id, "user_id": uid, "token": info[0], "ip": str(ip or ""), "ips": [str(ip)] if ip else [], "at": time.time() - 30, "port": port,
             "account_id": acc.id if acc else None, "adopted": True}
        d = _records()
        d[str(project.id)] = s
        set_setting(KEY, d)
        db.session.commit()
        return s
    return None


def open_for(project_id):
    for s in sessions():
        if int(s["project_id"]) == int(project_id):
            return s
    try:
        from flask import request, has_request_context
        from app.extensions import db
        from app.models import Project
        p = db.session.get(Project, int(project_id))
        if p is not None:
            return adopt(p, request.remote_addr if has_request_context() else "")
    except Exception:
        pass
    return None


def others():
    """Terminals open on other projects (names), for the project page."""
    return sessions()


def start_command(project, account, ip, token, port=PORT):
    """The exact command rootd runs. Everything in it was built here from checked values."""
    from app import cc_logins, workspace
    if not re.fullmatch(r"[0-9a-f]{48}", token):
        raise TerminalError("bad token")
    if port not in PORTS:
        raise TerminalError("bad port")
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        raise TerminalError("Your address could not be read, so the firewall can't be opened for it.")
    cfg = cc_logins.config_dir(account) if account is not None else None
    sid = project.cc_session_id if project.cc_session_id and SESSION_RE.match(project.cc_session_id) else "-"
    parts = [HELPER, "start", token, str(addr), cfg or "-", str(workspace.root_for(project)), sid, str(port)]
    return " ".join(shlex.quote(p) for p in parts)


def run_helper(*args):
    """(exit code, output) of `sudo -n aidash-term <args>`."""
    try:
        r = subprocess.run(["sudo", "-n", HELPER, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}"
    return r.returncode, (r.stdout or "").strip()


def run_helper_input(args, data, timeout=30):
    """Like run_helper, with text on the helper's stdin (chat-send / chat-decide). Returns (exit code, output)."""
    try:
        r = subprocess.run(["sudo", "-n", HELPER, *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}"
    return r.returncode, (r.stdout or "").strip() if r.returncode != 0 else (r.stdout or "")


def free_port(taken):
    for port in PORTS:
        if port not in taken and not unit_active(port):
            return port
    return None


def start(project, user, account, ip):
    """Open a terminal on `project` (several projects can have one at the same time, each on its own port).
    Returns the record. Raises TerminalError with a message for the owner."""
    from app.auth import log
    from app.extensions import db
    from app.models import Project
    if open_for(project.id) is not None:
        raise TerminalError("A Claude terminal is already open on this project.")
    from app import jobs
    busy = jobs.busy_reason(project.id)
    if busy:
        raise TerminalError(busy)
    open_now = sessions()
    port = free_port({int(x.get("port") or PORT) for x in open_now})
    if port is None:
        names = []
        for x in open_now:
            op = db.session.get(Project, int(x["project_id"]))
            names.append(op.name if op else "?")
        raise TerminalError(f"{MAX_TERMINALS} terminals are already open ({', '.join(names)}). Close one first.")
    token = secrets.token_hex(24)
    args = shlex.split(start_command(project, account, ip, token, port))[1:]
    rc, out = run_helper(*args)
    if rc != 0 and "not a project checkout" in (out or ""):
        # a project that just arrived from GitHub has no workspace folder yet: clone it, then try once more (an existing folder is never touched)
        from app import workspace
        try:
            workspace.ensure_checkout(project)
        except workspace.WorkspaceError as e:
            raise TerminalError("The project's code is not on this server yet and could not be fetched from GitHub: " + str(e))
        rc, out = run_helper(*args)
    if rc != 0:
        if "already open on that project" in (out or "") or "already in use" in (out or ""):
            _adopt_checked.pop(project.id, None)
            s2 = adopt(project, ip)
            if s2 is not None:
                return s2                  # the terminal was running all along: show it
        raise TerminalError("The terminal did not start: " + (out or "no answer")[-300:])
    s = {"project_id": project.id, "user_id": user.id, "token": token, "ip": str(ip), "ips": [str(ip)], "at": time.time(), "port": port,
         "account_id": account.id if account is not None else None}
    d = _records()
    d[str(project.id)] = s
    set_setting(KEY, d)
    log("Claude terminal opened", project_id=project.id, user=user, details=f"root · from {ip} · port {port} · account {account.name if account else 'server default'}")
    db.session.commit()
    return s


def refresh_address(project_id, user, ip):
    """The owner's network changed (Wi-Fi to mobile data, a new address from the provider) or another device is used: let every open terminal's
    port in for the address the dashboard sees now. The owner's 3 most recent addresses stay allowed (so two devices don't take the door from each
    other); older ones are closed. The sessions carry on. Returns True when this address was new."""
    from app.auth import log
    from app.extensions import db
    s = open_for(project_id)
    if s is None:
        return False
    try:
        addr = str(ipaddress.ip_address(ip))
    except ValueError:
        return False
    known = [x for x in (s.get("ips") or [s.get("ip")]) if x]
    if addr in known:
        return False
    new = [addr] + known[:MAX_ADDRESSES - 1]
    rc, out = run_helper("allow", *new)
    if rc != 0:
        raise TerminalError("Could not allow your new address: " + (out or "no answer")[-200:])
    recs = sessions()
    for r in recs:
        r["ip"], r["ips"] = addr, new
    _save(recs)
    log("Claude terminal address added", project_id=project_id, user=user, details=f"{addr} (allowed now: {', '.join(new)})")
    db.session.commit()
    return True


def _stop_unit(s):
    """Stop that terminal's unit, wait until it has ended (the root helper puts the files back and writes down the session id), forget the record."""
    port = int(s.get("port") or PORT)
    rc, out = run_helper("stop", str(port))
    if rc != 0:
        raise TerminalError("Could not close the terminal: " + (out or "no answer")[-200:])
    for _ in range(30):
        if not unit_active(port):
            break
        time.sleep(0.5)
    else:
        raise TerminalError("The terminal did not close in time. Try again in a moment.")
    finish(s)


def stop(user, project_id):
    from app.auth import log
    from app.extensions import db
    s = open_for(project_id)
    if s is None:
        return
    _stop_unit(s)
    log("Claude terminal closed", project_id=s["project_id"], user=user, details="by the owner")
    db.session.commit()


def url(s, host):
    return f"https://{host.split(':')[0]}:{int(s.get('port') or PORT)}/term/{s['token']}/"


MAX_UPLOAD = 100 * 1024 * 1024


def upload_dir(project):
    from app import workspace
    return workspace.root_for(project).parent / ".shots" / "terminal"


def save_upload(project, fobj):
    """Save a file the owner picked, for Claude in the terminal to open. Returns the full path. The name is cleaned and made unique;
    the file is only stored, never run."""
    import os
    from werkzeug.utils import secure_filename
    if open_for(project.id) is None:
        raise TerminalError("Open the terminal on this project first.")
    name = secure_filename(fobj.filename or "") or "file"
    d = upload_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{secrets.token_hex(3)}-{name}"[:150]
    fobj.save(dest)
    if dest.stat().st_size > MAX_UPLOAD:
        dest.unlink()
        raise TerminalError("That file is bigger than 100 MB.")
    os.chmod(dest, 0o640)
    return str(dest)


def switch(project, user, account, ip):
    """Close this project's terminal and open it again with another Claude account: the same chat carries on (sessions are shared)."""
    from app.auth import log
    from app.extensions import db
    s = open_for(project.id)
    if s is None:
        raise TerminalError("No terminal is open on this project.")
    _stop_unit(s)
    log("Claude terminal account switched", project_id=project.id, user=user, details=f"to {account.name if account else 'server default'}")
    db.session.commit()
    return start(project, user, account, ip)
