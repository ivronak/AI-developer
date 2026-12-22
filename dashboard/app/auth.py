"""Who may do what (F02), the activity log (F03), and the authenticator app (TOTP) helpers.
Security is enforced here, on the server — hiding a button in a page is never the protection."""
import secrets
import time
from datetime import timedelta
from functools import wraps

import pyotp
import qrcode
import qrcode.image.svg
from flask import abort, current_app, has_request_context, request
from flask_login import current_user
from markupsafe import Markup

from app.clock import now
from app.crypto import decrypt_secret, encrypt_secret, sha256
from app.extensions import db, login_manager
from app.models import ActivityLog, Project, ProjectMember, TrustedDevice, User

ISSUER = "AI Project Dashboard"


# ---------- sessions ----------
@login_manager.user_loader
def load_user(session_id):
    try:
        uid, version = (int(x) for x in str(session_id).split("."))
    except ValueError:
        return None
    user = db.session.get(User, uid)
    if user is None or not user.is_active or (user.totp_blocked and not user.is_owner) or user.session_version != version:
        return None
    return user


def owner_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not current_user.is_owner:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def terminal_access_required(view):
    """The Claude terminal + chat routes (they all take <project_id>). The owner always passes (Root, exactly as before). A developer passes only for a project
    assigned to them AND only when their Claude level is Darja 1 (the sandbox). Everybody else: 403 (404 for a project they cannot see)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not current_user.is_owner:
            from app import terminal_d1
            p = db.session.get(Project, kwargs.get("project_id"))
            if p is None or not can_see_project(current_user, p.id):
                abort(404)
            if not terminal_d1.may_use(current_user, p):
                abort(403)
        return view(*args, **kwargs)
    return wrapper


# ---------- projects a person may see ----------
def visible_projects_query(user):
    """Owner: every project. Developer: only projects assigned to them (and not expired)."""
    q = Project.query
    if user.is_owner:
        return q
    t = now()
    return q.join(ProjectMember, ProjectMember.project_id == Project.id).filter(
        ProjectMember.user_id == user.id,
        db.or_(ProjectMember.expires_at.is_(None), ProjectMember.expires_at > t))


def can_see_project(user, project_id):
    if user.is_owner:
        return True
    return visible_projects_query(user).filter(Project.id == project_id).first() is not None


def project_or_404(project_id, allow_inactive=False):
    p = db.session.get(Project, project_id)
    if p is None or not can_see_project(current_user, p.id):
        abort(404)
    if not allow_inactive and not current_user.is_owner and not p.is_active:
        abort(404)
    return p


# ---------- activity log (append-only) ----------
def client_ip():
    if not has_request_context():
        return ""
    return (request.remote_addr or "")[:64]     # behind the web server, wsgi.py's ProxyFix sets this from the proxy's header


def log(action, project_id=None, details="", prompt="", user=None):
    """Append one activity row. Works in requests and in CLI jobs (no user / IP there → "System")."""
    u = user
    if u is None and has_request_context() and current_user and current_user.is_authenticated:
        u = current_user
    db.session.add(ActivityLog(user_id=u.id if u else None, project_id=project_id, action=action,
                               details=details, prompt_text=prompt, ip=client_ip()))


# ---------- authenticator app (TOTP) ----------
def new_totp_secret(user):
    secret = pyotp.random_base32()
    user.totp_secret_enc = encrypt_secret(secret)
    return secret


def totp_uri(user):
    return pyotp.TOTP(decrypt_secret(user.totp_secret_enc)).provisioning_uri(name=user.email, issuer_name=ISSUER)


def totp_qr_svg(user):
    img = qrcode.make(totp_uri(user), image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    svg = img.to_string(encoding="unicode")
    return Markup(svg)


def check_totp(user, code):
    """True if the 6-digit code is right and has not been used before (each 30-second code works once)."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6 or not user.totp_secret_enc:
        return False
    totp = pyotp.TOTP(decrypt_secret(user.totp_secret_enc))
    step_now = int(time.time()) // 30
    for offset in (-1, 0, 1):                       # allow ±30 s clock difference
        step = step_now + offset
        if step > user.totp_last_step and secrets.compare_digest(totp.at(step * 30), code):
            user.totp_last_step = step
            return True
    return False


def new_recovery_codes(user):
    """8 one-time backup codes for a lost phone. Shown once; only hashes are stored."""
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(8)]
    user.recovery_codes = [sha256(c) for c in codes]
    return codes


def use_recovery_code(user, code):
    h = sha256((code or "").strip().lower())
    if h in (user.recovery_codes or []):
        user.recovery_codes = [x for x in user.recovery_codes if x != h]
        return True
    return False


def reset_totp(user):
    user.totp_secret_enc = ""
    user.totp_enabled = False
    user.totp_last_step = 0
    user.recovery_codes = []


# ---------- one-time "set your password" link ----------
def new_setup_link(user):
    from datetime import timedelta
    token = secrets.token_urlsafe(32)
    user.setup_token_hash = sha256(token)
    user.setup_token_expires = now() + timedelta(hours=current_app.config["SETUP_LINK_HOURS"])
    return token


def user_by_setup_token(token):
    if not token:
        return None
    u = User.query.filter_by(setup_token_hash=sha256(token)).first()
    if u is None or not u.setup_token_expires or u.setup_token_expires < now():
        return None
    return u


# ---------- 30-day trusted devices (skips authenticator step at sign-in only) ----------
TRUSTED_COOKIE = "aidash_td"
TRUSTED_DAYS = 30
MAX_TRUSTED_DEVICES = 5


def _ua_parts():
    ua = request.headers.get("User-Agent", "") if has_request_context() else ""
    low = ua.lower()
    if "edg/" in low or "edge/" in low:
        browser = "Edge"
    elif "opr/" in low or "opera" in low:
        browser = "Opera"
    elif "chrome/" in low or "crios/" in low:
        browser = "Chrome"
    elif "firefox/" in low or "fxios/" in low:
        browser = "Firefox"
    elif "safari/" in low:
        browser = "Safari"
    else:
        browser = "Browser"

    if "iphone" in low:
        os_name, dtype = "iPhone", "mobile"
    elif "ipad" in low:
        os_name, dtype = "iPad", "tablet"
    elif "android" in low:
        os_name = "Android"
        dtype = "mobile" if "mobile" in low else "tablet"
    elif "mobile" in low:
        os_name, dtype = "Mobile", "mobile"
    elif "mac os" in low or "macintosh" in low:
        os_name, dtype = "macOS", "computer"
    elif "windows" in low:
        os_name, dtype = "Windows", "computer"
    elif "linux" in low:
        os_name, dtype = "Linux", "computer"
    else:
        os_name, dtype = "Device", "computer"
    return browser, os_name, dtype


def _device_label():
    browser, os_name, _ = _ua_parts()
    return f"{browser} · {os_name}"[:120]


def _ua_hash():
    browser, os_name, _ = _ua_parts()
    return sha256(f"{browser}|{os_name}")


def lookup_ip_location(ip):
    """Best-effort city/region/country from public IP. Never raises or blocks sign-in."""
    import ipaddress
    import json
    import urllib.request

    raw_ip = (ip or "").strip()
    if not raw_ip:
        return ""
    try:
        addr = ipaddress.ip_address(raw_ip)
        if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
            return ""
    except ValueError:
        return ""
    if current_app and current_app.config.get("TESTING"):
        return ""
    try:
        req = urllib.request.Request(f"https://ipinfo.io/{raw_ip}/json", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read(4096).decode("utf-8", errors="replace"))
        parts = [str(data.get(k) or "").strip() for k in ("city", "region", "country")]
        loc = ", ".join(p for p in parts if p)
        return loc[:120]
    except Exception:
        return ""


def current_trusted_token_hash():
    raw = request.cookies.get(TRUSTED_COOKIE, "") if has_request_context() else ""
    return sha256(raw) if raw else ""


def trusted_device_from_cookie():
    """This browser's 30-day trusted device (any user), or None. Expired / other-browser rows are dropped — and logged."""
    raw = request.cookies.get(TRUSTED_COOKIE, "") if has_request_context() else ""
    if not raw:
        return None
    td = TrustedDevice.query.filter_by(token_hash=sha256(raw)).first()
    if td is None:
        return None
    if td.expires_at <= now() or td.ua_hash != _ua_hash():
        why = "30 days over" if td.expires_at <= now() else f"browser changed to {_device_label()}"
        log("Trusted device dropped", details=f"{td.device_name or td.device_label} ({why})", user=td.user)
        db.session.delete(td)
        db.session.commit()
        return None
    return td


def find_trusted_device(user):
    td = trusted_device_from_cookie()
    return td if td is not None and td.user_id == user.id else None


def create_trusted_device(user, device_name=""):
    t = now()
    TrustedDevice.query.filter(TrustedDevice.user_id == user.id, TrustedDevice.expires_at <= t).delete()
    existing = (TrustedDevice.query.filter_by(user_id=user.id)
                .order_by(TrustedDevice.last_used_at.asc()).all())
    while len(existing) >= MAX_TRUSTED_DEVICES:
        db.session.delete(existing.pop(0))
    raw = secrets.token_urlsafe(32)
    _, _, dtype = _ua_parts()
    ip = client_ip()
    clean_name = " ".join((device_name or "").split())[:80]
    td = TrustedDevice(
        user_id=user.id,
        token_hash=sha256(raw),
        device_name=clean_name,
        device_type=dtype,
        device_label=_device_label(),
        ua_hash=_ua_hash(),
        ip=ip,
        location=lookup_ip_location(ip),
        expires_at=t + timedelta(days=TRUSTED_DAYS),
        last_used_at=t,
    )
    db.session.add(td)
    return td, raw


def clear_trusted_devices(user):
    TrustedDevice.query.filter_by(user_id=user.id).delete()


def set_trusted_cookie(resp, raw):
    resp.set_cookie(
        TRUSTED_COOKIE,
        raw,
        max_age=TRUSTED_DAYS * 86400,
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path="/",
    )
    return resp


def clear_trusted_cookie(resp):
    resp.delete_cookie(TRUSTED_COOKIE, path="/")
    return resp


def idle_timeout_minutes():
    """Inactivity timeout in minutes (default 30, 0 = off)."""
    from app.models.setting import get_setting
    val = get_setting("idle_timeout_minutes")
    if val is None:
        return 30
    try:
        m = int(val)
    except (TypeError, ValueError):
        return 30
    return 0 if m <= 0 else max(5, min(480, m))


def passkeys_enabled():
    """Master switch for Face ID / Touch ID / fingerprint login (default On)."""
    from app.models.setting import get_setting
    val = get_setting("passkeys_enabled")
    return True if val is None else bool(val)


def device_type_from_ua():
    return _ua_parts()[2]
