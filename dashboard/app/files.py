"""File manager for a project's LIVE folder (owner, 2026-12-17): look around, view a text file, download. No edit, no delete, no upload (not yet).

Everything runs on the server over SSH as a small READ-ONLY script. Every request carries a path RELATIVE to the live folder; it is checked here
(no `..`, no odd characters) and again ON THE SERVER with `realpath -e`: the resolved file must sit inside the live folder, so a symlink that points
outside is refused. Secret files (.env, private keys, service-account json) are listed but can be neither viewed nor downloaded. The dashboard never
writes anything to the server here."""
import mimetypes
import re
import shlex
from datetime import datetime, timezone

from app import remote

MAX_LIST = 1500
MAX_VIEW = 400_000
MAX_DOWNLOAD = 4 * 1024 ** 3
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
SECRET_RE = re.compile(r"^(\.env(\.(?!example$|sample$|dist$|template$).*)?|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|.*\.(pem|key|p12|pfx|ppk)|credentials.*\.json|.*service[-_]?account.*\.json|\.htpasswd)$", re.I)


class FileError(Exception):
    pass


def is_secret(name):
    return bool(SECRET_RE.match(name or "")) and not (name or "").lower().endswith(".pub")


def clean_rel(rel):
    """A path relative to the live folder ('' = the folder itself). Raises FileError for anything that could leave it."""
    rel = (rel or "").strip().strip("/")
    if not rel:
        return ""
    if len(rel) > 1000 or any(ord(c) < 32 or ord(c) == 127 for c in rel):
        raise FileError("That path is not valid.")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise FileError("That path is not valid.")
    return "/".join(parts)


PRELUDE = r"""root=@ROOT@
rel=@REL@
cd "$root" 2>/dev/null || { echo "ERR=root"; exit 3; }
root=$(pwd -P)
if [ -n "$rel" ]; then target=$(realpath -e -- "$rel" 2>/dev/null) || { echo "ERR=missing"; exit 4; }; else target="$root"; fi
case "$target" in "$root"|"$root"/*) ;; *) echo "ERR=outside"; exit 5;; esac
"""
SECRET_GUARD = r"""case "$(basename "$target")" in
  .env.example|.env.sample|.env.dist|.env.template) ;;
  .env|.env.*|id_rsa|id_dsa|id_ecdsa|id_ed25519|*.pem|*.key|*.p12|*.pfx|*.ppk|.htpasswd|credentials*.json|*service*account*.json|*service-account*.json) echo "ERR=secret"; exit 7;;
esac
"""
LIST_SCRIPT = r"""[ -d "$target" ] || { echo "ERR=notdir"; exit 6; }
echo "TOTAL=$(find "$target" -mindepth 1 -maxdepth 1 | wc -l)"
find "$target" -mindepth 1 -maxdepth 1 -printf '%y\t%Y\t%s\t%T@\t%f\0' | LC_ALL=C sort -z -t "$(printf '\t')" -k5 | head -z -n @MAX@
"""
STAT_SCRIPT = r"""[ -f "$target" ] || { echo "ERR=notfile"; exit 6; }
""" + SECRET_GUARD + r"""echo "SIZE=$(stat -c %s -- "$target")"
echo "MTIME=$(stat -c %Y -- "$target")"
a=$(head -c 8192 -- "$target" | wc -c); b=$(head -c 8192 -- "$target" | tr -d '\000' | wc -c)
if [ "$a" = "$b" ]; then echo "BIN=0"; else echo "BIN=1"; fi
"""
VIEW_TAIL = r"""echo "---DATA---"
head -c @MAX@ -- "$target"
"""
CAT_SCRIPT = r"""[ -f "$target" ] || exit 6
""" + SECRET_GUARD + r"""exec cat -- "$target"
"""
ERRORS = {"root": "The live folder was not found on the server.", "missing": "That file or folder does not exist (any more).", "outside": "That path leads outside the live folder, so it was refused.",
          "notdir": "That is not a folder.", "notfile": "That is not a regular file.", "secret": "This file holds secrets (keys / passwords), so it is not shown or downloaded here."}


def _script(root, rel, body):
    return PRELUDE.replace("@ROOT@", shlex.quote(root)).replace("@REL@", shlex.quote(rel)) + body


def _err(out):
    m = re.search(rb"^ERR=(\w+)", out or b"", re.M)
    return ERRORS.get(m.group(1).decode(), "The server could not do that.") if m else None


def _val(out, key):
    m = re.search(rb"^" + key.encode() + rb"=(.*)$", out, re.M)
    return m.group(1).decode().strip() if m else ""


def list_dir(server, root, rel, run=None):
    """-> {path, entries, total, shown}. Folders first, then files, A-Z. `run` is the SSH runner (tests replace it)."""
    rel = clean_rel(rel)
    code, out, _ = (run or remote.run_bytes)(server, _script(root, rel, LIST_SCRIPT.replace("@MAX@", str(MAX_LIST))), timeout=60)
    msg = _err(out)
    if msg or code != 0:
        raise FileError(msg or "The server could not list that folder.")
    head, _, body = out.partition(b"\n")
    total = int(head.split(b"=")[1]) if head.startswith(b"TOTAL=") and head.split(b"=")[1].isdigit() else 0
    entries = []
    for rec in body.split(b"\0"):
        parts = rec.decode("utf-8", "replace").split("\t")
        if len(parts) != 5:
            continue
        y, yy, size, mtime, name = parts
        if not name or "\n" in name or any(ord(c) < 32 for c in name):
            continue
        is_dir = y == "d" or (y == "l" and yy == "d")
        try:
            sz, mt = int(size), int(float(mtime))
        except ValueError:
            continue
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        entries.append({"name": name, "dir": is_dir, "link": y == "l", "size": None if is_dir else sz, "mtime": mt, "secret": (not is_dir) and is_secret(name),
                        "image": (not is_dir) and ext in IMAGE_EXT, "kind": "dir" if is_dir else ("link" if y == "l" else "file")})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"path": rel, "entries": entries, "total": total, "shown": len(entries)}


def view(server, root, rel, run=None):
    """-> {name, size, mtime, binary, text, truncated, image}. Text is returned only for files that look like text and are not secret."""
    rel = clean_rel(rel)
    if not rel:
        raise FileError("Pick a file.")
    name = rel.rsplit("/", 1)[-1]
    if is_secret(name):
        raise FileError(ERRORS["secret"])
    code, out, _ = (run or remote.run_bytes)(server, _script(root, rel, STAT_SCRIPT + VIEW_TAIL.replace("@MAX@", str(MAX_VIEW))), timeout=60)
    msg = _err(out)
    if msg or code != 0:
        raise FileError(msg or "The server could not read that file.")
    meta, _, data = out.partition(b"\n---DATA---\n")
    size = int(_val(meta, "SIZE") or 0)
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    binary = _val(meta, "BIN") == "1"
    return {"name": name, "path": rel, "size": size, "mtime": int(_val(meta, "MTIME") or 0), "binary": binary, "image": ext in IMAGE_EXT,
            "text": "" if binary else data.decode("utf-8", "replace"), "truncated": (not binary) and size > MAX_VIEW}


def open_download(server, root, rel, run=None, popen=None):
    """Check the file first, then start `cat` on the server. -> (process, size, name, mime, inline). The caller streams process.stdout and kills it when done."""
    rel = clean_rel(rel)
    if not rel:
        raise FileError("Pick a file.")
    name = rel.rsplit("/", 1)[-1]
    if is_secret(name):
        raise FileError(ERRORS["secret"])
    code, out, _ = (run or remote.run_bytes)(server, _script(root, rel, STAT_SCRIPT), timeout=60)
    msg = _err(out)
    if msg or code != 0:
        raise FileError(msg or "The server could not read that file.")
    size = int(_val(out, "SIZE") or 0)
    if size > MAX_DOWNLOAD:
        raise FileError("This file is bigger than 4 GB: download it with SFTP instead.")
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    mime = IMAGE_EXT.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    proc = (popen or remote.popen_script)(server, _script(root, rel, CAT_SCRIPT))
    return proc, size, name, mime, ext in IMAGE_EXT


def when(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
