"""The owner's Claude terminal page (see app/terminal.py). Owner only."""
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import cc_logins, terminal, terminal_d1
from app.auth import project_or_404, terminal_access_required
from app.extensions import db
from app.models import ClaudeAccount

bp = Blueprint("terminal", __name__)


def _back(p):
    return redirect(url_for("projects.detail", project_id=p.id) + "#chat")


@bp.get("/projects/<int:project_id>/terminal")
@login_required
@terminal_access_required
def page(project_id):
    return _back(project_or_404(project_id))


@bp.post("/projects/<int:project_id>/terminal/start")
@login_required
@terminal_access_required
def start(project_id):
    p = project_or_404(project_id)
    acc = cc_logins.pick(request.form.get("account", type=int))
    try:
        if current_user.is_owner:
            terminal.start(p, current_user, acc, request.remote_addr or "")
        else:
            terminal_d1.start(p, current_user, acc, request.remote_addr or "")      # Darja 1: the sandbox (never reached by the owner)
    except terminal.TerminalError as e:
        flash(str(e), "bad")
        return _back(p)
    _warn_live_ahead(p)
    return _back(p)


def _warn_live_ahead(p):
    """Look at the live folder right now (read-only) and say it when it has edits GitHub does not have: Claude works on the GitHub code (owner 2026-12-17).
    Never stops the terminal: the page banner and Claude's own Step 0 do the rest."""
    from app import livesync
    try:
        st = livesync.refresh(p)
    except Exception:                       # unreachable server, not a git folder, ...: the card on the page says "could not compare"
        db.session.rollback()
        return
    if not st or not st.get("fetch_ok"):
        return
    n, ahead = len(st.get("files", [])) + len(st.get("new", [])), st.get("ahead", 0)
    if n or ahead:
        flash("Terminal opened. Live has " + (f"{n} file{'s' if n != 1 else ''} not on GitHub" if n else "") + (" and " if n and ahead else "") + (f"{ahead} commit{'s' if ahead != 1 else ''} not pushed" if ahead else "")
              + ". Push them first (Code on live card), or Claude starts from older code.", "warn")


@bp.post("/projects/<int:project_id>/terminal/stop")
@login_required
@terminal_access_required
def stop(project_id):
    p = project_or_404(project_id)
    wants_json = request.headers.get("X-Fetch") == "1"          # the Projects page closes a terminal without leaving the page
    try:
        if current_user.is_owner:
            terminal.stop(current_user, p.id)
        else:
            terminal_d1.stop(current_user, p.id)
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
@terminal_access_required
def upload(project_id):
    p = project_or_404(project_id)
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify(error="Pick a file first."), 400
    s = terminal.open_for(p.id)
    try:
        # a sandbox terminal gets the file in ITS upload folder (whoever sends it, the owner too); every other terminal keeps the Root folder
        path = terminal_d1.save_upload(p, f) if s and s.get("sandbox") else terminal.save_upload(p, f)
    except terminal.TerminalError as e:
        return jsonify(error=str(e)), 400
    return jsonify(path=path, name=f.filename[:120])


@bp.post("/projects/<int:project_id>/terminal/switch")
@login_required
@terminal_access_required
def switch(project_id):
    p = project_or_404(project_id)
    acc = cc_logins.pick(request.form.get("account", type=int))
    try:
        if current_user.is_owner:
            terminal.switch(p, current_user, acc, request.remote_addr or "")
        else:
            terminal_d1.switch(p, current_user, acc, request.remote_addr or "")
        flash("Opened again with the other account. Same chat.", "ok")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)


@bp.post("/projects/<int:project_id>/terminal/ping")
@login_required
@terminal_access_required
def ping(project_id):
    """The open Claude tab calls this now and then: if the owner's address changed, the firewall follows (no need to close and open)."""
    p = project_or_404(project_id)
    try:
        if current_user.is_owner:
            changed = terminal.refresh_address(p.id, current_user, request.remote_addr or "")
        else:
            changed = terminal_d1.refresh_address(p.id, current_user, request.remote_addr or "")
    except terminal.TerminalError as e:
        return jsonify(ok=False, error=str(e)), 500
    return jsonify(ok=True, changed=changed, open=terminal.open_for(p.id) is not None)
