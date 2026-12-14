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
UNIT = "aidash-term"
PORT = 7681
KEY = "terminal_session"
LAST_FILE = "/var/lib/aidash-term/last.json"
SESSION_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class TerminalError(Exception):
    pass


def unit_active():
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", UNIT], timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def state():
    """The open terminal's record, or None. A record whose unit has ended is closed here (and the session id taken over)."""
    s = get_setting(KEY)
    if not isinstance(s, dict) or not s.get("project_id"):
        return None
    if unit_active():
        return s
    if time.time() - float(s.get("at") or 0) < 20:       # just started: systemd may not show it yet
        return s
    finish(s)
    return None


def finish(s):
    """The terminal ended: forget it and let the project's chat carry on from where the terminal left the session."""
    from app.extensions import db
    from app.models import Project
    set_setting(KEY, None)
    try:
        with open(LAST_FILE) as f:
            last = json.load(f)
        p = db.session.get(Project, int(s["project_id"]))
        from app import workspace
        if p is not None and SESSION_RE.match(str(last.get("sid") or "")) and str(last.get("cwd")) == str(workspace.root_for(p)) \
                and int(last.get("at") or 0) >= int(s.get("at") or 0):
            p.cc_session_id = last["sid"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    db.session.commit()


def open_for(project_id):
    s = state()
    return s if s and int(s["project_id"]) == int(project_id) else None


def start_command(project, account, ip, token):
    """The exact command rootd runs. Everything in it was built here from checked values."""
    from app import cc_logins, workspace
    if not re.fullmatch(r"[0-9a-f]{48}", token):
        raise TerminalError("bad token")
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        raise TerminalError("Your address could not be read, so the firewall can't be opened for it.")
    cfg = cc_logins.config_dir(account) if account is not None else None
    sid = project.cc_session_id if project.cc_session_id and SESSION_RE.match(project.cc_session_id) else "-"
    parts = [HELPER, "start", token, str(addr), cfg or "-", str(workspace.root_for(project)), sid]
    return " ".join(shlex.quote(p) for p in parts)


def run_helper(*args):
    """(exit code, output) of `sudo -n aidash-term <args>`."""
    try:
        r = subprocess.run(["sudo", "-n", HELPER, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}"
    return r.returncode, (r.stdout or "").strip()


def close_other(user):
    """Close the terminal that is open on another project (one terminal at a time): the root helper puts its files back and writes down its
    session id when it ends, then the dashboard takes that over."""
    from app.auth import log
    from app.extensions import db
    s = state()
    if s is None:
        return
    rc, out = run_helper("stop")
    if rc != 0:
        raise TerminalError("Could not close the other terminal: " + (out or "no answer")[-200:])
    for _ in range(30):
        if not unit_active():
            break
        time.sleep(0.5)
    else:
        raise TerminalError("The other terminal did not close in time. Try again in a moment.")
    finish(s)
    log("Claude terminal closed", project_id=s["project_id"], user=user, details="by the owner, to open it on another project")
    db.session.commit()


def start(project, user, account, ip, replace=False):
    """Open the terminal on `project`. Returns the state dict. Raises TerminalError with a message for the owner.
    replace=True first closes a terminal that is open on another project."""
    from app.auth import log
    from app.extensions import db
    if replace and state() is not None and int(state()["project_id"]) != int(project.id):
        close_other(user)
    if state() is not None:
        raise TerminalError("A Claude terminal is already open. Close it first.")
    from app import jobs
    busy = jobs.busy_reason(project.id)
    if busy:
        raise TerminalError(busy)
    token = secrets.token_hex(24)
    args = shlex.split(start_command(project, account, ip, token))[1:]
    rc, out = run_helper(*args)
    if rc != 0:
        raise TerminalError("The terminal did not start: " + (out or "no answer")[-300:])
    s = {"project_id": project.id, "user_id": user.id, "token": token, "ip": str(ip), "at": time.time(),
         "account_id": account.id if account is not None else None}
    set_setting(KEY, s)
    log("Claude terminal opened", project_id=project.id, user=user, details=f"root · from {ip} · account {account.name if account else 'server default'}")
    db.session.commit()
    return s


def refresh_address(project_id, user, ip):
    """The owner's network changed (Wi-Fi to mobile data, a new address from the provider): let the terminal's port in for the address the
    dashboard sees now, and close it for the old one. The session itself carries on. Returns True when the address was changed."""
    from app.auth import log
    from app.extensions import db
    s = open_for(project_id)
    if s is None:
        return False
    try:
        addr = str(ipaddress.ip_address(ip))
    except ValueError:
        return False
    if addr == s.get("ip"):
        return False
    rc, out = run_helper("allow", addr)
    if rc != 0:
        raise TerminalError("Could not allow your new address: " + (out or "no answer")[-200:])
    old = s.get("ip")
    s["ip"] = addr
    set_setting(KEY, s)
    log("Claude terminal address changed", project_id=project_id, user=user, details=f"from {old} to {addr}")
    db.session.commit()
    return True


def stop(user):
    from app.auth import log
    from app.extensions import db
    s = state()
    if s is None:
        return
    rc, out = run_helper("stop")
    if rc != 0:
        raise TerminalError("Could not close the terminal: " + (out or "no answer")[-200:])
    log("Claude terminal closed", project_id=s["project_id"], user=user, details="by the owner")
    db.session.commit()


def url(s, host):
    return f"https://{host.split(':')[0]}:{PORT}/term/{s['token']}/"


MAX_UPLOAD = 100 * 1024 * 1024


def upload_dir(project):
    from app import workspace
    return workspace.root_for(project).parent / ".shots" / "terminal"


def save_upload(project, fobj):
    """Save a file the owner picked, for Claude in the terminal to open. Returns the full path. The name is cleaned and made unique;
    the file is only stored, never run."""
    import os
    from werkzeug.utils import secure_filename
    if state() is None or int(state()["project_id"]) != int(project.id):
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
    """Close the open terminal and open it again with another Claude account: the same chat carries on (sessions are shared)."""
    from app.auth import log
    from app.extensions import db
    s = open_for(project.id)
    if s is None:
        raise TerminalError("No terminal is open on this project.")
    rc, out = run_helper("stop")
    if rc != 0:
        raise TerminalError("Could not close the terminal: " + (out or "no answer")[-200:])
    for _ in range(30):                      # the root helper puts the files back and writes down the session id when it ends
        if not unit_active():
            break
        time.sleep(0.5)
    else:
        raise TerminalError("The old terminal did not close in time. Try again in a moment.")
    finish(s)
    log("Claude terminal account switched", project_id=project.id, user=user, details=f"to {account.name if account else 'server default'}")
    db.session.commit()
    return start(project, user, account, ip)
