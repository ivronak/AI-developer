"""Project -> Files tab: a read-only file manager for the live folder (owner only). See app/files.py for the rules."""
import re

from flask import Blueprint, Response, jsonify, request, stream_with_context
from flask_login import login_required

from app import files, remote
from app.auth import log, owner_required, project_or_404
from app.blueprints.projects import PATH_RE
from app.extensions import db

bp = Blueprint("files", __name__)


def _live(p):
    """(server, live folder) of the project, or a JSON error response."""
    live = p.env("live")
    if live is None or live.server is None or not live.deploy_path or not PATH_RE.match(live.deploy_path) or ".." in live.deploy_path:
        return None, None, (jsonify(error="Connect the project to its server first (Settings tab): then its live folder shows up here."), 400)
    return live.server, live.deploy_path.rstrip("/") or "/", None


@bp.get("/projects/<int:project_id>/files/list")
@login_required
@owner_required
def list_dir(project_id):
    p = project_or_404(project_id)
    server, root, bad = _live(p)
    if bad:
        return bad
    try:
        out = files.list_dir(server, root, request.args.get("path", ""))
    except files.FileError as e:
        return jsonify(error=str(e)), 400
    except remote.RemoteError as e:
        return jsonify(error=str(e)), 502
    out["root"] = root
    return jsonify(out)


@bp.get("/projects/<int:project_id>/files/view")
@login_required
@owner_required
def view(project_id):
    p = project_or_404(project_id)
    server, root, bad = _live(p)
    if bad:
        return bad
    try:
        out = files.view(server, root, request.args.get("path", ""))
    except files.FileError as e:
        return jsonify(error=str(e)), 400
    except remote.RemoteError as e:
        return jsonify(error=str(e)), 502
    log("File viewed", project_id=p.id, details=f"live folder · {out['path']}")
    db.session.commit()
    return jsonify(out)


@bp.get("/projects/<int:project_id>/files/download")
@login_required
@owner_required
def download(project_id):
    p = project_or_404(project_id)
    server, root, bad = _live(p)
    if bad:
        return bad
    try:
        proc, size, name, mime, is_image = files.open_download(server, root, request.args.get("path", ""))
    except files.FileError as e:
        return jsonify(error=str(e)), 400
    except remote.RemoteError as e:
        return jsonify(error=str(e)), 502
    inline = request.args.get("inline") == "1" and is_image                 # only plain pictures are shown in the browser; everything else is a download
    log("File downloaded" if not inline else "File viewed", project_id=p.id, details=f"live folder · {request.args.get('path', '')} · {size} bytes")
    db.session.commit()

    def chunks():
        try:
            while True:
                b = proc.stdout.read(65536)
                if not b:
                    break
                yield b
        finally:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()

    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120] or "file"
    r = Response(stream_with_context(chunks()), mimetype=mime if inline else "application/octet-stream")
    r.headers["Content-Length"] = str(size)
    r.headers["Content-Disposition"] = f"{'inline' if inline else 'attachment'}; filename=\"{safe}\""
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self' data:"
    r.headers["Cache-Control"] = "no-store"
    return r
