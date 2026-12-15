"""Projects overview (S2): KPI tiles, Health / Activity log / Approvals panels, project cards + list.
Also: the Owner recording a client's answer from the Approvals panel, and marking alerts seen."""
from flask import jsonify, Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import health
from app.auth import can_see_project, log, owner_required, visible_projects_query
from app.clock import now
from app.extensions import db
from app.models import ActivityLog, Alert, Change, ChangeMessage, Project

bp = Blueprint("main", __name__)

ACTIVITY_ICON = {
    "Go Live": ("rocket", 150), "Rollback": ("undo", 24), "Client approved": ("check", 150),
    "Client asked changes": ("activity", 35), "Approved for client": ("check", 150), "Changes for client": ("x", 35),
    "Sent to client": ("send", 215), "Prompt": ("activity", 265), "Backup": ("db", 175), "Restore": ("db", 24),
    "Sync": ("sync", 199), "Beta deploy": ("upload", 220), "Alert": ("bell", 0), "Tests": ("check", 160),
    "Settings": ("activity", 240),
}


def _safe_back(default):
    back = request.referrer or ""
    return back if back.startswith(request.host_url) else default


@bp.get("/")
def index():
    return redirect(url_for("main.projects"))


@bp.get("/projects")
@login_required
def projects():
    all_projects = visible_projects_query(current_user).order_by(Project.name).all()
    p_ids = [p.id for p in all_projects]
    last_work = {}
    if p_ids:
        for pid, ts in (db.session.query(ActivityLog.project_id, db.func.max(ActivityLog.created_at))
                        .filter(ActivityLog.project_id.in_(p_ids))
                        .group_by(ActivityLog.project_id).all()):
            if ts is not None:
                last_work[pid] = ts
    rows = [health.summary(p) for p in all_projects]
    rows.sort(key=lambda r: (last_work.get(r["p"].id) or r["p"].created_at), reverse=True)
    ids = [r["p"].id for r in rows]

    counts = {k: sum(1 for r in rows if r["level"] == k) for k in ("ok", "warn", "bad")}
    activity = (ActivityLog.query.filter(ActivityLog.project_id.in_(ids))
                .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(14).all()) if ids else []
    pending = (Change.query.filter(Change.project_id.in_(ids), Change.status == "client").all()) if ids else []
    pending.sort(key=lambda c: c.approval.sent_at if c.approval else now())
    approved = (Change.query.filter(Change.project_id.in_(ids), Change.status == "approved").all()) if ids else []

    ai = None
    from app.models.setting import get_setting as _gs
    if current_user.is_owner and not _gs("ai_cost_hidden"):
        from app import ai_budget
        starts = ai_budget.period_starts()
        left, base = ai_budget.balance()
        ai = {"left": left, "low": ai_budget.low_amount(), "today": ai_budget.spend(since=starts["today"]),
              "month": ai_budget.spend(since=starts["month"]),
              "near": [r for r in (dict(zip(("spent", "lim", "pct"), ai_budget.limit_state(p)), p=p)
                                   for p in Project.query.filter(Project.ai_monthly_limit_usd.isnot(None)).all())
                       if r["pct"] is not None and r["pct"] >= 80]}
    terms, max_terms = [], 4
    if current_user.is_owner:
        from datetime import datetime, timezone
        from app import terminal
        max_terms = terminal.MAX_TERMINALS
        by_id = {p.id: p for p in all_projects}
        for s_ in terminal.sessions():
            pid = int(s_["project_id"])
            pr = by_id.get(pid) or db.session.get(Project, pid)
            terms.append({"id": pid, "name": pr.name if pr else "Project %d" % pid,
                          "at": datetime.fromtimestamp(float(s_.get("at") or 0), timezone.utc).replace(tzinfo=None)})
    return render_template("pages/projects.html", page="projects", crumb="Overview", title="Projects", terms=terms, max_terms=max_terms,
                           rows=rows, counts=counts, activity=activity, pending=pending, approved=approved,
                           total_open=sum(r["open"] for r in rows), total_waiting=sum(r["waiting"] for r in rows),
                           ACTIVITY_ICON=ACTIVITY_ICON, slow_after=health.APPROVAL_SLOW, now=now(), ai=ai)


@bp.post("/changes/<int:change_id>/answer")
@login_required
@owner_required
def record_answer(change_id):
    """Owner records the client's answer (e.g. given on a call). Always with a note, always logged."""
    c = db.session.get(Change, change_id)
    if c is None or not can_see_project(current_user, c.project_id):
        abort(404)
    a = c.approval
    if c.status != "client" or a is None or a.decision:
        flash("This change is not waiting for the client any more.", "bad")
        return redirect(_safe_back(url_for("main.projects")))
    yes = request.form.get("decision") == "approved"
    note = (request.form.get("note") or "").strip()
    if not note:
        flash("Write how the client approved." if yes else "Write what the client wants changed.", "bad")
        return redirect(_safe_back(url_for("main.projects")))
    a.decision = "approved" if yes else "changes"
    a.decided_at = now()
    a.comment = note
    a.recorded_by_id = current_user.id
    c.status = "approved" if yes else "changes"
    if not yes:
        db.session.add(ChangeMessage(change_id=c.id, sender="owner", user_id=current_user.id,
                                     body=f"Client asked for changes: {note}"))
    log("Approved for client" if yes else "Changes for client", project_id=c.project_id, details=f"{c.title} — {note}")
    db.session.commit()
    flash("Approved. It is ready to go live." if yes else "Sent back with the client's note.", "ok")
    return redirect(_safe_back(url_for("main.projects")))


@bp.get("/backups")
@login_required
def backups():
    return render_template("pages/placeholder.html", page="backups", title="Backups",
                           lead="Daily database + files backups and a snapshot before every Go Live.",
                           next_step="Step 11 brings backups to cloud storage and Restore.")


@bp.post("/alerts/seen")
@login_required
def alerts_seen():
    q = Alert.query.filter(Alert.seen_at.is_(None))
    if not current_user.is_owner:
        ids = [p.id for p in visible_projects_query(current_user).with_entities(Project.id)]
        q = q.filter(Alert.project_id.in_(ids))
    for a in q.all():
        a.seen_at = now()
    db.session.commit()
    return redirect(_safe_back(url_for("main.projects")))


@bp.get("/health")
def health_check():
    """Plain liveness check for the monitor / deploy script."""
    return {"ok": True}


def _iso_utc(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else ""


@bp.get("/manage/projects")
@login_required
@owner_required
def manage_projects():
    """Mobile-first admin PWA page to quickly toggle projects Active / Inactive and Servers Connected / Paused."""
    from app.models import Environment, Server
    from app.models.setting import get_setting
    active_map = dict(get_setting("project_active_since") or {})
    projects_list = Project.query.order_by(Project.is_active.desc(), Project.name.asc()).all()
    items = []
    for p in projects_list:
        live = p.env("live")
        live_host = live.url.replace("https://", "").replace("http://", "").split("/")[0] if live and live.url else ""
        since_iso = ""
        if p.is_active:
            since_iso = active_map.get(str(p.id)) or _iso_utc(getattr(p, "updated_at", None) or p.created_at)
        items.append({
            "p": p,
            "live_host": live_host,
            "active_since": since_iso,
        })
    active_count = sum(1 for p in projects_list if p.is_active)

    servers_list = Server.query.order_by(Server.paused.asc(), Server.name.asc()).all()
    env_counts = dict(db.session.query(Environment.server_id, db.func.count(Environment.id))
                      .filter(Environment.server_id.isnot(None))
                      .group_by(Environment.server_id).all())
    server_items = [{"s": s, "env_count": env_counts.get(s.id, 0)} for s in servers_list]
    srv_paused = sum(1 for s in servers_list if s.paused)
    return render_template(
        "pages/manage_projects.html",
        items=items,
        total_count=len(projects_list),
        active_count=active_count,
        inactive_count=len(projects_list) - active_count,
        servers=server_items,
        srv_total=len(servers_list),
        srv_active=len(servers_list) - srv_paused,
        srv_paused=srv_paused,
    )


@bp.post("/manage/servers/<int:server_id>/toggle")
@login_required
@owner_required
def manage_server_toggle(server_id):
    """Pause or resume a server (JSON API for the admin mobile PWA)."""
    from app.models import Server
    s = db.session.get(Server, server_id)
    if s is None:
        return jsonify({"ok": False, "error": "Server not found."}), 404
    data = request.get_json(silent=True) or {}
    if "paused" in data:
        s.paused = bool(data["paused"])
    else:
        s.paused = not s.paused
    log("Settings", details=f"Server {s.name}: {'paused' if s.paused else 'resumed'} (mobile toggle)")
    db.session.commit()
    total = Server.query.count()
    paused = Server.query.filter_by(paused=True).count()
    return jsonify({
        "ok": True,
        "id": s.id,
        "name": s.name,
        "paused": s.paused,
        "counts": {"total": total, "active": total - paused, "paused": paused},
    })


@bp.post("/manage/projects/<int:project_id>/toggle")
@login_required
@owner_required
def manage_project_toggle(project_id):
    """Toggle a project's Active / Inactive state (JSON API for the admin mobile PWA)."""
    from app.models.setting import get_setting, set_setting
    p = db.session.get(Project, project_id)
    if p is None:
        return jsonify({"ok": False, "error": "Project not found."}), 404
    data = request.get_json(silent=True) or {}
    if "active" in data:
        p.is_active = bool(data["active"])
    else:
        p.is_active = not p.is_active
    active_map = dict(get_setting("project_active_since") or {})
    since_iso = ""
    if p.is_active:
        since_iso = _iso_utc(now())
        active_map[str(p.id)] = since_iso
    else:
        active_map.pop(str(p.id), None)
    set_setting("project_active_since", active_map)
    state_label = "Active" if p.is_active else "Inactive"
    log("Project settings", project_id=p.id, details=f"Project marked {state_label} (mobile toggle)")
    db.session.commit()
    total = Project.query.count()
    active = Project.query.filter_by(is_active=True).count()
    return jsonify({
        "ok": True,
        "id": p.id,
        "name": p.name,
        "is_active": p.is_active,
        "active_since": since_iso,
        "counts": {"total": total, "active": active, "inactive": total - active},
    })


@bp.get("/manage/manifest.webmanifest")
def manage_manifest():
    """Dedicated Web App Manifest scoped strictly to /manage/ so only this page installs as a PWA."""
    from flask import Response
    import json
    manifest = {
        "id": "/manage/projects",
        "name": "Projects Control · Aided",
        "short_name": "Projects",
        "description": "Admin mobile console to toggle projects Active or Inactive.",
        "start_url": "/manage/projects",
        "scope": "/manage/",
        "display": "standalone",
        "orientation": "portrait",
        "theme_color": "#18181b",
        "background_color": "#f4f4f5",
        "icons": [
            {"src": url_for("static", filename="pwa/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": url_for("static", filename="pwa/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    return Response(json.dumps(manifest), mimetype="application/manifest+json")


@bp.get("/manage/sw.js")
def manage_sw():
    """Minimal network-first service worker scoped to /manage/ for PWA installability."""
    from flask import Response
    js = """self.addEventListener('install', (e) => { self.skipWaiting(); });
self.addEventListener('activate', (e) => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request));
});
"""
    resp = Response(js, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/manage/"
    return resp


@bp.get("/ping")
@login_required
def ping():
    return jsonify({"ok": True})
