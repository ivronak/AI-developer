"""The owner's Claude terminal page (see app/terminal.py). Owner only."""
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import cc_logins, terminal
from app.auth import owner_required, project_or_404
from app.models import ClaudeAccount

bp = Blueprint("terminal", __name__)


def _back(p):
    return redirect(url_for("projects.detail", project_id=p.id) + "#chat")


@bp.get("/projects/<int:project_id>/terminal")
@login_required
@owner_required
def page(project_id):
    return _back(project_or_404(project_id))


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
    wants_json = request.headers.get("X-Fetch") == "1"          # the Projects page closes a terminal without leaving the page
    try:
        terminal.stop(current_user, p.id)
        if wants_json:
            return jsonify(ok=True, name=p.name)
        flash("Closing the terminal.", "ok")
    except terminal.TerminalError as e:
        if wants_json:
            return jsonify(ok=False, error=str(e)), 400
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


@bp.post("/projects/<int:project_id>/terminal/ping")
@login_required
@owner_required
def ping(project_id):
    """The open Claude tab calls this now and then: if the owner's address changed, the firewall follows (no need to close and open)."""
    p = project_or_404(project_id)
    try:
        changed = terminal.refresh_address(p.id, current_user, request.remote_addr or "")
    except terminal.TerminalError as e:
        return jsonify(ok=False, error=str(e)), 500
    return jsonify(ok=True, changed=changed, open=terminal.open_for(p.id) is not None)
