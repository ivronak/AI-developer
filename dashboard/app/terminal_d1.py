"""Darja 1 terminals: an employee's Claude in a sandbox (owner's plan: docs/discuss.md section 9).

A SEPARATE start path. The owner's Root terminal (app/terminal.py + deploy/aidash-term) is not changed by anything in this file: it only reuses its small,
level-free helpers (records of open terminals, free port, stop, chat). A Darja 1 terminal uses the same unit name, port range, state files and chat folder as a
Root one, so the project's chat page, the stop button and the activity list work on it as they are.

What is different: the root helper is /usr/local/sbin/aidash-d1 (it builds a room that sees ONLY this project's workspace + live folder + the person's own home),
and the helper gets a SPEC made here from the project's data. The room can never choose anything in the spec: it is read from the dashboard's own database."""
import base64
import ipaddress
import json
import re
import secrets
import subprocess
import time

from app import terminal
from app.models.setting import get_setting, set_setting

HELPER = "/usr/local/sbin/aidash-d1"
CRM_DIR = "/home/crm.ivinfotech.ca/iv-crm/backend"          # IV CRM on this server (the CRM helper writes to it with the CRM's own code)
CRM_PYTHON = CRM_DIR + "/venv/bin/python"
LINK_TMPL = "/var/lib/aidash-term/crmlink-{slug}.json"         # written by the helper after `crm project-add`
HOST_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}\.beta2?\.ivinfotech\.com$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
LIVE_RE = re.compile(r"^/home/[a-z0-9.-]+/[A-Za-z0-9._/-]{1,150}$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
ADDR_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
ACTOR_OK = re.compile(r"[^A-Za-z0-9 ._()-]")


# ---------------------------------------------------------------------------------------------------------------- who
def sandboxed(user):
    """True for a person who gets the sandbox: not the owner (always Root) and set to Darja 1."""
    return bool(user is not None and not user.is_owner and user.effective_claude_level == "darja1")


def uses_root(user):
    """The owner, and a developer the owner set to level Root: the Root terminal (same helper, same rules as the owner's)."""
    return bool(user is not None and (user.is_owner or user.effective_claude_level == "root"))


def may_use(user, project):
    """May this person open / use a terminal on this project? Owner: always (Root). A developer: only a project assigned to them (and not expired),
    with the Claude level the owner gave them (Root = the Root terminal, Darja 1 = the sandbox)."""
    from app.auth import can_see_project
    if user is None or not user.is_authenticated:
        return False
    if user.is_owner:
        return True
    return project.is_active and can_see_project(user, project.id)


# ---------------------------------------------------------------------------------------------------------------- the spec
_local = {"at": 0.0, "ips": set()}


def local_addresses():
    """IPv4 addresses of this machine (a server row with one of them IS this server). Cached for a minute."""
    if time.time() - _local["at"] > 60:
        ips = set()
        try:
            out = subprocess.run(["ip", "-o", "-4", "addr", "show"], stdout=subprocess.PIPE, text=True, timeout=5).stdout
            ips = set(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)/", out))
        except (OSError, subprocess.SubprocessError):
            pass
        _local.update(at=time.time(), ips=ips)
    return _local["ips"]


def is_local(server):
    return server is not None and (server.host or "").strip() in local_addresses()


def _alias(name):
    a = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:30]
    return a or "server"


def build_spec(project, user):
    """What the sandbox may reach, from the project's own data. Raises TerminalError when the project cannot be opened safely."""
    from app import betas, crm_backups, remote
    from app.terminal import TerminalError
    if not 1 <= project.id <= 999:
        raise TerminalError("This project's number is outside the range the sandbox supports.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", project.slug or ""):
        raise TerminalError("This project's folder name is not valid for the sandbox.")
    actor = " ".join(ACTOR_OK.sub("", f"{user.name} (Darja 1)").split())[:80]
    if len(actor) < 2:
        actor = "Employee (Darja 1)"
    live_path, mysql = "", False
    ssh, servers = [], []
    seen = set()
    for env in project.environments:
        srv = env.server
        if srv is None or srv.id in seen:
            continue
        seen.add(srv.id)
        if srv.host and ADDR_RE.match(srv.host):
            servers.append(srv.host)                                  # the CRM helper may only attach backups to this project's own servers (this one too)
        if is_local(srv):
            if env.kind == "live" and env.deploy_path and LIVE_RE.match(env.deploy_path):
                live_path = env.deploy_path.rstrip("/")
                mysql = bool(env.db_name)
            continue                                                  # this server's own folders are in the room; this server is never an ssh target
        if not (USER_RE.match(srv.ssh_user or "") and ADDR_RE.match(srv.host or "") and srv.host_key):
            continue                                                  # a server whose key was never pinned (or an odd user name) is not offered
        ssh.append({"alias": _alias(srv.name), "user": srv.ssh_user, "host": srv.host, "port": int(srv.port or 22), "known_hosts": str(remote._known_hosts(srv))})
    aliases = [e["alias"] for e in ssh]
    for i, e in enumerate(ssh):                                       # two servers with the same name: number them
        if aliases.count(e["alias"]) > 1:
            e["alias"] = f"{e['alias']}-{i + 1}"[:30]
    host = betas.names(project)["host"]
    spec = {"pid": project.id, "slug": project.slug, "name": " ".join((project.name or project.slug).split())[:120], "actor": actor,
            "repo": project.github_repo if REPO_RE.match(project.github_repo or "") else "", "live_path": live_path, "mysql": mysql,
            "ssh": ssh, "hosts": [host] if HOST_RE.match(host or "") else [], "servers": servers,
            "crm": {"id": crm_backups.crm_id_for(project.id) or "", "dir": CRM_DIR, "python": CRM_PYTHON}}
    return spec


def encode_spec(spec):
    return base64.b64encode(json.dumps(spec, separators=(",", ":")).encode()).decode()


def start_args(project, user, account, ip, token, port):
    """The exact arguments of `sudo aidash-d1 start ...`. The session id is the project's one session (the sandbox sees the same session folder as Root)."""
    from app import cc_logins, workspace
    from app.terminal import TerminalError, PORTS
    if not re.fullmatch(r"[0-9a-f]{48}", token):
        raise TerminalError("bad token")
    if port not in PORTS:
        raise TerminalError("bad port")
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        raise TerminalError("Your address could not be read, so the firewall can't be opened for it.")
    cfg = cc_logins.config_dir(account) if account is not None else None
    sid = project.cc_session_id if project.cc_session_id and terminal.SESSION_RE.match(project.cc_session_id) else "-"       # the project's ONE session, like Root
    return ["start", token, str(addr), cfg or "-", str(workspace.root_for(project)), sid, str(port), encode_spec(build_spec(project, user))]


def run_d1(*args, timeout=120):
    """(exit code, output) of `sudo -n aidash-d1 <args>`."""
    try:
        r = subprocess.run(["sudo", "-n", HELPER, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}"
    return r.returncode, (r.stdout or "").strip()


# ---------------------------------------------------------------------------------------------------------------- CRM link
def sync_crm_link(project):
    """After a sandbox ran `crm project-add` the helper wrote the new CRM id to a file: take it over as the project's CRM link (never replaces a link)."""
    from app import crm_backups
    if crm_backups.crm_id_for(project.id):
        return False
    try:
        with open(LINK_TMPL.format(slug=project.slug)) as f:
            cid = json.load(f).get("crm_id")
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(cid, str) or not re.fullmatch(r"p_[a-z0-9]{4,12}", cid):
        return False
    crm_backups.set_link(project.id, cid)
    return True


# ---------------------------------------------------------------------------------------------------------------- start / stop / switch / address
def start(project, user, account, ip):
    """Open a terminal on `project` for a developer. Level Root: the Root terminal (the Root helper, exactly as for the owner) + this person's own firewall rule.
    Level Darja 1: the sandbox (aidash-d1). Same record, same ports and same checks."""
    from app import jobs, workspace
    from app.auth import log
    from app.extensions import db
    from app.models import Project
    from app.terminal import PORTS, TerminalError
    if user.is_owner or not may_use(user, project):
        raise TerminalError("This terminal is not available for you.")
    if uses_root(user):
        s = terminal.start(project, user, account, ip)
        pin(s["port"], [str(ip)])
        return s
    if terminal.open_for(project.id) is not None:
        raise TerminalError("A Claude terminal is already open on this project.")
    busy = jobs.busy_reason(project.id)
    if busy:
        raise TerminalError(busy)
    open_now = terminal.sessions()
    port = terminal.free_port({int(x.get("port") or terminal.PORT) for x in open_now})
    if port is None:
        names = []
        for x in open_now:
            op = db.session.get(Project, int(x["project_id"]))
            names.append(op.name if op else "?")
        raise TerminalError(f"{terminal.MAX_TERMINALS} terminals are already open ({', '.join(names)}). Close one first.")
    token = secrets.token_hex(24)
    args = start_args(project, user, account, ip, token, port)
    rc, out = run_d1(*args)
    if rc != 0 and "not a project checkout" in (out or ""):
        try:
            workspace.ensure_checkout(project)
        except workspace.WorkspaceError as e:
            raise TerminalError("The project's code is not on this server yet and could not be fetched from GitHub: " + str(e))
        rc, out = run_d1(*args)
    if rc != 0:
        raise TerminalError("The terminal did not start: " + (out or "no answer")[-300:])
    s = {"project_id": project.id, "user_id": user.id, "token": token, "ip": str(ip), "ips": [str(ip)], "at": time.time(), "port": port,
         "account_id": account.id if account is not None else None, "sandbox": True}
    d = terminal._records()
    d[str(project.id)] = s
    set_setting(terminal.KEY, d)
    log("Claude terminal opened", project_id=project.id, user=user,
        details=f"Darja 1 sandbox · from {ip} · port {port} · account {account.name if account else 'server default'}")
    db.session.commit()
    return s


def pin(port, ips):
    """An employee's Root terminal: keep THEIR address open on THEIR port with a rule the Root `allow` (the owner's address moved) cannot remove. Best effort:
    the Root helper's own rule is there too."""
    rc, out = run_d1("allow", str(int(port)), *[str(x) for x in ips])
    return rc == 0


def stop(user, project_id):
    """Close it (the Root `stop` is the right tool: the unit's own end-hook is the Darja 1 clean-up), say who did it, take over a new CRM link."""
    from app.auth import log
    from app.extensions import db
    from app.models import Project
    s = terminal.open_for(project_id)
    if s is None:
        return
    terminal._stop_unit(s)
    if not s.get("sandbox"):
        run_d1("unpin", str(int(s.get("port") or terminal.PORT)))      # an employee's Root terminal: its address rules go
    p = db.session.get(Project, int(project_id))
    if p is not None:
        sync_crm_link(p)
    log("Claude terminal closed", project_id=int(project_id), user=user, details=("Darja 1 sandbox" if s.get("sandbox") else "Root") + (" · by the owner" if user.is_owner else ""))
    db.session.commit()


def switch(project, user, account, ip):
    from app.auth import log
    from app.extensions import db
    from app.terminal import TerminalError
    s = terminal.open_for(project.id)
    if s is None:
        raise TerminalError("No terminal is open on this project.")
    terminal._stop_unit(s)
    if not s.get("sandbox"):
        run_d1("unpin", str(int(s.get("port") or terminal.PORT)))
    log("Claude terminal account switched", project_id=project.id, user=user, details=f"to {account.name if account else 'server default'}")
    db.session.commit()
    return start(project, user, account, ip)


def refresh_address(project_id, user, ip):
    """The person's network changed: open THIS terminal's port for the new address (`aidash-d1 allow`, one port only — never the Root `allow`, which
    rewrites every terminal port and would cut other people). The 3 newest addresses stay. Returns True when the address was new."""
    from app.auth import log
    from app.extensions import db
    from app.terminal import TerminalError
    s = terminal.open_for(project_id)
    if s is None:
        return False
    try:
        addr = str(ipaddress.ip_address(ip))
    except ValueError:
        return False
    known = [x for x in (s.get("ips") or [s.get("ip")]) if x]
    if addr in known:
        return False
    new = [addr] + known[:terminal.MAX_ADDRESSES - 1]
    rc, out = run_d1("allow", str(int(s.get("port") or terminal.PORT)), *new)
    if rc != 0:
        raise TerminalError("Could not allow your new address: " + (out or "no answer")[-200:])
    recs = terminal.sessions()
    for r in recs:
        if int(r["project_id"]) == int(project_id):
            r["ip"], r["ips"] = addr, new
    terminal._save(recs)
    log("Claude terminal address added", project_id=project_id, user=user, details=f"{addr} (allowed now: {', '.join(new)})")
    db.session.commit()
    return True


MAX_UPLOAD = 100 * 1024 * 1024


def upload_dir(project):
    from app import workspace
    return workspace.root_for(project).parent / ".shots" / "terminal-d1" / project.slug


def save_upload(project, fobj):
    """Save a file for the sandbox's Claude: into this project's own upload folder (the room sees that folder read-only, nothing else of .shots).
    Returns the full path. Same rules as the Root upload: cleaned unique name, 100 MB, stored only, never run."""
    import os
    from werkzeug.utils import secure_filename
    from app.terminal import TerminalError
    if terminal.open_for(project.id) is None:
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
