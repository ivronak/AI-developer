"""The owner's Claude terminal page (see app/terminal.py). Owner only; every start needs a fresh authenticator code."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import cc_logins, rootd, terminal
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
    return render_template("projects/terminal.html", page="projects", crumb=f"{p.name} · Claude terminal", p=p, s=s,
                           src=terminal.url(s, request.host) if s else "", other=other,
                           accounts=cc_logins.accounts(), rootd=rootd.status(), port=terminal.PORT)


@bp.post("/projects/<int:project_id>/terminal/start")
@login_required
@owner_required
def start(project_id):
    p = project_or_404(project_id)
    acc = cc_logins.pick(request.form.get("account", type=int))
    try:
        terminal.start(p, current_user, acc, request.form.get("code", ""), request.remote_addr or "")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)


@bp.post("/projects/<int:project_id>/terminal/stop")
@login_required
@owner_required
def stop(project_id):
    p = project_or_404(project_id)
    try:
        terminal.stop(current_user, request.form.get("code", ""))
        flash("Closing the terminal.", "ok")
    except terminal.TerminalError as e:
        flash(str(e), "bad")
    return _back(p)
