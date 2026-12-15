"""Backup status of a project, read from the IV CRM's backup system (owner's idea 2026-12-15).

The CRM already runs the project backups (Drive, retention, schedule). Here the dashboard only READS its status through the CRM's
read-only endpoint /api/backup-status (token in app settings, Fernet-encrypted). Nothing is written to the CRM.

A dashboard project is linked to a CRM project by the CRM's id, written down on purpose (setting `crm_links` = {dashboard project id: "p_314cd2"}).
The names of the two systems differ ("Iv Vision Crm" / "IV CRM"), so nothing is guessed from names: no link = "not linked"."""
import re
import time

import requests

from app.crypto import decrypt_secret, encrypt_secret
from app.models.setting import get_setting, set_setting

LINKS_KEY = "crm_links"
URL_KEY = "crm_backup_url"                 # default https://crm.ivinfotech.ca
TOKEN_KEY = "crm_backup_token_enc"
DEFAULT_URL = "https://crm.ivinfotech.ca"
CRM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
TIMEOUT = 4
CACHE_SECONDS = 60
_cache = {}                                # crm id -> (time, answer)


def links():
    d = get_setting(LINKS_KEY)
    return dict(d) if isinstance(d, dict) else {}


def crm_id_for(project_id):
    return links().get(str(project_id)) or None


def set_link(project_id, crm_id):
    if crm_id is not None and not CRM_ID_RE.match(str(crm_id)):
        raise ValueError("bad CRM project id")
    d = links()
    if crm_id:
        d[str(project_id)] = str(crm_id)
    else:
        d.pop(str(project_id), None)
    set_setting(LINKS_KEY, d)


def set_token(token, url=None):
    set_setting(TOKEN_KEY, encrypt_secret(token.strip()))
    if url:
        set_setting(URL_KEY, url.rstrip("/"))
    _cache.clear()


def _base():
    u = (get_setting(URL_KEY) or DEFAULT_URL).rstrip("/")
    return u if u.startswith("https://") else DEFAULT_URL


def fetch(crm_id, fresh=False):
    """The CRM's answer for one project: {"id","name","backups":[…],"nowMs"} or {"error": "short text"}. Cached for a minute."""
    hit = _cache.get(crm_id)
    if hit and not fresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    token = decrypt_secret(get_setting(TOKEN_KEY) or "")
    if not token:
        return {"error": "No CRM token saved yet."}
    try:
        r = requests.get(f"{_base()}/api/backup-status/{crm_id}", headers={"X-Backup-Token": token}, timeout=TIMEOUT)
    except requests.RequestException:
        return {"error": "The CRM did not answer."}
    if r.status_code == 404:
        out = {"error": "The CRM has no project with that id."}
    elif r.status_code != 200:
        out = {"error": f"The CRM said {r.status_code}."}
    else:
        try:
            out = r.json()
        except ValueError:
            out = {"error": "The CRM's answer could not be read."}
    if "error" not in out:
        _cache[crm_id] = (time.time(), out)
    return out


def projects(fresh=False):
    """Every CRM project (for the link picker), with its status and how many backup entries it has (0 = none yet): {"projects": [{"id","name","backups"}]} or {"error": "short text"}."""
    key = ("list",)
    hit = _cache.get(key)
    if hit and not fresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    token = decrypt_secret(get_setting(TOKEN_KEY) or "")
    if not token:
        return {"error": "No CRM token saved yet."}
    try:
        r = requests.get(f"{_base()}/api/backup-status", headers={"X-Backup-Token": token}, timeout=TIMEOUT)
    except requests.RequestException:
        return {"error": "The CRM did not answer."}
    if r.status_code != 200:
        return {"error": f"The CRM said {r.status_code}."}
    try:
        rows = r.json().get("projects") or []
    except (ValueError, AttributeError):
        return {"error": "The CRM's answer could not be read."}
    out = {"projects": sorted(({"id": str(x.get("id")), "name": str(x.get("name") or x.get("id")), "status": str(x.get("status") or ""), "backups": int(x.get("backups") or 0)}
                               for x in rows if isinstance(x, dict) and x.get("id") and CRM_ID_RE.match(str(x.get("id")))),
                              key=lambda x: x["name"].lower())}
    _cache[key] = (time.time(), out)
    return out


def _ago(ms, now_ms):
    mins = max(0, int((now_ms - ms) // 60000))
    if mins < 2:
        return "just now"
    if mins < 120:
        return f"{mins} min ago"
    if mins < 60 * 48:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} days ago"


_DRIVE_PREFIXES = ("https://drive.google.com/", "https://docs.google.com/")


def _drive(url):
    """A Google Drive link from the CRM, or "" (checked again here: only plain https links on Google's hosts are ever put on a page)."""
    return url if isinstance(url, str) and url.startswith(_DRIVE_PREFIXES) and len(url) <= 600 and " " not in url else ""


def view(project):
    """What the project page shows: {"linked": False} or {"linked": True, "name", "backups": [{label, what, frequency, last, level, note}]}.
    level: ok | late | bad | never."""
    crm_id = crm_id_for(project.id)
    if not crm_id:
        return {"linked": False}
    data = fetch(crm_id)
    if "error" in data:
        return {"linked": True, "error": data["error"]}
    now_ms = int(data.get("nowMs") or time.time() * 1000)
    rows = []
    for b in data.get("backups") or []:
        if b.get("neverRun") or not b.get("lastRunMs"):
            level, last = "never", "never run"
        elif b.get("status") == "FAIL":
            level, last = "bad", "failed " + _ago(int(b["lastRunMs"]), now_ms)
        elif b.get("late"):
            level, last = "late", "late · last " + _ago(int(b["lastRunMs"]), now_ms)
        else:
            level, last = "ok", _ago(int(b["lastRunMs"]), now_ms)
        rows.append({"label": b.get("label") or "Backup", "what": b.get("what") or "", "frequency": b.get("frequency") or "",
                     "last": last, "level": level, "note": (b.get("lastRunError") or "") if level == "bad" else "",
                     "link": _drive(b.get("fileLink")) if level != "never" else "", "folder": _drive(b.get("folderLink"))})
    folder = next((r["folder"] for r in rows if r["folder"]), "")
    return {"linked": True, "name": data.get("name") or crm_id, "backups": rows, "folder": folder}
