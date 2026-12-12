"""The owner's Claude terminal page (see app/terminal.py). Owner only."""
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import cc_logins, terminal
from app.auth import owner_required, project_or_404
from app.models import ClaudeAccount

bp = Blueprint("terminal", __name__)


def _back(p):
    return redirect(url_for("terminal.page", project_id=p.id))


@bp.get("/projects/<int:project_id>/terminal")
@login_required
@owner_required
def page(project_id):
    p = project_or_404(project_id)
    s = terminal.open_for(p.id)
    other = terminal.state() if s is None else None
    from app.extensions import db
    from app.models import ClaudeAccount
    cur = db.session.get(ClaudeAccount, s.get("account_id")) if s and s.get("account_id") else None
    return render_template("projects/terminal.html", page="projects", crumb=f"{p.name} · Claude terminal", p=p, s=s, cur=cur,
                           src=terminal.url(s, request.host) if s else "", other=other,
                           accounts=cc_logins.accounts(), port=terminal.PORT)


@bp.post("/projects/<int:project_id>/terminal/start")
@login_required
@owner_required
def start(project_id):
    p = project_or_404(project_id)
    acc = cc_logins.pick(request.form.get("account", type=int))
    try:
        terminal.start(p, current_user, acc, request.remote_addr or "")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)


@bp.post("/projects/<int:project_id>/terminal/stop")
@login_required
@owner_required
def stop(project_id):
    p = project_or_404(project_id)
    try:
        terminal.stop(current_user)
        flash("Closing the terminal.", "ok")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)


@bp.post("/projects/<int:project_id>/terminal/upload")
@login_required
@owner_required
def upload(project_id):
    p = project_or_404(project_id)
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify(error="Pick a file first."), 400
    try:
        path = terminal.save_upload(p, f)
    except terminal.TerminalError as e:
        return jsonify(error=str(e)), 400
    return jsonify(path=path, name=f.filename[:120])


@bp.post("/projects/<int:project_id>/terminal/switch")
@login_required
@owner_required
def switch(project_id):
    p = project_or_404(project_id)
    acc = cc_logins.pick(request.form.get("account", type=int))
    try:
        terminal.switch(p, current_user, acc, request.remote_addr or "")
        flash("Opened again with the other account. Same chat.", "ok")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)
