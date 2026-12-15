"""PWA: web app manifest, service worker and the offline page. All three are public (no sign-in) — they hold no data."""
from flask import Blueprint, current_app, jsonify, make_response, render_template, send_from_directory, url_for

bp = Blueprint("pwa", __name__)

THEME = "#0a0a0a"      # splash / title-bar colour while the app opens (the page then sets its own theme-color)
BG = "#fafafa"


@bp.get("/manifest.webmanifest")
def manifest():
    ic = lambda f: url_for("static", filename="icons/" + f)
    name = current_app.config["APP_NAME"]
    data = {
        "id": "/",
        "name": name,
        "short_name": "AI Dashboard",
        "description": "Manage projects, changes, betas and releases from your phone or computer.",
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "any",
        "background_color": BG,
        "theme_color": THEME,
        "categories": ["productivity", "business", "developer"],
        "icons": [
            {"src": ic("icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": ic("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": ic("icon-maskable-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
            {"src": ic("icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "All Projects", "url": "/projects?source=shortcut", "icons": [{"src": ic("icon-192.png"), "sizes": "192x192"}]},
            {"name": "My account", "url": "/account?source=shortcut", "icons": [{"src": ic("icon-192.png"), "sizes": "192x192"}]},
        ],
    }
    resp = make_response(jsonify(data))
    resp.mimetype = "application/manifest+json"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/sw.js")
def service_worker():
    """Served from the root so its scope is the whole site; never cached by the browser's HTTP cache, so updates arrive."""
    resp = send_from_directory(current_app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache, max-age=0"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@bp.get("/offline")
def offline():
    resp = make_response(render_template("pages/offline.html"))
    resp.headers["Cache-Control"] = "no-cache"
    return resp
