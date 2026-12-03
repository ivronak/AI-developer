"""Project logos: found on the project's own live site (apple-touch-icon / icon / favicon.ico — the biggest picture wins),
saved on the dashboard (so pages never load them from outside), or uploaded by the owner (an upload is never replaced by the
automatic one). Only real PNG / JPG / WEBP / GIF files are kept (checked by their first bytes, not by their name)."""
import re
import secrets
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from flask import current_app

from app.clock import now
from app.extensions import db

MAX_BYTES = 1024 * 1024
TIMEOUT = 8
HEADERS = {"User-Agent": "ai-project-dashboard (logo check)"}


def logo_dir():
    d = Path(current_app.instance_path) / "logos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sniff(data):
    """File type from the first bytes: png | jpg | gif | webp, or '' (not accepted — SVG and ICO are skipped on purpose)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def png_size(data):
    return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")) if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24 else (0, 0)


class _Icons(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []          # (score, href)

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        href = a.get("href", "").strip()
        if not href or "icon" not in " ".join(rel) or "mask-icon" in rel:
            return
        m = re.match(r"(\d+)x(\d+)", a.get("sizes", "").lower())
        size = int(m.group(1)) if m else 0
        score = size + (1000 if "apple-touch-icon" in rel else 0) + (0 if href.lower().split("?")[0].endswith((".svg", ".ico")) else 50)
        self.found.append((score, href))


def _safe_url(url):
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and host and host not in ("localhost",) and not re.match(r"^(127\.|10\.|192\.168\.|169\.254\.|0\.)", host)


def _get(url, stream=False):
    return requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=stream, allow_redirects=True)


def _download(url):
    if not _safe_url(url):
        return b""
    try:
        r = _get(url, stream=True)
        if r.status_code != 200:
            return b""
        data = r.raw.read(MAX_BYTES + 1, decode_content=True)
        return data if len(data) <= MAX_BYTES else b""
    except requests.RequestException:
        return b""


def find_logo(site_url):
    """(bytes, ext) of the best logo on that site, or (b"", "")."""
    if not _safe_url(site_url):
        return b"", ""
    try:
        r = _get(site_url)
        page_url = r.url
        html = r.text[:400_000] if r.status_code == 200 else ""
    except requests.RequestException:
        return b"", ""
    parser = _Icons()
    try:
        parser.feed(html)
    except Exception:
        pass
    cands = [urljoin(page_url, h) for _, h in sorted(parser.found, reverse=True)]
    root = f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}"
    cands += [root + "/apple-touch-icon.png", root + "/apple-touch-icon-precomposed.png", root + "/favicon.png"]
    best = (0, b"", "")
    seen = set()
    for url in cands[:8]:
        if url in seen:
            continue
        seen.add(url)
        data = _download(url)
        ext = sniff(data) if data else ""
        if not ext:
            continue
        w, _ = png_size(data)
        score = w or 64
        if score > best[0]:
            best = (score, data, ext)
        if score >= 180:
            break
    return best[1], best[2]


def _save(project, data, ext, source):
    old = project.logo_file
    name = f"{project.id}-{secrets.token_hex(6)}.{ext}"
    (logo_dir() / name).write_bytes(data)
    project.logo_file, project.logo_source = name, source
    if old and old != name:
        try:
            (logo_dir() / old).unlink()
        except OSError:
            pass


def save_upload(project, data):
    ext = sniff(data)
    if not ext or len(data) > 2 * MAX_BYTES:
        return False
    _save(project, data, ext, "manual")
    project.logo_checked_at = now()
    return True


def remove(project):
    if project.logo_file:
        try:
            (logo_dir() / project.logo_file).unlink()
        except OSError:
            pass
    project.logo_file, project.logo_source = "", ""


def refresh(project, force=False):
    """Look for the logo on the live site. An uploaded logo stays unless force=True. Returns a short result text."""
    live = project.env("live")
    project.logo_checked_at = now()
    if project.logo_source == "manual" and not force:
        return "kept the uploaded logo"
    if live is None or not live.url:
        return "no live address set"
    data, ext = find_logo(live.url)
    if not ext:
        return "no logo found on the site"
    _save(project, data, ext, "auto")
    return "logo found"
