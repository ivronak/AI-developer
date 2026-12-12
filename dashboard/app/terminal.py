"""The owner's Claude terminal (owner's decision 2026-12-12): a real `claude` in a browser terminal on this server, as root, no rules.

The dashboard never holds root. Starting / stopping goes through aidash-rootd (one authenticator code per command, every command in
/var/log/aidash-rootd.log) and the root helper /usr/local/sbin/aidash-term, which checks every argument again. One terminal at a time
(one port, one systemd unit `aidash-term`). While it is open, nothing else starts Claude on that project (jobs.busy_reason)."""
import ipaddress
import json
import re
import secrets
import shlex
import subprocess
import time

from app import rootd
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


def start(project, user, account, code, ip):
    """Open the terminal on `project`. Returns the state dict. Raises TerminalError with a message for the owner."""
    from app.auth import log
    from app.extensions import db
    st = rootd.status()
    if not st.get("available") or not st.get("enrolled"):
        raise TerminalError("The root service is not ready (aidash-rootd). The terminal is started through it, with an authenticator code.")
    if state() is not None:
        raise TerminalError("A Claude terminal is already open. Close it first.")
    from app import jobs
    busy = jobs.busy_reason(project.id)
    if busy:
        raise TerminalError(busy)
    token = secrets.token_hex(24)
    cmd = start_command(project, account, ip, token)
    try:
        ticket, why = rootd.authorize(code, cmd, user.name)
    except rootd.RootdError as e:
        raise TerminalError(f"The root service did not answer ({e}).")
    if not ticket:
        raise TerminalError(why)
    try:
        res = rootd.execute(ticket, cmd, 60)
    except rootd.RootdError as e:
        raise TerminalError(f"The root service stopped answering ({e}); check `systemctl status aidash-term`.")
    if not res.get("ok") or res.get("exit") not in (0, None):
        raise TerminalError("The terminal did not start: " + str(res.get("output") or res.get("error") or "unknown")[-300:])
    s = {"project_id": project.id, "user_id": user.id, "token": token, "ip": str(ip), "at": time.time(),
         "account_id": account.id if account is not None else None}
    set_setting(KEY, s)
    log("Claude terminal opened", project_id=project.id, user=user, details=f"root · from {ip} · account {account.name if account else 'server default'}")
    db.session.commit()
    return s


def stop(user, code):
    from app.auth import log
    from app.extensions import db
    s = state()
    if s is None:
        return
    cmd = f"{shlex.quote(HELPER)} stop"
    try:
        ticket, why = rootd.authorize(code, cmd, user.name)
    except rootd.RootdError as e:
        raise TerminalError(f"The root service did not answer ({e}).")
    if not ticket:
        raise TerminalError(why)
    try:
        rootd.execute(ticket, cmd, 60)
    except rootd.RootdError as e:
        raise TerminalError(f"The root service stopped answering ({e}).")
    log("Claude terminal closed", project_id=s["project_id"], user=user, details="by the owner")
    db.session.commit()


def url(s, host):
    return f"https://{host.split(':')[0]}:{PORT}/term/{s['token']}/"
