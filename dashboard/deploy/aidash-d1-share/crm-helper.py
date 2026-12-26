#!/usr/bin/env python3
"""Darja 1 IV CRM helper (PROTOTYPE, not installed). Run by ROOT on the host (never inside the sandbox) with the CRM's own Python:
    <crm>/venv/bin/python crm-helper.py --crm-dir <crm>/backend --crm-id p_xxx --actor "Name" --servers 1.2.3.4,5.6.7.8 [--backup-dir D] CMD ...
It does what Root Claude does by hand today (owner, 2026-12-21: "abhi root claude karta he wese hi"), but with fixed rules:
  * a local `.backup` copy of crm.db (gzip) BEFORE every write, one transaction (BEGIN IMMEDIATE), the CRM's own functions (load_detail / merge_detail /
    save_detail, projects.new_project_id ... for a new project), an activity-log row ("Created" / "Updated" / "Deleted", actor = the person);
  * it only touches the project given with --crm-id (the project's own link in the dashboard); `project-add` only when there is no link yet and no CRM
    project with that name exists;
  * it NEVER prints a secret: `show` leaves out every field with pass / secret / key / token in its name and the connection fields;
  * a new backup entry copies its server connection from an existing CRM entry of one of THIS project's servers (--servers), so the employee never sees
    or types a server password; an entry for any other server is refused;
  * `backup-delete` removes an entry only (the Allow card comes from the guard hook before the command runs); no command deletes a project.
Output: one JSON line {"ok": true, ...} or {"ok": false, "error": "..."}."""
import argparse
import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import time

SAFE_SHOW = ("id", "label", "what", "host", "destinationType", "frequency", "sourcePath", "extraExcludes", "retainCount", "status", "lastRunMs",
             "lastRunError", "lastRunFile", "dbEngine", "dbPath", "dbName", "localDeployPath", "destLabel")
WHAT = ("FILES", "DATABASE")
FREQ = ("Manual", "Daily", "Weekly", "Monthly")
ENTRY_ID = re.compile(r"^bk_[a-z0-9_]{3,40}$")
EDITABLE = {"label": 120, "frequency": None, "sourcePath": 300, "extraExcludes": 300, "retainCount": None, "notes": 2000, "dbPath": 300, "dbName": 80}
CLONE_DROP_PREFIX = ("lastRun",)
CLONE_DROP = ("runHistory", "status", "reminderIds", "id", "label", "notes", "what", "frequency", "sourcePath", "extraExcludes", "retainCount", "dbPath", "dbName")


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(code)


def die(msg):
    out({"ok": False, "error": msg}, 1)


def secretish(k):
    k = k.lower()
    return any(s in k for s in ("pass", "secret", "key", "token")) or k.startswith("conn") or k in ("dbusername", "dbhost", "dbport", "dbosuser")


def local_copy(crm_dir, backup_dir, action):
    """sqlite .backup of crm.db (consistent while the CRM runs), integrity check, gzip; own old copies (> 7 days) are removed."""
    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
    os.chmod(backup_dir, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(backup_dir, f"ivcrm-{stamp}-before-darja1-{action}.db")
    src = sqlite3.connect(os.path.join(crm_dir, "crm.db"))
    dst = sqlite3.connect(dest)
    src.backup(dst)
    ok = dst.execute("pragma integrity_check").fetchone()[0]
    src.close()
    dst.close()
    if ok != "ok":
        os.unlink(dest)
        die("the local copy of the CRM database failed its check, nothing was changed")
    with open(dest, "rb") as f, gzip.open(dest + ".gz", "wb") as g:
        shutil.copyfileobj(f, g)
    os.unlink(dest)
    for n in os.listdir(backup_dir):
        p = os.path.join(backup_dir, n)
        if n.startswith("ivcrm-") and "-before-darja1-" in n and time.time() - os.path.getmtime(p) > 7 * 86400:
            os.unlink(p)
    return dest + ".gz"


def activity(now, actor, action, detail):
    return {"id": f"act_{now}_{action.lower()}", "ts": now, "kind": "crm", "actorName": actor, "employeeId": "emp_admin", "employeeName": actor,
            "action": action, "module": "Projects", "detail": detail}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--crm-dir", required=True)
    ap.add_argument("--crm-id", default="")
    ap.add_argument("--actor", required=True)
    ap.add_argument("--servers", default="")
    ap.add_argument("--folders", default="", help="the project's own site folders: a backup entry may only point inside them")
    ap.add_argument("--dbs", default="", help="the project's own database names, when the dashboard knows them")
    ap.add_argument("--backup-dir", default="/root/db-backups")
    ap.add_argument("--link-file", default="", help="project-add writes {\"crm_id\": ...} here (the broker and the dashboard read it)")
    ap.add_argument("cmd")
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9 ._()-]{2,80}", a.actor):
        die("bad actor")
    os.chdir(a.crm_dir)
    sys.path.insert(0, a.crm_dir)
    from database import get_db
    from project_detail import load_detail, merge_detail, save_detail, append_activity, empty_detail
    servers = [s for s in a.servers.split(",") if s]
    db = get_db()
    now = int(time.time() * 1000)

    def project():
        if not a.crm_id:
            die("this project is not linked to IV CRM yet (use project-add first)")
        row = db.execute("SELECT id,code,name,status,detail_json FROM projects WHERE id=?", (a.crm_id,)).fetchone()
        if not row:
            die("the linked IV CRM project was not found")
        return row

    folders = [f.rstrip("/") for f in a.folders.split(",") if f.startswith("/home/")]
    dbs = [d for d in a.dbs.split(",") if d]

    def own_path(v, what):
        inside = lambda p, roots: any(p == r or p.startswith(r + "/") for r in roots)
        # realpath: a link inside the project must not lead the backup somewhere else
        if os.path.normpath(v) != v.rstrip("/") or not inside(v, folders) or not inside(os.path.realpath(v), [os.path.realpath(f) for f in folders]):
            die(f"{what} must be inside this project's own folders: {', '.join(folders) or 'none recorded, ask the owner'}")

    def own_db(v):
        if v not in dbs:
            die(f"--db-name must be one of this project's own databases: {', '.join(dbs) or 'none recorded, ask the owner'}")

    sub = argparse.ArgumentParser(prog=a.cmd)
    if a.cmd == "show":
        r = project()
        d = load_detail(r)
        ents = [{k: e.get(k) for k in SAFE_SHOW if k in e and not secretish(k)} | {"notes": (e.get("notes") or "")[:300]} for e in (d.get("backups") or [])]
        out({"ok": True, "project": {"id": r["id"], "code": r["code"], "name": r["name"], "status": r["status"]}, "backups": ents})

    if a.cmd == "backup-add":
        sub.add_argument("--id", required=True)
        sub.add_argument("--label", required=True)
        sub.add_argument("--what", required=True, choices=WHAT)
        sub.add_argument("--server", required=True, help="the project's server (its IP / host): the connection is copied from an existing entry of that server")
        sub.add_argument("--frequency", default="Manual", choices=FREQ)
        sub.add_argument("--source-path", default="")
        sub.add_argument("--exclude", default="")
        sub.add_argument("--retain", type=int, default=3)
        sub.add_argument("--db-engine", default="", choices=("", "MYSQL", "SQLITE"))
        sub.add_argument("--db-path", default="")
        sub.add_argument("--db-name", default="")
        sub.add_argument("--notes", default="")
        p = sub.parse_args(a.rest)
        r = project()
        if not ENTRY_ID.match(p.id) or not 1 <= p.retain <= 30 or len(p.label) > 120 or len(p.notes) > 2000:
            die("bad entry id / retain / label / notes")
        if p.server not in servers:
            die(f"'{p.server}' is not one of this project's servers")
        if p.what == "FILES" and not p.source_path.startswith("/"):
            die("a files backup needs an absolute --source-path")
        if p.what == "DATABASE" and not (p.db_engine and (p.db_path or p.db_name)):
            die("a database backup needs --db-engine and --db-path (SQLite) or --db-name (MySQL)")
        if p.what == "FILES":
            own_path(p.source_path, "--source-path")
        if p.what == "DATABASE":
            if p.db_path:
                own_path(p.db_path, "--db-path")
            if p.db_name:
                own_db(p.db_name)
        d = load_detail(r)
        ents = list(d.get("backups") or [])
        if any(e.get("id") == p.id for e in ents):
            die("an entry with this id already exists (use backup-update)")
        ref = None
        for (dj,) in db.execute("SELECT detail_json FROM projects WHERE detail_json IS NOT NULL").fetchall():
            for e in (json.loads(dj).get("backups") or []):
                if isinstance(e, dict) and e.get("connHost") == p.server and e.get("host") == "VPS_SSH":
                    ref = ref or e
        if ref is None:
            die("no existing CRM backup entry uses this server, so its connection cannot be copied: ask the owner to add the first entry by hand")
        e = {k: v for k, v in ref.items() if not k.startswith(CLONE_DROP_PREFIX) and k not in CLONE_DROP}
        e.update(id=p.id, label=p.label, what=p.what, frequency=p.frequency, status=None, sourcePath=p.source_path if p.what == "FILES" else "",
                 extraExcludes=p.exclude, retainCount=p.retain, reminderIds=[], notes=p.notes,
                 dbEngine=p.db_engine or "NONE", dbPath=p.db_path if p.db_engine == "SQLITE" else "", dbName=p.db_name if p.db_engine == "MYSQL" else "")
        copy = local_copy(a.crm_dir, a.backup_dir, "backup-add")
        db.execute("BEGIN IMMEDIATE")
        d2 = append_activity(merge_detail(d, {"backups": ents + [e]}), [activity(now, a.actor, "Updated", f"Backup entry '{p.label}' added")])
        save_detail(db, a.crm_id, d2)
        db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, a.crm_id))
        db.commit()
        out({"ok": True, "added": p.id, "local_copy": copy})

    if a.cmd in ("backup-update", "backup-delete"):
        sub.add_argument("--id", required=True)
        if a.cmd == "backup-update":
            for k, v in (("label", str), ("frequency", str), ("source-path", str), ("exclude", str), ("retain", int), ("notes", str), ("db-path", str), ("db-name", str)):
                sub.add_argument("--" + k, type=v, default=None)
        p = sub.parse_args(a.rest)
        r = project()
        d = load_detail(r)
        ents = list(d.get("backups") or [])
        idx = next((i for i, e in enumerate(ents) if e.get("id") == p.id), None)
        if idx is None:
            die("no such backup entry in this project")
        if a.cmd == "backup-update":
            changes = {}
            for opt, key in (("label", "label"), ("frequency", "frequency"), ("source_path", "sourcePath"), ("exclude", "extraExcludes"), ("retain", "retainCount"),
                             ("notes", "notes"), ("db_path", "dbPath"), ("db_name", "dbName")):
                v = getattr(p, opt)
                if v is None:
                    continue
                if key == "frequency" and v not in FREQ:
                    die("frequency must be Manual, Daily, Weekly or Monthly")
                if key == "retainCount" and not 1 <= v <= 30:
                    die("retain must be 1 to 30")
                lim = EDITABLE.get(key)
                if lim and len(str(v)) > lim:
                    die(f"{opt} is too long")
                if key in ("sourcePath", "dbPath") and v:
                    if not v.startswith("/"):
                        die(f"{opt} must be an absolute path")
                    own_path(v, "--" + opt.replace("_", "-"))
                if key == "dbName" and v:
                    own_db(v)
                changes[key] = v
            if not changes:
                die("nothing to change")
            copy = local_copy(a.crm_dir, a.backup_dir, "backup-update")
            db.execute("BEGIN IMMEDIATE")
            ents[idx] = {**ents[idx], **changes}
            msg = f"Backup entry '{ents[idx].get('label')}' changed: {', '.join(sorted(changes))}"
            action = "Updated"
        else:
            copy = local_copy(a.crm_dir, a.backup_dir, "backup-delete")
            db.execute("BEGIN IMMEDIATE")
            msg = f"Backup entry '{ents[idx].get('label')}' deleted"
            del ents[idx]
            action = "Deleted"
        d2 = append_activity(merge_detail(d, {"backups": ents}), [activity(now, a.actor, action, msg)])
        save_detail(db, a.crm_id, d2)
        db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, a.crm_id))
        db.commit()
        out({"ok": True, "done": action.lower(), "entry": p.id, "local_copy": copy})

    if a.cmd == "project-add":
        sub.add_argument("--name", required=True)
        sub.add_argument("--description", default="")
        sub.add_argument("--start-date", required=True, help="YYYY-MM-DD")
        sub.add_argument("--end-date", default="")
        sub.add_argument("--estimate-hr", type=int, default=0)
        sub.add_argument("--tech", default="", help="a technology name that exists in the CRM masters")
        sub.add_argument("--team", default="", help="comma separated staff names that exist in the CRM")
        sub.add_argument("--client-name", default="")
        sub.add_argument("--client-phone", default="")
        p = sub.parse_args(a.rest)
        if a.crm_id:
            die("this project is already linked to IV CRM")
        if not re.fullmatch(r"[^\x00-\x1f]{2,120}", p.name) or len(p.description) > 2000 or not 0 <= p.estimate_hr <= 10000:
            die("bad name / description / estimate")
        if db.execute("SELECT id FROM projects WHERE lower(name)=lower(?)", (p.name,)).fetchone():
            die("a CRM project with this name already exists: link it instead of adding a new one")
        import calendar
        def ms(s):
            try:
                return calendar.timegm(time.strptime(s, "%Y-%m-%d")) * 1000
            except ValueError:
                die("dates must look like 2026-12-31")
        start, end = ms(p.start_date), (ms(p.end_date) if p.end_date else None)
        tech = None
        if p.tech:
            for (iid, dj) in db.execute("SELECT id,data_json FROM master_items WHERE entity_key='technology'").fetchall():
                if (json.loads(dj).get("name") or "").lower() == p.tech.lower():
                    tech = {"technologyId": iid, "technologyName": json.loads(dj).get("name")}
            if tech is None:
                die(f"the technology '{p.tech}' is not in the CRM masters")
        team = []
        for nm in [x.strip() for x in p.team.split(",") if x.strip()]:
            s = db.execute("SELECT id FROM staff WHERE lower(name)=lower(?)", (nm,)).fetchall()
            if len(s) != 1:
                die(f"the staff name '{nm}' matches {len(s)} people in the CRM")
            team.append(s[0]["id"])
        import projects as P
        body = {"projectNo": "PRJ-AUTO", "name": p.name, "startMs": start, "endMs": end, "assigneeIds": [], "description": p.description, "estimateHr": p.estimate_hr,
                "technologies": ([{**tech, "estimateHr": p.estimate_hr, "assigneeIds": team, "assigneeRates": {}}] if tech else []),
                "access": [{"userId": u, "permission": "CREDENTIALS"} for u in team],
                "client": {"isExisting": False, "existingClientId": None, "name": p.client_name, "phone": p.client_phone, "loginId": "", "password": ""},
                "costing": {"basis": "DYNAMIC", "fixedRate": None}}
        copy = local_copy(a.crm_dir, a.backup_dir, "project-add")
        db.execute("BEGIN IMMEDIATE")
        pid = P.new_project_id()
        form = P.normalize_form_in(body, db)
        form = P.sync_member_assigned_at({}, form, now, exclude_ids=[])
        form["projectNo"] = P.new_project_no(db)
        lr = P.list_row_from_form(pid, form, db, used_hr=0, status="ON_TIME")
        dn = P.denorm_from_list_row(pid, form, lr)
        det = append_activity(empty_detail(), [activity(now, a.actor, "Created", f"{p.name} created")])
        db.execute("INSERT INTO projects (id,code,name,client_id,client_name,start_ms,due_ms,est_hr,used_hr,status,form_json,list_json,detail_json,created_at,updated_at) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (pid, dn["code"], dn["name"], dn["client_id"], dn["client_name"], dn["start_ms"], dn["due_ms"], dn["est_hr"], dn["used_hr"], dn["status"],
                    json.dumps(form), json.dumps(lr), json.dumps(det), now, now))
        db.commit()
        if a.link_file:
            tmp = a.link_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"crm_id": pid, "code": dn["code"], "name": dn["name"], "at": now}, f)
            os.chmod(tmp, 0o644)
            os.replace(tmp, a.link_file)
        out({"ok": True, "crm_id": pid, "code": dn["code"], "name": dn["name"], "local_copy": copy, "link_this_id_to_the_dashboard_project": True})

    die("unknown command (show, project-add, backup-add, backup-update, backup-delete)")


if __name__ == "__main__":
    main()
