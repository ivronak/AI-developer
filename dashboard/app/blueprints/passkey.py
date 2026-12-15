"""WebAuthn passkeys (Face ID / Touch ID / fingerprint) — extra unlock & sign-in method.
Always enforces user.is_active, user.totp_blocked, account lockout, and per-device/global On-Off toggles."""
import json
import secrets
import time

from flask import Blueprint, current_app, jsonify, request, session, url_for
from flask_login import current_user, login_required, login_user
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.alerts import raise_alert
from app.auth import check_totp, client_ip, device_type_from_ua, log, passkeys_enabled
from app.clock import now
from app.extensions import db
from app.models import User, WebAuthnCredential

bp = Blueprint("passkey", __name__, url_prefix="/passkey")

_CHALLENGE_TTL = 120
_pending = {}   # token -> (purpose, challenge_bytes, user_id_or_None, expires_ts); safe for single Gunicorn worker
_ip_fails = {}  # ip -> [timestamps]
_NO_STORE = {"Cache-Control": "no-store"}


def _rp_id():
    return (request.host or "localhost").split(":")[0]


def _origin():
    return f"{request.scheme}://{request.host}"


def _stash(purpose, challenge, user_id=None):
    t = time.time()
    for k in [k for k, v in _pending.items() if v[3] < t]:
        _pending.pop(k, None)
    tok = secrets.token_urlsafe(24)
    _pending[tok] = (purpose, challenge, user_id, t + _CHALLENGE_TTL)
    return tok


def _take(tok, purpose):
    item = _pending.pop(tok or "", None)
    if not item or item[3] < time.time() or item[0] != purpose:
        return None
    return item


def _err(msg, status=400, **extra):
    resp = jsonify({"ok": False, "error": msg, **extra})
    resp.status_code = status
    resp.headers.update(_NO_STORE)
    return resp


def _ok(data=None):
    resp = jsonify({"ok": True, **(data or {})})
    resp.headers.update(_NO_STORE)
    return resp


def _ip_blocked():
    ip = client_ip() or "unknown"
    t = time.time()
    recent = [x for x in _ip_fails.get(ip, []) if t - x < 900]
    _ip_fails[ip] = recent
    return len(recent) >= 12


def _ip_fail():
    ip = client_ip() or "unknown"
    t = time.time()
    recent = [x for x in _ip_fails.get(ip, []) if t - x < 900]
    recent.append(t)
    _ip_fails[ip] = recent


def _default_label(typed):
    clean = " ".join((typed or "").split())[:80]
    if clean:
        return clean
    ua = request.headers.get("User-Agent", "")
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"),
                      ("Macintosh", "MacBook / Mac"), ("Windows", "Windows PC"), ("Linux", "Linux PC")):
        if key in ua:
            return name
    return "This device"


@bp.post("/register/options")
@login_required
def register_options():
    if not passkeys_enabled():
        return _err("Biometric / Face ID sign-in is turned off by the owner.", 403)
    from app.blueprints.auth import _fail, _locked_minutes
    u = current_user._get_current_object()
    if _locked_minutes(u):
        return _err("Account temporarily locked after too many wrong attempts.", 429)
    # Password + PIN are checked BEFORE the device makes a passkey: checked after, a wrong
    # value left a passkey on the phone that the server never saved (login then always 401).
    data = request.get_json(silent=True) or {}
    if not u.check_password(str(data.get("password") or "")):
        _fail(u, "wrong password on biometric register")
        return _err("Current password is not right.", 403)
    if u.totp_enabled and not check_totp(u, str(data.get("code") or "")):
        _fail(u, "wrong OTP on biometric register")
        return _err("Current Google Authenticator PIN is not right.", 403)
    exclude = [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
        for c in WebAuthnCredential.query.filter_by(user_id=u.id).all()
    ]
    opts = generate_registration_options(
        rp_id=_rp_id(),
        rp_name=current_app.config["APP_NAME"],
        user_id=str(u.id).encode(),
        user_name=u.email,
        user_display_name=u.name,
        exclude_credentials=exclude,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        timeout=60000,
    )
    tok = _stash("register", opts.challenge, u.id)
    return _ok({"token": tok, "options": json.loads(options_to_json(opts))})


@bp.post("/register/verify")
@login_required
def register_verify():
    if not passkeys_enabled():
        return _err("Biometric / Face ID sign-in is turned off by the owner.", 403)
    u = current_user._get_current_object()
    data = request.get_json(silent=True) or {}
    # The token is only handed out after the password/PIN check in register_options.
    item = _take(data.get("token"), "register")
    if not item or item[2] != u.id:
        return _err("This took too long — please start again.")
    try:
        v = verify_registration_response(
            credential=data.get("credential") or {},
            expected_challenge=item[1],
            expected_rp_id=_rp_id(),
            expected_origin=_origin(),
            require_user_verification=True,
        )
    except Exception:
        current_app.logger.warning("passkey register verify failed (origin %s)", _origin(), exc_info=True)
        return _err("Could not verify this device. Please try again.")
    cid = bytes_to_base64url(v.credential_id)
    if WebAuthnCredential.query.filter_by(credential_id=cid).first():
        return _err("This device is already registered.")
    label = _default_label(data.get("label"))
    dtype = device_type_from_ua()
    row = WebAuthnCredential(
        user_id=u.id,
        credential_id=cid,
        public_key=v.credential_public_key,
        sign_count=v.sign_count or 0,
        label=label,
        device_type=dtype,
        is_active=True,
    )
    db.session.add(row)
    u.failed_logins = 0
    u.locked_until = None
    log("Biometric device added", details=f"{label} ({dtype})", user=u)
    db.session.commit()
    raise_alert("security", f"{u.name}: registered biometric unlock ({label})", None)
    return _ok({"id": row.id, "label": label})


@bp.post("/login/options")
def login_options():
    if not passkeys_enabled():
        return _err("Biometric / Face ID sign-in is turned off by the owner.", 403, disabled=True)
    if _ip_blocked():
        return _err("Too many failed attempts. Try again in 15 minutes.", 429)
    opts = generate_authentication_options(
        rp_id=_rp_id(),
        user_verification=UserVerificationRequirement.REQUIRED,
        timeout=60000,
    )
    tok = _stash("login", opts.challenge)
    return _ok({"token": tok, "options": json.loads(options_to_json(opts))})


@bp.post("/login/verify")
def login_verify():
    if not passkeys_enabled():
        return _err("Biometric / Face ID sign-in is turned off by the owner.", 403)
    if _ip_blocked():
        return _err("Too many failed attempts. Try again in 15 minutes.", 429)
    from app.blueprints.auth import _fail, _locked_minutes
    data = request.get_json(silent=True) or {}
    item = _take(data.get("token"), "login")
    if not item:
        return _err("This took too long — please try again.")
    cred = data.get("credential") or {}
    row = WebAuthnCredential.query.filter_by(credential_id=str(cred.get("id") or "")).first()
    u = db.session.get(User, row.user_id) if row else None
    if not row or not u:
        _ip_fail()
        # unknown=True lets the page tell the phone to drop this orphan passkey.
        return _err("This device is not registered yet. Sign in with password and add it in Settings.", 401,
                    unknown=True, rp_id=_rp_id())
    if not row.is_active:
        return _err("This biometric device has been turned off by the owner. Use your password.", 403)
    if not u.is_active:
        return _err("This account's access is turned off. Ask the owner.", 403)
    if u.totp_blocked and not u.is_owner:
        return _err("Your authenticator access was turned off by the owner. Ask the owner to enable it.", 403)
    if _locked_minutes(u):
        return _err(f"Sign-in locked for {_locked_minutes(u)} min after too many wrong attempts.", 429)
    try:
        v = verify_authentication_response(
            credential=cred,
            expected_challenge=item[1],
            expected_rp_id=_rp_id(),
            expected_origin=_origin(),
            credential_public_key=bytes(row.public_key),
            credential_current_sign_count=row.sign_count or 0,
            require_user_verification=True,
        )
    except Exception:
        current_app.logger.warning("passkey login verify failed (origin %s)", _origin(), exc_info=True)
        _ip_fail()
        _fail(u, "failed biometric sign-in")
        return _err("Biometric verification failed.", 401)

    row.sign_count = v.new_sign_count
    row.last_used_at = now()
    u.failed_logins = 0
    u.locked_until = None
    u.last_login_at = now()
    session.pop("pending", None)
    session.permanent = True
    session["_last_act"] = now().timestamp()
    login_user(u)
    log("Sign in", details=f"Biometric ({row.label})", user=u)
    db.session.commit()
    return _ok({"next": url_for("main.projects")})


@bp.post("/toggle/<int:cred_id>")
@login_required
def toggle(cred_id):
    row = db.session.get(WebAuthnCredential, cred_id)
    if row is None or (not current_user.is_owner and row.user_id != current_user.id):
        return _err("Not found.", 404)
    data = request.get_json(silent=True)
    if isinstance(data, dict) and "on" in data:
        row.is_active = bool(data["on"])
    elif "on" in request.form:
        row.is_active = request.form.get("on") == "1"
    else:
        row.is_active = not row.is_active
    if not row.is_active and row.user_id != current_user.id:
        row.user.session_version += 1
    log("Biometric device " + ("on" if row.is_active else "off"),
        details=f"{row.user.name} · {row.label}")
    db.session.commit()
    return _ok({"is_active": row.is_active})


@bp.post("/remove/<int:cred_id>")
@login_required
def remove(cred_id):
    row = db.session.get(WebAuthnCredential, cred_id)
    if row is None or (not current_user.is_owner and row.user_id != current_user.id):
        return _err("Not found.", 404)
    label = f"{row.user.name} · {row.label}"
    db.session.delete(row)
    log("Biometric device removed", details=label)
    db.session.commit()
    return _ok()
