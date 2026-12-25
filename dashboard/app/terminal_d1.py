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


SITE_HOME_RE = re.compile(r"^(/home/[a-z0-9][a-z0-9.-]{0,80})(/|$)")


def _site_homes(project, srv):
    """The project's own website folders (/home/<domain>) on this remote server, live first. A command in the room then runs as that folder's owner,
    never as root (owner 2026-12-25). Comes from the project's own environments, never from the room."""
    out = []
    for env in sorted((e for e in project.environments if e.server_id == srv.id), key=lambda e: e.kind != "live"):
        m = SITE_HOME_RE.match((env.deploy_path or "").rstrip("/") + "/")
        if m and ".." not in m[1] and m[1] not in out:
            out.append(m[1])
    return out[:2]


CRM_FOLDER_RE = re.compile(r"^(/home/u[0-9]+/domains/[a-z0-9][a-z0-9.-]{0,80}|/home/(?!u[0-9]+/)[a-z0-9][a-z0-9.-]{0,80})(/|$)")


def _own_folders(project):
    """The project's own site folders, for the CRM backup entries the sandbox may add (owner 2026-12-25). On a shared host the site's own domain
    folder, never the whole account."""
    out = []
    for env in project.environments:
        m = CRM_FOLDER_RE.match((env.deploy_path or "").rstrip("/") + "/")
        if m and ".." not in m[1] and m[1] not in out:
            out.append(m[1])
    return out[:6]


def _own_dbs(project):
    return sorted({e.db_name for e in project.environments if e.db_name and re.fullmatch(r"[A-Za-z0-9_]{1,64}", e.db_name)})[:6]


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
        sites = _site_homes(project, srv) if srv.ssh_user == "root" else []      # a shared-host login (Hostinger) already IS the site's own user
        if srv.ssh_user == "root" and not sites:
            continue                                                  # root on a shared server with no site of this project to run as: not offered (owner 2026-12-25)
        known = str(remote._known_hosts(srv))
        for k, site in enumerate(sites or [""]):
            ssh.append({"alias": _alias(srv.name) + ("-preview" if k else ""), "user": srv.ssh_user, "host": srv.host, "port": int(srv.port or 22), "known_hosts": known,
                        **({"site": site} if site else {})})
    aliases = [e["alias"] for e in ssh]
    for i, e in enumerate(ssh):                                       # two servers with the same name: number them
        if aliases.count(e["alias"]) > 1:
            e["alias"] = f"{e['alias']}-{i + 1}"[:30]
    host = betas.names(project)["host"]
    import os
    web_root = ""
    if live_path:
        site = os.path.dirname(live_path)
        cand = live_path if live_path.endswith("/public_html") else site + "/public_html"
        web_root = cand if os.path.isdir(cand) and (cand == live_path or live_path.startswith(site + "/")) and re.fullmatch(r"/home/[a-z0-9][a-z0-9.-]{0,80}/public_html", cand) else ""
    preview = f"/home/{host}" if HOST_RE.match(host or "") and os.path.isdir(f"/home/{host}") else ""     # this project's own preview site, when it is on this server
    spec = {"pid": project.id, "slug": project.slug, "name": " ".join((project.name or project.slug).split())[:120], "actor": actor,
            "repo": project.github_repo if REPO_RE.match(project.github_repo or "") else "", "live_path": live_path, "web_path": web_root, "preview_path": preview, "mysql": mysql,
            "ssh": ssh, "hosts": [host] if HOST_RE.match(host or "") else [], "servers": servers, "folders": _own_folders(project), "dbs": _own_dbs(project),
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
    from app import cc_logins
    if cc_logins.owner_only(account):
        raise TerminalError("That Claude account is not available to you. Pick another one.")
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


def close_for(actor, user_id, project_ids=None):
    """Close this person's open terminals (all, or only on these projects): access turned off, project taken away, or level lowered (owner 2026-12-25)."""
    for s in terminal.sessions():
        if int(s.get("user_id") or 0) == user_id and (project_ids is None or int(s["project_id"]) in project_ids):
            stop(actor, int(s["project_id"]))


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

