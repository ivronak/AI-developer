"""Preview link for a project (owner, 2026-12-17): when Claude has a change ready to look at it makes a temporary preview site and tells the dashboard
with `aidash-term preview <slug> <https-url> "<what to look at>"` (root only). That writes /var/lib/aidash-term/preview-<slug>.json (world-readable, root
owned). The dashboard only READS it: it shows an "Open preview" button on the project page and in the terminal dock, and the app test build can
point at it. Nothing the dashboard reads here is trusted: the address is checked again (https, a plain host name, no credentials)."""
import json
import os
import re
import time

from app import chat, workspace

TTL = 7 * 86400
URL_RE = re.compile(r"^https://((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})(/[^\s<>\"'\\]{0,150})?$", re.I)


def path_for(project):
    return os.path.join(chat.STATE_DIR, f"preview-{workspace.root_for(project).name}.json")


def _manual_key(project):
    return f"preview_manual_{project.id}"


def _clean(d):
    """{url, host, note, at, age} from a {url, note, at} dict, or None when it is not a clean https address / too old."""
    url, note, at = str((d or {}).get("url") or ""), str((d or {}).get("note") or ""), (d or {}).get("at")
    m = URL_RE.match(url)
    if not m or not isinstance(at, (int, float)) or time.time() - at > TTL:
        return None
    return {"url": url, "host": m.group(1).lower(), "note": re.sub(r"[\x00-\x1f]", " ", note)[:200], "at": at, "age": max(0, int(time.time() - at))}


def read(project):
    """The project's current preview, or None. Two sources, the NEWEST wins: what Claude announced (the root-owned file) and what the owner typed or cleared on
    the page (a dashboard setting; a clear is a record with no address, it hides an older announcement)."""
    from app.models.setting import get_setting
    try:
        with open(path_for(project)) as f:
            claude = json.load(f)
    except (OSError, ValueError):
        claude = None
    owner = get_setting(_manual_key(project))
    cands = [x for x in (claude, owner) if isinstance(x, dict) and isinstance(x.get("at"), (int, float))]
    if not cands:
        return None
    return _clean(max(cands, key=lambda x: x["at"]))


def set_manual(project, url, note=""):
    """The owner pastes a preview address (Claude told it in the chat). Returns an error text or ''."""
    from app.models.setting import set_setting
    url = (url or "").strip()
    if not URL_RE.match(url):
        return "The preview address must be a plain https:// address (for example https://my-project.beta.ivinfotech.com)."
    set_setting(_manual_key(project), {"url": url, "note": re.sub(r"[\x00-\x1f]", " ", (note or "").strip())[:200], "at": time.time()})
    return ""


def clear(project):
    """Remove the preview button (also hides an older announcement of Claude's; a newer one shows again)."""
    from app.models.setting import set_setting
    set_setting(_manual_key(project), {"url": "", "note": "", "at": time.time()})
