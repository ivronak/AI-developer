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


def read(project):
    """{url, host, note, at, age} of the project's current preview, or None (none announced, too old, or not a clean https address)."""
    try:
        with open(path_for(project)) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    url, note, at = str((d or {}).get("url") or ""), str((d or {}).get("note") or ""), (d or {}).get("at")
    m = URL_RE.match(url)
    if not m or not isinstance(at, (int, float)) or time.time() - at > TTL:
        return None
    return {"url": url, "host": m.group(1).lower(), "note": re.sub(r"[\x00-\x1f]", " ", note)[:200], "at": at, "age": max(0, int(time.time() - at))}
