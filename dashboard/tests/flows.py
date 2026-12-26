"""End-to-end flow checks with the Flask test client, on a fresh throwaway database (never the dev / live DB).
Run:  cd dashboard && source venv/bin/activate && PYTHONPATH=. python tests/flows.py"""
import os
import re
import sys
import tempfile
import time

TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP}/flows.db"

import pyotp  # noqa: E402
from flask import g  # noqa: E402
from flask.testing import FlaskClient  # noqa: E402

from app import create_app  # noqa: E402
from app.crypto import decrypt_secret  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import ActivityLog, Alert, Project, User  # noqa: E402

app = create_app()
app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, SERVER_NAME="localhost")
app.instance_path = os.path.join(TMP, "instance")      # workspaces / uploads of the test stay in the temp folder
PASSED = []


class Client(FlaskClient):
    """Clears g before each request — Flask-Login caches the user on g, which leaks between clients in one context."""
    def open(self, *a, **kw):
        for k in list(g.__dict__.keys()):
            g.__dict__.pop(k, None)
        return super().open(*a, **kw)


app.test_client_class = Client


FAILED = []


def ok(cond, label):
    if not cond:
        print("FAIL:", label)
        if not os.environ.get("FLOWS_KEEP_GOING"):
            sys.exit(1)
        FAILED.append(label)      # keep going: lists every failing check at the end (FLOWS_KEEP_GOING=1)
        return
    PASSED.append(label)


def code_for(user, offset=0):
    db.session.refresh(user)
    return pyotp.TOTP(decrypt_secret(user.totp_secret_enc)).at(int(time.time()) + offset)


def login(c, ident, pw):
    return c.post("/login", data={"login": ident, "password": pw})


with app.app_context():
    from flask_migrate import upgrade
    upgrade()
    import seed
    seed.run_seed()
    owner = User.query.filter_by(role="owner").one()

    c = app.test_client()
    r = c.get("/projects")
    ok(r.status_code == 302 and "/login" in r.headers["Location"], "signed-out user is sent to /login")

    # wrong password ×5 → locked + owner alert
    for i in range(4):
        r = login(c, "owner@demo.test", "nope")
        ok(r.status_code == 200 and b"Wrong email/mobile or password" in r.data, f"wrong password {i + 1} shows a generic error")
    r = login(c, "owner@demo.test", "nope")
    ok(b"Sign-in locked" in r.data, "5th wrong password locks sign-in")
    ok(Alert.query.filter_by(kind="login_locked").count() == 1, "lock creates an owner alert")
    r = login(c, "owner@demo.test", "demo1234")
    ok(b"Sign-in locked" in r.data, "right password is refused while locked")
    owner.locked_until = None
    db.session.commit()

    # first sign-in: authenticator required → setup
    r = login(c, "owner@demo.test", "demo1234")
    ok(r.status_code == 302 and r.headers["Location"].endswith("/login/setup"), "password OK → authenticator setup")
    r = c.get("/login/setup")
    ok(b"<svg" in r.data and b"Set up the authenticator" in r.data, "setup page shows a QR code")
    r = c.post("/login/setup", data={"code": "000000"})
    ok(b"That code is not right" in r.data, "wrong setup code is refused")
    setup_code = code_for(owner)
    r = c.post("/login/setup", data={"code": setup_code})
    ok(r.status_code == 302 and r.headers["Location"].endswith("/account/recovery-codes"), "right code turns it on")
    r = c.get("/account/recovery-codes")
    codes = re.findall(rb"<span>([0-9a-f]{4}-[0-9a-f]{4})</span>", r.data)
    ok(len(codes) == 8, "8 recovery codes shown once")
    ok(c.get("/account/recovery-codes").status_code == 302, "recovery codes are not shown a second time")
    ok(c.get("/projects").status_code == 200, "signed in after setup")
    ok(c.get("/users").status_code == 200 and c.get("/activity").status_code == 200, "owner opens Users and Activity log")
    ok(b"Activity log" not in c.get("/users").data.replace(b"Activity log</a>", b""), "Users page has no log section")

    c.post("/logout")
    ok(c.get("/projects").status_code == 302, "sign out works")

    # second sign-in: the same 30-second code can't be reused; next code works; recovery code works once
    r = login(c, "+91 98765 44821", "demo1234")
    ok(r.headers["Location"].endswith("/login/code"), "sign in with mobile number → code step")
    r = c.post("/login/code", data={"code": setup_code, "use": "app"})        # the very code used at setup (not "now")
    ok(b"That code is not right" in r.data, "a code that was already used is refused (replay)")
    r = c.post("/login/code", data={"code": code_for(owner, 30), "use": "app"})
    ok(r.status_code == 302 and r.headers["Location"].endswith("/projects"), "next code signs in")
    c.post("/logout")
    login(c, "owner@demo.test", "demo1234")
    r = c.post("/login/code", data={"code": codes[0].decode(), "use": "recovery"})
    ok(r.status_code == 302, "recovery code signs in")
    db.session.refresh(owner)
    ok(len(owner.recovery_codes) == 7, "used recovery code is gone")
    c.post("/logout")
    login(c, "owner@demo.test", "demo1234")
    r = c.post("/login/code", data={"code": codes[0].decode(), "use": "recovery"})
    ok(b"That code is not right" in r.data, "a recovery code works only once")
    r = c.post("/login/code", data={"code": codes[1].decode(), "use": "recovery"})
    ok(r.status_code == 302, "owner signed in again")

    # owner adds a developer → one-time link → developer sets password → sets up authenticator
    r = c.post("/users/new", data={"name": "Developer 9", "email": "dev9@demo.test", "mobile": "+91 90000 00009", "projects": ["2", "5"],
                                    "designation": "Laravel dev", "gmail_id": "dev9@gmail.com", "gmail_pass": "Gm-secret-1", "github_id": "dev9gh", "github_pass": "Gh-secret-2"})
    r = c.get("/users")
    m = re.search(rb"/setup/([A-Za-z0-9_\-]+)", r.data)
    ok(b"dev9@gmail.com" in r.data and b"Laravel dev" in r.data, "user card shows designation + Gmail ID")
    ok(b"Gm-secret-1" not in r.data and b"Gh-secret-2" not in r.data, "saved passwords never appear in the page")
    u9 = User.query.filter_by(email="dev9@demo.test").one()
    ok(u9.gmail_pass_enc and "Gm-secret-1" not in u9.gmail_pass_enc, "passwords are stored encrypted")
    rv = c.post(f"/users/{u9.id}/reveal/gmail")
    ok(rv.get_json()["password"] == "Gm-secret-1" and c.post(f"/users/{u9.id}/reveal/github").get_json()["password"] == "Gh-secret-2", "owner can reveal saved passwords")
    c.post(f"/users/{u9.id}/edit", data={"name": "Developer 9", "email": "dev9@demo.test", "mobile": "+91 90000 00009", "gmail_id": "dev9@gmail.com", "gmail_pass": "", "github_id": "dev9gh", "clear_github_pass": "1", "projects": ["2", "5"]})
    db.session.refresh(u9)
    ok(c.post(f"/users/{u9.id}/reveal/gmail").get_json()["password"] == "Gm-secret-1" and not u9.github_pass_enc, "blank password keeps the saved one; remove clears it")
    ok(m is not None, "new user gets a one-time setup link")
    token = m.group(1).decode()
    ok(b"/setup/" not in c.get("/users").data, "setup link is shown only once")

    d = app.test_client()
    ok(b"Set your password" in d.get(f"/setup/{token}").data, "setup link opens")
    r = d.post(f"/setup/{token}", data={"password": "short", "password2": "short"})
    ok(b"at least 10" in r.data, "short password refused")
    r = d.post(f"/setup/{token}", data={"password": "a-long-password-1", "password2": "a-long-password-1"})
    ok(r.status_code == 302, "password saved")
    ok(b"does not work" in d.get(f"/setup/{token}").data, "setup link works only once")
    dev = User.query.filter_by(email="dev9@demo.test").one()
    login(d, "dev9@demo.test", "a-long-password-1")
    d.post("/login/setup", data={"code": code_for(dev)})
    ok(d.get("/projects").status_code == 200, "developer signed in")
    ok(d.get("/users").status_code == 403, "developer can't open Users (server-side 403)")
    ok(d.get("/activity").status_code == 403, "developer can't open the Activity log")
    ok(d.post(f"/users/{dev.id}/reveal/gmail").status_code == 403, "developer can't reveal saved passwords")
    ok(d.post("/settings/security", data={"require_2fa": "0"}).status_code == 403, "developer can't change security settings")
    from app.auth import can_see_project
    ok(can_see_project(dev, 2) and not can_see_project(dev, 1), "developer sees only assigned projects")

    # owner turns the developer's access off → their session ends at once
    c.post(f"/users/{dev.id}/access", data={"on": "0"})
    ok(d.get("/projects").status_code == 302, "access off signs the developer out immediately")
    r = login(d, "dev9@demo.test", "a-long-password-1")
    ok(b"access is turned off" in r.data, "turned-off account can't sign in")
    c.post(f"/users/{dev.id}/access", data={"on": "1"})

    # owner resets the developer's authenticator → setup again at next sign-in
    c.post(f"/users/{dev.id}/reset-2fa")
    r = login(d, "dev9@demo.test", "a-long-password-1")
    ok(r.headers["Location"].endswith("/login/setup"), "after reset the developer sets the authenticator up again")

    # authenticator optional: a user without it signs in with the password only; they can't turn it off while required
    c.post("/settings/security", data={"require_2fa": "0"})
    e = app.test_client()
    r = login(e, "dev2@demo.test", "demo1234")
    ok(r.status_code == 302 and r.headers["Location"].endswith("/projects"), "optional: password-only sign-in works")
    c.post("/settings/security", data={"require_2fa": "1"})
    r = login(app.test_client(), "dev2@demo.test", "demo1234")
    ok(r.headers["Location"].endswith("/login/setup"), "required again: setup is asked")

    # My account: page, new recovery codes, can't turn off while required, can when optional, password change
    ok(c.get("/account").status_code == 200 and b"Authenticator app" in c.get("/account").data, "My account opens")

    from app.auth import new_totp_secret
    if not owner.totp_enabled:                      # an earlier check turned it off — Go Live needs it
        new_totp_secret(owner)
        owner.totp_enabled = True
        db.session.commit()

    def fresh_code():
        owner.totp_last_step = 0      # test only: forget the replay guard so the current code can be used again
        db.session.commit()
        return code_for(owner)
    r = c.post("/account/2fa/codes", data={"code": fresh_code()})
    ok(r.headers["Location"].endswith("/account/recovery-codes"), "new recovery codes with a current code")
    r = c.post("/account/2fa/off", data={"code": fresh_code()})
    db.session.refresh(owner)
    ok(owner.totp_enabled, "can't turn the authenticator off while it is required")
    c.post("/settings/security", data={"require_2fa": "0"})
    c.post("/account/2fa/off", data={"code": fresh_code()})
    db.session.refresh(owner)
    ok(not owner.totp_enabled, "optional: owner turns their own authenticator off")
    c.post("/settings/security", data={"require_2fa": "1"})
    r = c.post("/account/password", data={"current": "wrong", "password": "another-long-pw", "password2": "another-long-pw"})
    db.session.refresh(owner)
    ok(owner.check_password("demo1234"), "password change needs the current password")
    c.post("/account/password", data={"current": "demo1234", "password": "another-long-pw", "password2": "another-long-pw"})
    db.session.refresh(owner)
    ok(owner.check_password("another-long-pw"), "password changed")
    ok(c.get("/projects").status_code == 200, "this device stays signed in after a password change")

    # ---------- Step 4: projects overview + project page ----------
    from app.models import Change, Environment
    r = c.get("/projects")
    ok(r.status_code == 200 and r.data.count(b'class="pl-row ') == 12, "owner sees all 12 project cards")
    ok(b"Parking Manager" in r.data and b"Live site down for 12 min" in r.data, "red project shows its incident")
    ok(b"Last backup is" not in r.data and b"No backup yet" not in r.data, "backup warnings are hidden for now")
    ok(b"Pending 4" in r.data, "4 approvals pending")
    for pid in range(1, 13):
        ok(c.get(f"/projects/{pid}").status_code == 200, f"project page {pid} opens")
    r = c.get("/projects/1")
    ok(b"Search by vehicle number" in r.data, "project page lists its changes")
    ok(c.get("/projects/999").status_code == 404, "unknown project is 404")

    dv = app.test_client()
    login(dv, "dev@demo.test", "demo1234")
    devu = User.query.filter_by(email="dev@demo.test").one()
    dv.post("/login/setup", data={"code": code_for(devu)})
    r = dv.get("/projects")
    ok(r.data.count(b'class="pl-row ') == 3, "developer sees only their 3 projects")
    ok(dv.get("/projects/1").status_code == 404, "developer can't open an unassigned project")
    ok(dv.get("/projects/2").status_code == 200, "developer opens an assigned project")
    ok(dv.post("/changes/8/answer", data={"decision": "approved", "note": "x"}).status_code == 403, "developer can't record a client answer")
    dv.post("/projects/2/settings", data={"msg": "on", "pay": "sandbox", "test_numbers": ""})
    ok(db.session.get(Environment, db.session.get(Project, 2).env("beta").id).message_mode == "off", "developer can't turn beta messages on for real users")
    dv.post("/projects/2/settings", data={"msg": "test", "pay": "sandbox", "test_numbers": "+91 90000 00001"})
    db.session.expire_all()
    ok(db.session.get(Project, 2).env("beta").message_mode == "test", "developer can switch beta messages to test numbers")
    ok(dv.post("/projects/1/settings", data={"msg": "off", "pay": "sandbox"}).status_code == 404, "developer can't change an unassigned project")

    ch = Change.query.filter_by(title="Low-stock report as Excel").one()
    r = c.post(f"/changes/{ch.id}/answer", data={"decision": "approved", "note": ""})
    db.session.refresh(ch)
    ok(ch.status == "client", "approve without a note is refused")
    c.post(f"/changes/{ch.id}/answer", data={"decision": "approved", "note": "Client said OK on a call"})
    db.session.refresh(ch)
    ok(ch.status == "approved" and ch.approval.recorded_by_id == owner.id, "owner records the client's approval")
    ch2 = Change.query.filter_by(title="Barcode on the product label").one()
    c.post(f"/changes/{ch2.id}/answer", data={"decision": "changes", "note": "Bigger barcode"})
    db.session.refresh(ch2)
    ok(ch2.status == "changes" and ch2.messages[-1].body.endswith("Bigger barcode"), "owner records the client's changes request")
    ok(ActivityLog.query.filter_by(action="Approved for client").count() == 1, "recorded answer is logged")
    r = c.get("/projects")
    ok(b"Pending 2" in r.data and b"Approved 2" in r.data, "approvals panel updates")

    # ---------- Step 5: GitHub sync (fake GitHub — tests never call the real API) ----------
    import app.github as gh
    from app.models.setting import get_setting
    seeded = [p.github_repo for p in Project.query.order_by(Project.id).all()]
    fake = [{"full_name": r, "name": r.split("/")[1], "private": True, "default_branch": "main", "language": "PHP",
             "archived": False, "pushed_at": "2026-10-14T08:00:00Z"} for r in seeded[:-1]]           # last one "deleted"
    fake.append({"full_name": "company-org/new-crm", "name": "new-crm", "private": True, "default_branch": "main",
                 "language": "Dart", "archived": False, "pushed_at": "2026-10-14T09:00:00Z"})
    fake.append({"full_name": "company-org/old-thing", "name": "old-thing", "private": False, "default_branch": "main",
                 "language": "PHP", "archived": True, "pushed_at": None})
    seen_args = {}

    def fake_fetch(owner, kind, token):
        seen_args.update(owner=owner, kind=kind, token=token)
        return fake
    gh.fetch_repos = fake_fetch
    gh.check_token = lambda token: "test-user"

    ok(d.get("/settings").status_code in (302, 403), "developer can't open Settings")
    ok(c.get("/settings").status_code == 200, "owner opens Settings")
    c.post("/settings/github", data={"owner": "company-org", "owner_type": "org", "token": "github_pat_secret1234"})
    enc = get_setting("github_token_enc")
    ok(enc and "secret" not in enc, "GitHub token is stored encrypted")
    r = c.get("/settings")
    ok(b"1234" in r.data and b"github_pat_secret1234" not in r.data, "only the last 4 characters of the token are shown")
    r = c.post("/settings/github/sync", follow_redirects=True)
    ok(seen_args == {"owner": "company-org", "kind": "org", "token": "github_pat_secret1234"}, "sync uses the saved owner + decrypted token")
    newp = Project.query.filter_by(github_repo="company-org/new-crm").one()
    ok(newp.needs_setup and newp.name == "New Crm" and newp.tech_stack == ["Flutter"], "a new repo becomes a project that needs setup")
    ok(Project.query.filter_by(github_repo="company-org/old-thing").first() is None, "archived repos are skipped")
    gone = Project.query.filter_by(github_repo=seeded[-1]).one()
    ok(gone.repo_missing, "a project whose repo disappeared is flagged, not deleted")
    ok(Project.query.count() == 13, "no project was deleted")
    c.post("/settings/github/sync")
    ok(Project.query.count() == 13, "a second sync adds nothing twice")
    # a repo the owner removed on purpose does not become a project again (Test Site came back 2 minutes after it was deleted, 2026-12-15)
    fake.append({"full_name": "company-org/test-site", "name": "test-site", "private": False, "default_branch": "main",
                 "language": "JavaScript", "archived": False, "pushed_at": "2026-10-14T09:30:00Z"})
    gh.ignore_repo("Company-Org/Test-Site")
    c.post("/settings/github/sync")
    ok(Project.query.filter_by(github_repo="company-org/test-site").first() is None and Project.query.count() == 13,
       "a repo on the ignore list is not made into a project again")
    fake.pop()
    ok(b"New Crm" in c.get("/projects").data, "new project shows on the overview")   # the live overview no longer prints a 'Needs setup' label (2026-12 redesign)
    ok(c.get(f"/projects/{newp.id}").status_code == 200, "the new project's page opens before setup")
    r = c.post(f"/projects/{newp.id}/details", data={"name": "New CRM", "client": "", "live_url": "", "beta_url": ""})
    db.session.refresh(newp)
    ok(newp.needs_setup, "details without a live address are refused (the client is optional now, owner 2026-12-16)")
    c.post(f"/projects/{newp.id}/details", data={"name": "New CRM", "client": "Client M", "live_url": "crm.example.com",
                                                 "beta_url": "beta.crm.example.com", "host_type": "vps", "repo": "company-org/new-crm",
                                                 "tech": "Laravel, Flutter", "active": "1"})
    db.session.refresh(newp)
    ok(not newp.needs_setup and newp.env("live").url == "https://crm.example.com" and newp.env("beta").branch == "beta",
       "owner fills in the details: environments are created")
    ok(dv.post(f"/projects/2/details", data={"name": "x"}).status_code == 403, "developer can't change project details")
    gh.fetch_repos = lambda *a: (_ for _ in ()).throw(gh.GitHubError("GitHub refused the token (401)."))
    r = c.post("/settings/github/sync", follow_redirects=True)
    ok(b"GitHub refused the token" in r.data and get_setting("github_last_result").startswith("Failed"), "a GitHub error is shown and saved")

    # ---------- Step 6: monitor + Telegram alerts (fake Telegram + fake web — no real network) ----------
    import app.monitor as mon
    import app.telegram as tg
    sent_msgs, tg_calls = [], []

    def fake_api(token, method, payload=None):
        tg_calls.append(method)
        if token != "123:GOOD":
            raise tg.TelegramError("Telegram refused the bot token. Copy it again from @BotFather.")
        if method == "getMe":
            return {"username": "test_alerts_bot"}
        if method == "getUpdates":
            code = get_setting("telegram_connect_code")
            return [{"message": {"text": "hello", "chat": {"id": 1, "first_name": "Stranger"}}},
                    {"message": {"text": code.lower(), "chat": {"id": 42, "first_name": "Owner", "last_name": "Phone"}}}]
        if method == "sendMessage":
            sent_msgs.append((payload["chat_id"], payload["text"]))
            return {}
        return {}
    tg.api = fake_api

    r = c.post("/settings/telegram", data={"token": "bad"}, follow_redirects=True)
    ok(b"Telegram refused the bot token" in r.data and not get_setting("telegram_token_enc"), "a wrong bot token is refused, not saved")
    c.post("/settings/telegram", data={"token": "123:GOOD"})
    ok(get_setting("telegram_token_enc") and "GOOD" not in get_setting("telegram_token_enc"), "bot token is stored encrypted")
    c.post("/settings/telegram/code")
    code = get_setting("telegram_connect_code")
    ok(code.startswith("CONNECT-"), "a one-time connect code is made")
    c.post("/settings/telegram/connect")
    chats = get_setting("telegram_chats")
    ok(chats == [{"id": 42, "name": "Owner Phone"}], "only the chat that sent the code is linked (not a stranger)")
    ok(get_setting("telegram_connect_code") == "", "the connect code works once")
    ok(sent_msgs and sent_msgs[-1][0] == 42, "a 'Connected' message is sent")
    c.post("/settings/telegram/test")
    ok("Test alert" in sent_msgs[-1][1] and Alert.query.filter_by(kind="test").count() == 1, "test alert reaches Telegram and the bell")

    # watch a real-looking project; fake the web answers
    pw = newp                                       # "New CRM", has a live address from the Step 5 checks
    c.post(f"/projects/{pw.id}/details", data={"name": "New CRM", "client": "Client M", "live_url": "crm.example.com",
                                               "beta_url": "beta.crm.example.com", "host_type": "vps", "repo": "company-org/new-crm",
                                               "tech": "Laravel", "active": "1", "watch": "1"})
    db.session.refresh(pw)
    ok(pw.monitor_enabled, "owner turns watching on")
    answers = []
    mon.fetch = lambda url: answers.pop(0)
    page_a = "<html><title>CRM</title><body>Welcome to the CRM. Today 14 Oct 2026, 12:01</body></html>"
    page_a2 = "<html><title>CRM</title><script>x=9</script><body>Welcome to the CRM. Today 15 Oct 2026, 09:59</body></html>"
    page_hacked = "<html><title>Hacked</title><body>Hacked by someone</body></html>"
    answers += [(200, 120, page_a)]
    ok(mon.check(pw) == "ok" and pw.env("live").page_hash, "first check saves the page fingerprint")
    answers += [(200, 110, page_a2)]
    ok(mon.check(pw) == "ok", "dates / numbers / scripts changing is not a page change")
    n_alerts = len(sent_msgs)
    answers += [(0, 12000, "")]
    ok(mon.check(pw) == "retry" and not pw.incident and len(sent_msgs) == n_alerts, "one failed check alone is not an alert")
    answers += [(503, 300, "")]
    ok(mon.check(pw) == "down" and pw.incident.startswith("Live site down"), "two failed checks in a row = down")
    ok("live site down" in sent_msgs[-1][1] and len(sent_msgs) == n_alerts + 1, "down alert sent once to Telegram")
    answers += [(0, 12000, "")]
    mon.check(pw)
    ok(len(sent_msgs) == n_alerts + 1, "no repeat alert while it stays down")
    ok(b"Live site down" in c.get("/projects").data, "down project shows red on the overview")
    answers += [(200, 100, page_a)]
    ok(mon.check(pw) == "ok" and not pw.incident and "back up" in sent_msgs[-1][1], "site back → red cleared + 'back up' alert")
    answers += [(200, 100, page_hacked), (200, 100, page_hacked)]
    ok(mon.check(pw) == "ok", "one changed look is not yet an alert")
    ok(mon.check(pw) == "changed" and pw.incident == "Home page changed unexpectedly", "changed twice in a row → alert")
    ok("home page changed" in sent_msgs[-1][1], "page-change alert sent")
    ok(b"This change is OK" in c.get(f"/projects/{pw.id}").data, "owner sees 'This change is OK'")
    answers += [(200, 100, page_hacked)]
    c.post(f"/projects/{pw.id}/accept-page")
    db.session.refresh(pw)
    ok(not pw.incident, "accepting the change clears the red")
    answers += [(200, 100, page_hacked)]
    ok(mon.check(pw) == "ok", "the accepted page is now normal")
    # a site whose home page changes by itself (a job list): the owner stops the text comparison, up / down watching stays
    page_b = "<html><title>CRM</title><body>Another page entirely, new jobs today</body></html>"
    page_c = "<html><title>CRM</title><body>Yet another page, other jobs now</body></html>"
    c.post(f"/projects/{pw.id}/page-watch", data={"watch": "0"})
    db.session.refresh(pw)
    ok(mon.text_watch_off(pw) and b"Not compared" in c.get(f"/projects/{pw.id}").data, "the owner can stop comparing the home page text; the Live site card says so")
    answers += [(200, 100, page_b), (200, 100, page_c), (200, 100, page_b)]
    n_pc = len(sent_msgs)
    r3 = [mon.check(pw), mon.check(pw), mon.check(pw)]
    ok(r3 == ["ok", "ok", "ok"] and not pw.incident and len(sent_msgs) == n_pc and pw.env("live").page_hash is None, "text watch off: a page that keeps changing never raises 'changed'")
    answers += [(503, 300, ""), (503, 300, "")]
    mon.check(pw)
    ok(mon.check(pw) == "down", "text watch off: a down site is still caught")
    answers += [(200, 100, page_b)]
    mon.check(pw)
    ok(dv.post(f"/projects/{pw.id}/page-watch", data={"watch": "1"}).status_code in (302, 403, 404) and mon.text_watch_off(pw), "a developer cannot switch the text watch")
    c.post(f"/projects/{pw.id}/page-watch", data={"watch": "1"})
    db.session.refresh(pw)
    answers += [(200, 100, page_b)]
    ok(not mon.text_watch_off(pw) and mon.check(pw) == "ok" and pw.env("live").page_hash, "text watch on again: the next look becomes the normal page")
    ok(Project.query.filter_by(monitor_enabled=True).count() == 1, "demo projects (made-up addresses) are not watched")
    answers += [(200, 90, page_hacked)]
    res = mon.run_all()
    ok(res == {"New CRM": "ok"} and get_setting("monitor_last_run"), "run_all checks only watched projects")

    # ---------- Step 7: chat + Claude agent (fake Claude, local git "GitHub" — no real network) ----------
    import io
    import subprocess
    from types import SimpleNamespace as NS
    import app.agent as agent_mod
    import app.workspace as wsmod
    from app.models import AiUsage, ChangeAttachment, ChangeMessage
    from app.crypto import encrypt_secret
    from app.models.setting import set_setting

    remotes = os.path.join(TMP, "remotes")
    bare = os.path.join(remotes, "company-org", "new-crm.git")
    os.makedirs(os.path.dirname(bare))
    seed_dir = os.path.join(TMP, "seedrepo")
    os.makedirs(seed_dir)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    run_git = lambda *a, cwd=seed_dir: subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True)
    open(os.path.join(seed_dir, "README.md"), "w").write("Hello CRM\n")
    open(os.path.join(seed_dir, ".env"), "w").write("DB_PASSWORD=secret\n")
    open(os.path.join(seed_dir, "check.py"), "w").write("print('Tests: 2 passed')\n")
    run_git("init", "-q", "-b", "main")
    run_git("add", "-A")
    run_git("commit", "-qm", "init")
    subprocess.run(["git", "clone", "-q", "--bare", seed_dir, bare], check=True, capture_output=True)
    app.config.update(GIT_REMOTE_TEMPLATE=remotes + "/{repo}.git", AGENT_SYNC=True)
    # the test live folders pull from local bare repositories; the git guard (correctly) refuses local paths on real servers
    from app import gitsafe as _gsx
    _gsx.GUARD = _gsx.GUARD.replace("^(https://", "^(" + remotes + "/|https://")
    newp.default_branch = "main"
    newp.test_command = "python3 check.py"
    db.session.commit()

    calls = []
    script = []

    def resp(stop, *blocks, inp=1000, out=200):
        return NS(stop_reason=stop, content=list(blocks), model=None,   # None → the agent uses the model it asked for
                  usage=NS(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=0, cache_read_input_tokens=0))

    def tool(i, name, **inp):
        return NS(type="tool_use", id=f"t{i}", name=name, input=inp)

    class FakeStream:
        def __init__(self, kw):
            calls.append(kw)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get_final_message(self):
            return script.pop(0)

    fake_client = NS(beta=NS(messages=NS(stream=lambda **kw: FakeStream(kw))))
    agent_mod._client = lambda: fake_client

    script[:] = [
        resp("tool_use", NS(type="text", text="Looking."), tool(1, "str_replace_based_edit_tool", command="view", path="")),
        resp("tool_use", tool(2, "str_replace_based_edit_tool", command="view", path=".env"),
             tool(3, "str_replace_based_edit_tool", command="view", path="../../etc/passwd")),
        resp("tool_use", tool(4, "str_replace_based_edit_tool", command="str_replace", path="README.md", old_str="Hello CRM", new_str="Hello CRM v2")),
        resp("tool_use", tool(5, "run_tests")),
        resp("end_turn", NS(type="text", text="मैंने README में version बदला। Beta पर पहला पेज देखें।")),
    ]
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    # setup steps: chat is locked until details, live folder and beta are done (only for projects without changes yet)
    from app.blueprints.projects import setup_steps
    _lv, _bt = newp.env("live"), newp.env("beta")
    from app.models import Server
    s1 = Server(name="setup-tmp", host="203.0.113.99", port=22, ssh_user="deploy")
    db.session.add(s1)
    db.session.commit()
    _keep_env = (_lv.server_id, _lv.deploy_path, _bt.server_id, _bt.deploy_path)
    _lv.server_id = _lv.deploy_path = _bt.server_id = _bt.deploy_path = None
    db.session.commit()
    st = setup_steps(newp)
    ok(st["locked"] and st["done"] == 1 and st["first"]["title"].startswith("Set the live folder"), "setup: details done, live folder is next, chat locked")
    pg = c.get(f"/projects/{newp.id}").data
    ok(b"Before changes" in pg and b"1 of 3 done" in pg and b'id="composer"' not in pg, "the page shows the 3 steps and has no chat composer")
    c.post(f"/projects/{newp.id}/chat", data={"message": "too early"})
    ok(Change.query.filter_by(project_id=newp.id).count() == 0, "a change can't be started before setup is done")
    _lv.server_id, _lv.deploy_path = s1.id, "/home/live/crm"
    db.session.commit()
    ok(setup_steps(newp)["first"]["title"].startswith("Make the beta") and setup_steps(newp)["locked"], "step 3 (beta) is next")
    _bt.server_id, _bt.deploy_path = s1.id, "/home/beta/crm"
    db.session.commit()
    ok(not setup_steps(newp)["locked"] and setup_steps(newp)["first"] is None and b"Before changes" not in c.get(f"/projects/{newp.id}").data,
       "all 3 steps done: banner gone, chat open")
    r = c.post(f"/projects/{newp.id}/chat", data={"message": "Show v2 on the home page", "preset": "best", "shots": (io.BytesIO(png), "screen.png")},
               content_type="multipart/form-data")
    ok(r.status_code == 302, "owner starts a change from the chat")
    from app.models import ChangeAttachment as _CA, Change as _Ch
    _states = {_c0.id: _c0.agent_state for _c0 in _Ch.query.filter(_Ch.project_id == newp.id).all()}
    for _c0 in _Ch.query.filter(_Ch.project_id == newp.id).all():
        _c0.agent_state = "idle"
    db.session.commit()
    from app import agent as _ag0
    _real_start = _ag0.start
    _max_ch = db.session.query(db.func.max(_Ch.id)).scalar() or 0
    _ag0.start = lambda *a_, **k_: None          # only the upload is tested here, no Claude run
    n_pdf0 = _CA.query.filter_by(kind="pdf").count()
    c.post(f"/projects/{newp.id}/chat", data={"message": "Build it like this spec", "shots": (io.BytesIO(b"fake, not a pdf"), "spec.pdf")}, content_type="multipart/form-data")
    ok(_CA.query.filter_by(kind="pdf").count() == n_pdf0, "a file named .pdf that is not a real PDF is refused")
    for _c0 in _Ch.query.filter(_Ch.project_id == newp.id).all():
        _c0.agent_state = "idle"
    db.session.commit()
    c.post(f"/projects/{newp.id}/chat", data={"message": "Build it like this spec", "shots": (io.BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"), "spec.pdf")}, content_type="multipart/form-data")
    _pa = _CA.query.filter_by(kind="pdf").order_by(_CA.id.desc()).first()
    ok(_pa is not None and _CA.query.filter_by(kind="pdf").count() == n_pdf0 + 1 and c.get(f"/attachments/{_pa.id}").mimetype == "application/pdf",
       "a PDF can be attached in the chat and opens as a PDF")
    n_vid0 = _CA.query.filter_by(kind="video").count()
    for _c0 in _Ch.query.filter(_Ch.project_id == newp.id).all():
        _c0.agent_state = "idle"
    db.session.commit()
    c.post(f"/projects/{newp.id}/chat", data={"message": "See this recording", "shots": (io.BytesIO(b"not a video at all, just text"), "rec.mp4")}, content_type="multipart/form-data")
    ok(_CA.query.filter_by(kind="video").count() == n_vid0, "a file named .mp4 that is not a real video is refused")
    for _c0 in _Ch.query.filter(_Ch.project_id == newp.id).all():
        _c0.agent_state = "idle"
    db.session.commit()
    c.post(f"/projects/{newp.id}/chat", data={"message": "See this recording", "shots": (io.BytesIO(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 400), "rec.mp4")}, content_type="multipart/form-data")
    _va = _CA.query.filter_by(kind="video").order_by(_CA.id.desc()).first()
    ok(_va is not None and _CA.query.filter_by(kind="video").count() == n_vid0 + 1 and c.get(f"/attachments/{_va.id}").mimetype == "video/mp4",
       "a video can be attached in the chat and is served as a video")
    _ag0.start = _real_start
    for _x in _Ch.query.filter(_Ch.id > _max_ch).all():          # these two uploads must not leave changes behind
        db.session.delete(_x)
    for _cid, _st in _states.items():
        _c1 = db.session.get(_Ch, _cid)
        if _c1 is not None:
            _c1.agent_state = _st
    db.session.commit()
    # project logo: upload (real picture only), served to signed-in users, owner only, auto-find keeps an upload
    from app import logos as _lg
    r = c.post(f"/projects/{newp.id}/logo", data={"action": "upload", "logo": (io.BytesIO(b"not a picture"), "x.png")}, content_type="multipart/form-data")
    db.session.refresh(newp)
    ok(not newp.logo_file, "a file that is not a real picture is refused as a logo")
    c.post(f"/projects/{newp.id}/logo", data={"action": "upload", "logo": (io.BytesIO(png), "logo.png")}, content_type="multipart/form-data")
    db.session.refresh(newp)
    ok(newp.logo_file and newp.logo_source == "manual" and c.get(f"/projects/{newp.id}/logo").mimetype == "image/png", "owner uploads a logo and it is served")
    ok(b"pav-logo" in c.get("/projects").data and b"pav-logo" in c.get(f"/projects/{newp.id}").data, "the logo shows on the project cards and the project page")
    ok(dv.post(f"/projects/{newp.id}/logo", data={"action": "remove"}).status_code == 403, "a developer can't change a project logo")
    ok("kept" in _lg.refresh(newp) and newp.logo_source == "manual", "finding a logo on the live site never replaces an uploaded one")
    _real_find = _lg.find_logo
    _lg.find_logo = lambda url: (png, "png")
    _lg.refresh(newp, force=True)
    _lg.find_logo = _real_find
    ok(newp.logo_source == "auto", "an automatic logo can replace it when asked (force)")
    c.post(f"/projects/{newp.id}/logo", data={"action": "remove"})
    db.session.refresh(newp)
    ok(not newp.logo_file and c.get(f"/projects/{newp.id}/logo").status_code == 404, "logo removed")
    _lv.server_id, _lv.deploy_path, _bt.server_id, _bt.deploy_path = _keep_env
    db.session.delete(s1)
    db.session.commit()

    # cancel / reopen a change
    from app.golive import SHIP_FROM
    from app.deploy import ON_BETA
    tmpc = Change(project_id=newp.id, title="Not wanted", requested_by_id=owner.id, status="passed", branch="change/tmp-cancel")
    db.session.add(tmpc)
    db.session.commit()
    ok(dv.post(f"/projects/{newp.id}/changes/{tmpc.id}/cancel").status_code == 403, "a developer can't cancel a change")
    tmpc.agent_state = "working"
    db.session.commit()
    c.post(f"/projects/{newp.id}/changes/{tmpc.id}/cancel")
    db.session.refresh(tmpc)
    ok(tmpc.status == "passed", "a change Claude is still working on can't be cancelled")
    tmpc.agent_state = "idle"
    db.session.commit()
    r = c.post(f"/projects/{newp.id}/changes/{tmpc.id}/cancel", follow_redirects=True)
    db.session.refresh(tmpc)
    ok(tmpc.status == "cancelled" and b"cancelled" in r.data.lower() and "cancelled" not in SHIP_FROM + ON_BETA, "owner cancels a change: it can't go live or stay on beta")
    ok(b"Reopen" in c.get(f"/projects/{newp.id}#changes").data, "cancelled change shows Reopen in the Changes tab")
    c.post(f"/projects/{newp.id}/chat", data={"message": "more", "change_id": str(tmpc.id)})
    ok(tmpc.status == "cancelled", "no chat on a cancelled change")
    c.post(f"/projects/{newp.id}/changes/{tmpc.id}/reopen")
    db.session.refresh(tmpc)
    ok(tmpc.status == "passed", "reopen brings it back")
    db.session.delete(tmpc)
    db.session.commit()
    ch7 = Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first()
    db.session.refresh(ch7)
    ok(ch7.agent_state == "done" and ch7.status == "passed", "Claude finished and the tests passed")
    ok(ch7.tests_passed == 2 and ch7.tests_total == 2, "test counts read from the output")
    ok(ch7.files == ["README.md"], "files changed are recorded")
    ok(ch7.branch.startswith(f"change/{ch7.id}-"), "the change has its own branch")
    ls = subprocess.run(["git", "ls-remote", "--heads", bare], capture_output=True, text=True).stdout
    ok(f"refs/heads/{ch7.branch}" in ls, "the branch was pushed to GitHub (local stand-in)")
    ok("refs/heads/main" in ls and subprocess.run(["git", "--git-dir", bare, "show", "main:README.md"], capture_output=True, text=True).stdout == "Hello CRM\n",
       "main is untouched")
    first = calls[0]
    ok(first["model"] == "claude-opus-5-5" and first["thinking"] == {"type": "adaptive"} and first["fallbacks"] == "default",
       "Opus 5.5, adaptive thinking, server-side fallbacks")
    ok(first["messages"][0]["content"][0].get("cache_control") == {"type": "ephemeral"}, "project brief is cached")
    ok(any(b.get("type") == "image" for b in first["messages"][0]["content"]), "the screenshot is sent to Claude")
    ok("Never edit .env" in first["system"], "system prompt carries the safety rules")
    tool_results = [b for kw in calls for m in kw["messages"] if m["role"] == "user" and isinstance(m["content"], list)
                    for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    by_id = {b["tool_use_id"]: b for b in tool_results}
    ok(by_id["t2"]["is_error"] and "secret" not in by_id["t2"]["content"].lower().replace("secret and git files", ""), ".env can't be read")
    ok(by_id["t3"]["is_error"], "a path outside the project is refused")
    ok(".env" not in by_id["t1"]["content"], ".env is hidden from the file list")
    ok(AiUsage.query.filter_by(change_id=ch7.id).count() == 5 and float(ch7.agent_cost_usd) > 0, "every call is recorded with its cost")
    last = ChangeMessage.query.filter_by(change_id=ch7.id, sender="claude").order_by(ChangeMessage.id.desc()).first()
    ok("README" in last.body, "Claude's plain-language note is in the chat")
    att = ChangeAttachment.query.first()
    ok(c.get(f"/attachments/{att.id}").status_code == 200, "owner can open the screenshot")
    ok(dv.get(f"/attachments/{att.id}").status_code == 404, "a developer without the project can't")
    ok(b"Claude stopped" not in c.get(f"/projects/{newp.id}?change={ch7.id}").data, "project page shows the finished change")
    from app.textfmt import simple_md
    md = str(simple_md("**Done** <script>x</script>\n\n- one `a<b`\n- two"))
    ok("<strong>Done</strong>" in md and "&lt;script&gt;" in md and "<script>" not in md and "<li>one <code>a&lt;b</code></li>" in md,
       "Claude's note shows bold / lists / code, and HTML in it stays plain text")

    # follow-up continues the same branch; the old client link closes
    script[:] = [resp("tool_use", tool(6, "str_replace_based_edit_tool", command="str_replace", path="README.md", old_str="v2", new_str="v3")),
                 resp("end_turn", NS(type="text", text="Changed to v3."))]
    c.post(f"/projects/{newp.id}/chat", data={"message": "Make it v3", "change_id": str(ch7.id)})
    out = subprocess.run(["git", "--git-dir", bare, "show", f"{ch7.branch}:README.md"], capture_output=True, text=True).stdout
    ok(out == "Hello CRM v3\n", "a follow-up continues the same branch")
    ok(calls[-1]["model"] == "claude-sonnet-5-5" and calls[-1]["output_config"] == {"effort": "medium"}, "no choice → the default (Normal = Sonnet 5.5, medium effort)")
    script[:] = [resp("end_turn", NS(type="text", text="Nothing to do."))]
    c.post(f"/projects/{newp.id}/chat", data={"message": "Quick look", "change_id": str(ch7.id), "preset": "quick"})
    ok(calls[-1]["model"] == "claude-haiku-5-5" and "fallbacks" not in calls[-1] and calls[-1]["output_config"] == {"effort": "low"},
       "Quick = Haiku 5.5, low effort, no server fallback")
    db.session.refresh(ch7)
    hu = AiUsage.query.filter_by(change_id=ch7.id, model="claude-haiku-5-5").first()
    ok(hu is not None and float(hu.cost_usd) < 0.01, "Haiku costs are counted at Haiku prices")

    # limits and errors
    set_setting("claude_max_usd", 0.5)
    db.session.commit()
    script[:] = [resp("tool_use", tool(7, "run_tests"), inp=1_000_000, out=10_000), resp("end_turn", NS(type="text", text="x"))]
    c.post(f"/projects/{newp.id}/chat", data={"message": "Another tweak", "change_id": str(ch7.id)})
    db.session.refresh(ch7)
    ok(ch7.agent_state == "failed" and "cost limit" in ch7.agent_note, "a run stops at the cost limit")
    set_setting("claude_max_usd", 3.0)
    ch7.agent_state = "working"
    db.session.commit()
    r = c.post(f"/projects/{newp.id}/chat", data={"message": "Something else"}, follow_redirects=True)
    ok(b"Claude is busy" in r.data, "only one Claude run per project at a time")
    ch7.agent_state = "idle"
    db.session.commit()
    agent_mod._client = lambda: (_ for _ in ()).throw(agent_mod.AgentStop("No Claude API key yet — the owner adds it in Settings → Claude."))
    c.post(f"/projects/{newp.id}/chat", data={"message": "No key test", "change_id": str(ch7.id)})
    db.session.refresh(ch7)
    ok(ch7.agent_state == "failed" and "API key" in ch7.agent_note, "missing API key is explained, not a crash")
    ok(c.get(f"/changes/{ch7.id}/status").json["state"] == "failed", "status endpoint reports the state")
    try:
        wsmod.safe_path(wsmod.Path(TMP), "../../x")
        ok(False, "path traversal is refused")
    except wsmod.WorkspaceError:
        ok(True, "path traversal is refused")
    ok(wsmod.parse_counts("FAILURES!\nTests: 24, Assertions: 50, Failures: 2.") == (22, 24), "PHPUnit failure summary is read")
    ok(wsmod.parse_counts("==== 3 failed, 21 passed in 2.1s ====") == (21, 24), "pytest summary is read")
    ok(dv.post("/settings/claude", data={"model": "claude-opus-5-5"}).status_code == 403, "developer can't change Claude settings")

    # ---------- servers, beta deploy, Live → Beta sync (Step 8) — fake SSH, nothing real is reached ----------
    from app import deploy as deploy_mod, remote as remote_mod
    from app.models import Deployment, Environment, Job, Server

    # a secret file is "exposed" only when its real content comes back — not when a single-page app answers 200 with HTML
    class _Resp:
        def __init__(self, status, ctype, text):
            self.status_code, self.headers, self.text = status, {"Content-Type": ctype}, text
    real_get = deploy_mod.requests.get
    answers = {"spa": _Resp(200, "text/html", "<!doctype html><html>app</html>"), "env": _Resp(200, "text/plain", "APP_KEY=base64:x\nDB_PASSWORD=y\n"),
               "git": _Resp(200, "application/octet-stream", "[core]\n\trepositoryformatversion = 0\n"), "403": _Resp(403, "text/html", "no")}
    for k, path, want in (("spa", "/.env", False), ("env", "/.env", True), ("git", "/.git/config", True), ("403", "/.env", False),
                          ("spa", "/.git/config", False)):
        deploy_mod.requests.get = lambda url, _k=k, **kw: answers[_k]
        ok(deploy_mod.exposed("https://x.example.com", path)[0] is want, f"leak check: {k} on {path} → {'leak' if want else 'no leak'}")
    deploy_mod.requests.get = real_get
    deploy_mod.exposed = lambda base, path, auth=None: (False, 404)      # tests never open real addresses
    remote_calls, pipe_calls = [], []
    run_answers = []

    def fake_run(server, script, timeout=900):
        remote_calls.append((server.name, script))
        return run_answers.pop(0) if run_answers else (0, "ok")

    def fake_pipe(src, src_cmd, dst, dst_cmd, timeout=3600):
        pipe_calls.append((src.name, src_cmd, dst.name, dst_cmd))
        return pipe_answer[0]

    pipe_answer = [""]
    health_answer = [(True, 200)]
    remote_mod.run, remote_mod.pipe = fake_run, fake_pipe
    remote_mod.keyscan = lambda s: f"{s.host} ssh-ed25519 AAAAC3NzaFAKE"
    deploy_mod.health_ok = lambda url: health_answer[0]

    real_args = remote_mod.ssh_args(NS(id=99, host="203.0.113.9", port=22, ssh_user="deploy", host_key="x"))
    ok(any(a.startswith('UserKnownHostsFile="') and a.endswith('"') for a in real_args), "the pinned host-key file path is quoted (folders with spaces)")
    r = c.get("/settings")
    ok(b"ssh-ed25519" in r.data and b"ai-project-dashboard" in r.data, "Settings shows the dashboard's own public SSH key")
    ok(os.path.exists(os.path.join(TMP, "instance", "ssh", "dashboard_ed25519")), "the key pair is made once, inside instance/")
    r = c.post("/settings/servers", data={"name": "VPS 1", "host": "1.2.3.4; rm -rf /", "user": "deploy", "port": "22"}, follow_redirects=True)
    ok(b"server address can only" in r.data and Server.query.count() == 0, "a bad server address is refused")
    c.post("/settings/servers", data={"name": "VPS 1", "host": "203.0.113.10", "user": "deploy", "port": "22"})
    c.post("/settings/servers", data={"name": "VPS 2", "host": "203.0.113.11", "user": "deploy", "port": "2222"})
    s1, s2 = Server.query.filter_by(name="VPS 1").one(), Server.query.filter_by(name="VPS 2").one()
    ok(dv.post("/settings/servers", data={"name": "X", "host": "x.y", "user": "u"}).status_code == 403, "developer can't add a server")
    run_answers[:] = [(0, "connected-ok\nLinux 6.8\ndeploy")]
    r = c.post(f"/settings/servers/{s1.id}/test", follow_redirects=True)
    db.session.refresh(s1)
    ok(b"Connected to VPS 1" in r.data and s1.host_key.startswith("203.0.113.10 ssh-ed25519") and s1.last_result.startswith("OK"),
       "first test pins the host key and connects")
    def refused(server, script, timeout=900):
        raise remote_mod.RemoteError("Could not sign in to the server over SSH — is the dashboard's public key added for this user?")
    remote_mod.run = refused
    r = c.post(f"/settings/servers/{s2.id}/test", follow_redirects=True)
    remote_mod.run = fake_run
    db.session.refresh(s2)
    ok(b"public key added" in r.data and not s2.last_ok_at, "a refused sign-in is explained")

    # beta deploy before the servers are set → explained, no crash
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "Set the beta server" in j.note, "beta deploy without a server is explained")
    ok(dv.post(f"/projects/{newp.id}/jobs/beta_deploy").status_code == 404, "a developer without the project can't deploy it")
    ok(c.post(f"/projects/{newp.id}/jobs/go_live").status_code == 404, "unknown job kinds are refused")

    base_form = {"beta_server": str(s1.id), "beta_path": "/home/beta/crm", "beta_db": "crm_beta",
                 "live_server": str(s1.id), "live_path": "/home/live/crm", "live_db": "crm_live", "db_engine": "mysql",
                 "deploy_script": deploy_mod.template_for(newp), "beta_env_off": "SMS_ENABLED=false\nMAIL_MAILER=log",
                 "beta_env_test": "", "beta_env_sandbox": "PAYMENT_KEY=test_123"}
    r = c.post(f"/projects/{newp.id}/deploy-settings", data=dict(base_form, beta_db="crm_live"), follow_redirects=True)
    ok(b"can&#39;t share the same folder or database" in r.data and newp.env("beta").db_name is None, "beta can't use live's database")
    r = c.post(f"/projects/{newp.id}/deploy-settings", data=dict(base_form, beta_path="/home/../etc"), follow_redirects=True)
    ok(b"must be a full path" in r.data, "a folder with .. is refused")
    r = c.post(f"/projects/{newp.id}/deploy-settings", data=dict(base_form, beta_env_off="sms enabled = no"), follow_redirects=True)
    ok(b"not a valid .env name" in r.data, "a bad .env line is refused")
    ok(dv.post(f"/projects/{newp.id}/deploy-settings", data=base_form).status_code == 403, "developer can't change servers & deploy")
    r = c.post(f"/projects/{newp.id}/deploy-settings", data=base_form, follow_redirects=True)
    db.session.refresh(newp)
    ok(b"Servers &amp; deploy saved" in r.data and newp.env("beta").server_id == s1.id and newp.env("live").db_name == "crm_live",
       "owner saves servers & deploy")
    ok(newp.deploy_script == "" and b'name="deploy_script"' not in c.get(f"/projects/{newp.id}").data, "no deploy-steps box on the page; the default steps follow the tech stack")

    # live auto-detect (read-only; only fills the form)
    _det_keep, _det_scripts = remote_mod.run, []
    def _det_run(server, script, timeout=900):
        _det_scripts.append(script)
        return _det_reply[0]
    _det_reply = [(0, "PATH=/home/u1/domains/crm.example.com/public_html\nGIT=1\nENGINE=mysql\nDB=u1_crm\n")]
    remote_mod.run = _det_run
    r = c.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)})
    jd = r.get_json()
    ok(jd["path"] == "/home/u1/domains/crm.example.com/public_html" and jd["db"] == "u1_crm" and jd["engine"] == "mysql" and jd["git"] and not jd["guess"],
       "auto-detect returns the live folder, database and type")
    ok("crm.example.com" in _det_scripts[0] and "DB_PASSWORD" not in _det_scripts[0] and "PASS" not in _det_scripts[0].upper().replace("PASSWD", ""),
       "the detect script asks for the domain and never reads a password")
    _det_reply[0] = (0, "PATH=/home/x/public_html\nGUESS=1\nENGINE=pgsql\nDB=pg_app\n")
    jd = c.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)}).get_json()
    ok(jd["guess"] and jd["engine"] == "postgres" and jd["db"] == "pg_app", "main-folder guess is flagged; pgsql maps to postgres")
    _det_reply[0] = (0, "PATH=/home/x/public_html\nENGINE=mysql\nDB=bad name; rm -rf\n")
    jd = c.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)}).get_json()
    ok(jd["path"] == "/home/x/public_html" and jd["db"] == "", "an odd database name is dropped, not trusted")
    _det_reply[0] = (0, "PATH=/home/../etc\n")
    ok("error" in c.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)}).get_json(), "a path with .. is refused")
    _det_reply[0] = (3, "")
    ok("No folder" in c.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)}).get_json()["error"], "nothing found is explained")
    ok("Pick the live server" in c.post(f"/projects/{newp.id}/detect-live", data={}).get_json()["error"], "no server picked is explained")
    ok(dv.post(f"/projects/{newp.id}/detect-live", data={"server": str(s1.id)}).status_code == 403, "developer can't run auto-detect")
    ok(newp.env("live").deploy_path == "/home/live/crm", "auto-detect saves nothing")
    remote_mod.run = _det_keep

    # AUTO SETUP (owner 2026-12-16): pick only the server; the site, folder and database are found by one read-only look
    import app.monitor as _mon_as
    from app import autosetup as _as
    _mon_keep = _mon_as.fetch; _mon_as.fetch = lambda url: (200, 50, "<html>ok</html>")
    _as_lines = ("SITE\tpramanbhutkhabar.com\t/home/pramanbhutkhabar.com/public_html\tgit@github-x:ivronak/pramanbhutkhabar.git\tLaravel\tmysql\tpram_db\n"
                 "SITE\tother-site.com\t/home/other-site.com/public_html\thttps://github.com/ivronak/something-else.git\tPHP\t\t\n"
                 "SITE\tnogit.org\t/home/nogit.org/public_html\t\tHTML\t\t\n"
                 "SITE\tbad domain;rm\t/home/x/public_html\t\t\t\t\n"
                 "SITE\tevil.com\t/home/../etc\t\t\t\t\n"
                 "SITE\tcyberpanel\t/home/cyberpanel/public_html\t\t\t\t\n"
                 "noise line\n")
    _as_calls = []
    def _as_run(server, script, timeout=900):
        _as_calls.append(script); return 0, _as_lines
    remote_mod.run = _as_run
    _sites = _as.parse_sites(_as_lines)
    ok([x["domain"] for x in _sites] == ["pramanbhutkhabar.com", "other-site.com", "nogit.org"],
       "the server's site list: odd domains, paths with .. and the server's own folders are dropped")
    ok(_sites[0]["git"] == "ivronak/pramanbhutkhabar" and _sites[0]["db"] == "pram_db" and _sites[0]["engine"] == "mysql" and _sites[0]["stack"] == "Laravel",
       "a git alias remote, the database name, type and stack are read")
    _ap = Project(name="Pramanbhutkhabar", slug="pramanbhutkhabar-t", client_name="Not set yet", tech_stack=[], github_repo="ivronak/pramanbhutkhabar",
                  host_type="vps", is_active=True, needs_setup=True); db.session.add(_ap); db.session.commit()
    ok(_ap.env("live") is None, "a project fresh from GitHub has no live / beta rows")
    ok(dv.post(f"/projects/{_ap.id}/auto-setup", data={"server": str(s2.id)}).status_code == 403, "a developer cannot run auto setup")
    ok("Pick a server" in c.post(f"/projects/{_ap.id}/auto-setup", data={}).get_json()["error"], "no server picked is explained")
    ja = c.post(f"/projects/{_ap.id}/auto-setup", data={"server": str(s2.id)}).get_json()
    db.session.refresh(_ap)
    ok(ja.get("done") and ja["site"]["domain"] == "pramanbhutkhabar.com" and "GitHub repo" in ja["reason"], "the site whose git origin is this repo is found and saved by itself")
    _lv = _ap.env("live")
    ok(_lv.url == "https://pramanbhutkhabar.com" and _lv.server_id == s2.id and _lv.deploy_path == "/home/pramanbhutkhabar.com/public_html" and _lv.db_name == "pram_db"
       and _lv.git_origin == "ivronak/pramanbhutkhabar" and _ap.db_engine == "mysql" and _ap.tech_stack == ["Laravel"] and not _ap.needs_setup and _ap.env("beta") is not None,
       "address, server, folder, database, engine, git link and tech are all filled; needs_setup is off")
    ok(_lv.last_http_status == 200, "the live address is checked once right away")
    ok("DB_PASSWORD" not in _as_calls[0] and "PASS" not in _as_calls[0].upper().replace("PASSWD", "") and "pramanbhutkhabar" in _as_calls[0] and "rm -rf" not in _as_calls[0],
       "the script is read-only, only knows the repo name, and never reads a password")
    _ap2 = Project(name="Second", slug="second-t", client_name="Not set yet", tech_stack=[], github_repo="ivronak/second", host_type="vps", is_active=True, needs_setup=True)
    db.session.add(_ap2); db.session.commit()
    ja = c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id)}).get_json()
    ok(ja.get("done") is False and len(ja["sites"]) == 3,
       "no confident match: the sites come back as a pick list and nothing is saved")
    ok(next(x for x in ja["sites"] if x["domain"] == "pramanbhutkhabar.com")["taken"] == "Pramanbhutkhabar", "a site another project already uses is marked as taken")
    ok(next(x for x in ja["sites"] if x["domain"] == "other-site.com")["why"].startswith("its code comes from another repo"), "a site pulling from another repo says so")
    ok(_ap2.env("live") is None, "the pick list saved nothing")
    ja = c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id), "domain": "pramanbhutkhabar.com"}).get_json()
    ok("belongs to Pramanbhutkhabar" in ja.get("error", "") and _ap2.env("live") is None, "choosing a taken site is refused")
    ja = c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id), "domain": "nogit.org"}).get_json()
    db.session.refresh(_ap2)
    ok(ja.get("done") and _ap2.env("live").url == "https://nogit.org" and _ap2.env("live").deploy_path == "/home/nogit.org/public_html" and _ap2.tech_stack == ["HTML"],
       "the owner's pick from the list is saved")
    ok("can't be used" in c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id), "domain": "nope.example"}).get_json()["error"], "a site that is not on the server is refused")
    # RESET CONNECTION (owner 2026-12-24): a project wrongly connected to a site (server set to "Not set" by hand keeps the address + folder)
    # must be able to let go of it, so the site can be given to its real project
    _ap3 = Project(name="Third", slug="third-t", client_name="Not set yet", tech_stack=[], github_repo="ivronak/third", host_type="vps", is_active=True, needs_setup=True)
    db.session.add(_ap3); db.session.commit()
    _nset = {"name": "Second", "client": "", "repo": "ivronak/second", "live_url": "https://nogit.org", "server": "", "live_path": "/home/nogit.org/public_html",
             "live_db": "", "db_engine": "mysql", "active": "1", "watch": "1", "mode": "auto"}
    c.post(f"/projects/{_ap2.id}/project-settings", data=_nset); db.session.refresh(_ap2)
    ok(_ap2.env("live").server_id is None and _ap2.env("live").url == "https://nogit.org",
       "setting the server to 'Not set' by hand keeps the address and folder (why a reset is needed)")
    ok("belongs to Second" in c.post(f"/projects/{_ap3.id}/auto-setup", data={"server": str(s2.id), "domain": "nogit.org"}).get_json().get("error", ""),
       "the site stays taken by the project that was only set to 'Not set'")
    _rs = f"/projects/{_ap2.id}/connection-reset"
    ok(dv.post(_rs).status_code == 403, "a developer cannot reset a connection")
    ok(c.post(_rs, follow_redirects=False).status_code == 302, "the owner can reset a connection")
    db.session.refresh(_ap2); _l2 = _ap2.env("live")
    ok(_l2.url == "" and _l2.server_id is None and _l2.server_host is None and _l2.deploy_path is None and _l2.db_name is None and _l2.git_origin is None
       and _l2.fail_count == 0 and _l2.last_http_status is None and _ap2.needs_setup and _ap2.env("beta") is not None,
       "reset forgets address, server, folder, database and monitor state, keeps the beta and marks the project as needing setup")
    ja = c.post(f"/projects/{_ap3.id}/auto-setup", data={"server": str(s2.id), "domain": "nogit.org"}).get_json()
    db.session.refresh(_ap3)
    ok(ja.get("done") and _ap3.env("live").url == "https://nogit.org", "after the reset the site can be connected to its real project")
    ok("Reset connection" not in c.get(f"/projects/{_ap2.id}").get_data(as_text=True), "nothing connected: no reset button")
    ok("Reset connection" in c.get(f"/projects/{_ap3.id}").get_data(as_text=True), "a connected project shows the reset button")
    c.post(_rs); ok(c.post(_rs, follow_redirects=True).status_code == 200, "resetting twice is harmless")

    _as_lines = "noise only\n"
    ok("No website folders" in c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id)}).get_json()["error"], "an empty server is explained")
    def _as_down(server, script, timeout=900): raise remote_mod.RemoteError("Could not sign in to the server over SSH")
    remote_mod.run = _as_down
    ok("sign in" in c.post(f"/projects/{_ap2.id}/auto-setup", data={"server": str(s2.id)}).get_json()["error"], "an unreachable server is explained, nothing breaks")
    remote_mod.run = _det_keep; _mon_as.fetch = _mon_keep

    # ONE settings form (owner 2026-12-16): everything the owner may still change by hand, one Save
    _sp = f"/projects/{_ap.id}/project-settings"
    _form = {"name": "Praman Khabar", "client": "Praman Media", "repo": "ivronak/pramanbhutkhabar", "live_url": "pramanbhutkhabar.com", "server": f"s:{s2.id}",
             "live_path": "/home/pramanbhutkhabar.com/public_html", "live_db": "sqlite:database/database.sqlite", "db_engine": "sqlite", "active": "1", "watch": "1", "mode": "auto"}
    ok(dv.post(_sp, data=_form).status_code == 403, "a developer cannot save the project settings")
    _beta_url = _ap.env("beta").url
    r = c.post(_sp, data=_form, follow_redirects=True); db.session.refresh(_ap)
    ok(b"Settings saved" in r.data and _ap.name == "Praman Khabar" and _ap.client_name == "Praman Media" and _ap.env("live").url == "https://pramanbhutkhabar.com"
       and _ap.is_active and _ap.monitor_enabled and _ap.memory_mode == "auto", "one form saves name, client, address, switches and memory together")
    ok(_ap.tech_stack == ["Laravel"] and _ap.env("beta").url == _beta_url, "fields that are not in the form (tech, beta) are left untouched")
    r = c.post(_sp, data=dict(_form, client="", active="", watch=""), follow_redirects=True); db.session.refresh(_ap)
    ok(_ap.client_name == "Not set yet" and not _ap.is_active and not _ap.monitor_enabled, "an empty client is fine; unticked switches turn off")
    for bad, why in ((dict(_form, name=""), "Enter the project name"), (dict(_form, repo="nonsense"), "owner/name"), (dict(_form, live_path="/home/../etc"), "full path"),
                     (dict(_form, live_db="x; rm"), "must be a name"), (dict(_form, live_url=""), "can't be empty"), (dict(_form, mode="files"), "Tick at least one")):
        r = c.post(_sp, data=bad, follow_redirects=True); db.session.refresh(_ap)
        ok(why.encode() in r.data.replace(b"&#39;", b"'") and _ap.name == "Praman Khabar" and _ap.env("live").deploy_path == "/home/pramanbhutkhabar.com/public_html", f"refused and nothing changed: {why}")
    r = c.post(_sp, data=dict(_form, live_path="", live_db=""), follow_redirects=True); db.session.refresh(_ap)
    ok(_ap.env("live").deploy_path is None and _ap.env("live").db_name is None, "a folder / database can be cleared")
    r = c.post(f"/settings/servers/{s1.id}/delete", follow_redirects=True)
    ok(b"still used by 2" in r.data and db.session.get(Server, s1.id) is not None, "a server in use can't be removed")

    # .env writer: runs for real in bash on a temp folder (no server) — keeps other lines, replaces / adds keys, no injection
    envdir = os.path.join(TMP, "envtest")
    os.makedirs(envdir)
    open(os.path.join(envdir, ".env"), "w").write("APP_NAME=CRM\nSMS_ENABLED=true\nDB_PASSWORD=a=b\n")
    script_txt = deploy_mod.env_script(envdir, [("SMS_ENABLED", "false"), ("NEW_KEY", "x'; touch pwned; '")])
    subprocess.run(["bash", "-se"], input=script_txt, text=True, capture_output=True, cwd=envdir, check=True)
    ok(open(os.path.join(envdir, ".env")).read() == "APP_NAME=CRM\nSMS_ENABLED=false\nDB_PASSWORD=a=b\nNEW_KEY=x'; touch pwned; '\n"
       and not os.path.exists(os.path.join(envdir, "pwned")), ".env lines are replaced / added safely")

    # a second ready change that conflicts with ch7 → beta is built without it
    run_git("fetch", "-q", bare, f"{ch7.branch}:ch7")
    run_git("checkout", "-q", "-b", "change/99-clash", "main")
    open(os.path.join(seed_dir, "README.md"), "w").write("Totally different\n")
    run_git("commit", "-qam", "clash")
    run_git("push", "-q", bare, "change/99-clash")
    run_git("checkout", "-q", "main")
    ch7.status = "passed"
    clash = Change(project_id=newp.id, title="Clash", status="passed", branch="change/99-clash")
    db.session.add(clash)
    db.session.commit()
    remote_calls.clear()
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "done" and j.by_user_id == owner.id, "beta deploy runs to the end")
    beta_readme = subprocess.run(["git", "--git-dir", bare, "show", "beta:README.md"], capture_output=True, text=True).stdout
    ok(beta_readme == "Hello CRM v3\n", "beta branch = main + the passed change")
    ok(f"#{clash.id}" in j.note and "conflict" in j.note, "a conflicting change is skipped and named")
    ok(subprocess.run(["git", "--git-dir", bare, "show", "main:README.md"], capture_output=True, text=True).stdout == "Hello CRM\n",
       "main is still untouched")
    ok(len(remote_calls) == 2 and "SMS_ENABLED" in remote_calls[0][1] and "PAYMENT_KEY" in remote_calls[0][1],
       "beta safety lines are written before the deploy")
    ok("cd /home/beta/crm" in remote_calls[1][1] and "origin/beta" in remote_calls[1][1] and "/home/live" not in remote_calls[1][1],
       "the deploy runs in the beta folder on branch beta — never live")
    d = Deployment.query.order_by(Deployment.id.desc()).first()
    ok(d.environment.kind == "beta" and d.change_ids == [ch7.id] and d.result == "ok" and newp.env("beta").current_commit == d.commit,
       "the beta deployment is recorded")
    ok(ActivityLog.query.filter_by(action="Beta deploy", project_id=newp.id).count() == 1, "beta deploy is in the activity log")
    ok(c.get(f"/jobs/{j.id}/status").json["state"] == "done", "job status endpoint")
    r = c.get(f"/projects/{newp.id}")
    ok(b"Recent runs" in r.data and b"Beta updated" in r.data, "Deploys tab lists the run")

    run_answers[:] = [(0, "env ok"), (1, "composer: command not found")]
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "deploy script failed" in j.note and "composer: command not found" in j.output,
       "a failing deploy step stops the deploy and keeps the server output")
    health_answer[0] = (False, 502)
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "502" in j.note and Deployment.query.order_by(Deployment.id.desc()).first().result == "failed",
       "beta site not answering after a deploy → failed")
    health_answer[0] = (True, 200)

    # a developer pushed to beta by hand → the next beta deploy keeps that work (updated on top, normal push, no force)
    run_git("fetch", "-q", bare, "beta:devbeta")
    run_git("checkout", "-q", "devbeta")
    open(os.path.join(seed_dir, "dev.txt"), "w").write("developer work\n")
    run_git("add", "dev.txt")
    run_git("commit", "-qm", "dev: hotfix pushed straight to beta")
    dev_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=seed_dir, capture_output=True, text=True).stdout.strip()
    run_git("push", "-q", bare, "devbeta:beta")
    run_git("checkout", "-q", "main")
    run_git("branch", "-q", "-D", "devbeta")
    bare_show = lambda ref: subprocess.run(["git", "--git-dir", bare, "show", ref], capture_output=True, text=True).stdout
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "done" and "developer pushed 1 commit" in j.output, "beta deploy notices a developer's commit on beta")
    ok(bare_show("beta:dev.txt") == "developer work\n" and bare_show("beta:README.md") == "Hello CRM v3\n"
       and subprocess.run(["git", "--git-dir", bare, "merge-base", "--is-ancestor", dev_sha, "beta"]).returncode == 0,
       "the developer's work is still on beta, together with main and the ready change")
    ok(bare_show("main:dev.txt") == "", "the developer's beta work never reaches main by itself")
    # developer work that conflicts with main → nothing is pushed, plain message
    main_before_dev = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    run_git("fetch", "-q", bare, "main:devmain")
    run_git("checkout", "-q", "devmain")
    open(os.path.join(seed_dir, "README.md"), "w").write("main moved on\n")
    run_git("commit", "-qam", "main moved on")
    run_git("push", "-q", bare, "devmain:main")
    run_git("fetch", "-q", bare, "beta:devbeta2")
    run_git("checkout", "-q", "devbeta2")
    open(os.path.join(seed_dir, "README.md"), "w").write("developer's own README\n")
    run_git("commit", "-qam", "dev: README on beta")
    run_git("push", "-q", bare, "devbeta2:beta")
    beta_before = subprocess.run(["git", "--git-dir", bare, "rev-parse", "beta"], capture_output=True, text=True).stdout
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "conflicts with main" in j.note and
       subprocess.run(["git", "--git-dir", bare, "rev-parse", "beta"], capture_output=True, text=True).stdout == beta_before,
       "developer work on beta that conflicts with main stops the deploy and changes nothing")
    # put the shared test repo back as it was (main, and a beta that holds no hand-made work)
    run_git("checkout", "-q", "-f", "main")
    run_git("branch", "-q", "-D", "devmain", "devbeta2")
    subprocess.run(["git", "--git-dir", bare, "update-ref", "refs/heads/main", main_before_dev], check=True)
    subprocess.run(["git", "--git-dir", bare, "update-ref", "-d", "refs/heads/beta"], check=True)

    # Live → Beta sync
    remote_calls.clear()
    c.post(f"/projects/{newp.id}/jobs/sync")
    j = Job.query.order_by(Job.id.desc()).first()
    db.session.refresh(newp)
    ok(j.state == "done" and newp.env("beta").last_sync_at is not None, "Live → Beta sync runs")
    src_cmd, dst_cmd = pipe_calls[-1][1], pipe_calls[-1][3]
    ok(src_cmd.startswith("mysqldump") and src_cmd.endswith("crm_live") and dst_cmd == "mysql crm_beta",
       "live is only dumped (read); the copy loads into the beta database")
    ok(len(remote_calls) == 1 and "SMS_ENABLED" in remote_calls[0][1], "beta safety lines are applied again after the copy")
    pipe_answer[0] = "Reading the live database failed: Access denied"
    c.post(f"/projects/{newp.id}/jobs/sync")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "Access denied" in j.note, "a failed copy is explained")
    pipe_answer[0] = ""

    # one job at a time per project
    busy_job = Job(project_id=newp.id, kind="sync", state="running", by_user_id=owner.id)
    db.session.add(busy_job)
    db.session.commit()
    n_jobs = Job.query.count()
    r = c.post(f"/projects/{newp.id}/jobs/beta_deploy", follow_redirects=True)
    ok(b"Another job is running" in r.data and Job.query.count() == n_jobs, "only one job per project at a time")
    ok(b"data-job-poll" in r.data, "the project page follows a running job")
    busy_job.state = "done"
    db.session.commit()

    # a change whose tests pass goes on beta by itself; the change card says whether it is on beta
    agent_mod._client = lambda: fake_client
    script[:] = [resp("tool_use", tool(20, "str_replace_based_edit_tool", command="create", path="about.html", file_text="<h1>About</h1>\n")),
                 resp("end_turn", NS(type="text", text="Added an **About** page."))]
    n_jobs = Job.query.count()
    c.post(f"/projects/{newp.id}/chat", data={"message": "Add an about page"})
    auto = Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first()
    j = Job.query.order_by(Job.id.desc()).first()
    ok(auto.status == "passed" and Job.query.count() == n_jobs + 1 and j.kind == "beta_deploy" and j.state == "done"
       and auto.id in Deployment.query.order_by(Deployment.id.desc()).first().change_ids, "a passed change goes on beta automatically")
    r = c.get(f"/projects/{newp.id}?change={auto.id}")
    auto.status = "live"                             # keep it out of the later Go Live checks
    db.session.commit()

    # ---------- Claude Code engine: one session per project (owner, 2026-10-16) — fake CLI, nothing real starts ----------
    import json as _json
    import app.claude_code as cc_mod
    cc_calls, cc_mode = [], ["ok"]

    class FakeCC:
        def __init__(self, args, cwd, env):
            cc_calls.append((args, str(cwd), env))
            sid = args[args.index("--session-id") + 1] if "--session-id" in args else args[args.index("--resume") + 1]
            if cc_mode[0] == "lost" and "--resume" in args:
                self.stdout, self.stderr = iter([]), io.StringIO("Error: No conversation found with session ID: " + sid)
            else:
                open(os.path.join(cwd, "contact.html"), "a").write("<h1>Contact</h1>\n")
                lines = [{"type": "system", "subtype": "init", "session_id": sid},
                         {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": "contact.html"}}]}},
                         {"type": "result", "subtype": "success", "is_error": False, "result": "Contact page **added**.", "session_id": sid,
                          "total_cost_usd": 0.12, "num_turns": 3, "usage": {"input_tokens": 100, "output_tokens": 50}}]
                self.stdout, self.stderr = iter([_json.dumps(l) + "\n" for l in lines]), io.StringIO("")
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

        def kill(self):
            pass

    cc_mod._spawn = lambda args, cwd, env: FakeCC(args, cwd, env)
    ok(dv.post(f"/projects/{newp.id}/engine", data={"engine": "claude_code"}).status_code == 403, "developers can't change the AI engine")
    # Claude accounts with a web login (owner, 2026-11-04): a fake `claude` — auth login / status / logout, initialize, mcp list
    from app import cc_logins as cl_mod
    from app.models import ClaudeAccount
    from app.clock import now as _now
    from datetime import timedelta
    cl_state = {"logged": set(), "codes": [], "keepalive": 0, "init": 0}
    MODELS_BY = {"a1": [{"value": "default", "displayName": "Default", "resolvedModel": "sonnet"},
                        {"value": "opus", "displayName": "Opus 5.5", "supportsEffort": True, "supportedEffortLevels": ["low", "high"]}],
                 "a2": [{"value": "default", "displayName": "Default", "resolvedModel": "opus"},
                        {"value": "fable", "displayName": "Fable 5.1"}]}

    def _slug(kw, args):
        d = (kw.get("env") or {}).get("CLAUDE_CONFIG_DIR") or next((a.split("=", 1)[1] for a in args if str(a).startswith("CLAUDE_CONFIG_DIR=")), "")
        return os.path.basename(d) if d else ""

    class _R:
        def __init__(self, out="", rc=0, err=""):
            self.stdout, self.returncode, self.stderr = out, rc, err

    def fake_cl_run(args, **kw):
        slug = _slug(kw, args)
        if args[0] == "/bin/sh":                                  # _as_runner scripts
            if "expiresAt" in args[2] and "accessToken" in args[2]:
                return _R(f"{int((time.time() + 3 * 3600) * 1000)}\nsk-ant-oat01-access-{slug}\n")
            if "expiresAt" in args[2]:
                return _R(str(int((time.time() + 5 * 3600) * 1000)))
            if "mkdir" in args[2]:
                os.makedirs(args[-1], exist_ok=True)
            return _R()
        if "status" in args and "auth" in args:
            return _R(_json.dumps({"loggedIn": slug in cl_state["logged"], "subscriptionType": "max", "email": f"owner.{slug}@example.com"}))
        if "logout" in args:
            cl_state["logged"].discard(slug)
            return _R()
        if "--input-format" in args:
            cl_state["init"] += 1
            return _R(_json.dumps({"type": "control_response", "response": {"subtype": "success", "response": {"models": MODELS_BY.get(slug, [])}}}) + "\n")
        if "mcp" in args:
            return _R("claude.ai Mobbin: https://api.mobbin.com/mcp - ✔ Connected\n")
        if "Reply with the word OK." in args:
            cl_state["keepalive"] += 1
            return _R('{"is_error":false}')
        return _R("", 1)

    class FakeLoginProc:
        def __init__(self, args, **kw):
            self.slug, self.rc, self.args = _slug(kw, args), None, args
            self.stdout = iter(["Opening browser to sign in…\n",
                                "If the browser didn't open, visit: https://claude.com/cai/oauth/authorize?code=true&client_id=x&state=y\n"])
            outer = self

            class _In:
                def write(self, t):
                    cl_state["codes"].append(t)
                    if t.strip() == "goodcode#state123":
                        cl_state["logged"].add(outer.slug)

                def flush(self):
                    pass

                def close(self):
                    pass
            self.stdin = _In()

        def poll(self):
            return self.rc

        def wait(self, timeout=None):
            self.rc = 0
            return 0

        def kill(self):
            self.rc = -9

    cl_mod._run = fake_cl_run
    cl_mod._popen = lambda args, **kw: FakeLoginProc(args, **kw)
    ok("Add a Claude account" in c.get("/settings").data.decode() and dv.post("/settings/claude-accounts", data={"name": "X"}).status_code == 403,
       "Settings offers Claude accounts; developers can't add one")
    r = c.post("/settings/claude-accounts", data={"name": "Office Max"}, follow_redirects=True)
    acc1 = ClaudeAccount.query.filter_by(name="Office Max").first()
    page = r.data.decode()
    ok(acc1 and acc1.slug == f"a{acc1.id}" and acc1.is_default and "https://claude.com/cai/oauth/authorize" in page
       and "Code from the login page" in page, "adding an account starts a web login: the page shows the Claude login link and a code box")
    ok(os.path.isdir(cl_mod.config_dir(acc1)), "each account gets its own Claude Code folder")
    r = c.post(f"/settings/claude-accounts/{acc1.id}/code", data={"code": "bad code with spaces"}, follow_redirects=True)
    db.session.refresh(acc1)
    ok(acc1.status != "ok" and "doesn&#39;t look like the code" in r.data.decode(), "a code that doesn't look like one is refused")
    c.post(f"/settings/claude-accounts/{acc1.id}/login")
    r = c.post(f"/settings/claude-accounts/{acc1.id}/code", data={"code": "wrongcode#123"}, follow_redirects=True)
    db.session.refresh(acc1)
    ok(acc1.status == "logged_out" and "did not accept the code" in r.data.decode(), "a code Claude doesn't accept leaves the account logged out")
    c.post(f"/settings/claude-accounts/{acc1.id}/login")
    r = c.post(f"/settings/claude-accounts/{acc1.id}/code", data={"code": " goodcode#state123 "}, follow_redirects=True)
    db.session.refresh(acc1)
    ok(acc1.status == "ok" and acc1.plan == "max" and acc1.email_hint == "o***@example.com" and len(acc1.models) == 2
       and acc1.connectors == [{"name": "Mobbin", "status": "connected"}] and acc1.expires_at is not None
       and "is logged in" in r.data.decode() and "owner.a" not in r.data.decode(),
       "the right code logs the account in: plan, a masked e-mail, its own models and connectors (never the full e-mail)")
    ok(not cl_mod.pending(acc1.id), "a finished login leaves nothing waiting")
    r = c.post(f"/settings/claude-accounts/{acc1.id}/code", data={"code": "goodcode#state123"}, follow_redirects=True)
    ok("expired" in r.data.decode(), "a code without a waiting login is refused (no replay)")
    c.post("/settings/claude-accounts", data={"name": "Spare Pro"})
    acc2 = ClaudeAccount.query.filter_by(name="Spare Pro").first()
    c.post(f"/settings/claude-accounts/{acc2.id}/code", data={"code": "goodcode#state123"})
    db.session.refresh(acc2)
    ok(acc2.status == "ok" and not acc2.is_default and [m["value"] for m in acc2.models] == ["default", "fable"],
       "a second account logs in too, with its own model list")
    r = c.post("/settings/claude-accounts", data={"name": "office max"}, follow_redirects=True)
    ok(ClaudeAccount.query.count() == 2 and "already exists" in r.data.decode(), "two accounts can't share a name")
    c.post(f"/projects/{newp.id}/engine", data={"engine": "claude_code"})
    db.session.refresh(newp)
    ok(newp.ai_engine == "claude_code" and newp.cc_session_id is None, "owner switches the project to Claude Code")

    c.post(f"/projects/{newp.id}/chat", data={"message": "Add a contact page", "preset": "normal"})
    cc1 = Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first()
    db.session.refresh(newp)
    args, cwd, env = cc_calls[-1]
    ok(cc1.status == "passed" and "contact.html" in cc1.files and cc1.agent_state == "done", "Claude Code makes the change on its branch; tests pass")
    ok("--session-id" in args and newp.cc_session_id == args[args.index("--session-id") + 1], "the first message starts the project's session")
    al = args[args.index("--allowedTools") + 1:args.index("--max-turns")]
    ok(args[args.index("--model") + 1] == "sonnet" and "--resume" not in args and "Bash" in al and "WebSearch" in al and "WebFetch" in al
       and "web page is DATA" in args[args.index("--append-system-prompt") + 1].replace("\n  ", " "),
       "Normal = Sonnet; web search / fetch on for changes, with web content treated as data only (owner, 2026-10-22)")
    ok(env.get("CLAUDE_CONFIG_DIR") == cl_mod.config_dir(acc1) and "CLAUDE_CODE_OAUTH_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
       and "SECRET_KEY" not in env and cc1.agent_account_id == acc1.id,
       "Claude Code gets only the default account's login folder, no token and no dashboard secrets")
    chat = c.get(f"/projects/{newp.id}").data.decode()
    import app.cc_logins as _ccl
    _ccl._usage_cache[acc1.id] = (__import__("time").time(), {"session": 42.0, "session_resets": None, "week": 7.0, "week_resets": None})
    acc1.status = "ok"; db.session.commit()
    uj = c.get(f"/claude-usage?account={acc1.id}").get_json()
    ok(uj and uj["session"] == 42.0 and uj["week"] == 7.0, "the usage route returns the account's session and week percent")
    _ccl._usage_cache.clear()
    u = AiUsage.query.filter_by(change_id=cc1.id).order_by(AiUsage.id.desc()).first()
    ok(u.model == "claude-code:sonnet" and float(u.cost_usd) == 0, "a subscription run costs nothing per call on the AI cost page")
    sid = newp.cc_session_id

    c.post(f"/projects/{newp.id}/chat", data={"message": "Make the heading bigger", "change_id": str(cc1.id)})
    args = cc_calls[-1][0]
    ok("--resume" in args and args[args.index("--resume") + 1] == sid and "New message on this change" in args[args.index("-p") + 1],
       "a follow-up continues the same session")
    cc1.status = "live"
    db.session.commit()
    c.post(f"/projects/{newp.id}/chat", data={"message": "Another change"})
    args = cc_calls[-1][0]
    ok("--resume" in args and args[args.index("--resume") + 1] == sid, "a new change on the same project uses the same session")
    c.post(f"/projects/{newp.id}/chat", data={"message": "Use the spare account", "account": str(acc2.id), "model": "default",
                                              "change_id": str(Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first().id)})
    args, cwd, env = cc_calls[-1]
    chx = Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first()
    ok(env.get("CLAUDE_CONFIG_DIR") == cl_mod.config_dir(acc2) and chx.agent_account_id == acc2.id
       and args[args.index("--model") + 1] == "opus" and "--resume" in args and args[args.index("--resume") + 1] == sid,
       "a message can pick another account: its login and its own Default model, same project session")
    c.post(f"/projects/{newp.id}/chat", data={"message": "Unknown account", "account": "999", "change_id": str(chx.id)})
    args, cwd, env = cc_calls[-1]
    db.session.refresh(chx)
    ok(env.get("CLAUDE_CONFIG_DIR") == cl_mod.config_dir(acc1) and chx.agent_account_id == acc1.id,
       "an unknown account falls back to the default one")
    # staying logged in: the 5-minute tick checks hourly, renews a run-out login, alerts once when an account is logged out
    acc1.checked_at = acc2.checked_at = None
    acc1.expires_at = _now() + timedelta(minutes=5)
    db.session.commit()
    real_expiry = cl_mod._expiry
    cl_mod._expiry = lambda a: _now() + timedelta(minutes=5)
    cl_mod.tick()
    cl_mod._expiry = real_expiry
    ok(cl_state["keepalive"] == 2, "a login about to run out gets one tiny call so Claude Code renews it")
    n_alerts = Alert.query.filter_by(kind="claude_login").count()
    cl_state["logged"].discard(acc2.slug)
    acc1.checked_at, acc2.checked_at = _now(), None
    db.session.commit()
    cl_mod.tick()
    acc2.checked_at = None
    db.session.commit()
    cl_mod.tick()
    db.session.refresh(acc2)
    ok(acc2.status == "logged_out" and Alert.query.filter_by(kind="claude_login").count() == n_alerts + 1,
       "a logged-out account raises ONE alert, not one per check")
    r = c.post(f"/projects/{newp.id}/chat", data={"message": "On the logged-out one", "account": str(acc2.id), "change_id": str(chx.id)},
               follow_redirects=True)
    db.session.refresh(chx)
    ok(chx.agent_state == "failed" and "Spare Pro" in (chx.agent_note or ""), "a run on a logged-out account stops with a clear message")
    c.post(f"/settings/claude-accounts/{acc2.id}/default")
    db.session.refresh(acc1)
    db.session.refresh(acc2)
    ok(acc2.is_default and not acc1.is_default, "another account can be made the default")
    c.post(f"/settings/claude-accounts/{acc2.id}/rename", data={"name": "Spare"})
    r = c.post(f"/settings/claude-accounts/{acc2.id}/remove", data={}, follow_redirects=True)
    ok(db.session.get(ClaudeAccount, acc2.id) is not None and "nothing was removed" in r.data.decode(), "removing needs the tick box")
    acc2_dir = cl_mod.config_dir(acc2)
    c.post(f"/settings/claude-accounts/{acc2.id}/remove", data={"confirm": "1"})
    db.session.expire_all()
    acc1 = db.session.get(ClaudeAccount, acc1.id)
    ok(db.session.get(ClaudeAccount, acc2.id) is None and acc1.is_default and ActivityLog.query.filter(
        ActivityLog.details.like("%Claude account removed%Spare%")).count() == 1,
       "removing the default account logs it out, forgets it and makes another one the default")
    ok(cl_mod.default_account().id == acc1.id and acc2_dir.endswith("/claude-accounts/a" + str(acc2.id)), "the remaining account is used")

    cc_mode[0] = "lost"
    c.post(f"/projects/{newp.id}/chat", data={"message": "One more", "change_id": str(Change.query.filter_by(project_id=newp.id).order_by(Change.id.desc()).first().id)})
    db.session.refresh(newp)
    ok(newp.cc_session_id != sid and "--session-id" in cc_calls[-1][0], "a lost session is replaced by a fresh one automatically")
    cc_mode[0] = "ok"
    for ch in Change.query.filter_by(project_id=newp.id).filter(Change.status != "live").all():
        ch.status = "live"
    c.post(f"/projects/{newp.id}/engine", data={"engine": "api"})
    db.session.refresh(newp)
    ok(newp.ai_engine == "api", "owner can switch back to the Claude API")
    pg = c.get(f"/projects/{newp.id}").data
    from app import github as _gh
    _real = _gh.list_doc_files
    _gh.list_doc_files = lambda repo, branch: ["CLAUDE.md", "docs/PRD.md"]
    ok(c.get(f"/projects/{newp.id}/memory-files").get_json()["files"] == ["CLAUDE.md", "docs/PRD.md"], "memory picker lists the repo's md files")
    _gh.list_doc_files = _real
    ok(b'id="project-memory"' in pg and b'id="project-notes"' not in pg and b'value="files"' in pg, "Project memory panel replaces Project notes")
    r = c.post(f"/projects/{newp.id}/memory", data={"mode": "files"}, follow_redirects=True)
    db.session.refresh(newp)
    ok(newp.memory_mode == "auto" and b"Tick at least one file" in r.data, "picking 'files' with none ticked is refused")
    c.post(f"/projects/{newp.id}/memory", data={"mode": "files", "files": ["docs/PRD.md", "../bad.md", "CLAUDE.md"]})
    db.session.refresh(newp)
    ok(newp.memory_mode == "files" and newp.memory_files == ["docs/PRD.md", "CLAUDE.md"], "owner picks memory files (unsafe paths dropped)")
    ok(dv.post(f"/projects/{newp.id}/memory", data={"mode": "auto"}).status_code == 403, "developers can't change project memory")
    c.post(f"/projects/{newp.id}/memory", data={"mode": "auto"})
    db.session.refresh(newp)
    ok(newp.memory_mode == "auto" and newp.memory_files == [], "back to 'Claude manages it'")

    # ---------- client approval link (Step 9) ----------
    from app.models import Approval
    from app.crypto import sha256 as _sha
    ch7.status, ch7.agent_state = "passed", "idle"
    db.session.commit()
    anon = app.test_client()
    r = c.post(f"/changes/{ch7.id}/send", data={"checklist": "  \n "}, follow_redirects=True)
    ok(b"at least one thing" in r.data and ch7.status == "passed", "a link needs at least one thing to check")
    ok(dv.post(f"/changes/{ch7.id}/send", data={"checklist": "x"}).status_code == 404, "a developer without the project can't send it")
    n_sent0 = len(sent_msgs)
    r = c.post(f"/changes/{ch7.id}/send", data={"checklist": "Open the test site\nCheck the home page says v3"}, follow_redirects=True)
    db.session.refresh(ch7)
    a1 = ch7.approval
    ok(ch7.status == "client" and a1.checklist == ["Open the test site", "Check the home page says v3"], "Send to client makes a link")
    tok1 = decrypt_secret(a1.token_enc)                      # the chat card that showed the link is gone: the stored secret is the same link
    link1 = f"http://localhost/a/{tok1}"
    ok(a1.token == _sha(tok1) and tok1 not in a1.token and a1.token_enc and tok1 not in a1.token_enc, "only the hash is used to find the link; the secret is stored encrypted")
    ok(ActivityLog.query.filter_by(action="Sent to client", project_id=newp.id).count() == 1, "sending is logged")

    r = anon.get(f"/a/{tok1}")
    ok(r.status_code == 200 and b"Check the home page says v3" in r.data and b"Show v2 on the home page" in r.data and b"Open the test site" in r.data,
       "client page opens without login: request, checklist, beta link")
    ok(r.headers.get("Referrer-Policy") == "no-referrer" and "no-store" in r.headers.get("Cache-Control", ""), "the link never leaks via referrer or cache")
    ok(b"Owner" not in r.data and b"/projects/" not in r.data, "the client page shows nothing of the dashboard")
    ok(b"not valid" in anon.get("/a/not-a-real-token").data, "a wrong link is refused")

    # a new link closes the old one
    c.post(f"/changes/{ch7.id}/send", data={"checklist": "Open the test site"})
    db.session.refresh(ch7)
    a2 = ch7.approval
    tok2 = decrypt_secret(a2.token_enc)
    ok(a2.id != a1.id and b"link is closed" in anon.get(f"/a/{tok1}").data and b"Please check" in anon.get(f"/a/{tok2}").data,
       "a new link closes the old one")

    # changes needed: comment required, screenshot kept, alert, status
    r = anon.post(f"/a/{tok2}", data={"decision": "changes", "comment": " "})
    ok(b"Please write what should change" in r.data and ch7.status == "client", "changes need a note")
    r = anon.post(f"/a/{tok2}", data={"decision": "changes", "comment": "Make the v3 text bigger", "shot": (io.BytesIO(png), "mine.png")},
                  content_type="multipart/form-data")
    db.session.refresh(ch7)
    ok(b"sent to the team" in r.data and ch7.status == "changes" and ch7.approval.decision == "changes", "client asks for changes")
    cm = ChangeMessage.query.filter_by(change_id=ch7.id, sender="client").order_by(ChangeMessage.id.desc()).first()
    ok(cm.body == "Make the v3 text bigger" and ChangeAttachment.query.filter_by(message_id=cm.id).count() == 1,
       "the client's note + screenshot land in the chat")
    ok(Alert.query.filter(Alert.message.contains("asked for changes")).count() == 1 and len(sent_msgs) > n_sent0, "the team gets an alert (bell + Telegram)")
    ok(ActivityLog.query.filter_by(action="Client asked changes", project_id=newp.id).count() == 1, "the answer is logged")
    ok(b"Already answered" in anon.get(f"/a/{tok2}").data, "the link closes after one answer")
    r = anon.post(f"/a/{tok2}", data={"decision": "approved"})
    db.session.refresh(ch7)
    ok(ch7.status == "changes", "a second answer on a closed link is ignored")

    # approve on a fresh link
    ch7.status = "passed"
    db.session.commit()
    c.post(f"/changes/{ch7.id}/send", data={"checklist": "Open the test site"})
    tok3 = (db.session.refresh(ch7), decrypt_secret(ch7.approval.token_enc))[1]
    anon.post(f"/a/{tok3}", data={"decision": "approved"})
    db.session.refresh(ch7)
    ok(ch7.status == "approved" and ch7.approval.decided_ip is not None and Alert.query.filter(Alert.message.contains(f"{newp.name}: client approved")).count() == 1,
       "client approves → change approved + alert")
    ok(c.post(f"/changes/{ch7.id}/send", data={"checklist": "x"}, follow_redirects=True).data.count(b"Only a change whose tests passed") == 1,
       "an approved change can't be sent again")

    # expiry + a follow-up to Claude closes the link
    ch7.status = "passed"
    db.session.commit()
    c.post(f"/changes/{ch7.id}/send", data={"checklist": "Open the test site"})
    tok4 = (db.session.refresh(ch7), decrypt_secret(ch7.approval.token_enc))[1]
    a4 = ch7.approval
    a4.expires_at = a4.sent_at
    db.session.commit()
    ok(b"link is closed" in anon.get(f"/a/{tok4}").data, "an expired link is closed for the client")

    # ---------- AI cost & balance (Step 13) ----------
    from decimal import Decimal as _D
    from app import ai_budget
    from app.models import AiCredit
    ok(dv.get("/ai-cost").status_code == 403, "developers can't open the AI cost page")
    r = c.get("/ai-cost")
    ok(r.status_code == 200 and b"AI spend summary" in r.data and b"Most expensive changes" in r.data, "owner opens the AI cost page")
    ok(b"Show v2 on the home page" in r.data or ch7.title.encode() in r.data, "the costly changes are listed")
    r = c.post("/ai-cost/credit", data={"kind": "balance", "amount": "abc"}, follow_redirects=True)
    ok(b"Enter the amount" in r.data and AiCredit.query.count() == 0, "a wrong amount is refused")
    c.post("/ai-cost/credit", data={"kind": "balance", "amount": "10", "note": "from Console"})
    ok(ai_budget.balance()[0] == _D("10.00"), "recorded Console balance = the estimate")
    db.session.add(AiUsage(project_id=newp.id, change_id=ch7.id, model="claude-sonnet-5-5", cost_usd=_D("2.5")))
    db.session.commit()
    ok(ai_budget.balance()[0] == _D("7.50"), "Claude's cost since then is taken off")
    c.post("/ai-cost/credit", data={"kind": "topup", "amount": "$5"})
    ok(ai_budget.balance()[0] == _D("12.50"), "a top-up is added")
    ok(ActivityLog.query.filter_by(action="AI credit").count() == 2, "balance / top-up entries are logged")

    n_alerts = Alert.query.filter_by(kind="ai_cost").count()
    c.post("/ai-cost/alert", data={"low": "20"})
    ok(Alert.query.filter_by(kind="ai_cost").count() == n_alerts + 1 and "balance is low" in Alert.query.order_by(Alert.id.desc()).first().message,
       "balance below the alert amount → alert")
    ai_budget.check()
    ok(Alert.query.filter_by(kind="ai_cost").count() == n_alerts + 1, "the low-balance alert goes only once")
    ok(b"Anthropic balance is low" in c.get("/ai-cost").data, "the page warns too")
    c.post("/ai-cost/credit", data={"kind": "topup", "amount": "50"})
    ok(get_setting("ai_alert_state").get("low") is False, "after a top-up the alert is armed again")
    c.post("/ai-cost/alert", data={"low": "5"})

    # per-project monthly limit: 80% alert, 100% → developers blocked, owner not
    lp = db.session.get(Project, 2)
    spent0 = ai_budget.limit_state(lp)[0]
    r = c.post(f"/ai-cost/limit/{lp.id}", data={"limit": "0.1"}, follow_redirects=True)
    ok(b"between $0.50" in r.data, "a too-small limit is refused")
    c.post(f"/ai-cost/limit/{lp.id}", data={"limit": str(spent0 + _D("10"))})
    db.session.refresh(lp)
    ok(lp.ai_monthly_limit_usd == spent0 + _D("10"), "owner sets a monthly limit")
    db.session.add(AiUsage(project_id=lp.id, model="claude-sonnet-5-5", cost_usd=_D("8.5")))
    db.session.commit()
    ai_budget.check()
    ok(Alert.query.filter(Alert.kind == "ai_cost", Alert.message.contains("85%")).count() == 1, "80% of the limit → alert")
    ai_budget.check()
    ok(Alert.query.filter(Alert.kind == "ai_cost", Alert.message.contains(lp.name)).count() == 1, "the 80% alert goes once")
    db.session.add(AiUsage(project_id=lp.id, model="claude-sonnet-5-5", cost_usd=_D("2")))
    db.session.commit()
    ai_budget.check()
    ok(Alert.query.filter(Alert.kind == "ai_cost", Alert.message.contains("needs the owner")).count() == 1, "100% → alert")
    n_changes = Change.query.filter_by(project_id=lp.id).count()
    r = dv.post(f"/projects/{lp.id}/chat", data={"message": "Small tweak please"}, follow_redirects=True)
    ok(b"used its AI limit" in r.data and Change.query.filter_by(project_id=lp.id).count() == n_changes, "at 100% a developer can't start Claude")
    ok(ai_budget.blocked_reason(lp, owner) == "", "the owner is never blocked by a limit")
    c.post(f"/ai-cost/limit/{lp.id}", data={"limit": ""})
    db.session.refresh(lp)
    ok(lp.ai_monthly_limit_usd is None and ai_budget.blocked_reason(lp, User.query.filter_by(email="dev@demo.test").one()) == "", "empty = no limit")

    ok(b"Anthropic balance" in c.get("/projects").data and b"Anthropic balance" not in dv.get("/projects").data,
       "the Projects overview shows the AI balance / cost strip to the owner only")
    # Anthropic refusing for low credit
    ok(ai_budget.is_credit_error(Exception("Your credit balance is too low to access the Anthropic API.")), "low-credit error is recognised")
    ok(ai_budget.credit_refused() is True and ai_budget.credit_refused() is False, "low-credit alert goes once a day")

    # ---------- Go Live / Rollback (Step 10) — fake SSH, local bare repo as GitHub ----------
    from app import golive as gl_mod
    from app.clock import now as _now
    from app.models import Backup, Deployment, Job
    main_sha = lambda: subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    main_readme = lambda: subprocess.run(["git", "--git-dir", bare, "show", "main:README.md"], capture_output=True, text=True).stdout
    live_calls, drift_files = [], [""]

    def live_run(server, script, timeout=900):
        live_calls.append(script)
        if "git status --porcelain" in script:
            return 0, f"HEAD={main_sha()}\n{drift_files[0]}"
        if "gzip >" in script:
            return 0, "SIZE=2048\nPATH=/root/ai-dashboard-snapshots/new-crm-1.sql.gz"
        return 0, "ok"

    remote_mod.run = live_run
    health_answer[0] = (True, 200)

    from app.auth import new_totp_secret
    if not owner.totp_enabled:                      # an earlier check turned it off — Go Live needs it
        new_totp_secret(owner)
        owner.totp_enabled = True
        db.session.commit()

    def fresh_code():
        owner.totp_last_step = 0
        db.session.commit()
        return code_for(owner)

    # The old deterministic Go Live / Rollback tests are skipped by default (2026-12-15): on the live server Go Live is now done by Claude
    # (golive._claude_go_live, no strict drift check) and the old flow is switched off on every project. Set FLOWS_OLD_GOLIVE=1 to run them.
    if os.environ.get("FLOWS_OLD_GOLIVE"):
        clash.status = "beta"
        ch7.status = "approved"
        db.session.commit()
        ok(dv.post(f"/projects/{newp.id}/go-live", data={"code": "123456"}).status_code == 403, "developers can't Go Live")
        ok(b'data-open="dlg-golive"' in c.get(f"/projects/{newp.id}").data, "the owner gets the Go Live dialog")
        n_jobs = Job.query.count()
        r = c.post(f"/projects/{newp.id}/go-live", data={"code": "000000"}, follow_redirects=True)
        ok(b"code is wrong" in r.data and Job.query.count() == n_jobs, "a wrong authenticator code stops Go Live")

        # wrong repo on the live server → Go Live refuses before anything changes
        wrong_origin = ["https://github.com/someone-else/new-crm.git"]
        orig_live_run = live_run

        def origin_run(server, script, timeout=900):
            if "git status --porcelain" in script:
                return 0, f"HEAD={main_sha()}\nORIGIN={wrong_origin[0]}\n"
            return orig_live_run(server, script, timeout)

        remote_mod.run = origin_run
        gh.resolve_repo = lambda name: (111, "someone-else/new-crm")          # really another repo
        before = main_sha()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code()})
        j = Job.query.order_by(Job.id.desc()).first()
        ok(j.state == "failed" and "someone-else/new-crm" in j.note and main_sha() == before,
           "a live folder pulling from another repo blocks Go Live before anything changes")
        db.session.refresh(newp)
        ok(b"pulls its code from someone-else/new-crm" in c.get(f"/projects/{newp.id}").data, "the project page warns about the wrong repo")
        # an OLD NAME of the same repo (after a transfer GitHub redirects it) is not a problem
        newp.github_repo_id = 222
        db.session.commit()
        gh.resolve_repo = lambda name: (222, newp.github_repo)
        wrong_origin[0] = "https://github.com/old-owner/new-crm.git"
        c.post(f"/projects/{newp.id}/go-live", data={"code": "000000"})        # wrong code: stops before the job, but…
        from app import gitcheck as _gc
        _gc._remember_alias("old-owner/new-crm")
        newp.env("live").git_origin = "old-owner/new-crm"
        db.session.commit()
        ok(_gc.problem(newp, newp.env("live")) == "", "an old name of the same repo (transfer redirect) is not flagged")
        newp.env("live").git_origin = None
        db.session.commit()
        remote_mod.run = live_run

        # drift: someone edited a file directly on the live server
        drift_files[0] = " M app/Http/Controllers/HomeController.php"
        before = main_sha()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code()})
        j = Job.query.order_by(Job.id.desc()).first()
        ok(j.kind == "go_live" and j.state == "failed" and "directly on the live server" in j.note and main_sha() == before,
           "direct edits on the live server stop Go Live before anything changes")
        drift_files[0] = ""

        # the real thing
        live_calls.clear()
        n_alerts = Alert.query.filter_by(kind="golive").count()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code()})
        j = Job.query.order_by(Job.id.desc()).first()
        db.session.refresh(ch7)
        d = Deployment.query.order_by(Deployment.id.desc()).first()
        ok(j.state == "done" and ch7.status == "live" and ch7.live_at is not None, "Go Live runs to the end; the change is live")
        ok(main_readme() == "Hello CRM v3\n" and d.previous_commit == before, "main now has the change; the earlier commit is kept for Rollback")
        ok(d.environment.kind == "live" and d.change_ids == [ch7.id] and d.snapshot is not None and d.snapshot.kind == "snapshot"
           and d.snapshot.storage_url.endswith("new-crm-1.sql.gz") and d.snapshot.size_bytes == 2048, "a database snapshot is taken first and linked")
        ok(any("mysqldump" in s and "crm_live" in s and "gzip" in s for s in live_calls), "the snapshot dumps the live database")
        ok(any("cd /home/live/crm" in s and "origin/main" in s for s in live_calls) and not any("/home/beta" in s for s in live_calls),
           "the deploy runs in the live folder on main")
        ok(newp.env("live").watch_until is not None and newp.env("live").watch_until > _now(), "15-minute close watch starts")
        ok(Alert.query.filter_by(kind="golive").count() == n_alerts + 1 and ActivityLog.query.filter_by(action="Go Live", project_id=newp.id).count() == 1,
           "Go Live raises an alert and is logged")

        # close watch: the first failed check already counts as down
        newp.monitor_enabled = False
        newp.incident = ""
        newp.env("live").fail_count = 0
        db.session.commit()
        mon.fetch = lambda url: (0, 0, "")
        mon.run_all()
        db.session.refresh(newp)
        ok(newp.incident.startswith("Live site down"), "during the close watch one failed check is enough (even when watching is off)")
        newp.incident = ""
        newp.env("live").fail_count, newp.env("live").down_since = 0, None
        db.session.commit()

        # override without client approval: reason needed; a conflict stops everything
        clash.status = "passed"
        db.session.commit()
        r = c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code(), "override": "1", "reason": " "}, follow_redirects=True)
        ok(b"Write why" in r.data, "sending unapproved changes needs a reason")
        before = main_sha()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code(), "override": "1", "reason": "Client said yes on the phone"})
        j = Job.query.order_by(Job.id.desc()).first()
        ok(j.state == "failed" and "conflicts" in j.note and main_sha() == before and clash.status == "passed",
           "a conflicting change stops Go Live; nothing is pushed")
        clash.status = "beta"
        db.session.commit()

        # rollback (code + database snapshot)
        cur, target = gl_mod.rollback_target(newp)
        ok(cur.id == d.id and target == d.previous_commit, "Rollback goes back to what live ran before")
        ok(dv.post(f"/projects/{newp.id}/rollback", data={"deployment": str(cur.id), "code": "1"}).status_code == 403, "developers can't Rollback")
        live_calls.clear()
        c.post(f"/projects/{newp.id}/rollback", data={"deployment": str(cur.id), "code": fresh_code(), "with_db": "1"})
        j = Job.query.order_by(Job.id.desc()).first()
        db.session.refresh(ch7)
        db.session.refresh(cur)
        ok(j.kind == "rollback" and j.state == "done" and main_readme() == "Hello CRM\n", "Rollback puts the earlier code back on main and live")
        ok(cur.rolled_back and ch7.status == "beta" and ch7.live_at is None, "the release is marked rolled back; its change goes back to beta")
        ok(any("gunzip -c /root/ai-dashboard-snapshots/new-crm-1.sql.gz | mysql crm_live" in s for s in live_calls), "the database snapshot is restored when asked")
        ok("rolled back from live" in ChangeMessage.query.filter_by(change_id=ch7.id).order_by(ChangeMessage.id.desc()).first().body,
           "Claude's chat says the change was rolled back")
        ok(ActivityLog.query.filter_by(action="Rollback", project_id=newp.id).count() == 1, "Rollback is logged")

        # a rolled-back change can go live again later (squash merges)
        ch7.status = "approved"
        db.session.commit()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code()})
        db.session.refresh(ch7)
        ok(ch7.status == "live" and main_readme() == "Hello CRM v3\n", "after a fix, the same change can go live again")

        # main moved on after that Go Live (a developer pushed) → Rollback undoes only the release and keeps the newer work
        cur2, target2 = gl_mod.rollback_target(newp)
        run_git("fetch", "-q", bare, "main:devmain")
        run_git("checkout", "-q", "devmain")
        open(os.path.join(seed_dir, "dev2.txt"), "w").write("later developer work\n")
        run_git("add", "dev2.txt")
        run_git("commit", "-qm", "dev: later work on main")
        run_git("push", "-q", bare, "devmain:main")
        run_git("checkout", "-q", "main")
        run_git("branch", "-q", "-D", "devmain")
        c.post(f"/projects/{newp.id}/rollback", data={"deployment": str(cur2.id), "code": fresh_code()})
        j = Job.query.order_by(Job.id.desc()).first()
        ok(j.kind == "rollback" and j.state == "done" and main_readme() == "Hello CRM\n"
           and subprocess.run(["git", "--git-dir", bare, "show", "main:dev2.txt"], capture_output=True, text=True).stdout == "later developer work\n",
           "Rollback undoes the release but keeps work a developer pushed to main afterwards")
        ch7.status = "approved"
        db.session.commit()
        c.post(f"/projects/{newp.id}/go-live", data={"code": fresh_code()})
        db.session.refresh(ch7)
        ok(ch7.status == "live" and main_readme() == "Hello CRM v3\n", "and it goes live again")

    # ---------- SQLite live database: snapshot + restore (release folders were dropped, owner 2026-11-05) ----------
    from app import golive as golive_mod
    remote_mod.push_dir = (lambda s, l, r, timeout=1800: "")
    health_answer[0] = (True, 200)
    deploy_mod.health_ok = lambda url, auth=None: health_answer[0]
    lv = newp.env("live")
    keep_live_db = lv.db_name
    lv.db_name, lv.restart_units, newp.db_engine = "sqlite:backend/crm.db", ["crm-api.service"], "sqlite"
    db.session.commit()
    snap_scripts = []
    remote_mod.run = lambda server, script, timeout=900: (snap_scripts.append(script), (0, "SIZE=10\nPATH=/root/ai-dashboard-snapshots/x.sqlite.gz"))[1]
    sj = Job(project_id=newp.id, kind="go_live", by_user_id=owner.id)
    db.session.add(sj)
    db.session.commit()
    sn = golive_mod.snapshot(newp, lv, sj)
    remote_mod.run = fake_run
    sj.state = "done"
    ok(sn and "s.backup(d)" in snap_scripts[0] and f"readlink -f {lv.deploy_path}/backend/crm.db" in snap_scripts[0] and ".sqlite.gz" in snap_scripts[0]
       and "mysqldump" not in snap_scripts[0], "a Go Live snapshot of a SQLite site is a consistent SQLite backup")
    rs = golive_mod.restore_script(newp, lv, "/root/ai-dashboard-snapshots/x.sqlite.gz")
    ok(rs.index("systemctl stop crm-api.service") < rs.index('mv -f "$T" "$D"') and "trap 'systemctl start crm-api.service" in rs
       and 'rm -f "$D-wal"' in rs, "restoring a SQLite snapshot swaps the file only while the service is stopped")
    lv.db_name, lv.restart_units, newp.db_engine = keep_live_db, [], "mysql"
    db.session.commit()
    from app.blueprints.projects import DB_RE
    ok(DB_RE.match("sqlite:backend/crm.db") and DB_RE.match("shop_live") and not DB_RE.match("sqlite:/etc/x") and not DB_RE.match("a b"),
       "a database is a name or sqlite:<file inside the folder>")
    ch7.status = "approved"
    db.session.commit()
    remote_mod.run = fake_run

    # ---------- live folder vs GitHub main: drift panel, Commit & push, Update live (real git, scripts run locally) ----------
    from app import livesync
    live_dir = os.path.join(TMP, "livecopy")
    subprocess.run(["git", "clone", "-q", "--branch", "main", bare, live_dir], check=True, capture_output=True, env=env)
    main_before_live = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()

    def local_run(server, script, timeout=900):
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
        return r.returncode, r.stdout + r.stderr

    def bare_main(path):
        return subprocess.run(["git", "--git-dir", bare, "show", f"main:{path}"], capture_output=True, text=True).stdout

    def last_job():
        db.session.expire_all()
        return Job.query.order_by(Job.id.desc()).first()

    readme_before_live = bare_main("README.md")      # main's README before this section (it differs when the old Go Live tests are skipped)
    lv = newp.env("live")
    keep = (lv.deploy_path, lv.db_name, newp.deploy_script, lv.watch_until)
    lv.deploy_path, lv.db_name = live_dir, ""
    newp.deploy_script = "git fetch --quiet origin {branch}\ngit checkout --quiet -B {branch} origin/{branch}"
    db.session.commit()
    remote_mod.run = local_run

    st = livesync.refresh(newp)
    ok(st["files"] == [] and st["new"] == [] and st["ahead"] == 0 and st["behind"] == 0 and st["fetch_ok"], "a live folder equal to main shows no difference")
    r = c.get(f"/projects/{newp.id}")
    ok(b"same code as main" in r.data and b'disabled title="Live already has everything main has"' in r.data,
       "live equal to main: the update button is disabled")

    open(os.path.join(live_dir, "README.md"), "w").write("edited on the server by FTP\n")
    open(os.path.join(live_dir, "upload.txt"), "w").write("new file from FTP\n")
    st = livesync.refresh(newp)
    ok(st["files"] == ["README.md"] and st["new"] == ["upload.txt"], "edited and new files in live are noticed")
    r = c.get(f"/projects/{newp.id}")
    ok(b"Live differs from main" in r.data and b"Commit &amp; push to GitHub" in r.data and b"upload.txt" in r.data, "the project page says live differs and offers Commit & push")
    ok(dv.post(f"/projects/{newp.id}/live-push", data={"code": "1"}).status_code in (403, 404), "developers can't Commit & push")
    c.post(f"/projects/{newp.id}/live-push", data={"code": "000000"})
    ok(bare_main("upload.txt") == "", "a wrong authenticator code pushes nothing")

    open(os.path.join(live_dir, "server.pem"), "w").write("-----BEGIN KEY-----\n")
    c.post(f"/projects/{newp.id}/live-push", data={"code": fresh_code()})
    j = last_job()
    ok(j.kind == "live_push" and j.state == "failed" and "secret" in j.note and bare_main("README.md") == readme_before_live,
       "a secret-looking file stops the commit; GitHub is untouched")
    os.remove(os.path.join(live_dir, "server.pem"))

    c.post(f"/projects/{newp.id}/live-push", data={"code": fresh_code()})
    j = last_job()
    ok(j.state == "done" and bare_main("README.md") == "edited on the server by FTP\n" and bare_main("upload.txt") == "new file from FTP\n",
       "Commit & push puts the live edits on GitHub main")
    ok("Live folder edits committed" in subprocess.run(["git", "--git-dir", bare, "log", "-1", "--format=%s", "main"], capture_output=True, text=True).stdout
       and ActivityLog.query.filter_by(action="Live folder committed", project_id=newp.id).count() == 1, "the commit is labelled and logged")
    db.session.refresh(lv)
    ok(lv.drift["files"] == [] and lv.drift["new"] == [] and lv.drift["ahead"] == 0 and lv.drift["behind"] == 0, "live equals main again afterwards")

    # a developer pushes to main; live gets an edit too → live commits go through a side branch and are merged here
    run_git("fetch", "-q", bare, "main:devmain")
    run_git("checkout", "-q", "devmain")
    open(os.path.join(seed_dir, "dev3.txt"), "w").write("developer v1\n")
    run_git("add", "dev3.txt")
    run_git("commit", "-qm", "dev: dev3")
    run_git("push", "-q", bare, "devmain:main")
    open(os.path.join(live_dir, "live2.txt"), "w").write("live only\n")
    st = livesync.refresh(newp)
    ok(st["new"] == ["live2.txt"] and st["behind"] == 1, "a new file in live and a newer main are both seen")
    c.post(f"/projects/{newp.id}/live-update", data={"code": fresh_code()})
    j = last_job()
    ok(j.state == "failed" and "Commit & push" in j.note, "Update live refuses while live has edits GitHub lacks (they would be lost)")
    c.post(f"/projects/{newp.id}/live-push", data={"code": fresh_code()})
    j = last_job()
    ok(j.state == "done" and bare_main("live2.txt") == "live only\n" and bare_main("dev3.txt") == "developer v1\n",
       "when main moved too, live's work is merged into main — nothing lost on either side")
    ok(subprocess.run(["git", "--git-dir", bare, "rev-parse", "--verify", "-q", "refs/heads/dashboard/live-edits"], capture_output=True).returncode != 0,
       "the side branch is removed after the merge")
    db.session.refresh(lv)
    ok(lv.drift["ahead"] == 0 and lv.drift["behind"] >= 1, "afterwards live only lacks the newer main")

    # Update live from main: deploys by git pull in the live folder, records a deployment
    deps = Deployment.query.filter_by(project_id=newp.id).count()
    c.post(f"/projects/{newp.id}/live-update", data={"code": fresh_code()})
    j = last_job()
    head_live = subprocess.run(["git", "rev-parse", "HEAD"], cwd=live_dir, capture_output=True, text=True).stdout.strip()
    head_main = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    ok(j.state == "done" and head_live == head_main and os.path.exists(os.path.join(live_dir, "dev3.txt")), "Update live from main brings live to main with git pull")
    d2 = Deployment.query.filter_by(project_id=newp.id).order_by(Deployment.id.desc()).first()
    ok(Deployment.query.filter_by(project_id=newp.id).count() == deps + 1 and d2.change_ids == [] and "Update from main" in d2.note, "the update is recorded as a deployment")
    deps += 1
    c.post(f"/projects/{newp.id}/live-update", data={"code": fresh_code()})
    j = last_job()
    ok(j.state == "done" and "nothing to do" in (j.note + j.output) and Deployment.query.filter_by(project_id=newp.id).count() == deps,
       "when live already equals main there is nothing to deploy")

    # conflict: developer changes dev3.txt on main while live edits it by hand → stops, nothing lost, main untouched
    run_git("checkout", "-q", "devmain")
    run_git("fetch", "-q", bare, "main")
    run_git("reset", "-q", "--hard", "FETCH_HEAD")
    open(os.path.join(seed_dir, "dev3.txt"), "w").write("developer v2\n")
    run_git("commit", "-qam", "dev: dev3 v2")
    run_git("push", "-q", bare, "devmain:main")
    open(os.path.join(live_dir, "dev3.txt"), "w").write("live v2\n")
    before = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout
    c.post(f"/projects/{newp.id}/live-push", data={"code": fresh_code()})
    j = last_job()
    ok(j.state == "failed" and "conflict" in j.note and subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout == before
       and subprocess.run(["git", "--git-dir", bare, "show", "dashboard/live-edits:dev3.txt"], capture_output=True, text=True).stdout == "live v2\n",
       "conflicting live edits stop the merge; main is untouched and the edits are kept on a side branch")

    # put the shared test repo and the project back as they were
    run_git("checkout", "-q", "-f", "main")
    run_git("branch", "-q", "-D", "devmain")
    subprocess.run(["git", "--git-dir", bare, "update-ref", "refs/heads/main", main_before_live], check=True)
    subprocess.run(["git", "--git-dir", bare, "update-ref", "-d", "refs/heads/dashboard/live-edits"], check=True)
    lv.deploy_path, lv.db_name, newp.deploy_script, lv.watch_until = keep
    lv.drift = lv.drift_at = None
    db.session.commit()
    remote_mod.run = fake_run

    # ---------- automatic beta (owner, 2026-10-17) — fake server + fake Claude Code ----------
    from app import betas as betas_mod
    real_dns_problem = betas_mod.dns_problem
    betas_mod.dns_problem = lambda host, server: ""          # the real one asks DNS — tested on its own further down
    setup_scripts, recipe_exit = [], [0]

    def setup_run(server, script, timeout=900):
        setup_scripts.append(script)
        if "grep -o 'lsphp" in script:
            return 0, "PHP=84"
        if "stat -c %U /home/$H" in script:
            return 0, "USER=betauser1"
        if "grep -oE '^[A-Za-z0-9_]+='" in script:
            return 0, "APP_KEY\nAPP_DEBUG\nAPP_URL\nDB_DATABASE\nRAZORPAY_KEY_SECRET\nMAIL_PASSWORD\nCACHE_STORE"
        if script.startswith("runuser -u"):
            return recipe_exit[0], "npm ERR! Missing script: build" if recipe_exit[0] else "done"
        if "openssl passwd -1 -stdin" in script:
            return 0, "CHANGED=1" if not locked_once else ""
        if "[Service]" in script:
            return 0, "PORT=6101\nSTATE=active"
        if "lswsctrl restart" in script:
            restarted[0] = True
        if "for V in /usr/local/lsws/conf/vhosts" in script:
            return 0, "SITE eyenosis.com 200\nSITE crm.verixaatech.com 302\nSITE crm.ivinfotech.ca " + (sites_after[0] if restarted[0] else "200")
        return 0, "ok"

    cc_setup = []
    locked_once, sites_after, restarted = False, ["200"], [False]
    import secrets

    from app import beta_tools as bt
    from app.crypto import sha256 as _sha256
    plans, tool_log = {"setup": [], "fix": []}, []

    class FakeClaudeTools:
        """Stands in for Claude Code: reads the MCP config it was given and calls the beta tools in order."""
        def __init__(self, args, cwd, env):
            cc_setup.append((args, str(cwd), env))
            cfg = _json.load(open(args[args.index("--mcp-config") + 1]))["mcpServers"]["beta"]
            job = Job.query.filter_by(tool_token_hash=_sha256(cfg["headers"]["Authorization"][7:])).one()
            plan = plans["fix"] if "saved steps failed" in args[args.index("-p") + 1] else plans["setup"]
            for name, a in plan:
                tool_log.append((name, bt.call(job, name, a)))
            ev = {"type": "result", "subtype": "success", "is_error": False, "result": "The beta works.\nCheck the login page.",
                  "session_id": "s", "total_cost_usd": 0.3, "num_turns": 9, "usage": {}}
            self.stdout, self.stderr, self.returncode = iter([_json.dumps(ev) + "\n"]), io.StringIO(""), 0

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

        def kill(self):
            pass

    plans["setup"] = [("status", {}), ("make_website", {}), ("copy_database", {"engine": "mysql"}), ("put_code", {}),
                      ("write_env", {"set": {"APP_NAME": "CRM beta"}}), ("run", {"command": "composer install --no-interaction"}),
                      ("write_file", {"path": ".htaccess", "content": "RewriteEngine On\nRewriteRule ^(.*)$ public/$1 [L]"}),
                      ("check_site", {"paths": ["/", "/login"]}),
                      ("save_recipe", {"steps": ["composer install --no-interaction", "php artisan migrate --force", "@restart api"]})]
    plans["fix"] = [("run", {"command": "npm install"}), ("save_recipe", {"steps": ["composer install --no-interaction", "php artisan migrate --force"]})]

    remote_mod.run, remote_mod.push_dir = setup_run, (lambda s, l, r, timeout=1800: "")
    cc_mod._spawn = lambda args, cwd, env: FakeClaudeTools(args, cwd, env)
    health_answer[0] = (True, 200)
    deploy_mod.health_ok = lambda url, auth=None: ((True, 404) if url.endswith((".env", "/.git/config")) else health_answer[0])
    n = betas_mod.names(newp)
    ok(n["host"] == f"{newp.slug}.beta.ivinfotech.com" and n["db"].endswith("_beta") and len(n["dbuser"]) <= 32, "beta names come from the project")
    ok(dv.post(f"/projects/{newp.id}/jobs/beta_setup").status_code in (403, 404), "developers can't make a beta")
    ok(b"Create beta automatically" in c.get(f"/projects/{newp.id}").data or b"Rebuild beta automatically" in c.get(f"/projects/{newp.id}").data,
       "the owner gets the automatic beta button")
    c.post(f"/projects/{newp.id}/jobs/beta_setup")
    j = Job.query.order_by(Job.id.desc()).first()
    db.session.refresh(newp)
    b = newp.env("beta")
    ok(j.kind == "beta_setup" and j.state == "done" and "Beta ready" in j.note, "Claude makes the whole beta with the tools")
    ok(all(not err for name, (txt, err) in tool_log), "every tool call in the setup succeeded: " + "; ".join(f"{n_}:{t[:60]}" for n_, (t, e) in tool_log if e))
    ok(b.managed and b.url == f"https://{n['host']}" and b.site_user == "betauser1" and b.db_name == n["db"]
       and decrypt_secret(b.db_password_enc), "the beta is recorded: its address, website user, own database")
    ok(any("cyberpanel createWebsite" in sc and "--php 8.4" in sc for sc in setup_scripts), "the website gets live's PHP version")
    dbs = next(sc for sc in setup_scripts if "mysqldump" in sc)
    ok("crm_live" in dbs and f"| mysql {n['db']}" in dbs and "DROP" not in dbs.upper().replace("IF NOT EXISTS", ""),
       "live's database is only dumped (read) into the beta's own database")
    envs = next(sc for sc in setup_scripts if "EF=" in sc and "RAZORPAY_KEY_SECRET" in sc)
    ok("APP_DEBUG" in envs and "VAL=''" in envs and "CRM beta" in envs and "crm_live" not in envs,
       "beta settings: secrets blanked, debug off, Claude's own keys added, never the live database")
    args, cwd, env = cc_setup[-1]
    al = args[args.index("--allowedTools") + 1:args.index("--disallowedTools")]
    ok("--strict-mcp-config" not in args and al == ["mcp__beta", "WebSearch", "WebFetch"] and "Bash" in args[args.index("--disallowedTools"):]
       and args[args.index("--append-system-prompt") + 1] == betas_mod.TOOL_RULES and "SECRET_KEY" not in env
       and env.get("CLAUDE_CONFIG_DIR") == cl_mod.config_dir(cl_mod.default_account()) and "CLAUDE_CODE_OAUTH_TOKEN" not in env,
       "beta tool runs: the beta tools + web, the default account's login (connectors load) — no shell, no own file access, no secrets")
    ok(not any("AIDASH-BETA-LOCK" in sc for sc in setup_scripts) and not b.beta_password_enc,
       "a new beta is made without a password (owner, 2026-12-12)")
    ok(newp.beta_recipe.splitlines() == ["composer install --no-interaction", "php artisan migrate --force", "@restart api"],
       "the steps Claude found are kept as the recipe")
    ok(Deployment.query.order_by(Deployment.id.desc()).first().note.startswith("Beta made by Claude") and j.tool_token_hash is None,
       "the setup is recorded and the tools' key is gone when the job ends")

    # the tools refuse what is not allowed
    j.state = "running"
    db.session.commit()
    refused = {
        "sudo": bt.call(j, "run", {"command": "sudo rm -rf /"}),
        "traversal": bt.call(j, "read_file", {"path": "../../etc/passwd"}),
        "env read": bt.call(j, "read_file", {"path": "backend/.env"}),
        "live secret": bt.call(j, "write_env", {"set": {"RAZORPAY_KEY_SECRET": "rzp_live_x"}}),
        "live db": bt.call(j, "write_env", {"set": {"DB_DATABASE": "crm_live"}}),
        "postgres": bt.call(j, "copy_database", {"engine": "postgres"}),
        "sqlite outside": bt.call(j, "copy_database", {"engine": "sqlite", "live_file": "../other/app.db"}),
        "not sqlite": bt.call(j, "copy_database", {"engine": "sqlite", "live_file": "notes.txt"}),
        "bad service": bt.call(j, "start_service", {"name": "API!", "command": "python app.py"}),
        "service sudo": bt.call(j, "start_service", {"name": "api", "command": "sudo python app.py"}),
        "recipe sudo": bt.call(j, "save_recipe", {"steps": ["sudo systemctl restart x"]}),
    }
    ok(all(err for txt, err in refused.values()), "tools refuse: " + ", ".join(k for k, (t, e) in refused.items() if not e))
    setup_scripts.clear()
    txt, err = bt.call(j, "copy_database", {"engine": "sqlite", "live_file": "backend/crm.db"})
    sq = next(sc for sc in setup_scripts if "sqlite3.connect" in sc)
    ok(not err and "mode=ro" in sq and "/home/live/crm/backend/crm.db" in sq and f"{b.deploy_path}/backend/crm.db" in sq,
       "SQLite is copied with a read-only online backup into the same path in the beta")
    txt, err = bt.call(j, "start_service", {"name": "api", "command": "venv/bin/gunicorn -b 127.0.0.1:$PORT app:app", "workdir": "backend"})
    unit = next(sc for sc in setup_scripts if "[Service]" in sc)
    ok(not err and "User=betauser1" in unit and "Environment=PORT=$PORT" in unit and f"WorkingDirectory={b.deploy_path}/backend" in unit,
       "a backend runs as the beta website's user on its own port")
    ok(any("AIDASH-PROXY-6101" in sc for sc in setup_scripts)
       and "127.0.0.1:" in betas_mod.PROXY_BLOCK.format(port=6100), "the service port is registered with the web server for this beta only")
    try:
        betas_mod.allow_proxy(newp.env("beta"), 5050, j)
        ok(False, "proxy entries only for beta service ports")
    except deploy_mod.DeployError:
        ok(True, "proxy entries only for beta service ports (live ports refused)")
    ok(not bt.call(j, "web_errors", {})[1], "Claude can read this beta's web-server errors")
    ok("abc123" not in bt._redact("DB_PASSWORD=abc123\nAPP_KEY=base64:zz") and "APP_NAME=CRM" in bt._redact("APP_NAME=CRM"),
       "secret values are hidden in what tools send back to Claude")

    # Step 4: code outside the web root (backends / single-page apps) + publishing the built files
    setup_scripts.clear()
    txt, err = bt.call(j, "put_code", {"place": "app"})
    db.session.refresh(newp)
    ok(not err and newp.env("beta").deploy_path == f"/home/{n['host']}/app", "put_code place=app keeps the code outside the web root")
    txt, err = bt.call(j, "write_file", {"path": "web:.htaccess", "content": "RewriteEngine On"})
    ok(not err and any(f"/home/{n['host']}/public_html/.htaccess" in sc for sc in setup_scripts), "write_file web: writes into the web root")
    ok("restarted gracefully" in txt and any("lswsctrl restart" in sc for sc in setup_scripts),
       "writing the web routing restarts the web server gracefully so it is used at once")
    ok(any("RewriteCond %{HTTPS} !=on" in sc and "AIDASH-HTTPS" in sc for sc in setup_scripts), "the beta's .htaccess redirects http:// to https://")
    ok(bt.https_first("x\nRewriteEngine On\nRewriteRule a b\n").index("AIDASH-HTTPS") < bt.https_first("x\nRewriteEngine On\nRewriteRule a b\n").index("RewriteRule a b")
       and bt.https_first("RewriteRule a b").startswith("RewriteEngine On") and bt.https_first(bt.https_first("RewriteEngine On")).count("AIDASH-HTTPS") == 2 - 1,
       "https rule goes right after RewriteEngine On, is added once and the engine line is added if missing")
    setup_scripts.clear()
    txt, err = bt.call(j, "write_file", {"path": "notes.txt", "content": "hello"})
    ok(not any("lswsctrl restart" in sc for sc in setup_scripts), "other files don't restart the web server")
    txt, err = bt.call(j, "publish", {"folder": "web/dist"})
    pub = next(sc for sc in setup_scripts if "rsync -a --delete --exclude=/.htaccess" in sc)
    ok(not err and f"/home/{n['host']}/app/web/dist" in pub and f"/home/{n['host']}/public_html" in pub, "publish copies the built folder into the web root")
    keep_run = remote_mod.run
    remote_mod.run = lambda server, script, timeout=900: (3, "LIVE_ADDRESS_IN_BUILD") if "LIVE_ADDRESS_IN_BUILD" in script else keep_run(server, script, timeout)
    txt, err = bt.call(j, "publish", {"folder": "web/dist"})
    remote_mod.run = keep_run
    ok(err and "still call the LIVE site" in txt, "a build that still calls the live site is never published on a beta")
    restarted[0] = False
    remote_mod.run = lambda server, script, timeout=900: (0, "CHANGED=1") if "before-open-api" in script else keep_run(server, script, timeout)
    txt, err = bt.call(j, "publish", {"folder": "web/dist"})
    remote_mod.run = keep_run
    ok(not err and "asked once" in txt and restarted[0], "a single-page app with an API: the password stays on the pages (asked once), /api/ uses the app's own login")
    from app.betas import OPEN_API_PY, LOCK_BLOCK, LOCK_MARK
    import tempfile as _tf, subprocess as _sp2
    _d = _tf.mkdtemp()
    open(f"{_d}/v", "w").write(LOCK_BLOCK.format(mark=LOCK_MARK, host="x.beta.ivinfotech.com") + "\nvhssl  {\n}\n")
    open(f"{_d}/h", "w").write("RewriteRule ^api/(.*)$ http://127.0.0.1:6100/api/$1 [P,L]\n")
    r1 = _sp2.run(["python3", "-c", OPEN_API_PY, f"{_d}/v", f"{_d}/h", LOCK_MARK], capture_output=True, text=True).stdout
    r2 = _sp2.run(["python3", "-c", OPEN_API_PY, f"{_d}/v", f"{_d}/h", LOCK_MARK], capture_output=True, text=True).stdout
    vtxt = open(f"{_d}/v").read()
    ok("CHANGED=1" in r1 and r2 == "" and vtxt.count("realm                   aidashBeta") == 1 and "context exp:^/(?!api/)" in vtxt
       and "handler                 127.0.0.1:6100" in vtxt, "the vhost change: realm moves to every path except /api/, once")
    open(f"{_d}/h", "w").write("RewriteRule ^(.*)$ http://127.0.0.1:6100/$1 [P,L]\n")
    open(f"{_d}/v", "w").write(LOCK_BLOCK.format(mark=LOCK_MARK, host="x.beta.ivinfotech.com") + "\nvhssl  {\n}\n")
    ok(_sp2.run(["python3", "-c", OPEN_API_PY, f"{_d}/v", f"{_d}/h", LOCK_MARK], capture_output=True, text=True).stdout == "",
       "a site that is all one service keeps the whole password lock")
    ok(not bt.call(j, "save_recipe", {"steps": ["npm ci", "@publish web/dist"]})[1] and bt.call(j, "save_recipe", {"steps": ["@publish ../x"]})[1],
       "recipes may publish a built folder, never outside the code folder")
    bt.call(j, "put_code", {"place": "webroot"})
    bt.call(j, "save_recipe", {"steps": ["composer install --no-interaction", "php artisan migrate --force", "@restart api"]})

    # the tools endpoint: local only, one-job key, MCP messages
    db.session.refresh(newp)
    key = "test-key-" + secrets.token_hex(4)
    j.tool_token_hash = _sha256(key)
    db.session.commit()
    loc = {"REMOTE_ADDR": "127.0.0.1"}
    H = {"Authorization": f"Bearer {key}"}
    r = c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, headers=H, environ_base=loc)
    ok(r.status_code == 200 and r.json["result"]["protocolVersion"] == "2025-06-18", "MCP initialize answers")
    ok(c.post("/internal/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=H, environ_base=loc).status_code == 202, "MCP notifications are accepted")
    r = c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=H, environ_base=loc)
    ok({t["name"] for t in r.json["result"]["tools"]} >= {"make_website", "copy_database", "put_code", "write_env", "run", "start_service", "save_recipe", "report_problem"},
       "MCP lists the beta tools")
    r = c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run", "arguments": {"command": "sudo id"}}}, headers=H, environ_base=loc)
    ok(r.json["result"]["isError"] is True, "MCP tool refusals come back as errors Claude can read")
    ok(c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"}, headers=dict(H, **{"X-Forwarded-For": "1.2.3.4"}), environ_base=loc).status_code == 404,
       "the tools can't be reached through the web server")
    ok(c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 5, "method": "tools/list"}, headers={"Authorization": "Bearer wrong"}, environ_base=loc).status_code == 401,
       "a wrong key is refused")
    j.state = "done"
    db.session.commit()
    ok(c.post("/internal/mcp", json={"jsonrpc": "2.0", "id": 6, "method": "tools/list"}, headers=H, environ_base=loc).status_code == 401,
       "the key stops working when the job is over")
    j.tool_token_hash = None
    db.session.commit()

    # a later beta deploy replays the recipe (no Claude); when a step fails, Claude fixes it with the tools
    setup_scripts.clear()
    n_cc = len(cc_setup)
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "done" and len(cc_setup) == n_cc and any(sc.startswith("runuser -u betauser1") and "php artisan migrate --force" in sc for sc in setup_scripts)
       and any("systemctl restart" in sc for sc in setup_scripts), "a beta deploy replays the recipe without Claude, restarts the service")
    rep = next(sc for sc in setup_scripts if sc.startswith("runuser -u betauser1"))
    lh, bh = betas_mod._hosts(newp)
    ok(".env.production.local" in rep and f"//{bh}" in rep and rep.index(".env.production.local") < rep.index("php artisan migrate"),
       "before every beta build, a frontend's live address is replaced by the beta's own (.env.production.local)")
    recipe_exit[0] = 1
    c.post(f"/projects/{newp.id}/jobs/beta_deploy")
    j = Job.query.order_by(Job.id.desc()).first()
    db.session.refresh(newp)
    ok(j.state == "done" and len(cc_setup) == n_cc + 1 and "Claude fixed a step" in j.note and "Missing script" in cc_setup[-1][0][cc_setup[-1][0].index("-p") + 1]
       and "@restart api" not in newp.beta_recipe, "a failing step is handed to Claude with the error; it fixes the beta and the steps")
    recipe_exit[0] = 0

    # Step 3: saving the details of a project whose live is known (and that has no beta) starts the beta by itself
    from app.models import Environment as _Env
    q = Project(name="Shop", slug="shop", client_name="Client S", github_repo="company-org/new-crm", tech_stack=["Laravel"],
                default_branch="main", needs_setup=True)
    q.environments.append(_Env(kind="live", branch="main", url="https://shop.example.com", server_id=s1.id,
                               deploy_path="/home/shop/public_html", db_name="shop_live"))
    db.session.add(q)
    db.session.commit()
    n_jobs = Job.query.filter_by(project_id=q.id).count()
    r = c.post(f"/projects/{q.id}/details", data={"name": "Shop", "client": "Client S", "live_url": "shop.example.com",
                                                 "beta_url": "", "tech": "Laravel", "host_type": "vps", "repo": "company-org/new-crm", "active": "1"},
               follow_redirects=True)
    db.session.refresh(q)
    qj = Job.query.filter_by(project_id=q.id).order_by(Job.id.desc()).first()
    ok(b"Claude is making the beta now" in r.data and qj is not None and qj.kind == "beta_setup" and Job.query.filter_by(project_id=q.id).count() == n_jobs + 1,
       "saving project details starts the beta by itself")
    ok(q.env("beta").url == "https://shop.beta.ivinfotech.com" and q.env("beta").managed, "an empty beta address becomes <project>.beta.ivinfotech.com")
    n_jobs = Job.query.filter_by(project_id=q.id).count()
    c.post(f"/projects/{q.id}/details", data={"name": "Shop", "client": "Client S", "live_url": "shop.example.com", "beta_url": "",
                                             "tech": "Laravel", "host_type": "vps", "repo": "company-org/new-crm", "active": "1"})
    ok(Job.query.filter_by(project_id=q.id).count() == n_jobs, "a project that already has a beta doesn't get another one")

    # one Server dropdown = hosting + server name
    from app.models import Server as _Srv
    _s = _Srv.query.first()
    pg = c.get(f"/projects/{q.id}").data
    ok(b'name="server"' in pg and b'name="host_type"' not in pg and b'value="cpanel"' in pg, "Project details has one Server dropdown (no separate Hosting)")
    base = {"name": "Shop", "client": "Client S", "live_url": "shop.example.com", "beta_url": "", "tech": "Laravel", "repo": "company-org/new-crm", "active": "1"}
    if _s is not None:
        c.post(f"/projects/{q.id}/details", data={**base, "server": f"s:{_s.id}"})
        db.session.refresh(q)
        ok(q.host_type == "vps" and q.env("live").server_id == _s.id and q.env("live").server_host == _s.name, "picking a server sets hosting VPS + server")
    c.post(f"/projects/{q.id}/details", data={**base, "server": "cpanel"})
    db.session.refresh(q)
    ok(q.host_type == "cpanel" and q.env("live").server_host == "cPanel", "picking cPanel sets hosting cPanel")
    c.post(f"/projects/{q.id}/details", data={**base, "server": "keep"})
    db.session.refresh(q)
    ok(q.host_type == "cpanel" and q.env("live").server_host == "cPanel", "'keep' leaves hosting as it is")

    # Step 5: a repo that is renamed / transferred stays the same project (GitHub's id), never "new" or "missing"
    from app import gitcheck
    gp = Project(name="Moved", slug="moved", client_name="Client M2", github_repo="company-org/clinic-app", github_repo_id=987654)
    db.session.add(gp)
    db.session.commit()
    n_proj = Project.query.count()
    fake.append({"id": 987654, "full_name": "company-org/clinic-app-v2", "name": "clinic-app-v2", "private": True,
                 "default_branch": "main", "language": "PHP", "archived": False, "pushed_at": "2026-10-17T09:00:00Z"})
    gh.fetch_repos = fake_fetch
    new_p, missing_p, total_p = gh.sync()
    db.session.refresh(gp)
    ok(gp.github_repo == "company-org/clinic-app-v2" and Project.query.count() == n_proj and gp not in missing_p and not gp.repo_missing
       and ActivityLog.query.filter_by(action="GitHub repo moved").count() == 1, "a renamed / transferred repo is followed, not duplicated")
    fake.pop()
    ok([gitcheck.repo_slug(u) for u in ("https://github.com/ivalema35/eye-saas-hms.git", "git@github-x:IvRonak/A.git", "https://gitlab.com/a/b")]
       == ["ivalema35/eye-saas-hms", "ivronak/a", ""], "git origins are read the same in every URL form")

    # beta lock: a new password; a site that stops answering after the restart raises an alert
    old_pw = decrypt_secret(newp.env("beta").beta_password_enc)
    keep_h_lock = deploy_mod.health_ok
    deploy_mod.health_ok = lambda url, auth=None: (True, 401)          # a deliberately re-locked beta answers 401 without the password
    c.post(f"/projects/{newp.id}/jobs/beta_lock", data={"new_password": "1"})
    deploy_mod.health_ok = keep_h_lock
    db.session.refresh(newp)
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.kind == "beta_lock" and j.state == "done" and decrypt_secret(newp.env("beta").beta_password_enc) != old_pw, "owner can renew the beta password")
    ok(dv.post(f"/projects/{newp.id}/jobs/beta_lock").status_code in (403, 404), "developers can't change the beta lock")
    newp.env("beta").beta_password_enc = ""
    db.session.commit()
    n_err = Alert.query.filter_by(kind="error").count()
    sites_after[0], restarted[0] = "000", False
    sc_before = len(setup_scripts)
    import app.betas as _b
    vh = newp.env("beta")
    orig_run = remote_mod.run
    remote_mod.run = lambda server, script, timeout=900: (0, "CHANGED=1") if "openssl passwd" in script else orig_run(server, script, timeout)
    c.post(f"/projects/{newp.id}/jobs/beta_lock")
    remote_mod.run = orig_run
    j = Job.query.order_by(Job.id.desc()).first()
    ok(j.state == "failed" and "crm.ivinfotech.ca" in j.note and Alert.query.filter_by(kind="error").count() == n_err + 1,
       "a site that stops answering after the restart is caught and alerted")
    sites_after[0] = "200"
    ok(_b.names(newp)["host"].endswith(".beta.ivinfotech.com"), "beta names stay under the beta domain")
    remote_mod.run = fake_run
    remote_mod.run = fake_run

    # ---------- expiry reminders (GitHub token / Anthropic key) ----------
    from datetime import timedelta
    from app import reminders
    from app.clock import to_local, now as _now
    today = to_local(_now()).date()
    gh._remember_expiry(NS(headers={"github-authentication-token-expiration": f"{(today + timedelta(days=6)).isoformat()} 00:00:00 UTC"}))
    ok(get_setting("github_token_expires") == (today + timedelta(days=6)).isoformat(), "GitHub token expiry is read from GitHub's answer")
    n0 = len(sent_msgs)
    msgs = reminders.check()
    ok(len(msgs) == 1 and "in 7 days" in msgs[0] and len(sent_msgs) == n0 + 1, "7-day reminder goes to Telegram")
    ok(reminders.check() == [], "the same reminder is not sent twice")
    set_setting("github_token_expires", (today + timedelta(days=1)).isoformat())
    db.session.commit()
    ok("tomorrow" in reminders.check()[0], "1-day reminder")
    set_setting("github_token_expires", (today - timedelta(days=1)).isoformat())
    db.session.commit()
    msgs = reminders.check()
    ok(msgs and "expired" in msgs[0], "expired GitHub token → alert")
    ok(b"expired on" in c.get("/settings").data, "Settings shows the expiry warning")

    # a checkout made with a narrow umask is opened up for the runner user (group write), Claude can edit it
    import stat as _st
    _rt = wsmod.prepare(newp, newp.default_branch or "main", newp.default_branch or "main")
    _f = next(p for p in _rt.rglob("*") if p.is_file() and ".git" not in p.parts)
    os.chmod(_f, 0o644)
    os.chmod(_f.parent, 0o755)
    wsmod.prepare(newp, newp.default_branch or "main", newp.default_branch or "main")
    ok(os.stat(_f).st_mode & _st.S_IWGRP and os.stat(_f.parent).st_mode & _st.S_IWGRP and os.stat(_f.parent).st_mode & _st.S_ISGID,
       "every checkout is group-writable for Claude Code's runner user (no 'Permission denied')")

    # ---------- mobile apps: test builds on Codemagic (CHANGES Step 10) — fake Codemagic, local repos ----------
    from app import codemagic as cm_mod, mobile as mobile_mod
    from app.models import AppBuild
    import tempfile as _tf2
    _ad = _tf2.mkdtemp()
    os.makedirs(f"{_ad}/eye_app/android")
    os.makedirs(f"{_ad}/eye_app/lib")
    os.makedirs(f"{_ad}/vendor/x/android")
    open(f"{_ad}/eye_app/pubspec.yaml", "w").write("name: eye_care_app\ndependencies:\n  flutter:\n    sdk: flutter\n")
    open(f"{_ad}/vendor/x/pubspec.yaml", "w").write("name: x\ndependencies:\n  flutter:\n    sdk: flutter\n")
    open(f"{_ad}/composer.json", "w").write("{}")
    ok(mobile_mod.find_apps(_ad) == [{"dir": "eye_app", "name": "eye_care_app"}], "Flutter apps are found in the repo (vendor folders skipped)")
    y = mobile_mod.yaml_for([{"dir": "eye_app", "name": "eye_care_app"}])
    ok("aidash_android_eye_app:" in y and "flutter build apk --release" in y and "$BETA_HOST" in y and "The live address is still in the app" in y
       and y.index("Point the app at the beta") < y.index("flutter build apk"), "the build points the app at the beta before building, and stops if live is left")
    ok("flutter config --jdk-dir" in y and "java: 17" in y, "the build tells Flutter to use Java 17")
    ok("keytool -genkeypair" in y and "android/key.properties" in y and "storeFile=/tmp/aidash-test.jks" in y, "a test build gets a throw-away signing key when the repo has none")
    open(f"{_ad}/eye_app/pubspec.lock", "w").write('sdks:\n  dart: ">=3.11.0-0 <4.0.0"\n')
    mobile_mod._FLUTTER_RELEASES["rows"] = [{"channel": "stable", "version": "3.50.3", "dart_sdk_version": "3.14.3"},
                                            {"channel": "stable", "version": "3.41.9", "dart_sdk_version": "3.11.5"}]
    ok(mobile_mod.flutter_pin(_ad, "eye_app") == "3.41.9", "the Flutter version is pinned to the one that matches the app's Dart (not 'stable')")
    mobile_mod._FLUTTER_RELEASES.clear()

    calls, cm_state = [], {"status": "building"}

    def fake_cm(method, path, json=None):
        calls.append((method, path, json))
        if path == "/apps":
            return {"applications": [{"_id": "app1", "appName": "new-crm"}]} if method == "GET" else {"_id": "app1"}
        if path == "/builds":
            return {"buildId": f"b{len([c for c in calls if c[1] == '/builds'])}"}
        if path.startswith("/builds/"):
            return {"build": {"status": cm_state["status"], "artefacts": [
                {"name": "app-release.apk", "url": "https://api.codemagic.io/artifacts/u1/u2/app-release.apk"},
                {"name": "mapping.txt", "url": "https://api.codemagic.io/artifacts/u1/u2/mapping.txt"}]}}
        if path.endswith("/public-url"):
            return {"url": "https://api.codemagic.io/artifacts/.public-link", "expiresAt": "2030-01-01T00:00:00+00:00"}
        return {}

    cm_mod.api = fake_cm
    ok(dv.post("/settings/codemagic", data={"token": "x" * 40}).status_code == 403, "developers can't set the Codemagic token")
    c.post("/settings/codemagic", data={"token": "cm-token-" + "a" * 30})
    ok(get_setting("codemagic_token_enc") and "cm-token" not in get_setting("codemagic_token_enc"), "the Codemagic token is stored encrypted")
    c.post("/settings/codemagic/test")
    ok((get_setting("codemagic_last_test") or "").startswith("OK"), "Test Codemagic reads the account")

    newp.mobile_apps = [{"dir": "eye_app", "name": "eye_care_app"}]
    db.session.commit()
    lh, bh = betas_mod._hosts(newp)
    ok(lh and bh and lh != bh, "the project has a live and a beta address")
    c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "../etc"})
    ok(AppBuild.query.count() == 0, "only a known app folder can be built")
    c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "eye_app", "target": "beta"})
    b1 = AppBuild.query.order_by(AppBuild.id.desc()).first()
    sb = next(cl for cl in calls if cl[1] == "/builds")
    yml = subprocess.run(["git", "--git-dir", bare, "show", "aidash/app-main:codemagic.yaml"], capture_output=True, text=True).stdout
    ok(b1 and b1.status == "building" and b1.branch == "aidash/app-main" and sb[2]["workflowId"] == "aidash_android_eye_app"
       and sb[2]["branch"] == "aidash/app-main" and sb[2]["environment"]["variables"] == {"LIVE_HOST": lh, "BETA_HOST": bh}
       and "aidash_android_eye_app" in yml, "a test build: own branch with codemagic.yaml, Codemagic told the live + beta addresses")
    main_yaml = subprocess.run(["git", "--git-dir", bare, "show", "main:codemagic.yaml"], capture_output=True, text=True)
    ok(main_yaml.returncode != 0, "the default branch is never touched by a test build")
    _calls_n, _last_b = len(calls), AppBuild.query.order_by(AppBuild.id.desc()).first().id
    # --- app detection by the GitHub tree, builds from their own clone, target live / beta, branch, terminal open (owner 2026-12-17) ---
    from app import github as _gh, terminal as _tmx, workspace as _wsx
    class _R:
        def __init__(s_, code, js): s_.status_code, s_._j, s_.headers = code, js, {}
        def json(s_): return s_._j
    _tree = {"tree": [{"path": "FlutterAppCode", "type": "tree"}, {"path": "FlutterAppCode/android", "type": "tree"}, {"path": "FlutterAppCode/pubspec.yaml", "type": "blob"},
                      {"path": "web_only", "type": "tree"}, {"path": "web_only/pubspec.yaml", "type": "blob"},
                      {"path": "vendor/x", "type": "tree"}, {"path": "vendor/x/android", "type": "tree"}, {"path": "vendor/x/pubspec.yaml", "type": "blob"},
                      {"path": "a/b/c/d", "type": "tree"}, {"path": "a/b/c/d/android", "type": "tree"}, {"path": "a/b/c/d/pubspec.yaml", "type": "blob"},
                      {"path": "dartonly", "type": "tree"}, {"path": "dartonly/android", "type": "tree"}, {"path": "dartonly/pubspec.yaml", "type": "blob"}]}
    import base64 as _b64
    def _fake_get(url, **kw):
        if "/git/trees/" in url: return _R(200, _tree)
        pth = url.split("/contents/")[1]
        txt = {"FlutterAppCode/pubspec.yaml": "name: gotilo_job\ndependencies:\n  flutter:\n    sdk: flutter\n", "dartonly/pubspec.yaml": "name: plain_dart\n"}.get(pth, "name: x\n")
        return _R(200, {"content": _b64.b64encode(txt.encode()).decode()})
    _get_keep = _gh.requests.get; _gh.requests.get = _fake_get
    ok(_gh.find_flutter_apps("o/r", "main") == [{"dir": "FlutterAppCode", "name": "gotilo_job"}],
       "Flutter apps are found from the GitHub tree alone: needs sdk: flutter and an android folder, skips vendor and anything deeper than 3 folders")
    _gh.requests.get = _get_keep
    def _br_get(url, **kw):
        pg = (kw.get("params") or {}).get("page", 1)
        names = ["zeta", "main", "preview/map-colors", "aidash/app-main", "Alpha", "preview/login"] if pg == 1 else []
        return _R(200, [{"name": n} for n in names])
    _gh.requests.get = _br_get
    ok(_gh.list_branches("o/r", "main") == ["main", "preview/login", "preview/map-colors", "Alpha", "zeta"], "the branch list: default first, then preview/*, then A-Z, and the dashboard's own aidash/* build branches are left out")
    _gh.requests.get = _get_keep
    _gl_keep = _gh.list_branches; _gh.list_branches = lambda repo, default=None: ["main", "preview/x", "dev"]
    _bj = c.get(f"/projects/{newp.id}/apps/branches").get_json()
    ok(_bj == {"branches": ["main", "preview/x", "dev"], "default": newp.default_branch or "main"} and dv.get(f"/projects/{newp.id}/apps/branches").status_code == 403, "the Apps tab dropdown gets its branches from the server, owner only")
    _gh.list_branches = _gl_keep
    _pg_apps = c.get(f"/projects/{newp.id}").data
    ok(b'<select name="branch"' in _pg_apps and b'<input name="branch"' not in _pg_apps, "the branch is a dropdown, not a text box")
    _api_keep = cm_mod.api
    def _api_manual(method, path, json=None):
        return {"applications": [{"_id": "man1", "appName": "new-crm", "repository": {"provider": "generic"}}]}
    cm_mod.api = _api_manual
    try:
        cm_mod.app_id_for("company-org/new-crm", private=True); _e2 = ""
    except cm_mod.CodemagicError as e:
        _e2 = str(e)
    ok("added by hand" in _e2 and "Add application" in _e2 and "private" in _e2, "a Codemagic app added by hand cannot read a private repo: told at once with the way out")
    ok(cm_mod.app_id_for("company-org/new-crm", private=False) == "man1", "the same app is fine for a public repo")
    cm_mod.api = lambda m_, p_, j_=None: {"applications": [{"_id": "man1", "appName": "new-crm", "repository": {"provider": "generic"}}, {"_id": "gh1", "appName": "new-crm", "repository": {"provider": "github"}}]}
    ok(cm_mod.app_id_for("company-org/new-crm", private=True) == "gh1", "when both exist the GitHub-connected app is used")
    _posts = []
    def _api_none(method, path, json=None):
        _posts.append((method, path)); return {"applications": []}
    cm_mod.api = _api_none
    try:
        cm_mod.app_id_for("company-org/brand-new", private=True); _e3 = ""
    except cm_mod.CodemagicError as e:
        _e3 = str(e)
    ok("Add application" in _e3 and "GitHub" in _e3 and ("POST", "/apps") not in _posts, "a PRIVATE repo that is not in Codemagic yet is NOT added by the dashboard (that would make a 'manually added' app that cannot read it): the owner is told to add it from GitHub")
    cm_mod.api = _api_keep
    _ws_keep = _wsx.prepare
    def _no_ws(*a, **k): raise AssertionError("the workspace must not be touched by a scan")
    _wsx.prepare = _no_ws; _gf_keep = _gh.find_flutter_apps; _gh.find_flutter_apps = lambda repo, br: [{"dir": "app1", "name": "app_one"}]
    ok(mobile_mod.scan(newp) == [{"dir": "app1", "name": "app_one"}] and newp.mobile_apps == [{"dir": "app1", "name": "app_one"}], "Look for apps reads the repo through GitHub and never resets / cleans the workspace")
    _wsx.prepare = _ws_keep; _gh.find_flutter_apps = _gf_keep
    newp.mobile_apps = [{"dir": "eye_app", "name": "eye_care_app"}]; db.session.commit()
    _root = _wsx.root_for(newp); open(os.path.join(str(_root), "claude-wip.txt"), "w").write("uncommitted work in the terminal")
    _tm_keep = _tmx.open_for; _tmx.open_for = lambda pid: {"project_id": newp.id, "port": 7681, "token": "t" * 48}
    import glob as _gl
    _nb = AppBuild.query.count()
    c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "eye_app", "target": "live", "branch": "main"})
    _bl = AppBuild.query.order_by(AppBuild.id.desc()).first()
    _sb2 = [cl for cl in calls if cl[1] == "/builds"][-1]
    ok(AppBuild.query.count() == _nb + 1 and _bl.target == "live" and _bl.source == "main" and _sb2[2]["environment"]["variables"] == {"LIVE_HOST": lh, "BETA_HOST": lh, "KEEP_LIVE": "1"},
       "a build can be made while the terminal is open, and 'Live API' keeps the live address (KEEP_LIVE) for the test app")
    ok(open(os.path.join(str(_root), "claude-wip.txt")).read() == "uncommitted work in the terminal" and not _gl.glob("/var/tmp/aidash-app-*"),
       "the workspace (Claude's uncommitted work) is untouched by a build, and the short-lived clone is removed")
    _yml2 = subprocess.run(["git", "--git-dir", bare, "show", "aidash/app-main:codemagic.yaml"], capture_output=True, text=True).stdout
    ok('KEEP_LIVE:-' in _yml2 and "The live address is still in the app" in _yml2, "the build script has the KEEP_LIVE switch and still stops when live is left by mistake")
    _tmx.open_for = _tm_keep
    _nb = AppBuild.query.count(); c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "eye_app", "branch": "bad branch; rm -rf /"})
    ok(AppBuild.query.count() == _nb, "an odd branch name is refused")
    import json, tempfile as _tf; _pv_dir = _tf.mkdtemp(); from app import chat as _chx, preview as _pvx
    _chk = _chx.STATE_DIR; _chx.STATE_DIR = _pv_dir
    import time as _tm2
    open(os.path.join(_pv_dir, f"preview-{_wsx.root_for(newp).name}.json"), "w").write(json.dumps({"url": "https://eye.beta2.ivinfotech.com/", "note": "login page", "at": _tm2.time()}))
    c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "eye_app", "target": "beta"})
    _sb3 = [cl for cl in calls if cl[1] == "/builds"][-1]
    ok(_sb3[2]["environment"]["variables"] == {"LIVE_HOST": lh, "BETA_HOST": "eye.beta2.ivinfotech.com"}, "with a preview running, a 'Preview backend' build points the test app at the preview's address")
    open(os.path.join(_pv_dir, f"appchange-{_wsx.root_for(newp).name}.json"), "w").write(json.dumps({"branch": "main", "app_dir": "eye_app", "api": lh, "backend": "", "note": "test", "at": _tm2.time()}))
    _os = os.path.join(_pv_dir, f"preview-{_wsx.root_for(newp).name}.json")
    if os.path.exists(_os): os.unlink(_os)
    _nb2 = AppBuild.query.count()
    c.post(f"/projects/{newp.id}/apps/build", data={})
    _bb = AppBuild.query.order_by(AppBuild.id.desc()).first()
    ok(AppBuild.query.count() == _nb2 + 1 and _bb.app_dir == "eye_app" and _bb.target == "live" and _bb.source == "main",
       "an EMPTY form builds: the app and branch come from Claude's announcement and, with no preview, the test app talks to the live API")
    _chx.STATE_DIR = _chk
    from datetime import timedelta as _td
    from app.clock import now as _now2
    _n0 = _now2().replace(day=1, hour=0, minute=5, second=0, microsecond=0)
    _keep_rows = AppBuild.query.filter(AppBuild.id <= _last_b).all()
    _base_use = mobile_mod.month_usage()
    _t1 = AppBuild(project_id=newp.id, app_dir="eye_app", branch="x", cm_build_id="u1", status="failed", created_at=_n0, finished_at=_n0 + _td(minutes=7))
    _t2 = AppBuild(project_id=newp.id, app_dir="eye_app", branch="x", cm_build_id="u2", status="ready", created_at=_n0 + _td(hours=1), finished_at=_n0 + _td(hours=1, minutes=11))
    _t3 = AppBuild(project_id=newp.id, app_dir="eye_app", branch="x", cm_build_id="u3", status="ready", created_at=_n0 - _td(days=40), finished_at=_n0 - _td(days=40) + _td(minutes=50))
    db.session.add_all([_t1, _t2, _t3]); db.session.commit()
    _u = mobile_mod.month_usage()
    ok(_u["minutes"] - _base_use["minutes"] == 18 and _u["builds"] - _base_use["builds"] == 2 and _u["limit"] == 500, "the month's Codemagic minutes are added up from the dashboard's own builds (failed ones count, last month's do not)")
    _t4 = AppBuild(project_id=newp.id, app_dir="eye_app", branch="x", cm_build_id="u4", status="ready", created_at=_n0, finished_at=_n0 + _td(minutes=450)); db.session.add(_t4); db.session.commit()
    ok(mobile_mod.month_usage()["level"] in ("warn", "bad") and b"minutes</strong> used this month" in c.get(f"/projects/{newp.id}").data, "the Apps tab shows the minutes and turns amber / red near the 500 free minutes")
    for _x in (_t1, _t2, _t3, _t4): db.session.delete(_x)
    db.session.commit()
    AppBuild.query.filter(AppBuild.id > _last_b).delete(); db.session.commit(); del calls[_calls_n:]      # the later app tests start from the one build they made themselves
    n_alerts = Alert.query.count()
    page = c.get(f"/projects/{newp.id}").data
    ok(b"Building" in page and AppBuild.query.get(b1.id).status == "building", "a running build shows as building")
    cm_state["status"] = "finished"
    page = c.get(f"/projects/{newp.id}").data
    db.session.refresh(b1)
    pub = [cl for cl in calls if cl[1].endswith("/public-url")]
    ok(b1.status == "ready" and b1.file_name == "app-release.apk" and b1.file_url.endswith(".public-link")
       and pub and pub[-1][1] == "/artifacts/u1/u2/app-release.apk/public-url" and b">Download</a>" in page and b'class="ap-qr"' in page and b"Install on phone" in page and b'<dialog class="ap-dlg"' in page and b"<svg" in page
       and Alert.query.count() == n_alerts + 1, "a finished build gets a public download link + QR code, and the owner is told")
    ch_app = Change(project_id=newp.id, title="App text", status="passed", branch=ch7.branch, files=["eye_app/lib/main.dart", "README.md"],
                    requested_by_id=owner.id)
    db.session.add(ch_app)
    db.session.commit()
    ok(mobile_mod.touched_apps(newp, ch_app) == ["eye_app"], "a change that touches an app is noticed")
    ok(mobile_mod.needs_build(newp, ch_app) == ["eye_app"], "it is highlighted for a test build (nothing builds by itself)")
    cm_state["status"] = "failed"
    c.post(f"/projects/{newp.id}/apps/build", data={"app_dir": "eye_app", "change_id": ch_app.id})
    nb = AppBuild.query.order_by(AppBuild.id.desc()).first()
    ok(nb.change_id == ch_app.id and nb.branch == f"aidash/app-change-{ch_app.id}", "the owner builds the change's test app by hand")
    mobile_mod.refresh_due()
    db.session.refresh(nb)
    ok(nb.status == "failed" and "failed" in nb.error and mobile_mod.needs_build(newp, ch_app) == ["eye_app"],
       "a failed build is marked, reported and highlighted again")
    ch_app.files = ["README.md"]
    db.session.commit()
    ok(mobile_mod.needs_build(newp, ch_app) == [], "a change that doesn't touch an app asks for nothing")
    # the QR code holds a short public link (the Codemagic link is ~400 characters — too dense to scan)
    with app.test_request_context():
        tok = mobile_mod.download_token(b1)
    pub_c = app.test_client()
    r = pub_c.get(f"/d/{b1.id}/{tok}")
    ok(r.status_code == 302 and r.headers["Location"] == b1.file_url and r.headers.get("Referrer-Policy") == "no-referrer",
       "the short phone link opens the download without a dashboard login")
    ok(pub_c.get(f"/d/{b1.id}/{'0' * 24}").status_code == 404 and pub_c.get(f"/d/{nb.id}/{tok}").status_code == 404,
       "a wrong token or a build that isn't ready gives nothing")
    b1.url_expires_at = _now() - timedelta(hours=1)
    db.session.commit()
    ok(pub_c.get(f"/d/{b1.id}/{tok}").status_code == 404, "an expired link gives nothing")

    # change runs can look at the beta: reproduce on the beta, read its logs, run checks there (owner, 2026-10-22)
    from app import agent as agent_mod, claude_code as cc_mod2, beta_tools as bt3
    import requests as _rq
    beta_d = newp.env("beta")
    beta_d.managed, beta_d.site_user = True, beta_d.site_user or "betauser1"
    db.session.commit()
    dbg = agent_mod._beta_debug_start(ch7, newp)
    dj = Job.query.get(dbg[2])
    ok(dbg and dj.kind == "change_debug" and dj.state == "running" and dj.tool_token_hash and dj.context["mode"] == "change_debug"
       and {t["name"] for t in bt3.tool_list(dj)} == {"beta_status", "beta_request", "beta_logs", "beta_run", "report_problem",
                                                      "beta_probe", "beta_access_log", "beta_webserver", "ask_owner", "permission_prompt",
                                                      "server_command", "root_command", "live_logs", "live_read"},
       "a change run gets the beta tools (status, request, logs, run) through a one-time key")
    ok(bt3.call(dj, "live_read", {"path": ".env"})[1] and bt3.call(dj, "live_read", {"path": "../x"})[1]
       and bt3.call(dj, "live_read", {"path": "config/.env.production"})[1],
       "live_read refuses settings files and paths outside the live folder")
    with app.test_request_context():
        cargs = cc_mod2.command("x", "claude-sonnet-5-5", "s", False, 5, 1.0, mcp_config=dbg[0])
    al2 = cargs[cargs.index("--allowedTools") + 1:cargs.index("--mcp-config")]
    ok("mcp__beta" in al2 and "Edit" in al2 and "WebSearch" in al2 and "--strict-mcp-config" not in cargs
       and cargs[cargs.index("--permission-prompt-tool") + 1] == "mcp__beta__permission_prompt",
       "Claude Code keeps its normal tools, gets the beta tools, the account's connectors, and asks the owner for anything else")
    seen_req = []

    class _R:
        def __init__(self, status, text, ctype="text/html", url="", history=()):
            self.status_code, self.text, self.headers, self.url, self.history = status, text, {"Content-Type": ctype}, url, list(history)

    real_req = _rq.Session.request

    def fake_req(self, method, url, **kw):
        seen_req.append((method, url, kw.get("data"), self.auth))
        if method == "GET":
            return _R(200, '<form><input type="hidden" name="_token" value="tok123"></form><script>x()</script><p>Forgot password</p>', url=url)
        return _R(500, "<h1>Server Error</h1>", url=url)

    _rq.Session.request = fake_req
    _rq.Session.get = lambda self, url, **kw: fake_req(self, "GET", url, **kw)
    out = bt3.call(dj, "beta_request", {"method": "POST", "path": "/forgot-password", "form": {"email": "a@b.c"}})[0]
    _rq.Session.request = real_req
    del _rq.Session.get
    ok("POST /forgot-password → 500" in out and "Server Error" in out and seen_req[-1][2]["_token"] == "tok123"
       and seen_req[-1][3] == betas_mod.beta_auth(beta_d) and seen_req[0][1].startswith(beta_d.url.rstrip("/")),
       "beta_request opens the beta with its password and fills Laravel's CSRF token by itself")
    ok(bt3.call(dj, "beta_request", {"path": "https://evil.example.com/"})[1], "beta_request only opens paths on the beta")
    keep_run3 = remote_mod.run
    logs_seen = []
    remote_mod.run = lambda server, script, timeout=900: (logs_seen.append(script), (0, "--- app log:\n[2026] local.ERROR: boom APP_KEY=secret123"))[1]
    lo = bt3.call(dj, "beta_logs", {})[0]
    remote_mod.run = keep_run3
    ok("boom" in lo and "secret123" not in lo and "storage/logs" in logs_seen[0] and "stderr.log" in logs_seen[0],
       "beta_logs shows the beta's errors with secrets hidden")
    probes = []
    remote_mod.run = lambda server, script, timeout=900: (probes.append(script), (0, "" if "aidash-probe" not in script else "CURL_EXIT=92"))[1]
    pr = bt3.call(dj, "beta_probe", {"method": "POST", "path": "/forgot-password", "http": "2", "form": {"email": "a@b.c"}})[0]
    ok("--http2 -K -" in probes[-1] and 'request = "POST"' in probes[-1] and 'user = "beta:' in probes[-1]
       and "curl exit 92" in pr and "HTTP/2 stream error" in pr, "beta_probe tries a protocol (HTTP/1.1 vs 2) and explains curl's failure")
    ok(bt3.call(dj, "beta_probe", {"path": "/x' ; rm -rf /"})[1], "beta_probe refuses odd paths")
    bt3.call(dj, "beta_access_log", {"filter": "forgot"})
    bt3.call(dj, "beta_webserver", {})
    ok(any("access_log" in sc and "grep -F -- forgot" in sc for sc in probes) and any("vhost.conf" in sc and "(hidden)" in sc for sc in probes)
       and not any("lswsctrl" in sc or "sed -i" in sc for sc in probes), "access log + web-server settings are read only")
    remote_mod.run = keep_run3
    # Claude asks the owner (decision / permission) and waits; the owner answers on a card in the chat
    from app.models import ChangeQuestion
    keep_wait = bt3._wait_answer

    def answered_wait(qid, seconds):
        row = ChangeQuestion.query.get(qid)
        page_q = c.get(f"/projects/{newp.id}?change={ch7.id}").data
        seen_req.append(("page", b"Claude asks for permission" in page_q and b"Approve" in page_q))
        ok(dv.post(f"/changes/{ch7.id}/questions/{qid}/answer", data={"answer": "Approved"}).status_code in (403, 404),
           "only the owner gives permission")
        c.post(f"/changes/{ch7.id}/questions/{qid}/answer", data={"answer": "Approved", "note": "only on beta"})
        return ChangeQuestion.query.get(qid)

    bt3._wait_answer = answered_wait
    n_al = Alert.query.count()
    ans = bt3.call(dj, "ask_owner", {"question": "May I set HTTP/1.1 on the beta's web server?", "permission": True})[0]
    q1 = ChangeQuestion.query.order_by(ChangeQuestion.id.desc()).first()
    ok(("page", True) in seen_req and "answered: Approved — only on beta" in ans and q1.status == "answered" and Alert.query.count() == n_al + 1
       and any(m.body.startswith("Answer to Claude: Approved") for m in ch7.messages),
       "Claude asks for permission: a card in the chat + an alert; the owner's answer goes back to Claude")
    bt3._wait_answer = lambda qid, seconds: ChangeQuestion.query.get(qid)
    ans2 = bt3.call(dj, "ask_owner", {"question": "Which colour?", "options": ["Blue", "Green"]})[0]
    ok("No answer within 30 minutes" in ans2 and ChangeQuestion.query.order_by(ChangeQuestion.id.desc()).first().status == "expired",
       "no answer in time → Claude is told not to do it")
    # a tool outside the allowed list (e.g. a connector) → the owner decides: once / for this run / deny
    def allow_run(qid, seconds):
        c.post(f"/changes/{ch7.id}/questions/{qid}/answer", data={"answer": "Allow for this run"})
        return ChangeQuestion.query.get(qid)

    bt3._wait_answer = allow_run
    import json
    pp = json.loads(bt3.call(dj, "permission_prompt", {"tool_name": "mcp__mobbin__search_screens", "input": {"query": "login"}})[0])
    nq = ChangeQuestion.query.count()
    pp2 = json.loads(bt3.call(dj, "permission_prompt", {"tool_name": "mcp__mobbin__search_screens", "input": {"query": "otp"}})[0])
    ok(pp == {"behavior": "allow", "updatedInput": {"query": "login"}} and pp2["behavior"] == "allow" and ChangeQuestion.query.count() == nq,
       "the owner allows a tool for this run once — Claude isn't asked again")
    bt3._wait_answer = lambda qid, seconds: (c.post(f"/changes/{ch7.id}/questions/{qid}/answer", data={"answer": "Deny"}), ChangeQuestion.query.get(qid))[1]
    pp3 = json.loads(bt3.call(dj, "permission_prompt", {"tool_name": "Bash(rm -rf storage)", "input": {"command": "rm -rf storage"}})[0])
    ok(pp3["behavior"] == "deny", "a denied tool is refused")
    bt3._wait_answer = keep_wait
    r = c.post(f"/changes/{ch7.id}/questions/{q1.id}/answer", data={"answer": "Approved"}, follow_redirects=True)
    ok(b"already answered" in r.data, "a question is answered once")
    # live steps while Claude works, kept on its reply
    ch7.agent_state, ch7.agent_steps = "working", []
    db.session.commit()
    agent_mod._note(ch7, "Reading routes/web.php")
    agent_mod._note(ch7, "Running php artisan test")
    st = c.get(f"/changes/{ch7.id}/status").get_json()
    ok([x["text"] for x in st["steps"]] == ["Reading routes/web.php", "Running php artisan test"] and "open_questions" in st,
       "the chat shows Claude's steps live")
    from app.models import ChangeMessage as _CM
    db.session.add(_CM(change_id=ch7.id, sender="claude", body="Done.", steps=list(ch7.agent_steps)))
    ch7.agent_state = "done"
    db.session.commit()

    agent_mod._beta_debug_end(dbg)
    db.session.refresh(dj)
    ok(dj.state == "done" and dj.tool_token_hash is None, "the beta tools' key ends with the Claude run")

    # the beta API is opened for the apps (Laravel: own artisan service; pages keep the password, asked once)
    from app.betas import OPEN_API_PY, LOCK_BLOCK, LOCK_MARK
    import subprocess as _sp3
    _ld = _tf2.mkdtemp()
    os.makedirs(f"{_ld}/public")
    open(f"{_ld}/public/index.php", "w").write("<?php")
    open(f"{_ld}/.htaccess", "w").write("RewriteRule ^(.*)$ public/$1 [L]\n")
    open(f"{_ld}/v", "w").write(LOCK_BLOCK.format(mark=LOCK_MARK, host="x.beta.ivinfotech.com") + "\nvhssl  {\n  enableSpdy              15\n}\n")
    r1 = _sp3.run(["python3", "-c", OPEN_API_PY, f"{_ld}/v", f"{_ld}/.htaccess", LOCK_MARK, "laravel", "6107"], capture_output=True, text=True).stdout
    vt = open(f"{_ld}/v").read()
    ok("CHANGED=1" in r1 and "handler                 127.0.0.1:6107" in vt and "$DOC_ROOT/public/$1" in vt and "RewriteRule ^ /index.php [L]" in vt
       and vt.count("realm                   aidashBeta") == 1 and "enableSpdy              0" in vt,
       "Laravel beta: /api/ → its own service, pages from public/ behind the password, HTTP/1.1 only (OLS H2 POST bug)")
    scripts_api = []
    keep_run2 = remote_mod.run

    def api_run(server, script, timeout=900):
        scripts_api.append(script)
        if "grep -q AIDASH-API-OPEN" in script:
            return 0, "LARAVEL=1\nPHP=lsphp84"
        if "[Service]" in script:
            return 0, "PORT=6107\nSTATE=active"
        if "before-open-api" in script:
            return 0, "CHANGED=1"
        if "for V in /usr/local/lsws/conf/vhosts" in script:
            return 0, "SITE eyenosis.com 200"
        return 0, "ok"

    remote_mod.run = api_run
    beta_e = newp.env("beta")
    beta_e.managed = True
    beta_e.beta_password_enc = ""                     # betas have no password now (owner, 2026-12-12)
    db.session.commit()
    jb = Job(project_id=newp.id, kind="beta_api", state="running", by_user_id=owner.id)
    db.session.add(jb)
    db.session.commit()
    changed = betas_mod.ensure_app_api(jb, beta_e)
    svc = next((sc for sc in scripts_api if "[Service]" in sc), "")
    ok(changed and "artisan serve --host=127.0.0.1 --port=$PORT" in svc and "/usr/local/lsws/lsphp84/bin/php" in svc
       and any("laravel 6107" in sc for sc in scripts_api) and any("lswsctrl restart" in sc for sc in scripts_api),
       "a project with apps: the beta API gets its own service and skips the beta password (pages keep it)")
    scripts_api.clear()
    remote_mod.run = lambda server, script, timeout=900: (scripts_api.append(script), (0, "OPEN=1"))[1]
    ok(betas_mod.ensure_app_api(jb, beta_e) is False and not any("[Service]" in sc for sc in scripts_api), "already open → nothing changes")
    remote_mod.run = keep_run2
    jb.state = "done"
    db.session.commit()

    # ---------- a beta domain per server (owner, 2026-11-06) ----------
    from app.models import Environment as _Env2, Server as _Srv2
    from app.models.setting import get_setting as _gs2, set_setting as _ss2
    srv_a, srv_b = _Srv2.query.order_by(_Srv2.id).all()[:2]
    for k in ("server_beta_domains",):
        _ss2(k, {})
    db.session.commit()
    ok(betas_mod.domain(srv_b) == "beta.ivinfotech.com" and betas_mod.domain(None) == "beta.ivinfotech.com", "without a setting every server uses the default beta domain")
    r = c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": " *.Beta2.Example-Test.com "}, follow_redirects=True)
    ok(_gs2("server_beta_domains") == {str(srv_b.id): "beta2.example-test.com"} and b"beta2.example-test.com" in r.data,
       "the owner gives a server its own beta domain (typed any way: wildcard, capitals, spaces)")
    ok(betas_mod.domain(srv_b) == "beta2.example-test.com" and betas_mod.domain(srv_a) == "beta.ivinfotech.com",
       "only that server's betas move to the new domain")
    ok(set(betas_mod.domains()) == {"beta.ivinfotech.com", "beta2.example-test.com"}, "the list of beta domains has both")
    ok(betas_mod.is_beta_host("shop.beta2.example-test.com") and betas_mod.is_beta_host("x.beta.ivinfotech.com")
       and not betas_mod.is_beta_host("shop.example-test.com") and not betas_mod.is_beta_host("beta2.example-test.com.evil.org")
       and not betas_mod.is_beta_host("evilbeta2.example-test.com") and not betas_mod.is_beta_host(""), "a beta host must sit under a beta domain (nothing else is ever locked)")
    lv2 = newp.env("live")
    keep_srv = lv2.server_id
    lv2.server_id = srv_b.id
    db.session.commit()
    ok(betas_mod.names(newp, fresh=True)["host"] == f"{newp.slug}.beta2.example-test.com", "a new / rebuilt beta's address follows its live server's beta domain")
    ok(newp.env("beta").managed and betas_mod.names(newp)["host"] == (newp.env("beta").url.split("//")[-1]),
       "a beta that already exists keeps its address when the server's beta domain changes")
    ok(betas_mod.names(newp, server=srv_a)["host"] == f"{newp.slug}.beta.ivinfotech.com" and betas_mod.names(newp, server=None)["host"].endswith(".beta.ivinfotech.com"),
       "names() can be asked for another server / the default")
    lv2.server_id = keep_srv
    db.session.commit()
    r = c.get("/settings")
    ok(b"beta2.example-test.com" in r.data and b"Beta domain for" in r.data, "Settings shows each server's beta domain")
    lk = []
    keep_run3 = remote_mod.run
    remote_mod.run = lambda server, script, timeout=900: (lk.append(script), (0, "CHANGED=1"))[1]
    ok(betas_mod.open_api.__doc__ is not None, "open_api still there")
    bj = Job(project_id=newp.id, kind="beta_lock", state="running", note="t")
    db.session.add(bj)
    db.session.commit()
    bt_env = newp.env("beta")
    keep_url, keep_sid = bt_env.url, bt_env.server_id
    bt_env.url, bt_env.server_id = f"https://{newp.slug}.beta2.example-test.com", srv_b.id
    db.session.commit()
    keep_health2 = deploy_mod.health_ok
    deploy_mod.health_ok = lambda url, auth=None: (True, 401)          # a locked beta answers 401 without the password
    try:
        betas_mod.lock(bt_env, bj)
        locked_ok = True
    except Exception as e:
        locked_ok = False
    ok(locked_ok and any(f"{newp.slug}.beta2.example-test.com" in sc for sc in lk), "a beta under the server's own domain can be locked")
    bt_env.url = "https://shop.not-a-beta.example.org"
    db.session.commit()
    lk.clear()
    try:
        betas_mod.lock(bt_env, bj)
        refused = False
    except deploy_mod.DeployError as e:
        refused = "not a beta address" in str(e)
    ok(refused and not lk, "a site outside the beta domains is never locked")
    bt_env.url, bt_env.server_id = keep_url, keep_sid
    bj.state = "done"
    db.session.commit()
    remote_mod.run = keep_run3
    deploy_mod.health_ok = keep_health2

    # what the owner may type
    for bad, why in (("example.com", "two labels (a whole domain)"), ("beta2", "one word"), ("a b.example.com", "a space"),
                     ("beta2.example.com/x", "a path"), ("beta2.-bad.example.com", "a label starting with -"), ("x" * 70 + ".example.com", "a label over 63 characters")):
        before = _gs2("server_beta_domains")
        c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": bad})
        ok(_gs2("server_beta_domains") == before, f"{why} is refused")
    keep_live_url = newp.env("live").url
    newp.env("live").url = "https://app.shop.example-live.com"
    db.session.commit()
    for bad, why in (("app.shop.example-live.com", "a live site's own address"), ("shop.example-live.com", "a parent of a live site")):
        before = _gs2("server_beta_domains")
        c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": bad})
        ok(_gs2("server_beta_domains") == before, f"{why} is refused as a beta domain")
    # a separate sub-domain below a live site is fine (nothing live sits inside it), so it is accepted
    before = _gs2("server_beta_domains")
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": "x.app.shop.example-live.com"})
    ok(_gs2("server_beta_domains").get(str(srv_b.id)) == "x.app.shop.example-live.com", "a name below a live site is accepted as a beta domain")
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": before.get(str(srv_b.id), "")})
    ok(_gs2("server_beta_domains") == before, "…and the earlier domain is put back")
    newp.env("live").url = keep_live_url
    db.session.commit()
    before = _gs2("server_beta_domains")
    r = c.post(f"/settings/servers/{srv_a.id}/beta-domain", data={"beta_domain": "beta2.example-test.com"}, follow_redirects=True)
    ok(_gs2("server_beta_domains") == before and b"already used by another server" in r.data, "two servers can't share one beta domain")
    r = c.post(f"/settings/servers/{srv_a.id}/beta-domain", data={"beta_domain": "BETA.ivinfotech.com"})
    ok(_gs2("server_beta_domains") == before, "typing the default domain changes nothing")
    ok(dv.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": "beta3.example-test.com"}).status_code == 403, "only the owner can change a beta domain")
    ok(c.post("/settings/servers/9999/beta-domain", data={"beta_domain": "beta3.example-test.com"}).status_code == 404, "unknown server → 404")

    # DNS: the wildcard must lead to the server (the usual reason a new beta "does not answer"). Public DNS is asked directly
    # (app/dnspin.py): the dashboard machine's own resolver answers every *.ivinfotech.com name with loopback.
    from app import dnspin as dnspin_mod
    real_pub, real_srv_addr = dnspin_mod.public_ips, betas_mod._server_addresses
    pub = {"shop.beta2.example-test.com": ["198.51.100.7"], "x.beta.ivinfotech.com": ["198.51.100.8"]}
    dnspin_mod.public_ips = lambda name, *a_, **k_: pub.get(name, [])
    betas_mod._server_addresses = lambda server: {"93.184.216.34"}
    msg = real_dns_problem("shop.beta2.example-test.com", srv_b)
    ok("198.51.100.7" in msg and srv_b.name in msg and "93.184.216.34" in msg and "fix the DNS record" in msg,
       "DNS check says where the address points and where it should")
    pub["shop.beta2.example-test.com"] = ["93.184.216.34"]
    ok(real_dns_problem("shop.beta2.example-test.com", srv_b) == "", "DNS check is quiet when the address leads to the server")
    ok("no DNS record" in real_dns_problem("nope.beta2.example-test.com", srv_b), "DNS check says when there is no record")
    msg = real_dns_problem("x.beta.ivinfotech.com", srv_b)
    ok("another server" in msg and "Rebuild" in msg and "beta2.example-test.com" in msg and "fix the DNS record" not in msg,
       "a beta still under the old wildcard is told to Rebuild, not to repoint the shared wildcard")
    dnspin_mod.public_ips = lambda name, *a_, **k_: None
    ok(real_dns_problem("shop.beta2.example-test.com", srv_b) == "" and real_dns_problem("x", None) == "", "a DNS outage is not reported as a wrong record")
    dnspin_mod.public_ips = lambda name, *a_, **k_: ["198.51.100.7"]
    betas_mod._server_addresses = lambda server: {"127.0.0.1"}
    ok(real_dns_problem("shop.beta2.example-test.com", srv_b) == "", "a loopback / private server address can't be compared, so it is not called wrong")
    betas_mod._server_addresses = real_srv_addr
    ok(betas_mod._server_addresses(type("S", (), {"host": "203.0.113.5"})()) == {"203.0.113.5"}, "an IP address as the server's host is used as it is")

    # the lookups themselves (standard library DNS over UDP) — no network here
    import socket as _sock2
    import struct as _st
    qn = dnspin_mod._question("x.beta2.example-test.com")
    resp = _st.pack(">HHHHHH", 4242, 0x8180, 1, 2, 0, 0) + qn + b"\xc0\x0c" + _st.pack(">HHIH", 5, 1, 300, 4) + b"\x01a\xc0\x0c" \
        + b"\xc0\x0c" + _st.pack(">HHIH", 1, 1, 300, 4) + bytes([93, 184, 216, 34])
    ok(dnspin_mod.parse(resp, 4242) == (0, ["93.184.216.34"]), "a DNS answer with a CNAME and a compressed name is read right")
    ok(dnspin_mod.parse(_st.pack(">HHHHHH", 4242, 0x8183, 1, 0, 0, 0) + qn, 4242) == (3, []), "NXDOMAIN is read right")
    try:
        dnspin_mod.parse(resp, 4243)
        wrong_id = False
    except ValueError:
        wrong_id = True
    ok(wrong_id, "an answer to another question is refused")
    answers = iter([OSError("timeout"), (2, []), (0, ["93.184.216.34"])])

    def fake_ask(name, server, timeout):
        a2 = next(answers)
        if isinstance(a2, Exception):
            raise a2
        return a2
    real_ask = dnspin_mod._ask
    dnspin_mod._ask = fake_ask
    ok(real_pub("x.example-test.com") == ["93.184.216.34"], "the next resolver is asked when one times out or fails (SERVFAIL)")
    answers = iter([(3, []), (0, ["1.2.3.4"])])
    ok(real_pub("nope.example-test.com") == [], "NXDOMAIN from a resolver is an answer: no such name")
    answers = iter([OSError("t"), OSError("t"), OSError("t")])
    ok(real_pub("x.example-test.com") is None, "when nobody answers nothing is known (None)")
    dnspin_mod._ask = real_ask

    # a beta under a server's own domain is reached at the address public DNS gives; other names are looked up as before
    dnspin_mod.public_ips = lambda name, *a_, **k_: ["93.184.216.34"] if name.endswith(".beta2.example-test.com") else None
    ctx_pin = deploy_mod.lookup_for("https://x.beta2.example-test.com/login")
    with ctx_pin:
        pinned_to = _sock2.getaddrinfo("x.beta2.example-test.com", 443, type=_sock2.SOCK_STREAM)[0][4][0]
    ok(pinned_to == "93.184.216.34" and getattr(dnspin_mod._local, "pins", None) is None, "a beta under a server's own domain is reached at the public DNS address, only inside the check")
    ok(type(deploy_mod.lookup_for("https://x.beta.ivinfotech.com/")).__name__ == "nullcontext" and type(deploy_mod.lookup_for("https://pawcount.com/")).__name__ == "nullcontext",
       "betas under the default domain and live sites are looked up as before")
    dnspin_mod.public_ips = lambda name, *a_, **k_: None
    ok(type(deploy_mod.lookup_for("https://x.beta2.example-test.com/")).__name__ == "nullcontext", "no public answer → the normal lookup is used")
    dnspin_mod.public_ips = real_pub

    # the DNS mistake is caught before Claude starts, and named when the beta does not answer
    spawned = len(cc_setup)
    betas_mod.dns_problem = lambda host, server: f"{host} points to 198.51.100.7, but {server.name} is {server.host} — fix the DNS record"
    db.session.refresh(newp)
    newp.env("live").server_id = srv_b.id
    db.session.commit()
    c.post(f"/projects/{newp.id}/jobs/beta_setup")
    jd = Job.query.order_by(Job.id.desc()).first()
    ok(jd.kind == "beta_setup" and jd.state == "failed" and "198.51.100.7" in jd.note and len(cc_setup) == spawned,
       "a beta whose DNS points elsewhere stops before Claude is started (no cost)")
    keep_health = deploy_mod.health_ok
    deploy_mod.health_ok = lambda url, auth=None: (False, 0)
    smoke_job = Job(project_id=newp.id, kind="beta_deploy", state="running", note="t")
    db.session.add(smoke_job)
    db.session.commit()
    ok("does not answer (no answer)" in betas_mod._smoke("https://x.beta2.example-test.com", smoke_job, None, srv_b)
       and "198.51.100.7" in betas_mod._smoke("https://x.beta2.example-test.com", smoke_job, None, srv_b), "'does not answer' now names the DNS problem")
    betas_mod.dns_problem = lambda host, server: ""
    ok(betas_mod._smoke("https://x.beta2.example-test.com", smoke_job, None, srv_b) == "the beta address does not answer (no answer)", "without a DNS problem the message is as before")
    deploy_mod.health_ok = keep_health
    smoke_job.state = "done"
    newp.env("live").server_id = keep_srv
    db.session.commit()

    # back to the default; removing a server drops its domain (an id can be reused)
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": ""})
    ok(_gs2("server_beta_domains") == {} and betas_mod.domain(srv_b) == "beta.ivinfotech.com", "an empty value puts the server back on the default domain")
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": "beta2.example-test.com"})
    spare = _Srv2(name="spare", host="203.0.113.77", port=22, ssh_user="deploy")
    db.session.add(spare)
    db.session.commit()
    c.post(f"/settings/servers/{spare.id}/beta-domain", data={"beta_domain": "beta9.example-test.com"})
    spare_id = spare.id
    ok(_gs2("server_beta_domains").get(str(spare_id)) == "beta9.example-test.com", "a third server gets its own domain")
    c.post(f"/settings/servers/{spare_id}/delete")
    ok(str(spare_id) not in (_gs2("server_beta_domains") or {}) and _gs2("server_beta_domains").get(str(srv_b.id)) == "beta2.example-test.com",
       "removing a server removes only its own beta domain")
    betas_mod.dns_problem = lambda host, server: ""

    # a beta made under a server's own domain keeps working when that domain is changed / cleared (its website is still there)
    bta = newp.env("beta")
    keep_beta = (bta.url, bta.server_id, bta.managed)
    host2 = f"{newp.slug}.beta2.example-test.com"
    bta.url, bta.server_id, bta.managed = f"https://{host2}", srv_b.id, True
    newp.env("live").server_id = srv_b.id                      # the project's live site is on the server with its own beta domain
    db.session.commit()
    ok(betas_mod.names(newp)["host"] == host2 and betas_mod.is_beta_host(host2), "a beta under the server's own domain keeps its address")
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": "beta3.example-test.com"})
    ok(_gs2("server_beta_domains_legacy") == ["beta2.example-test.com"] and betas_mod.is_beta_host(host2) and betas_mod.names(newp)["host"] == host2,
       "changing the domain keeps the old one known while a beta still uses it")
    ok(betas_mod.names(newp, fresh=True)["host"] == f"{newp.slug}.beta3.example-test.com", "only a rebuild (fresh) moves the beta to the new domain")
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": ""})
    ok("beta2.example-test.com" in _gs2("server_beta_domains_legacy") and betas_mod.names(newp)["host"] == host2 and "beta3.example-test.com" not in _gs2("server_beta_domains_legacy"),
       "clearing the domain doesn't strand the beta either (and the unused new domain is not remembered)")
    lk2, keep_run4, keep_health4 = [], remote_mod.run, deploy_mod.health_ok
    remote_mod.run = lambda server, script, timeout=900: (lk2.append(script), (0, "CHANGED=1"))[1]
    deploy_mod.health_ok = lambda url, auth=None: (True, 401)
    lj = Job(project_id=newp.id, kind="beta_lock", state="running", note="t")
    db.session.add(lj)
    db.session.commit()
    betas_mod.lock(bta, lj)
    ok(any(host2 in sc for sc in lk2), "a beta under a retired domain can still be locked")
    lj.state = "done"
    db.session.commit()
    remote_mod.run, deploy_mod.health_ok = keep_run4, keep_health4
    bta.url = f"https://{newp.slug}.beta.ivinfotech.com"          # as if it was rebuilt under the default domain
    db.session.commit()
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": "beta4.example-test.com"})
    ok(_gs2("server_beta_domains_legacy") == [], "a retired domain is forgotten once no beta uses it")
    bta.url = "https://a$(id).beta.ivinfotech.com"
    db.session.commit()
    nh = betas_mod.names(newp)["host"]
    ok("$" not in nh and "(" not in nh and nh.startswith(newp.slug + "."), "a strange stored beta address is never used as the host (it goes into shell scripts)")

    # an emptied "Beta address" in Project details leaves a dashboard-made beta where its website is
    bta.url, bta.managed, bta.server_id = f"https://{host2}", True, srv_b.id
    db.session.commit()
    c.post(f"/projects/{newp.id}/details", data={"name": newp.name, "client": newp.client_name or "Client", "live_url": newp.env("live").url,
                                                 "beta_url": "", "tech": "Laravel", "host_type": "vps", "repo": newp.github_repo or "", "active": "1"})
    db.session.refresh(bta)
    ok(bta.url == f"https://{host2}", "emptying the beta address does not re-address a beta that already exists")
    c.post(f"/projects/{newp.id}/details", data={"name": newp.name, "client": newp.client_name or "Client", "live_url": newp.env("live").url,
                                                 "beta_url": "https://elsewhere.beta.ivinfotech.com", "tech": "Laravel", "host_type": "vps", "repo": newp.github_repo or "", "active": "1"})
    db.session.refresh(bta)
    ok(bta.url == f"https://{host2}", "a posted address (e.g. from a form opened before a rebuild) does not move a dashboard-made beta either")

    # a rebuild (beta_setup) alone sees the new address; every other tool follows the beta's recorded one
    from app import beta_tools as _bt2
    bta.url, bta.managed = f"https://{newp.slug}.beta.ivinfotech.com", True
    newp.env("live").server_id = srv_b.id
    db.session.commit()
    sj = Job(project_id=newp.id, kind="beta_setup", state="running", note="t")
    dj = Job(project_id=newp.id, kind="beta_deploy", state="running", note="t")
    db.session.add_all([sj, dj])
    db.session.commit()
    new_host = f"{newp.slug}.beta4.example-test.com"
    ok(_bt2._ctx(sj, fresh=True)[3]["host"] == new_host and _bt2._ctx(sj)[3]["host"] == f"{newp.slug}.beta.ivinfotech.com"
       and _bt2._ctx(dj, fresh=True)[3]["host"] == f"{newp.slug}.beta.ivinfotech.com",
       "only status / make_website of a beta_setup job use the new address; the other tools follow the recorded one")
    keep_dp, keep_su = bta.deploy_path, bta.site_user
    bta.deploy_path, bta.site_user = f"/home/{newp.slug}.beta.ivinfotech.com/public_html", "betauser1"
    newp.beta_recipe = "echo old steps"
    db.session.commit()
    ok(_bt2._beta_ready(bta) is bta, "a beta whose folder belongs to its address is ready for the tools")
    bta.deploy_path = "/home/some-other-site.example.org/public_html"
    try:
        _bt2._beta_ready(bta)
        mismatch = False
    except _bt2.ToolError as e:
        mismatch = "call make_website first" in str(e)
    ok(mismatch, "a beta whose folder does not belong to its address is refused by every tool but make_website")
    bta.deploy_path = f"/home/{newp.slug}.beta.ivinfotech.com/public_html"
    db.session.commit()
    keep_run5, keep_health5 = remote_mod.run, deploy_mod.health_ok
    remote_mod.run = setup_run
    deploy_mod.health_ok = lambda url, auth=None: (True, 401)
    msg_mw, err_mw = _bt2.call(sj, "make_website", {})
    remote_mod.run, deploy_mod.health_ok = keep_run5, keep_health5
    db.session.refresh(bta)
    db.session.refresh(newp)
    ok(not err_mw and bta.url == f"https://{new_host}" and bta.deploy_path == f"/home/{new_host}/public_html" and bta.managed, "a rebuild's make_website moves the beta to the new address")
    ok(newp.beta_recipe == "" and "The old website is still on the server" in (db.session.get(Job, sj.id).output or "")
       and ActivityLog.query.filter_by(action="Beta moved").count() == 1, "the old website is written down, and the old steps are dropped so Claude must save new ones")
    bta.deploy_path, bta.site_user = keep_dp, keep_su
    sj.state = dj.state = "done"
    newp.env("live").server_id = keep_srv
    bta.url, bta.server_id, bta.managed = keep_beta
    db.session.commit()
    c.post(f"/settings/servers/{srv_b.id}/beta-domain", data={"beta_domain": ""})
    ok(_gs2("server_beta_domains") == {} and _gs2("server_beta_domains_legacy") == [], "beta-domain test data cleaned up")

    # owner can't be edited / switched off from the users list
    ok(c.post(f"/users/{owner.id}/access", data={"on": "0"}).status_code == 403, "owner account can't be turned off from the list")

    ok(ActivityLog.query.filter_by(action="Sign in").count() >= 5, "sign-ins are logged")
    ok(ActivityLog.query.filter_by(action="Sign-in locked").count() == 1, "lock is logged")

    # the owner's Claude terminal (2026-12-12): owner login only (no authenticator code, owner's call), one at a time
    import json
    from app import terminal as term_mod, jobs as jobs_mod, workspace as ws_mod
    tp = Project(name="Term", slug="term-test", client_name="T", tech_stack=[], host_type="vps")
    db.session.add(tp)
    db.session.commit()
    keep_t = (term_mod.run_helper, term_mod.unit_active, term_mod.LAST_TMPL)
    seen = {}
    live_ports = set()
    seen["all"] = []
    def fake_helper(*args):
        seen["args"] = args
        seen["all"].append(args)
        if args[0] == "start":
            live_ports.add(int(args[-1]))
        elif args[0] == "stop":
            live_ports.discard(int(args[1]))
        return 0, "started"
    term_mod.run_helper = fake_helper
    term_mod.unit_active = lambda port=7681: port in live_ports
    term_mod.LAST_TMPL = os.path.join(TMP, "term-last-{slug}.json")
    ok(app.test_client().get(f"/projects/{tp.id}/terminal").status_code in (302, 401), "terminal page needs a login")
    ok(c.get(f"/projects/{tp.id}/terminal").status_code == 302 and b"Claude" in c.get(f"/projects/{tp.id}").data
       and b'id="composer"' not in c.get(f"/projects/{tp.id}").data, "the project page has the Claude terminal tab and no dashboard chat")
    ok(app.test_client().post(f"/projects/{tp.id}/terminal/start").status_code in (302, 400, 401), "nobody without a login can open the terminal")
    ok(term_mod.state() is None, "no terminal is open before the owner asks")
    idle_pg = c.get(f"/projects/{tp.id}").data
    ok(b'data-panel="chat" data-idle="1"' in idle_pg and b'id="tstart-form"' in idle_pg and b'class="tstart"' not in idle_pg and b"Recent activity on Term" in idle_pg,
       "no terminal yet: the Claude tab shows the idle card with recent activity and a hidden start form (the Open terminal button is the dock button), not the big box")
    c.post(f"/projects/{tp.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.9"})
    st_t = term_mod.state()
    ok(st_t is not None and st_t["project_id"] == tp.id and len(st_t["token"]) == 48, "the right code opens the terminal and remembers it")
    ok(seen["args"][0] == "start" and st_t["token"] in seen["args"] and "203.0.113.9" in seen["args"]
       and any("term-test" in a_ for a_ in seen["args"]), "the root helper is asked to start, for the owner's address and this project's folder only")
    ok("terminal is open" in jobs_mod.busy_reason(tp.id), "while the terminal is open nothing else starts Claude on that project")
    _run_pg = c.get(f"/projects/{tp.id}").data
    ok(b'id="tchat"' in _run_pg and b'data-view="chat"' in _run_pg and b"chat-live.js" in _run_pg and b"/chat/poll" in _run_pg and b"chat-demo.js" not in _run_pg, "with the terminal open the panel has the Terminal | Chat toggle and the chat view (preview)")
    ok(b'data-panel="chat" data-idle="1"' not in c.get(f"/projects/{tp.id}").data and b'id="tstart-form"' not in c.get(f"/projects/{tp.id}").data,
       "with the terminal open the Claude tab shows it (no idle card, no start form)")
    ok(c.get(f"/projects/{tp.id}").data.count(b"/term/" + st_t["token"].encode()) >= 1, "the project page shows the terminal for the open session")
    import io
    up = c.post(f"/projects/{tp.id}/terminal/upload", data={"file": (io.BytesIO(b"\x89PNG fake"), "../my shot.png")}, content_type="multipart/form-data")
    up_path = (up.get_json() or {}).get("path", "")
    ok(up.status_code == 200 and up_path.endswith("-my_shot.png") and "/.shots/terminal/" in up_path and ".." not in up_path
       and os.path.isfile(up_path), "a picture given in the terminal page is stored under a cleaned, unique name")
    ok(app.test_client().post(f"/projects/{tp.id}/terminal/upload", data={"file": (io.BytesIO(b"x"), "a.png")}, content_type="multipart/form-data").status_code in (302, 400, 401),
       "nobody without a login can upload to the terminal")
    c.post(f"/projects/{tp.id}/terminal/start", data={})
    ok(term_mod.state()["token"] == st_t["token"], "a second terminal cannot be opened on top of the first")
    # several projects can have a terminal at the same time, each on its own port (owner 2026-12-14)
    tp2 = Project(name="Term two", slug="term-test-2", client_name="T", tech_stack=[], host_type="vps")
    db.session.add(tp2)
    db.session.commit()
    c.post(f"/projects/{tp2.id}/terminal/start", data={})
    st2 = term_mod.open_for(tp2.id)
    ok(st2 is not None and st2["port"] == st_t["port"] + 1 and term_mod.open_for(tp.id)["token"] == st_t["token"]
       and seen["all"][-1][-1] == str(st2["port"]), "a second project gets its own terminal on the next port; the first one stays")
    ok(f":{st2['port']}/term/{st2['token']}/".encode() in c.get(f"/projects/{tp2.id}").data and
       f":{st_t['port']}/term/{st_t['token']}/".encode() in c.get(f"/projects/{tp.id}").data, "each project's tab shows its own terminal")
    c.post(f"/projects/{tp2.id}/terminal/stop", data={})
    ok(seen["all"][-1] == ("stop", str(st2["port"])), "closing one terminal stops only that one's port")
    ok(term_mod.open_for(tp2.id) is None and term_mod.open_for(tp.id) is not None, "and the other keeps running")
    # at the limit: a clear message
    extra = []
    for n in range(4):
        px = Project(name=f"Term x{n}", slug=f"term-test-x{n}", client_name="T", tech_stack=[], host_type="vps")
        db.session.add(px)
        extra.append(px)
    db.session.commit()
    for px in extra[:3]:
        c.post(f"/projects/{px.id}/terminal/start", data={})
    ok(len(term_mod.sessions()) == term_mod.MAX_TERMINALS, "up to four terminals can be open at once")
    c.post(f"/projects/{extra[3].id}/terminal/start", data={})
    ok(term_mod.open_for(extra[3].id) is None, "a fifth one is refused")
    for px in [tp2] + extra:
        rec = term_mod.open_for(px.id)
        if rec: term_mod.finish(rec)
    st_t = term_mod.open_for(tp.id)
    # switching the Claude account: closes the terminal, opens it again (new token), the chat's session is kept
    flag_t = [True]
    def fake_helper2(*args):
        seen.setdefault("calls", []).append(args[0])
        flag_t[0] = args[0] == "start"
        return 0, "ok"
    term_mod.run_helper, term_mod.unit_active = fake_helper2, (lambda port=7681: flag_t[0] and port == 7681)
    seen["calls"] = []
    c.post(f"/projects/{tp.id}/terminal/switch", data={})
    st_sw = term_mod.state()
    ok(seen["calls"] == ["stop", "start"] and st_sw is not None and st_sw["token"] != st_t["token"] and st_sw["project_id"] == tp.id,
       "switching the Claude account closes the terminal and opens it again for the same project")
    st_t = st_sw
    term_mod.run_helper, term_mod.unit_active = fake_helper, (lambda port=7681: True)
    # the owner's network changes while the terminal is open: the page's ping moves the firewall to the new address, the session stays
    seen["calls"] = []
    def fake_helper3(*args):
        seen["calls"].append(args)
        return 0, "allowed"
    term_mod.run_helper = fake_helper3
    old_ip = term_mod.state()["ip"]
    r_same = c.post(f"/projects/{tp.id}/terminal/ping", data={}, environ_overrides={"REMOTE_ADDR": old_ip}).get_json()
    ok(r_same["ok"] and r_same["changed"] is False and seen["calls"] == [], "the ping from the same address changes nothing")
    r_new = c.post(f"/projects/{tp.id}/terminal/ping", data={}, environ_overrides={"REMOTE_ADDR": "198.51.100.7"}).get_json()
    ok(r_new["changed"] is True and seen["calls"] == [("allow", "198.51.100.7", old_ip)] and term_mod.state()["ip"] == "198.51.100.7"
       and term_mod.state()["token"] == st_t["token"], "a new address is let through the firewall and the same terminal carries on")
    seen["calls"] = []
    r_back = c.post(f"/projects/{tp.id}/terminal/ping", data={}, environ_overrides={"REMOTE_ADDR": old_ip}).get_json()
    ok(r_back["changed"] is False and seen["calls"] == [], "the first device is still allowed when a second one is used (no ping-pong between two devices)")
    ok(app.test_client().post(f"/projects/{tp.id}/terminal/ping").status_code in (302, 400, 401), "nobody without a login can ping the terminal")
    term_mod.run_helper = fake_helper
    sid_new = "11111111-2222-3333-4444-555555555555"
    with open(term_mod.LAST_TMPL.format(slug=ws_mod.root_for(tp).name), "w") as f_:
        json.dump({"cwd": str(ws_mod.root_for(tp)), "sid": sid_new, "at": int(time.time()) + 5}, f_)
    st_t["at"] = time.time() - 60
    term_mod.set_setting(term_mod.KEY, {str(tp.id): st_t})
    db.session.commit()
    term_mod.unit_active = lambda port=7681: False
    term_mod.unit_gone = lambda port=7681: True            # (this server's real terminal on 7681 may be running: the test says "ended" itself)
    ok(term_mod.state() is None and db.session.get(Project, tp.id).cc_session_id == sid_new,
       "when the terminal ends, the project's chat carries on from the session the terminal left")
    try:
        term_mod.start_command(tp, None, "not-an-ip", "a" * 48)
        bad_ip = False
    except term_mod.TerminalError:
        bad_ip = True
    ok(bad_ip and not term_mod.open_for(tp.id), "an unreadable address is refused before anything is run")
    # live has edits that GitHub does not have: warned before / while the terminal is open, fresh look when it is opened (owner 2026-12-17)
    from app import livesync as _ls
    _lp = Project(name="Live Warn", slug="live-warn", client_name="T", tech_stack=[], host_type="vps", github_repo="company-org/new-crm", default_branch="main")
    db.session.add(_lp); db.session.commit()
    _lenv = Environment(project_id=_lp.id, kind="live", url="https://lw.example.com", branch="main", server_id=s1.id if "s1" in dir() else None, deploy_path="/home/lw/public_html")
    db.session.add(_lenv); db.session.commit()
    _lenv.server_id = db.session.query(Server).first().id; db.session.commit()
    _pg = c.get(f"/projects/{_lp.id}").data
    ok(b'class="live-warn"' not in _pg, "no warning while live has not been compared or is clean")
    _lenv.drift = {"fetch_ok": True, "files": ["a.php", "b.php"], "new": ["c.php"], "ahead": 1, "behind": 0, "head": "x"}; db.session.commit()
    _pg = c.get(f"/projects/{_lp.id}").data
    ok(_pg.count(b'class="live-warn"') >= 1 and b"3 files that are not on GitHub" in _pg and b"1 commit that is not pushed" in _pg and b'data-open="dlg-livepush"' in _pg,
       "the idle terminal card warns: live has 3 files not on GitHub and 1 commit not pushed, with a Commit & push button")
    _lenv.drift = {"fetch_ok": True, "files": [], "new": [], "ahead": 0, "behind": 2, "head": "x"}; db.session.commit()
    ok(b'class="live-warn"' not in c.get(f"/projects/{_lp.id}").data, "live clean (only behind GitHub): no warning")
    _ls_keep = _ls.refresh
    _ls.refresh = lambda p_: {"head": "x", "ahead": 0, "behind": 0, "fetch_ok": True, "files": ["m.php"], "new": ["n.php", "o.php"]}
    r = c.post(f"/projects/{_lp.id}/terminal/start", data={}, follow_redirects=True)
    ok(b"Live has 3 files not on GitHub" in r.data and b"Claude starts from older code" in r.data, "opening the terminal looks at live right then and says so when it has edits GitHub lacks")
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    def _boom(p_): raise RuntimeError("ssh down")
    _ls.refresh = _boom
    r = c.post(f"/projects/{_lp.id}/terminal/start", data={}, follow_redirects=True)
    ok(r.status_code == 200 and b"not on GitHub" not in r.data, "an unreachable live server never stops the terminal from opening")
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    _ls.refresh = _ls_keep
    # the chat shows Markdown tables as tables (owner 2026-12-17: they showed as one paragraph of | and ---)
    import subprocess as _sp
    _node = "/opt/aidash-node/bin/node"
    if os.path.exists(_node):
        _js = ("const fs=require('fs');const src=fs.readFileSync(process.argv[1],'utf8');const a=src.indexOf('function esc'),b=src.indexOf('/* \"> **Summary**\"');eval(src.slice(a,b)+';globalThis.md=md;');"
               "const h=md('Intro\\n\\n| Kya | Line |\\n|---|--:|\\n| a <b>x</b> | **9** |\\n| b | 2 |\\n\\nafter');"
               "const p=md('use a | b here\\nnext');console.log(JSON.stringify({h:h,p:p}));")
        _o = json.loads(_sp.run([_node, "-e", _js, os.path.join(os.path.dirname(__file__), "..", "app", "static", "js", "chat.js")], capture_output=True, text=True, timeout=30).stdout or "{}")
        ok(_o.get("h", "").count("<table>") == 1 and _o["h"].count("<tr>") == 3 and '<th class="al-r">Line</th>' in _o["h"] and "<strong>9</strong>" in _o["h"] and "|---" not in _o["h"] and "<p>after</p>" in _o["h"],
           "the chat renders a Markdown table as a table (header, aligned column, bold inside cells) and keeps the text around it")
        ok("&lt;b&gt;x&lt;/b&gt;" in _o["h"] and "<b>x" not in _o["h"], "text inside table cells is escaped (no HTML from the model gets through)")
        ok(_o.get("p") == "<p>use a | b here next</p>", "a sentence with a single | stays an ordinary paragraph")
    # FILE MANAGER (owner 2026-12-17): the real scripts run on a temp tree here; routes use them through a local runner instead of SSH
    import subprocess as _sp
    from app import files as _fm, remote as _rm
    _fr = _tf.mkdtemp(); _out = _tf.mkdtemp()
    os.makedirs(os.path.join(_fr, "app", "Http")); os.makedirs(os.path.join(_fr, "uploads")); os.makedirs(os.path.join(_fr, "empty"))
    open(os.path.join(_fr, "index.php"), "w").write("<?php echo 'hi';\n")
    open(os.path.join(_fr, ".env"), "w").write("DB_PASSWORD=topsecret\n")
    open(os.path.join(_fr, ".env.example"), "w").write("DB_PASSWORD=\n")
    open(os.path.join(_fr, "my 'quoted' $name.txt"), "w").write("odd name ok\n")
    open(os.path.join(_fr, "app", "Http", "C.php"), "wb").write(b"x" * 10)
    open(os.path.join(_fr, "logo.png"), "wb").write(b"\x89PNG\r\n\x1a\n" + b"\0" * 50)
    open(os.path.join(_fr, "big.log"), "w").write("line\n" * 120000)                      # 600 KB: bigger than the view limit
    open(os.path.join(_fr, "hindi.txt"), "w", encoding="utf-8").write("नमस्ते duniya\n")
    open(os.path.join(_out, "outside-secret.txt"), "w").write("must never be shown")
    os.symlink(_out, os.path.join(_fr, "escape"))                                          # a link out of the live folder
    os.symlink(os.path.join(_out, "outside-secret.txt"), os.path.join(_fr, "escape.txt"))
    os.symlink(os.path.join(_fr, ".env"), os.path.join(_fr, "innocent.txt"))              # a harmless name that points at a secret inside
    os.symlink(os.path.join(_fr, "app"), os.path.join(_fr, "applink"))                    # a link that stays inside
    def _local_run(server, script, timeout=60, limit=8_000_000):
        r = _sp.run(["bash", "-se"], input=script.encode(), capture_output=True, timeout=timeout); return r.returncode, r.stdout[:limit], r.stderr[-300:]
    def _local_popen(server, script):
        pr = _sp.Popen(["bash", "-se"], stdin=_sp.PIPE, stdout=_sp.PIPE, stderr=_sp.DEVNULL); pr.stdin.write(script.encode()); pr.stdin.close(); return pr
    _srv = db.session.query(Server).first()
    _ld = _fm.list_dir(_srv, _fr, "", run=_local_run)
    _names = [e["name"] for e in _ld["entries"]]
    ok(_names[:5] == ["app", "applink", "empty", "escape", "uploads"] and _ld["total"] == len(_names) and all(e["dir"] for e in _ld["entries"][:5]), "the live folder is listed folders first, then files, A-Z, with the real count")
    _byn = {e["name"]: e for e in _ld["entries"]}
    ok(_byn[".env"]["secret"] and not _byn[".env.example"]["secret"] and _byn["logo.png"]["image"] and _byn["index.php"]["size"] == 17, "secrets are marked, .env.example is not, pictures are recognised, sizes are given")
    ok("my 'quoted' $name.txt" in _byn and _fm.list_dir(_srv, _fr, "app", run=_local_run)["entries"][0]["name"] == "Http", "odd file names (spaces, quotes, $) survive, and a sub folder opens")
    for bad in ("../x", "app/../../x", "/etc/passwd", "a//b", "./a", "app/\x00x"):
        try:
            _fm.clean_rel(bad); _ok_bad = False
        except _fm.FileError:
            _ok_bad = True
        ok(_ok_bad or bad == "/etc/passwd", f"path refused before it reaches the server: {bad!r}") if bad != "/etc/passwd" else None
    ok(_fm.clean_rel("/etc/passwd") == "etc/passwd", "an absolute path is only ever read as relative to the live folder")
    for rel_, why_ in (("escape", "outside"), ("escape/outside-secret.txt", "outside"), ("escape.txt", "outside"), ("nothere", "does not exist")):
        try:
            (_fm.list_dir if rel_ == "escape" or rel_ == "nothere" else _fm.view)(_srv, _fr, rel_, run=_local_run); _e = ""
        except _fm.FileError as e:
            _e = str(e)
        ok(why_ in _e, f"a link out of the folder / a missing path is refused on the server: {rel_}")
    _v = _fm.view(_srv, _fr, "index.php", run=_local_run)
    ok(_v["text"] == "<?php echo 'hi';\n" and not _v["binary"] and not _v["truncated"] and _v["size"] == 17, "a text file is viewed")
    ok(_fm.view(_srv, _fr, "hindi.txt", run=_local_run)["text"].startswith("नमस्ते"), "UTF-8 (Hindi) text is shown properly")
    _vb = _fm.view(_srv, _fr, "big.log", run=_local_run)
    ok(_vb["truncated"] and len(_vb["text"]) == _fm.MAX_VIEW, "a big text file is cut at the view limit and says so")
    ok(_fm.view(_srv, _fr, "logo.png", run=_local_run)["binary"], "a binary file is not shown as text")
    for rel_ in (".env", "innocent.txt"):
        try:
            _fm.view(_srv, _fr, rel_, run=_local_run); _e = ""
        except _fm.FileError as e:
            _e = str(e)
        ok("secrets" in _e, f"a secret file is never shown, even through a harmless-looking link: {rel_}")
    try:
        _fm.open_download(_srv, _fr, "innocent.txt", run=_local_run, popen=_local_popen); _e = ""
    except _fm.FileError as e:
        _e = str(e)
    ok("secrets" in _e, "and never downloaded")
    _pr, _sz, _nm, _mi, _img = _fm.open_download(_srv, _fr, "app/Http/C.php", run=_local_run, popen=_local_popen)
    _bytes = _pr.stdout.read(); _pr.wait()
    ok(_bytes == b"x" * 10 and _sz == 10 and _nm == "C.php" and not _img, "a download streams exactly the file's bytes")
    ok(_fm.view(_srv, _fr, "applink/Http/C.php", run=_local_run)["size"] == 10, "a link that stays inside the live folder works")
    # routes
    _lenv.deploy_path = _fr; _lenv.server_id = _srv.id; db.session.commit()
    _rm_keep = (_rm.run_bytes, _rm.popen_script); _rm.run_bytes, _rm.popen_script = _local_run, _local_popen
    _fu = f"/projects/{_lp.id}/files"
    _j = c.get(_fu + "/list").get_json()
    ok(_j["root"] == _fr and any(e["name"] == "index.php" for e in _j["entries"]), "owner: the Files list route returns the live folder")
    ok(dv.get(_fu + "/list").status_code == 403 and dv.get(_fu + "/download?path=index.php").status_code == 403 and app.test_client().get(_fu + "/list").status_code in (302, 401), "a developer or nobody cannot use the file manager")
    ok(c.get(_fu + "/list?path=escape").status_code == 400 and c.get(_fu + "/list?path=../etc").status_code == 400, "the route refuses a link out of the folder and '..'")
    _d = c.get(_fu + "/download?path=app/Http/C.php")
    ok(_d.status_code == 200 and _d.data == b"x" * 10 and "attachment" in _d.headers["Content-Disposition"] and _d.headers["X-Content-Type-Options"] == "nosniff" and "sandbox" in _d.headers["Content-Security-Policy"],
       "download: the bytes, as an attachment, with nosniff and a sandbox policy")
    _di = c.get(_fu + "/download?path=logo.png&inline=1")
    ok(_di.status_code == 200 and "inline" in _di.headers["Content-Disposition"] and _di.mimetype == "image/png", "a plain picture can be shown inline")
    open(os.path.join(_fr, "x.svg"), "w").write("<svg onload=alert(1)/>")
    _ds = c.get(_fu + "/download?path=x.svg&inline=1")
    ok("attachment" in _ds.headers["Content-Disposition"] and _ds.mimetype != "image/svg+xml", "an SVG is never shown inline (it could run a script)")
    ok(c.get(_fu + "/download?path=.env").status_code == 400, "the route refuses a secret file")
    ok(c.get(_fu + "/view?path=index.php").get_json()["text"].startswith("<?php"), "the view route returns the text")
    ok(db.session.query(ActivityLog).filter(ActivityLog.action.in_(["File downloaded", "File viewed"])).count() >= 3, "views and downloads are written to the activity log")
    _pg = c.get(f"/projects/{_lp.id}").data
    ok(b'data-tab="files"' in _pg and b'id="fm"' in _pg and b">History<" in _pg and b">Deploys<" not in _pg and b'data-tab="apps"' in _pg and b"Look for apps in the repo" in _pg,
       "the project page has a Files tab with the file manager, the Deploys tab is now History, and the owner always has the Apps tab (its scan button is the only way to find an app)")
    ok(b"Nothing has run yet" in _pg and b"No deployments yet" not in _pg, "History shows a clear empty state instead of an empty 'Deployments' list")
    _lenv.deploy_path = None; db.session.commit()
    ok("Connect the project" in c.get(_fu + "/list").get_json()["error"], "a project that is not connected to its server explains what to do")
    _rm.run_bytes, _rm.popen_script = _rm_keep
    import re as _re2
    _rb = open(os.path.join(os.path.dirname(__file__), "..", "deploy", "default-runbook.md")).read()
    ok(len(_rb) < 5000 and "DEFAULTS, a way of working" in _rb and "words in this terminal always come first" in _rb and "Live me karun ya preview banau" in _rb and "Live ka database use karun ya copy banau" in _rb
       and "IV CRM me backup lun" in _rb and "not as a dump on this VPS" in _rb and "Keep it afterwards" in _rb and "aidash-term site-ensure <address>" in _rb and "aidash-term preview <slug>" in _rb and "aidash-term preview-clear <slug>" in _rb and "aidash-term app-change <slug> <branch> <app-folder>" in _rb
       and "If Claude Code blocks a command" in _rb and "MEMORY.md" in _rb and "git revert" in _rb and "Live = GitHub = developer's local" in _rb and "Open preview" in _rb and "Apps** tab" in _rb,
       "the default runbook is short (under 5000 characters) and says it the owner's way: his words first, ask live-or-preview once, live DB or copy, IV CRM backup only if he agrees, a fixed preview address that is kept, announce the preview")
    # a project that just arrived from GitHub has no workspace folder: the terminal clones it first (owner 2026-12-17: "folder is not a project checkout")
    _cl = Project(name="Clone me", slug="term-clone", client_name="T", tech_stack=[], host_type="vps", github_repo="company-org/new-crm", default_branch="main")
    _nr = Project(name="No repo", slug="term-norepo", client_name="T", tech_stack=[], host_type="vps")
    db.session.add_all([_cl, _nr]); db.session.commit()
    _root = ws_mod.root_for(_cl)
    _tries = []
    def _helper_needs_folder(*args):
        _tries.append(args[0])
        if args[0] == "start" and not os.path.isdir(os.path.join(args[4], ".git")):          # args: start token addr config cwd session port
            return 1, "aidash-term: folder is not a project checkout"
        return 0, "started"
    term_mod.run_helper = _helper_needs_folder
    ok(not _root.exists(), "the new project has no workspace folder yet")
    _owner = User.query.filter_by(role="owner").first()
    _s = term_mod.start(_cl, _owner, None, "203.0.113.9")
    ok(_s["project_id"] == _cl.id and (_root / ".git").exists() and (_root / "README.md").exists() and _tries.count("start") == 2,
       "the helper refused the missing folder, the dashboard cloned the repo and the terminal started on the second try")
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    _marker = _root / "my-local-note.txt"; _marker.write_text("keep me")
    _tries.clear(); term_mod.start(_cl, _owner, None, "203.0.113.9")
    ok(_marker.read_text() == "keep me" and _tries.count("start") == 1, "an existing checkout is never touched or re-cloned")
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    try:
        term_mod.start(_nr, _owner, None, "203.0.113.9"); _e = ""
    except term_mod.TerminalError as e:
        _e = str(e)
    ok("no GitHub repo" in _e and "not on this server yet" in _e, "a project without a GitHub repo gets a clear message instead of a crash")
    _odd = Project(name="Odd", slug="term-odd", client_name="T", tech_stack=[], host_type="vps", github_repo="company-org/new-crm")
    db.session.add(_odd); db.session.commit()
    _odd_root = ws_mod.root_for(_odd); _odd_root.mkdir(); (_odd_root / "x.txt").write_text("something else")
    try:
        term_mod.start(_odd, _owner, None, "203.0.113.9"); _e = ""
    except term_mod.TerminalError as e:
        _e = str(e)
    ok("not a git checkout" in _e and (_odd_root / "x.txt").read_text() == "something else", "a folder that holds something else is left alone and explained")
    term_mod.run_helper, term_mod.unit_active, term_mod.LAST_TMPL = keep_t

    # retiring the old flow (owner 2026-12-14): the old buttons / tiles / tab can be hidden per project with one setting, and shown again
    page_old = c.get(f"/projects/{tp.id}").data
    ok(b'<span class="lbl">Go Live</span>' in page_old and b'data-tab="changes"' in page_old and b"waiting approval" in page_old,
       "by default the old flow's buttons, tiles and Changes tab are still on the project page")
    term_mod.set_setting("old_flow_hidden", [tp.id])
    db.session.commit()
    page_new = c.get(f"/projects/{tp.id}").data
    ok(b'<span class="lbl">Go Live</span>' not in page_new and b'<span class="lbl">Beta deploy</span>' not in page_new
       and b'<span class="lbl">Rollback</span>' not in page_new and b"waiting approval" not in page_new and b'data-tab="changes"' not in page_new,
       "hidden: no Go Live / Beta deploy / Rollback, no open-changes tiles, no Changes tab")
    ok(b'data-tab="chat"' in page_new and b'data-tab="deploys"' in page_new and b'<span class="lbl">Sync</span>' not in page_new and b'aria-label="Project overview"' in page_new and b'class="p-rail"' not in page_new,
       "hidden: the Claude tab, Deploys and the project overview stay; Sync (it feeds a beta) and the old beta rail go")
    # step 2: the old actions themselves are refused on a project where the old flow is off (nothing started, nothing changed)
    from app.models import Job as Job_
    n_jobs = Job_.query.count()
    n_changes = Change.query.filter_by(project_id=tp.id).count()
    off_rs = [c.post(f"/projects/{tp.id}/jobs/beta_deploy", data={}), c.post(f"/projects/{tp.id}/jobs/beta_setup", data={}),
              c.post(f"/projects/{tp.id}/go-live", data={}), c.post(f"/projects/{tp.id}/rollback", data={}),
              c.post(f"/projects/{tp.id}/chat", data={"message": "make it blue"})]
    ok(all(r_.status_code == 302 for r_ in off_rs) and Job_.query.count() == n_jobs and Change.query.filter_by(project_id=tp.id).count() == n_changes,
       "switched off: chat, Beta deploy, Go Live and Rollback start nothing and create nothing")
    ok(b"Claude terminal" in c.get(f"/projects/{tp.id}").data, "and the owner is told to use the Claude terminal")
    term_mod.set_setting("old_flow_hidden", [tp.id + 1000])
    db.session.commit()
    ok(b'<span class="lbl">Go Live</span>' in c.get(f"/projects/{tp.id}").data, "it only hides on the projects listed")
    term_mod.set_setting("old_flow_hidden", "all")
    db.session.commit()
    ok(b'<span class="lbl">Go Live</span>' not in c.get(f"/projects/{tp.id}").data, 'the setting "all" hides the old flow on every project')
    _pg = c.get(f"/projects/{tp.id}").data
    ok(_pg.count(b"<form") >= 1 and b'id="pf-save"' in _pg and b'name="live_path"' in _pg and b'name="mode"' in _pg and b'id="set-details"' not in _pg and b'id="deploy-settings"' not in _pg,
       "Advanced is ONE form (project, live site, memory) with one Save, the old separate forms are gone")
    ok(b'id="pf-live"' in _pg, "the live-site fields exist in Advanced (hidden while the Server card already shows them, 'Edit by hand' opens them)")
    ok(b"p-solo" in _pg and b'id="set-connect"' in _pg and b'id="set-advanced"' in _pg and b'id="cn-servers"' in _pg,
       "with the old flow off the Settings tab starts with the Server card (pick a server, the rest is found) and keeps the old forms under Advanced; the page uses its full width")
    from app.blueprints.projects import setup_steps as _ss
    ok(len(_ss(db.session.get(Project, tp.id))["steps"]) == 2 and b"of 2 done" in _pg or b"Before changes" not in _pg, "no 'make the beta' step when the old flow is off")
    term_mod.set_setting("old_flow_hidden", None)
    db.session.commit()

    # Project settings with the old flow off (owner 2026-12-15): no Beta setup on the page, beta settings untouched, no automatic beta
    import app.betas as betas_mod
    auto_calls = []
    real_mas = betas_mod.maybe_auto_setup
    betas_mod.maybe_auto_setup = lambda p_, u_: auto_calls.append(p_.id)
    term_mod.set_setting("old_flow_hidden", [newp.id])
    db.session.commit()
    page = c.get(f"/projects/{newp.id}").data
    ok(b'id="auto-beta"' not in page and b"Beta safety lines" not in page and b'name="beta_server"' not in page and b'name="beta_env_off"' not in page,
       "old flow off: no 'Automatic beta', no beta server / safety lines in the project settings")
    ok(b'name="server"' in page and b'name="live_path"' in page and b'name="db_engine"' in page, "and the live server / folder / database settings are still there (in the one Advanced form)")
    ok(b'id="set-msg"' not in page and b'id="set-pay"' not in page, "and the beta messages / payments cards are gone")
    db.session.refresh(newp)
    beta_before = (newp.env("beta").server_id, newp.env("beta").deploy_path, newp.env("beta").db_name, newp.beta_env_off, newp.beta_env_sandbox)
    r = c.post(f"/projects/{newp.id}/deploy-settings", data={"live_server": str(s1.id), "live_path": "/home/live/crm-two", "live_db": "crm_live", "db_engine": "mysql"},
               follow_redirects=True)
    db.session.refresh(newp)
    ok(b"Servers &amp; deploy saved" in r.data and newp.env("live").deploy_path == "/home/live/crm-two", "old flow off: live settings still save")
    ok((newp.env("beta").server_id, newp.env("beta").deploy_path, newp.env("beta").db_name, newp.beta_env_off, newp.beta_env_sandbox) == beta_before,
       "and the beta settings are not touched (not wiped by the missing fields)")
    ok(auto_calls == [], "and saving does not make Claude start a beta")
    term_mod.set_setting("old_flow_hidden", None)
    db.session.commit()
    page = c.get(f"/projects/{newp.id}").data
    ok(b'id="auto-beta"' in page and b"Beta safety lines" in page and b'name="beta_server"' in page, "old flow on again: the beta settings are back")
    c.post(f"/projects/{newp.id}/deploy-settings", data=base_form, follow_redirects=True)
    ok(auto_calls == [newp.id], "old flow on: saving asks for the automatic beta as before")
    betas_mod.maybe_auto_setup = real_mas
    db.session.commit()

    # The beta address field of the project details (owner 2026-12-15): hidden with the old flow off, the saved address stays
    term_mod.set_setting("old_flow_hidden", [newp.id])
    db.session.commit()
    db.session.refresh(newp)
    beta_saved = newp.env("beta").url
    ok(b'name="beta_url"' not in c.get(f"/projects/{newp.id}").data and b'name="live_url"' in c.get(f"/projects/{newp.id}").data,
       "old flow off: no beta address field in the project details (the live address is still there)")
    c.post(f"/projects/{newp.id}/details", data={"name": "New CRM", "client": "Client M", "live_url": "crm.example.com", "server": "keep"})
    db.session.refresh(newp)
    ok(newp.env("beta").url == beta_saved and beta_saved, "saving the details without that field keeps the saved beta address")
    term_mod.set_setting("old_flow_hidden", None)
    db.session.commit()
    ok(b'name="beta_url"' in c.get(f"/projects/{newp.id}").data, "old flow on again: the beta address field is back")

    def crm_backups_links_empty(_cb, pid): return _cb.crm_id_for(pid) is None
    # Backup status from the IV CRM (owner 2026-12-15): linked by the CRM's id, read-only, never guessed from names
    from app import crm_backups as cb
    import requests as _rq
    class _Resp:
        def __init__(self, code, body): self.status_code, self._b = code, body
        def json(self):
            if self._b is None: raise ValueError("no json")
            return self._b
    crm_calls = []
    def fake_get(url, headers=None, timeout=None):
        crm_calls.append((url, dict(headers or {}), timeout))
        if url.endswith("/api/backup-status"): return _Resp(200, {"nowMs": 2_000_000_000_000, "projects": [
            {"id": "p_ok", "name": "CRM Project", "status": "ON_TIME", "backups": 4}, {"id": "p_empty", "name": "Alpha CRM", "status": "DONE", "backups": 1},
            {"id": "p_other", "name": "Other", "status": "ON_TIME", "backups": 2}, {"id": "p_none", "name": "No Backup Yet", "status": "ON_TIME", "backups": 0}]})
        if url.endswith("/p_missing"): return _Resp(404, {"error": "Project not found"})
        if url.endswith("/p_down"): raise _rq.ConnectionError("down")
        if url.endswith("/p_empty"): return _Resp(200, {"id": "p_empty", "name": "Empty", "backups": [], "nowMs": 2_000_000_000_000})
        now = 2_000_000_000_000
        return _Resp(200, {"id": "p_ok", "name": "CRM Project", "nowMs": now, "backups": [
            {"label": "DB", "what": "DATABASE", "frequency": "Daily", "status": "OK", "lastRunMs": now - 3 * 3600_000, "neverRun": False, "late": False, "lastRunError": None},
            {"label": "Code", "what": "FILES", "frequency": "Manual", "status": "OK", "lastRunMs": None, "neverRun": True, "late": False, "lastRunError": None},
            {"label": "Old", "what": "DATABASE", "frequency": "Daily", "status": "OK", "lastRunMs": now - 5 * 86400_000, "neverRun": False, "late": True, "lastRunError": None},
            {"label": "Broken", "what": "DATABASE", "frequency": "Daily", "status": "FAIL", "lastRunMs": now - 600_000, "neverRun": False, "late": False, "lastRunError": "ssh refused"}]})
    real_get = cb.requests.get
    cb.requests.get = fake_get
    cb.set_link(tp.id, None)
    cb._cache.clear()
    db.session.commit()
    ok(c.get(f"/projects/{tp.id}/crm-backup").get_json() == {"linked": False}, "a project with no CRM link says 'not linked' (nothing is guessed from names)")
    ok(crm_calls == [], "and the CRM is not asked at all")
    cb.set_link(tp.id, "p_ok")
    cb.set_token("tok-secret-1", "https://crm.example.test/")
    db.session.commit()
    from app.models.setting import get_setting as _gs
    ok("tok-secret-1" not in str(_gs(cb.TOKEN_KEY)) and cb.decrypt_secret(_gs(cb.TOKEN_KEY)) == "tok-secret-1", "the CRM token is kept encrypted")
    j = c.get(f"/projects/{tp.id}/crm-backup").get_json()
    lv = {b["label"]: b for b in j["backups"]}
    ok(j["linked"] and j["name"] == "CRM Project" and lv["DB"]["level"] == "ok" and lv["DB"]["last"] == "3 h ago", "a linked project shows the CRM's name and 'DB 3 h ago'")
    ok(lv["Code"]["level"] == "never" and lv["Old"]["level"] == "late" and lv["Broken"]["level"] == "bad" and lv["Broken"]["note"] == "ssh refused",
       "never run / late / failed backups are told apart")
    ok(crm_calls[0][0] == "https://crm.example.test/api/backup-status/p_ok" and crm_calls[0][1] == {"X-Backup-Token": "tok-secret-1"} and crm_calls[0][2] == cb.TIMEOUT,
       "the call goes to the configured CRM with the token and a short time-out")
    n_calls = len(crm_calls)
    c.get(f"/projects/{tp.id}/crm-backup")
    ok(len(crm_calls) == n_calls, "the answer is kept for a minute (the page does not hammer the CRM)")
    cb.set_link(tp.id, "p_down"); db.session.commit()
    ok(c.get(f"/projects/{tp.id}/crm-backup").get_json() == {"linked": True, "error": "The CRM did not answer."}, "when the CRM is down the page says so, nothing breaks")
    cb.set_link(tp.id, "p_missing"); db.session.commit()
    ok("no project" in c.get(f"/projects/{tp.id}/crm-backup").get_json()["error"], "a wrong CRM id is reported, not hidden")
    cb.set_link(tp.id, "p_empty"); db.session.commit()
    ok(c.get(f"/projects/{tp.id}/crm-backup").get_json()["backups"] == [], "a CRM project with no backup entries shows an empty list")
    try:
        cb.set_link(tp.id, "../x?y=1")
        bad_id = False
    except ValueError:
        bad_id = True
    ok(bad_id, "a CRM id with odd characters is refused")
    ok(app.test_client().get(f"/projects/{tp.id}/crm-backup").status_code in (302, 401), "nobody without a login can read it")
    ok(b'id="crmbk"' in c.get(f"/projects/{tp.id}").data, "the project page has the 'Backups (CRM)' card")
    # the link dropdown: the CRM's own list, one link at a time, every change in the activity log
    cb.set_link(tp.id, None); cb._cache.clear(); db.session.commit()
    lp = c.get(f"/projects/{tp.id}/crm-projects").get_json()
    ok([x["name"] for x in lp["projects"]] == ["Alpha CRM", "CRM Project", "No Backup Yet", "Other"] and lp["current"] is None
       and {x["id"]: x["status"] for x in lp["projects"]}["p_empty"] == "DONE", "the picker lists EVERY CRM project (also ones with no backup yet) by name with its status, nothing linked yet")
    ok(c.post(f"/projects/{tp.id}/crm-link", data={"crm_id": "p_none"}).get_json()["name"] == "No Backup Yet" and cb.crm_id_for(tp.id) == "p_none", "a CRM project with no backup entry yet can be linked too")
    cb.set_link(tp.id, None); db.session.commit()
    r_bad = c.post(f"/projects/{tp.id}/crm-link", data={"crm_id": "p_nothere"})
    ok(r_bad.status_code == 400 and crm_backups_links_empty(cb, tp.id), "an id the CRM did not list is refused, no link is made")
    r_set = c.post(f"/projects/{tp.id}/crm-link", data={"crm_id": "p_ok"})
    ok(r_set.get_json() == {"ok": True, "name": "CRM Project"} and cb.crm_id_for(tp.id) == "p_ok", "choosing a CRM project links it and answers with its name")
    ok(ActivityLog.query.filter_by(action="CRM backup link", project_id=tp.id).count() == 2, "every link change is written to the activity log (the p_none link and the p_ok link)")
    c.post(f"/projects/{tp2.id}/crm-link", data={"crm_id": "p_ok"})
    used = {x["id"]: x["used_by"] for x in c.get(f"/projects/{tp.id}/crm-projects").get_json()["projects"]}
    ok(used["p_ok"] == "Term two" and used["p_other"] is None, "the dropdown tells which CRM project another project already uses")
    cb.set_link(tp2.id, None)
    ok(c.post(f"/projects/{tp.id}/crm-link", data={"crm_id": ""}).get_json()["ok"] and cb.crm_id_for(tp.id) is None, "an empty choice removes the link")
    ok(b'id="crmbk-opts"' in c.get(f"/projects/{tp.id}").data and b'id="crmbk-sel"' not in c.get(f"/projects/{tp.id}").data, "the Backups card has the searchable CRM project picker")
    ok(dv.get(f"/projects/{tp.id}/crm-projects").status_code in (302, 403, 404) and dv.post(f"/projects/{tp.id}/crm-link", data={"crm_id": "p_ok"}).status_code in (302, 403, 404),
       "a developer can neither read the CRM list nor change the link")
    cb.set_link(tp.id, None); db.session.commit()
    cb.requests.get = real_get
    cb.set_link(tp.id, None)
    cb.set_setting(cb.TOKEN_KEY, "")
    cb.set_setting(cb.URL_KEY, None)
    cb._cache.clear()
    db.session.commit()

    # AI cost hidden (owner 2026-12-15): no sidebar item, no Projects chip, the page redirects to Projects; the data stays
    page_on = c.get("/projects").data
    ok(b"AI cost" in page_on and c.get("/ai-cost").status_code == 200, "by default the AI cost page, its sidebar item and the Projects chip are there")
    term_mod.set_setting("ai_cost_hidden", True)
    db.session.commit()
    page_off = c.get("/projects").data
    r_off = c.get("/ai-cost")
    ok(b"AI cost" not in page_off and b"pl-chip-link" not in page_off and r_off.status_code == 302 and r_off.headers["Location"].endswith("/projects"),
       "hidden: no AI cost item, no spend chip, and the page goes back to Projects")
    term_mod.set_setting("ai_cost_hidden", None)
    db.session.commit()

    # Claude run limits tab hidden (owner 2026-12-15): default shows it, the setting hides rail item and panel; Claude Code tab stays
    st_on = c.get("/settings").data
    ok(b'data-set-nav="claude"' in st_on and b'id="claude"' in st_on and b'data-set-nav="claude-code"' in st_on, "by default Settings has the Claude run limits tab and the Claude Code tab")
    term_mod.set_setting("claude_limits_hidden", True)
    db.session.commit()
    st_off = c.get("/settings").data
    ok(b'data-set-nav="claude"' not in st_off and b'id="claude"' not in st_off and b'data-set-nav="claude-code"' in st_off,
       "hidden: no Claude run limits tab or panel, the Claude Code tab is still there")
    term_mod.set_setting("claude_limits_hidden", None)
    db.session.commit()

    # Users page (redesign 2026-12-15): summary tiles + "has not joined yet" box for a person without a password
    up = c.get("/users").data
    ok(b"us-tiles" in up and b"Authenticator on" in up and b"Waiting to join" in up, "Users page shows the people summary tiles")
    ok((b"has not joined yet" in up) == (User.query.filter(User.password_hash.is_(None)).count() > 0 or User.query.filter(User.password_hash == "").count() > 0),
       "Users page shows the 'has not joined yet' box exactly when someone has no password")
    # Claude level on a user (Darja 1 plan, step 1: recorded only). The owner is always Root, a developer defaults to Darja 1.
    from app.models.user import CLAUDE_LEVELS
    own = User.query.filter_by(role="owner").first()
    ok(CLAUDE_LEVELS == ("root", "darja1") and own.effective_claude_level == "root", "the owner's Claude level is always Root")
    own.claude_level = "darja1"                       # even a wrong stored value cannot lower the owner
    ok(own.effective_claude_level == "root", "a stored 'darja1' on the owner still reads as Root")
    own.claude_level = "root"
    lv_u = User.query.filter_by(email="dev9@demo.test").one()
    ok(lv_u.claude_level == "darja1" and lv_u.effective_claude_level == "darja1", "a new developer defaults to Darja 1")
    up = c.get("/users").data
    ok(b'name="claude_level"' in up and b"Claude: Darja 1" in up and b"Claude level" in up, "Users page: the level select in the form and a Darja 1 chip on the developer's card")
    ok(b"Claude: Root" not in up.split(b"Developer 9")[0], "the owner's card has no level chip (always Root)")
    c.post(f"/users/{lv_u.id}/edit", data={"name": lv_u.name, "email": lv_u.email, "mobile": lv_u.mobile, "claude_level": "root"})
    db.session.refresh(lv_u)
    ok(lv_u.claude_level == "root" and b"Claude: Root" in c.get("/users").data, "owner can give a developer Root; the card shows it")
    c.post(f"/users/{lv_u.id}/edit", data={"name": lv_u.name, "email": lv_u.email, "mobile": lv_u.mobile, "claude_level": "banana"})
    db.session.refresh(lv_u)
    ok(lv_u.claude_level == "root", "an unknown level is refused, nothing changes")
    c.post(f"/users/{lv_u.id}/edit", data={"name": lv_u.name, "email": lv_u.email, "mobile": lv_u.mobile})
    db.session.refresh(lv_u)
    ok(lv_u.claude_level == "root", "a form without the field keeps the saved level")
    c.post(f"/users/{lv_u.id}/edit", data={"name": lv_u.name, "email": lv_u.email, "mobile": lv_u.mobile, "claude_level": "darja1"})
    db.session.refresh(lv_u)
    ok(lv_u.claude_level == "darja1", "owner can set a developer back to Darja 1")
    c.post("/users/new", data={"name": "Level Tester", "email": "lvl@demo.test", "mobile": "+91 90000 00077", "claude_level": "root"})
    ok(User.query.filter_by(email="lvl@demo.test").one().claude_level == "root", "a new user can be created with Root")
    # REGRESSION (owner's rule 2026-12-21): Darja 1 never touches today's Root Claude. Step 1 records the level only: the start path and the helper do not read it.
    import inspect
    tsrc = inspect.getsource(term_mod)
    hsrc = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "aidash-term")).read()
    ok("claude_level" not in tsrc and "darja" not in tsrc.lower(), "step 1: the terminal start code does not read the Claude level")
    ok("claude_level" not in hsrc and "darja" not in hsrc.lower(), "step 1: the root helper does not know about levels")
    sc = term_mod.start_command(tp, None, "203.0.113.5", "a" * 48).split()
    ok(sc[0].endswith("aidash-term") and sc[1] == "start" and len(sc) == 8 and sc[-1] == str(term_mod.PORT), "the Root start command keeps its shape (helper start token ip cfg folder session port)")
    # DARJA 1 helper (deploy/aidash-d1, a SEPARATE file; owner's rule: it never restricts the Root Claude)
    import importlib.machinery as _im, importlib.util as _iu, base64 as _b64, tempfile as _tf, io as _io, contextlib as _cl
    _dep = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy")
    os.environ["AIDASH_TERM_BIN"] = os.path.join(_dep, "aidash-term")
    os.environ["AIDASH_D1_DRYRUN"] = "1"
    _l = _im.SourceFileLoader("aidash_d1_mod", os.path.join(_dep, "aidash-d1"))
    D1 = _iu.module_from_spec(_iu.spec_from_loader("aidash_d1_mod", _l))
    _l.exec_module(D1)
    _term_src, _d1_src = open(os.path.join(_dep, "aidash-term")).read(), open(os.path.join(_dep, "aidash-d1")).read()
    ok("aidash-d1" not in _term_src and "darja" not in _term_src.lower() and "d1p" not in _term_src, "the Root helper does not know the Darja 1 helper (nothing of it can change Root)")
    ok("aidash-chat-hook" in _d1_src and "/root/.claude/" not in _d1_src.replace("never be read", ""), "the Darja 1 supervisor never lists the owner's transcript folder")
    def _spec(**kw):
        d = {"pid": 31, "slug": "pramanbhutkhabar", "name": "Pramanbhut Khabar", "actor": "Hardik Vaghela (Darja 1)", "repo": "ivronak/pramanbhutkhabar", "live_path": "/home/pramanbhutkhabar.com/public_html",
             "mysql": False, "ssh": [{"alias": "vps2", "user": "root", "host": "187.127.130.116", "port": 22, "known_hosts": "/home/aided.ivinfotech.com/app/instance/ssh/known_hosts_2", "site": "/home/pramanbhutkhabar.com"}],
             "hosts": ["pramanbhutkhabar.beta2.ivinfotech.com"], "crm": {"id": "p_a404ef", "dir": "/home/crm.ivinfotech.ca/iv-crm/backend", "python": "/home/crm.ivinfotech.ca/iv-crm/backend/venv/bin/python"}, "servers": ["187.127.130.116"]}
        d.update(kw)
        return _b64.b64encode(json.dumps(d).encode()).decode()
    def _bad(**kw):
        err = _io.StringIO()
        try:
            with _cl.redirect_stderr(err):
                D1.parse_spec(_spec(**kw))
        except SystemExit:
            return err.getvalue().strip()
        return ""
    good = D1.parse_spec(_spec())
    ok(good["pid"] == 31 and good["slug"] == "pramanbhutkhabar" and good["crm"]["id"] == "p_a404ef" and D1.uid_of(31) == 61031 and D1.user_name(31) == "d1p31", "Darja 1 spec: a good spec is accepted, user d1p31, uid 61031")
    for kw, why in (({"pid": 0}, "project id"), ({"pid": 1000}, "project id"), ({"slug": "../x"}, "slug"), ({"actor": "a;b"}, "actor"), ({"repo": "a b/c"}, "repo"),
                    ({"live_path": "/etc/shadow"}, "live path"), ({"live_path": "/home/../etc"}, "live path"), ({"hosts": ["aided.ivinfotech.com"]}, "hosts"),
                    ({"ssh": [{"alias": "x", "user": "root", "host": "1.2.3.4", "port": 22, "known_hosts": "/etc/passwd"}]}, "ssh target"),
                    ({"ssh": [{"alias": "x", "user": "ro ot", "host": "1.2.3.4", "port": 22, "known_hosts": "/home/aided.ivinfotech.com/app/instance/ssh/known_hosts_2"}]}, "ssh target"),
                    ({"crm": {"id": "p_../x", "dir": "", "python": ""}}, "crm"), ({"servers": ["a b"]}, "servers"), ({"name": "x\nbad"}, "project name")):
        ok(why in _bad(**kw), f"Darja 1 spec: a bad {why} is refused")
    ok(D1.parse_spec(_spec(preview_path="/home/pramanbhutkhabar.beta2.ivinfotech.com"))["preview_path"] == "/home/pramanbhutkhabar.beta2.ivinfotech.com", "Darja 1 spec: the project's own preview site folder is accepted")
    ok(all("bad preview path" in _bad(preview_path=x) for x in ("/home/other.beta2.ivinfotech.com", "/home/crm.ivinfotech.ca", "/home/pramanbhutkhabar.beta2.ivinfotech.com/../x", "/etc", "/home/aided.ivinfotech.com")),
       "Darja 1 spec: a preview folder that is not '/home/<one of the project's own preview addresses>' is refused")
    ok(D1.parse_spec(_spec(live_path="/home/portal.ivinfotech.com/wire_soldering", web_path="/home/portal.ivinfotech.com/public_html"))["web_path"] == "/home/portal.ivinfotech.com/public_html"
       and D1.parse_spec(_spec())["web_path"] == "" and D1.parse_spec(_spec(web_path="/home/pramanbhutkhabar.com/public_html"))["web_path"] == "/home/pramanbhutkhabar.com/public_html",
       "Darja 1 spec: the live site's own web root (public_html next to the live folder, or the live folder itself) is accepted")
    ok(all("bad web root" in _bad(web_path=x) for x in ("/home/other.com/public_html", "/home/aided.ivinfotech.com/public_html", "/home/pramanbhutkhabar.com/public_html/x", "/etc", "/home/pramanbhutkhabar.com/../x/public_html")),
       "Darja 1 spec: a web root that is not the live site's own public_html is refused")
    ok("bad live path" in _bad(live_path="/home/aided.ivinfotech.com/app/instance") and "bad live path" in _bad(live_path="/home/site.com/a//b") and "bad live path" in _bad(live_path="/home/site.com/./x"), "Darja 1 spec: '..', '.', empty parts and the dashboard's own site are refused as a live path")
    st = {"cwd": "/srv/ai-dashboard/workspaces/pramanbhutkhabar", "user": "d1p31", "uid": 61031, "home": "/var/lib/d1/home/d1p31", "cred": "/var/lib/aided-runner/claude-accounts/a3/.credentials.json",
          "pdir": "/var/lib/aided-runner/.claude/projects/-srv-ai-dashboard-workspaces-pramanbhutkhabar", "upl": "/srv/ai-dashboard/workspaces/.shots/terminal"}
    argv = D1.room_argv(7683, good, st, "echo inner")
    j = " ".join(argv)
    ok("--ro-bind /usr /usr" in j and "--tmpfs /root" in j and "--tmpfs /home" in j and "--tmpfs /srv" in j and "--tmpfs /var/lib" in j, "Darja 1 room: /usr read-only, /root /home /srv /var/lib start empty")
    ok(all(x not in j for x in ("/etc/ai-dashboard", "/etc/letsencrypt", "/etc/cyberpanel", "/etc/sudoers", "/etc/shadow", "instance/ssh", "/home/aided.ivinfotech.com", "dashboard_ed25519")), "Darja 1 room: no secret path is bound")
    ok("--bind /srv/ai-dashboard/workspaces/pramanbhutkhabar /srv/ai-dashboard/workspaces/pramanbhutkhabar" in j and "--bind /home/pramanbhutkhabar.com/public_html /home/pramanbhutkhabar.com/public_html" in j, "Darja 1 room: exactly the project's workspace and live folder are bound")
    ok("--ro-bind /var/lib/aidash-term/chat-7683/decide /var/lib/aidash-term/chat-7683/decide" in j and "--ro-bind /var/lib/d1/sess-7683/managed /etc/claude-code" in j and "--ro-bind /var/lib/d1/sess-7683/hooks /d1hooks" in j, "Darja 1 room: decide/ is read-only, managed settings and hooks are read-only")
    ok("--bind /var/lib/aided-runner/.claude/projects/-srv-ai-dashboard-workspaces-pramanbhutkhabar /d1home/.claude/projects/-srv-ai-dashboard-workspaces-pramanbhutkhabar" in j
       and "--ro-bind /srv/ai-dashboard/workspaces/.shots/terminal /srv/ai-dashboard/workspaces/.shots/terminal" in j
       and "/var/lib/aided-runner/.claude/projects " not in j and "--bind /var/lib/aided-runner/.claude " not in j,
       "Darja 1 room: ONE shared session folder (this project's only) and the upload folder (read-only, the same one Root uses) are bound, not all sessions")
    ok("--setenv PATH /d1bin:/opt/aidash-node/bin:/usr/local/bin:/usr/bin:/bin" in j and (not os.path.isdir("/opt/aidash-node") or "--ro-bind /opt/node-v" in j), "Darja 1 room: Node 24 (/opt/aidash-node) is there, read-only, in the PATH after the helper shims")
    st_p = dict(st, preview="/home/pramanbhutkhabar.beta2.ivinfotech.com")
    jp = " ".join(D1.room_argv(7683, good, st_p, "echo inner"))
    ok("--bind /home/pramanbhutkhabar.beta2.ivinfotech.com /home/pramanbhutkhabar.beta2.ivinfotech.com" in jp and "--bind /home/pramanbhutkhabar.beta2.ivinfotech.com" not in j,
       "Darja 1 room: the project's own preview site folder is bound read-write when it exists on this server, nothing else under /home")
    st_w = dict(st, web="/home/crm.ivinfotech.ca/public_html")
    good_w = dict(good, live_path="/home/crm.ivinfotech.ca/iv-crm")
    jw = " ".join(D1.room_argv(7683, good_w, st_w, "echo inner"))
    ok("--bind /home/crm.ivinfotech.ca/public_html /home/crm.ivinfotech.ca/public_html" in jw and "--bind /home/crm.ivinfotech.ca/iv-crm /home/crm.ivinfotech.ca/iv-crm" in jw
       and "D1_LIVE_PATHS /home/crm.ivinfotech.ca/iv-crm:/home/crm.ivinfotech.ca/public_html" in jw and "--bind /home/crm.ivinfotech.ca " not in jw,
       "Darja 1 room: the live site's web root is bound next to the live folder (not the whole site home) and the delete guard knows both")
    import importlib.util as _iu2
    _hs = _iu2.spec_from_file_location("hbroker", os.path.join(_dep, "aidash-d1-share", "helper-broker.py")); HB = _iu2.module_from_spec(_hs); _hs.loader.exec_module(HB)
    _cfg = {"units": ["iv-crm-backend"]}
    ok(HB.plan_ops(["units"], _cfg)[1] == "iv-crm-backend" and HB.plan_ops(["hup", "iv-crm-backend"], _cfg) == ("hup", "iv-crm-backend.service") and HB.plan_ops(["restart", "iv-crm-backend"], _cfg)[1][:2] == ["systemctl", "restart"],
       "Darja 1 `ops`: units / hup / restart / status work for the project's own service")
    def _refused(argv):
        try:
            HB.plan_ops(argv, _cfg)
        except HB.Refuse:
            return True
        return False
    ok(all(_refused(a_) for a_ in (["hup", "sshd"], ["restart", "ai-dashboard"], ["stop", "iv-crm-backend"], ["hup"], ["hup", "iv-crm-backend", "x"], ["restart", "iv-crm-backend.service"])) and HB.plan_ops(["units"], {"units": []})[1].startswith("("),
       "Darja 1 `ops`: any other service, any other action, extra arguments are refused")
    ok(D1.SKIP_UNITS.match("sshd.service") and D1.SKIP_UNITS.match("ai-dashboard.service") and D1.SKIP_UNITS.match("aidash-term-7681.service") and not D1.SKIP_UNITS.match("iv-crm-backend.service"), "Darja 1: system and dashboard services are never in a project's service list")
    ok(D1.WEB_PORTS == [80, 443] and 'WEB_PORTS' in _d1_src.split("def cmd_start")[1].split("def cmd_run")[0] and 'WEB_PORTS' in _d1_src.split("def cleanup")[1].split("def cmd_after")[0],
       "Darja 1 firewall: ports 80 and 443 only (the public web ports) are opened on loopback for the sandbox user, added at start and removed at the end")
    ok("--ro-bind /var/lib/d1/sess-7683/bin/aidash-term /usr/local/sbin/aidash-term" in j and "--bind /var/lib/aided-runner/claude-accounts/a3/.credentials.json /d1home/.claude/.credentials.json" in j, "Darja 1 room: the helper shim replaces aidash-term, only the one login FILE of the account is bound")
    ok("--setenv GIT_CONFIG_VALUE_0 https://github.com/" in j and f"url.http://127.0.0.1:{D1.GIT_PORT_BASE + 7683}/.insteadOf" in j and "ghp_" not in j, "Darja 1 room: git goes through the project's broker, no token in the command")
    ok(argv[-3:-1] == ["sh", "-c"] or "setpriv --reuid=61031 --regid=61031 --clear-groups --bounding-set=-all --inh-caps=-all --no-new-privs" in j, "Darja 1 room: the user is switched with no new privileges and no capabilities")
    ok("--die-with-parent" not in j, "Darja 1 room: it lives with the terminal's unit, not with one connection")
    rules = D1.fw_rules(61031, [D1.GIT_PORT_BASE + 7683, 3306], [D1.GIT_PORT_BASE + 7683])
    ok(rules[0][1].endswith("-m owner ! --uid-owner 61031 -j REJECT") and rules[-1] == ("1", "-o lo -p tcp -m owner --uid-owner 61031 -j REJECT") and sum("ACCEPT" in r[1] for r in rules) == 2, "Darja 1 firewall: broker port closed to all other users, only its own ports open for the room user, the rest of loopback rejected")
    ms = D1.managed_settings()
    ok(set(ms["hooks"]) == set(D1.T.HOOK_EVENTS) and ms["permissions"]["allow"] == D1.T.ALLOW_RULES and any("d1-guard.py" in h["command"] for h in ms["hooks"]["PreToolUse"][0]["hooks"]), "Darja 1 managed settings: all hook events, the guard on PreToolUse, the same 10 allow rules as Root")
    msl = D1.managed_settings(live_steps=True)
    ok(msl["permissions"]["allow"][:len(D1.T.ALLOW_RULES)] == D1.T.ALLOW_RULES and msl["permissions"]["allow"][len(D1.T.ALLOW_RULES):] == D1.LIVE_RULES and len(D1.LIVE_RULES) == 5
       and all(r.startswith(("Bash(git ", "Bash(GIT_TERMINAL_PROMPT=0 git ", "Bash(ops ", "Bash(rsync ")) for r in D1.LIVE_RULES) and ms["permissions"]["allow"] == D1.T.ALLOW_RULES,
       "Darja 1 managed settings: the 3 owner-approved live rules (live git pull, ops, rsync) are added only for a project with a live folder; the Root rule list is untouched")
    ok(all("rm" not in r and "ssh" not in r and "Bash(*)" != r for r in D1.LIVE_RULES), "Darja 1 managed settings: no rule for rm, ssh or a catch-all")
    ok(all("/d1hooks/" in h["command"] or "/usr/local/sbin/aidash-chat-hook" in h["command"] for e in ms["hooks"].values() for g in e for h in g["hooks"]), "Darja 1 managed settings: hooks only from read-only places")
    note = D1.d1_note(good)
    ok("Pramanbhut Khabar" in note and "ssh vps2" in note and "Allow card" in note and "OWNER'S OWN root terminal" not in note, "Darja 1 note: names the project and its ssh servers, says nothing of the owner's root terminal")
    ok("Preview banau ya seedha live?" in note and f"aidash-term preview {good['slug']} https://<preview address>" in note and "Open preview button" in note and "ops hup" in note and "never stop at 'I cannot'" in note,
       "Darja 1 note: preview vs live words, the mandatory preview announce (Open preview button), the direct-live steps and 'ask to allow a blocked command'")
    _t = _tf.mkdtemp(); _real = os.path.join(_t, "real.jsonl"); _dst = os.path.join(_t, "dst.jsonl"); _stt = {}
    open(_real, "w").write('{"a":1}\n'); D1.safe_copy(_real, _dst, _stt)
    open(_real, "a").write('{"b":2}\n'); D1.safe_copy(_real, _dst, _stt)
    ok(open(_dst).read() == '{"a":1}\n{"b":2}\n', "Darja 1 chat sync: new lines are appended, nothing is repeated")
    _link = os.path.join(_t, "link.jsonl"); os.symlink("/etc/hostname", _link); _d2 = os.path.join(_t, "dst2.jsonl"); D1.safe_copy(_link, _d2, {})
    ok(not os.path.exists(_d2), "Darja 1 chat sync: a symlink put there by the sandbox is never followed")
    _big = os.path.join(_t, "big.jsonl"); open(_big, "w").write("x" * 100); _d3 = os.path.join(_t, "dst3.jsonl"); D1.safe_copy(_big, _d3, {}, cap=50)
    ok(not os.path.exists(_d3), "Darja 1 chat sync: a file over the size limit is ignored")
    _buf = _io.StringIO()
    with _cl.redirect_stdout(_buf):
        D1.cmd_after.__doc__ and None
    ok(D1.DRY is True and D1.GIT_PORT_BASE + 7684 < 65536, "Darja 1 helper: dry-run switch works and the broker ports stay valid")
    del os.environ["AIDASH_D1_DRYRUN"]
    # ---------- DARJA 1 on the dashboard side (app/terminal_d1.py): a developer's sandbox terminal. The owner's Root path must stay exactly as it was ----------
    from app import terminal_d1 as d1m
    from app.models import ProjectMember
    from app.models.server import Server
    from app.models import Environment as _Env
    _r4, _r6 = D1.port_rule(D1.ipaddress.ip_address("203.0.113.7"), 7683), D1.port_rule(D1.ipaddress.ip_address("2001:db8::1"), 7683)
    ok(_r4 == 'rule family="ipv4" source address="203.0.113.7" port port="7683-7683" protocol="tcp" accept' and _r6.startswith('rule family="ipv6"'),
       "Darja 1: a terminal port is opened with a firewalld RICH rule per address (a direct ACCEPT rule does not let traffic in: proven with a real connection)")
    ok('port port="7683"' not in _r4 and "f'port port=\"{port}\"' in line" in _term_src.replace('f\'port port="{port}"\' in line', "f'port port=\"{port}\"' in line"),
       "Darja 1: the rule's port is a one-port RANGE, so the text Root's `allow` / `stop` look for (port port=\"N\") never matches it (Root cannot cut the employee)")
    ok('"--add-rich-rule' in _d1_src.replace("f\"--add-rich-rule", '"--add-rich-rule') and '"--direct", "--add-rule"' not in _d1_src, "Darja 1 helper: it never adds a direct ACCEPT rule for its terminal port")
    ok("def cmd_allow" in _d1_src and "def cmd_unpin" in _d1_src and "def sweep_pins" in _d1_src, "Darja 1 helper: it has its own `allow PORT IP...` / `unpin PORT` (one port only, also for an employee's Root terminal) and sweeps rules of ended terminals")
    ok('"--add-dir", st["upl"]' in _d1_src and "shared_pdir(cwd)" in _d1_src and "projects_root()" in _d1_src and 'os.path.join(st["home"], ".claude")' not in _d1_src.split("def cmd_run")[1].split("def cleanup")[0],
       "Darja 1 helper: the sandbox resumes the project's ONE session from the shared session folder (not a home of its own) and may read the project's upload folder")
    ok('"setfacl", "-R", "-b", st["pdir"]' in _d1_src and '"chown", "-R", "--from", str(uid), "root:root", st["pdir"]' in _d1_src, "Darja 1 helper: when the sandbox ends the session files go back to root and the ACLs are gone")
    _sud = open(os.path.join(_dep, "aidash-d1.sudoers")).read()
    ok(_sud.count("NOPASSWD") == 1 and "aidash-d1 stop" not in _sud and "ALL=(root) NOPASSWD: /usr/local/sbin/aidash-d1 start *, /usr/local/sbin/aidash-d1 allow *, /usr/local/sbin/aidash-d1 unpin *" in _sud,
       "Darja 1 sudoers: the dashboard user may run only `aidash-d1 start`, `allow` and `unpin`")
    # --- the spec the dashboard builds from a project
    _live_srv = Server(name="IV Live VPS", host="198.51.100.10", port=22, ssh_user="root", host_key="x")
    _vps2 = Server(name="VPS 2", host="198.51.100.20", port=22, ssh_user="root", host_key="[198.51.100.20]:22 ssh-ed25519 AAAA")
    _nokey = Server(name="Fresh box", host="198.51.100.30", port=22, ssh_user="root", host_key="")
    db.session.add_all([_live_srv, _vps2, _nokey]); db.session.flush()
    d1p = Project(name="D1 Spec", slug="d1-spec", client_name="T", tech_stack=[], host_type="vps", github_repo="acme/d1-spec")
    db.session.add(d1p); db.session.flush()
    db.session.add_all([_Env(project_id=d1p.id, kind="live", url="https://d1spec.example.com", branch="main", server_id=_live_srv.id, deploy_path="/home/d1spec.example.com/public_html", db_name="d1spec_db"),
                        _Env(project_id=d1p.id, kind="beta", url="https://d1-spec.beta2.ivinfotech.com", branch="beta", server_id=_vps2.id, deploy_path="/home/x/app")])
    d1dev = User.query.filter_by(email="dev@demo.test").one()
    db.session.add(ProjectMember(user_id=d1dev.id, project_id=d1p.id)); db.session.commit()
    d1m._local.update(at=time.time() + 3600, ips={"198.51.100.10"})
    sp = d1m.build_spec(d1p, d1dev)
    ok(sp["pid"] == d1p.id and sp["slug"] == "d1-spec" and sp["repo"] == "acme/d1-spec" and sp["live_path"] == "/home/d1spec.example.com/public_html" and sp["mysql"] is True,
       "Darja 1 spec: project, repo, live folder (on THIS server) and its database come from the project's own data")
    ok(sp["actor"].endswith("(Darja 1)") and d1dev.name.split()[0] in sp["actor"], "Darja 1 spec: the actor names the person and the level")
    ok([e["host"] for e in sp["ssh"]] == ["198.51.100.20"] and sp["ssh"][0]["alias"] == "vps-2" and "known_hosts_" in sp["ssh"][0]["known_hosts"], "Darja 1 spec: other servers of the project are ssh targets, THIS server never, one without a pinned key is left out")
    ok(sorted(sp["servers"]) == ["198.51.100.10", "198.51.100.20"], "Darja 1 spec: the CRM helper's server list = the project's own servers (this one included)")
    ok(sp["hosts"] and sp["hosts"][0].endswith(".ivinfotech.com") and sp["crm"]["dir"].startswith("/home/crm.") and sp["crm"]["id"] == "", "Darja 1 spec: the project's own preview address and the CRM place; no CRM link yet")
    _chk = json.loads(json.dumps(sp))
    for e in _chk["ssh"]:
        e["known_hosts"] = "/home/aided.ivinfotech.com/app/instance/ssh/known_hosts_" + e["known_hosts"].rsplit("_", 1)[1]
    ok(D1.parse_spec(_b64.b64encode(json.dumps(_chk).encode()).decode())["slug"] == "d1-spec", "Darja 1 spec: the root helper's own validator accepts what the dashboard builds")
    # --- a project on another server runs as its OWN website user there, never as root (owner 2026-12-25)
    ok(sp["ssh"][0].get("site") == "/home/x", "Darja 1 spec: a root login on another server carries the project's own site folder")
    _kh = "/home/aided.ivinfotech.com/app/instance/ssh/known_hosts_2"
    def _spec_ok(e): return D1.parse_spec(_b64.b64encode(json.dumps({**_chk, "ssh": [{**e, "known_hosts": _kh}]}).encode()).decode())
    def _spec_bad(e):
        try: _spec_ok(e); return False
        except SystemExit: return True
    _e0 = {"alias": "vps-2", "user": "root", "host": "198.51.100.20", "port": 22}
    ok(_spec_bad(_e0) and _spec_bad({**_e0, "site": "/home/../etc"}) and _spec_bad({**_e0, "site": "/etc/passwd"}) and _spec_bad({**_e0, "site": "/home/x y"}),
       "Darja 1 helper: a root login with no site folder, or an odd one, is refused")
    _hk = Server(name="Shared host", host="198.51.100.40", port=65002, ssh_user="u890356114", host_key="[198.51.100.40]:65002 ssh-ed25519 AAAA"); db.session.add(_hk); db.session.flush()
    _hp = Project(name="D1 Hk", slug="d1-hk", client_name="T", tech_stack=[], host_type="vps", github_repo="acme/d1-hk"); db.session.add(_hp); db.session.flush()
    db.session.add(_Env(project_id=_hp.id, kind="live", url="https://hk.example.com", branch="main", server_id=_hk.id, deploy_path="/home/u890356114/domains/hk.example.com/public_html")); db.session.commit()
    ok(d1m.build_spec(_hp, d1dev)["ssh"][0].get("site") is None, "Darja 1 spec: a shared-host login (its own user) gets no site folder to run as")
    ok(_spec_ok({**_e0, "site": "/home/x"})["ssh"][0]["site"] == "/home/x" and _spec_ok({**_e0, "user": "u890356114", "port": 65002})["ssh"][0]["user"] == "u890356114",
       "Darja 1 helper: a root login with its site folder passes, and a shared-host user needs none")
    _two = Project(name="D1 Two", slug="d1-two", client_name="T", tech_stack=[], host_type="vps", github_repo="acme/d1-two"); db.session.add(_two); db.session.flush()
    db.session.add_all([_Env(project_id=_two.id, kind="live", url="https://two.example.com", branch="main", server_id=_vps2.id, deploy_path="/home/two.example.com/public_html"),
                        _Env(project_id=_two.id, kind="beta", url="https://d1-two.beta2.ivinfotech.com", branch="beta", server_id=_vps2.id, deploy_path="/home/d1-two.beta2.ivinfotech.com/public_html")])
    db.session.add(ProjectMember(user_id=d1dev.id, project_id=_two.id)); db.session.commit()
    _sp2 = d1m.build_spec(_two, d1dev)
    ok([(e["alias"], e["site"]) for e in _sp2["ssh"]] == [("vps-2", "/home/two.example.com"), ("vps-2-preview", "/home/d1-two.beta2.ivinfotech.com")],
       "Darja 1 spec: live and preview site on one server are two targets, each as its own website user")
    _nopath = Project(name="D1 NoPath", slug="d1-nopath", client_name="T", tech_stack=[], host_type="vps", github_repo="acme/d1-nopath"); db.session.add(_nopath); db.session.flush()
    db.session.add(_Env(project_id=_nopath.id, kind="live", url="https://np.example.com", branch="main", server_id=_vps2.id, deploy_path=None)); db.session.commit()
    ok(d1m.build_spec(_nopath, d1dev)["ssh"] == [], "Darja 1 spec: root on a server with no site folder of this project is not offered at all")
    import importlib.util as _ilu
    _bs = _ilu.spec_from_file_location("d1_ssh_broker", os.path.join(_dep, "aidash-d1-share", "ssh-broker.py")); _bm = _ilu.module_from_spec(_bs); _bs.loader.exec_module(_bm)
    _f, _c = _bm.as_site_user("/home/two.example.com", ["-C"], ["ls", "-la", "x; id"])
    ok(_f == ["-C"] and len(_c) == 1 and 'stat -c %U /home/two.example.com' in _c[0] and "exec runuser -l \"$u\" -c 'ls -la x; id'" in _c[0] and "root" in _c[0].split("esac")[0],
       "ssh broker: a command is wrapped to run as the site folder's owner, root and system users are refused, the room's words are one quoted argument")
    _f, _c = _bm.as_site_user("/home/two.example.com", ["-s", "-C"], ["sftp"])
    ok("-s" not in _f and "sftp-server" in _c[0] and "runuser -u" in _c[0], "ssh broker: scp / sftp are served as the website user too")
    def _brefuse(*a):
        try: _bm.as_site_user(*a); return False
        except _bm.Refuse: return True
    ok(_brefuse("/home/two.example.com", ["-s"], ["bash"]) and _brefuse("/home/../etc", [], ["id"]) and _brefuse("", [], ["id"]) and _brefuse("/etc", [], ["id"]),
       "ssh broker: another subsystem, a path with .., no site, or a site outside /home is refused")
    # named jobs that need root on a shared server: one fixed script, the site and repo come from the project, never from the room
    _j = _bm.root_job("/home/two.example.com", "acme/d1-two", ["ops", "restart", "my-app"])
    ok(_j.startswith("bash -c ") and "/home/two.example.com" in _j and "my-app" in _j and "runuser" not in _j.split(" _ ")[1], "ssh broker: `ops restart <service>` becomes one fixed root script for the project's own site")
    ok(_bm.root_job("/home/two.example.com", "acme/d1-two", ["ls", "-la"]) is None and _bm.root_job("/home/two.example.com", "acme/d1-two", ["opsx"]) is None, "ssh broker: a normal command is not a job (it still runs as the site user)")
    def _jrefuse(cmd, site="/home/two.example.com", repo="acme/d1-two"):
        try: _bm.root_job(site, repo, cmd); return False
        except _bm.Refuse: return True
    ok(_jrefuse(["ops", "restart", "a;id"]) and _jrefuse(["ops", "restart", "$(id)"]) and _jrefuse(["fix-owner", "x"]) and _jrefuse(["ops", "a", "b", "c", "d", "e"]) and _jrefuse(["ops"], site="/etc") and _jrefuse(["git-setup"], repo=""),
       "ssh broker: a job with shell characters, extra words, a bad site or no repo is refused")
    ok("acme/d1-two" in _bm.root_job("/home/two.example.com", "acme/d1-two", ["git-setup"]) and "acme/d1-two" not in _bm.root_job("/home/two.example.com", "acme/d1-two", ["git-key"]),
       "ssh broker: git-setup uses the project's own repo (never one from the room)")
    ok(all("getent passwd" in v and "-ge 1000" in v for v in _bm.SCRIPTS.values()) and "-R -h" in _bm.SCRIPTS["fix-owner"] and "runuser -l" in _bm.SCRIPTS["git-key"],
       "ssh broker: every job checks that the folder is a real website account's own home, chown never follows links")
    ok('chown -R -h "$u" "$site"' in _bm.SCRIPTS["fix-owner"] and "id -gn" not in _bm.SCRIPTS["fix-owner"],
       "ssh broker: fix-owner changes the owner only, never the group (public_html keeps the web server's group, or the site goes offline)")
    _sp3 = _ilu.spec_from_file_location("d1h", os.path.join(_dep, "aidash-d1")); _d1src = open(os.path.join(_dep, "aidash-d1")).read()
    ok('--repo={S[' in _d1src and "ops units|status|hup|restart" in _d1src, "Darja 1 helper: the broker gets the project's repo and the sandbox's note names the server jobs")
    _fc, _cc = _bm.as_site_user("/home/two.example.com", [], ["id"])
    ok("getent passwd" in _cc[0] and "-ge 1000" in _cc[0] and "= /home/two.example.com ]" in _cc[0], "ssh broker: an ordinary command also needs a real website account whose home is that folder")
    ok('runs as root, so it cannot be restarted from here' in _bm.SCRIPTS["ops"] and '"$sub" != status' in _bm.SCRIPTS["ops"], "ssh broker: ops never restarts a service that runs as root (status is still allowed)")
    _pr, _tg = _bm.parse_request(["-o", "BatchMode=yes", "vps-2", "id"], {"vps-2": {"alias": "vps-2", "user": "root", "host": "198.51.100.20", "port": 22, "known_hosts": "/x"}}), None
    ok(_pr[0]["alias"] == "vps-2", "ssh broker: a target knows its own alias")
    from app import crm_backups as _crmb
    _crmb.set_link(d1p.id, "p_abc123")
    ok(d1m.build_spec(d1p, d1dev)["crm"]["id"] == "p_abc123", "Darja 1 spec: a linked CRM project is passed on")
    _crmb.set_link(d1p.id, None); db.session.commit()
    _linkf = os.path.join(TMP, "crmlink-{slug}.json"); keep_link = d1m.LINK_TMPL; d1m.LINK_TMPL = _linkf
    json.dump({"crm_id": "p_zz99aa"}, open(_linkf.format(slug="d1-spec"), "w"))
    ok(d1m.sync_crm_link(d1p) is True and _crmb.crm_id_for(d1p.id) == "p_zz99aa", "Darja 1: a CRM project the sandbox added becomes the project's CRM link")
    json.dump({"crm_id": "p_other1"}, open(_linkf.format(slug="d1-spec"), "w"))
    ok(d1m.sync_crm_link(d1p) is False and _crmb.crm_id_for(d1p.id) == "p_zz99aa", "Darja 1: an existing link is never replaced")
    json.dump({"crm_id": "../../x"}, open(_linkf.format(slug="d1-spec"), "w")); _crmb.set_link(d1p.id, None)
    ok(d1m.sync_crm_link(d1p) is False and _crmb.crm_id_for(d1p.id) is None, "Darja 1: a wrong CRM id in the link file is ignored")
    d1m.LINK_TMPL = keep_link; db.session.commit()
    # --- who may open a terminal
    keep_d = (term_mod.run_helper, term_mod.unit_active, term_mod.LAST_TMPL, d1m.run_d1)
    d1_live, d1_calls, root_calls = set(), [], []
    def _root_helper(*args):
        root_calls.append(args)
        if args[0] == "stop":
            d1_live.discard(int(args[1]))
        return 0, "ok"
    def _d1_helper(*args, timeout=120):
        d1_calls.append(args)
        if args[0] == "start":
            d1_live.add(int(args[6]))
        return 0, "started"
    term_mod.run_helper, term_mod.unit_active, d1m.run_d1 = _root_helper, (lambda port=7681: port in d1_live), _d1_helper
    term_mod.LAST_TMPL = os.path.join(TMP, "term-last-{slug}.json")
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    ok(dv.get(f"/projects/{d1p.id}/chat/poll").status_code == 200, "Darja 1: an assigned developer reaches the project's chat")
    ok(dv.get("/projects/1/chat/poll").status_code == 404 and dv.post("/projects/1/terminal/start").status_code == 404, "Darja 1: a project that is not assigned stays 404 (chat and terminal)")
    # a developer the owner set to Root gets the ROOT terminal (the Root helper, like the owner) with their own address rule; the sandbox is not used
    d1dev.claude_level = "root"; db.session.commit()
    ok(b'id="tstart-form"' in dv.get(f"/projects/{d1p.id}").data, "a developer set to Root sees the terminal panel")
    d1_calls.clear(); root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.60"})
    rrec = term_mod.open_for(d1p.id)
    ok(rrec is not None and rrec["user_id"] == d1dev.id and "sandbox" not in rrec and root_calls and root_calls[0][0] == "start" and not any(a_[0] == "start" for a_ in d1_calls),
       "Root level for a developer: the Root helper starts it (no sandbox), the record is a plain Root one")
    ok(d1_calls and d1_calls[0][0] == "allow" and d1_calls[0][1:] == (str(rrec["port"]), "203.0.113.60"), "Root level for a developer: their address is pinned with `aidash-d1 allow <port> <ip>` (the owner's Root allow cannot cut it)")
    d1_calls.clear(); root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/ping", environ_overrides={"REMOTE_ADDR": "203.0.113.61"})
    ok(len(d1_calls) == 1 and d1_calls[0][0] == "allow" and not root_calls, "Root level for a developer: an address change never calls the Root `allow` (it would move the owner's terminals)")
    ok(dv.get(f"/projects/{d1p.id}/chat/poll").status_code == 200, "Root level for a developer: the project's chat answers")
    d1_calls.clear(); root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/stop")
    ok(root_calls and root_calls[0][0] == "stop" and any(a_[0] == "unpin" for a_ in d1_calls) and term_mod.open_for(d1p.id) is None, "Root level for a developer: closing uses the Root `stop` and takes their address rules out")
    ok(dv.get("/projects/1/chat/poll").status_code == 404, "Root level for a developer: an unassigned project is still 404")
    d1dev.claude_level = "darja1"; db.session.commit()
    pg = dv.get(f"/projects/{d1p.id}").data
    ok(b'data-panel="chat" data-idle="1"' in pg and b'id="tstart-form"' in pg, "Darja 1: the developer's project page has the terminal panel")
    d1p.cc_session_id = "11111111-2222-3333-4444-555555555555"; db.session.commit()
    d1_calls.clear(); root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.50"})
    rec = term_mod.open_for(d1p.id)
    ok(rec is not None and rec["user_id"] == d1dev.id and rec.get("sandbox") is True and len(rec["token"]) == 48, "Darja 1: the terminal opens and the record says it is a sandbox")
    ok(len(d1_calls) == 1 and d1_calls[0][0] == "start" and d1_calls[0][2] == "203.0.113.50" and not any(a_[0] == "start" for a_ in root_calls),
       "Darja 1: the sandbox helper was asked (the employee's address) and the Root helper was NOT")
    ok(d1_calls[0][5] == "11111111-2222-3333-4444-555555555555", "ONE session per project: the sandbox resumes the project's own session id, the same one Root uses")
    _sent = json.loads(_b64.b64decode(d1_calls[0][-1]))
    ok(_sent["pid"] == d1p.id and _sent["repo"] == "acme/d1-spec" and d1_calls[0][4].endswith("/d1-spec"), "Darja 1: the spec and folder sent are this project's own")
    ok(ActivityLog.query.filter(ActivityLog.action == "Claude terminal opened", ActivityLog.details.like("Darja 1 sandbox%")).count() == 1, "Darja 1: opening is logged, as a sandbox terminal")
    dv.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.50"})
    ok(len(d1_calls) == 1, "Darja 1: a second start on the same project does not start another")
    d1_calls.clear(); root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/ping", environ_overrides={"REMOTE_ADDR": "203.0.113.51"})
    ok(len(d1_calls) == 1 and d1_calls[0][0] == "allow" and d1_calls[0][1] == str(rec["port"]) and d1_calls[0][2:] == ("203.0.113.51", "203.0.113.50") and not root_calls,
       "Darja 1: a new address is let in with `aidash-d1 allow <this port>` only, never the Root `allow` (it would move every terminal)")
    # file upload: exactly the Root code and folder (owner, 2026-12-22); the sandbox sees that folder read-only
    import io as _uio
    up1 = dv.post(f"/projects/{d1p.id}/terminal/upload", data={"file": (_uio.BytesIO(b"PNG"), "../shot one.png")}, content_type="multipart/form-data")
    pth = (up1.get_json() or {}).get("path", "")
    ok(up1.status_code == 200 and "/.shots/terminal/" in pth and "terminal-d1" not in pth and ".." not in pth.split("/.shots/")[-1] and os.path.isfile(pth) and open(pth, "rb").read() == b"PNG",
       "Darja 1: a file sent from the page lands in the same upload folder as the owner's (cleaned name)")
    up2 = c.post(f"/projects/{d1p.id}/terminal/upload", data={"file": (_uio.BytesIO(b"X"), "owner.png")}, content_type="multipart/form-data")
    ok("/.shots/terminal/" in (up2.get_json() or {}).get("path", ""), "Darja 1: the owner's upload to a sandbox terminal goes to the same folder")
    ok(dv.post(f"/projects/{d1p.id}/terminal/upload", data={}).status_code == 400, "Darja 1: an upload without a file is refused")
    root_calls.clear()
    dv.post(f"/projects/{d1p.id}/terminal/stop")
    ok(root_calls and root_calls[0][0] == "stop" and term_mod.open_for(d1p.id) is None, "Darja 1: closing goes through the Root `stop` (its unit's end-hook cleans the sandbox) and forgets the record")
    ok(ActivityLog.query.filter(ActivityLog.action == "Claude terminal closed", ActivityLog.details.like("Darja 1 sandbox%")).count() == 1, "Darja 1: closing is logged")
    # --- the session id of the project follows the ONE session (a sandbox terminal hands it on exactly like a Root one)
    json.dump({"cwd": str(ws_mod.root_for(d1p)), "sid": "99999999-2222-3333-4444-555555555555", "at": int(time.time()) + 5}, open(term_mod.LAST_TMPL.format(slug="d1-spec"), "w"))
    term_mod.finish({"project_id": d1p.id, "token": "t", "at": time.time() - 10, "sandbox": True}); db.session.refresh(d1p)
    ok(d1p.cc_session_id == "99999999-2222-3333-4444-555555555555", "ONE session per project: when a sandbox terminal ends, the project's session id moves on like it does after a Root one")
    # --- Root terminal notice (owner 2026-12-25): files in the project folder that would run by themselves as root are named before he opens it
    from app import root_check as _rc
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    _w = str(ws_mod.root_for(d1p)); os.makedirs(os.path.join(_w, ".claude"), exist_ok=True); os.makedirs(os.path.join(_w, ".git", "hooks"), exist_ok=True)
    def _put(n, t):
        with open(os.path.join(_w, n), "w") as f: f.write(t)
    _put(".claude/settings.local.json", '{"permissions": {"allow": ["Bash(ls)"]}}'); _put(".git/hooks/pre-commit.sample", "x")
    _put(".git/config", '[core]\n\trepositoryformatversion = 0\n[remote "origin"]\n\turl = https://github.com/acme/d1-spec.git\n[branch "main"]\n\tmerge = refs/heads/main\n')
    ok(_rc.findings(d1p) == [], "Root notice: plain permissions, sample hooks and an ordinary git config say nothing")
    ok(b"Check this folder before you open" not in c.get(f"/projects/{d1p.id}").data, "Root notice: nothing to say, nothing shown")
    _put(".claude/settings.json", '{"hooks": {"SessionStart": []}, "env": {"A": "secret-value-1"}}'); _put(".mcp.json", '{"mcpServers": {"x": {"command": "sh"}}}')
    _put(".git/hooks/post-checkout", "#!/bin/sh"); _put(".git/config", '[core]\n\tfsmonitor = /tmp/x\n\thooksPath = .h\n[alias]\n\tst = !sh -c id\n[include]\n\tpath = ../x\n')
    _f = "; ".join(_rc.findings(d1p))
    ok(all(x in _f for x in ("settings.json sets hooks, env", "MCP servers", "post-checkout", "core.fsmonitor", "core.hooksPath", "alias.st", "include.path")) and "secret-value-1" not in _f,
       "Root notice: hooks, env, MCP servers, git hooks and program-running git settings are named, values are not shown")
    ok(b"Check this folder before you open" in c.get(f"/projects/{d1p.id}").data, "Root notice: the owner sees it on the project page")
    ok(b"Check this folder before you open" not in dv.get(f"/projects/{d1p.id}").data, "Root notice: the developer does not")
    d1_calls.clear(); root_calls.clear()
    c.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.9"})
    ok(term_mod.open_for(d1p.id) is not None and root_calls and root_calls[0][0] == "start", "Root notice: it is only a notice, the Root terminal opens as before")
    c.post(f"/projects/{d1p.id}/terminal/stop")
    for _n in (".claude/settings.json", ".claude/settings.local.json", ".mcp.json", ".git/hooks/post-checkout", ".git/hooks/pre-commit.sample", ".git/config"):
        os.remove(os.path.join(_w, _n))
    os.symlink("/etc/hostname", os.path.join(_w, ".mcp.json"))
    ok(_rc.findings(d1p) == [".mcp.json is a link"], "Root notice: a link is reported and never followed")
    os.remove(os.path.join(_w, ".mcp.json"))
    for _f, _t in ((".claude/commands/go.md", "Do it: !`touch /tmp/x`\n"), (".claude/skills/s/SKILL.md", "---\nname: s\nhooks:\n  Stop: x\n---\nhi\n"),
                   (".claude/agents/plain.md", "---\nname: plain\n---\nUse `git status` and tell me! Done.\n"), ("tools/.git/config", "[core]\n\tfsmonitor = /tmp/x\n"),
                   ("plain-inner/.git/config", "[core]\n\tbare = false\n")):
        os.makedirs(os.path.dirname(os.path.join(_w, _f)), exist_ok=True); open(os.path.join(_w, _f), "w").write(_t)
    _said = "; ".join(_rc.findings(d1p))
    ok(".claude/commands/go.md" in _said and ".claude/skills/s/SKILL.md" in _said and "plain.md" not in _said, "Root notice: a command or skill that runs things by itself is named, an ordinary one is not")
    ok("tools/.git" in _said and "plain-inner" not in _said, "Root notice: a repo inside with programs in its settings is named, a plain one is not")
    import shutil as _sh7
    for _d7 in (".claude/commands", ".claude/skills", ".claude/agents", "tools", "plain-inner"):
        _sh7.rmtree(os.path.join(_w, _d7))
    # --- an open terminal is closed when the person loses access, the project or the Root level (owner 2026-12-25)
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit(); d1_live.clear()
    _keep_u = (d1dev.session_version, d1dev.claude_level, [m.project_id for m in d1dev.memberships], d1dev.mobile)
    def _open_dev():
        term_mod.set_setting(term_mod.KEY, {}); db.session.commit(); d1_live.clear()
        dv.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.50"})
        d1_calls.clear(); root_calls.clear()
        return term_mod.open_for(d1p.id) is not None
    def _form(level, projects):
        return {"name": d1dev.name, "email": d1dev.email, "mobile": "9999999999", "claude_level": level, "projects": [str(i) for i in projects]}
    ok(_open_dev(), "terminal closing: the developer's terminal is open for the test")
    from app import livesync as _lso, remote as _rmo
    try: _lso.read(d1p, None); _said = ""
    except _rmo.RemoteError as e: _said = str(e)
    ok("terminal is open" in _said, "live check: not run as root while a developer's terminal is open (the sandbox can write that .git)")
    for _act, _name in (("reset-2fa", "resetting the authenticator"), ("setup-link", "a new set-password link")):
        _pw, _totp = d1dev.password_hash, (d1dev.totp_secret_enc, d1dev.totp_enabled)
        ok(_open_dev(), f"terminal closing: open before {_name}")
        c.post(f"/users/{d1dev.id}/{_act}"); db.session.refresh(d1dev)
        ok(term_mod.open_for(d1p.id) is None and root_calls and root_calls[0][0] == "stop", f"terminal closing: {_name} closes the open terminal")
        d1dev.password_hash, d1dev.session_version = _pw, _keep_u[0]; d1dev.totp_secret_enc, d1dev.totp_enabled = _totp; db.session.commit()
    ok(_open_dev(), "terminal closing: open again")
    c.post(f"/users/{d1dev.id}/edit", data=_form("darja1", _keep_u[2])); db.session.refresh(d1dev)
    ok(term_mod.open_for(d1p.id) is not None and not root_calls, "terminal closing: saving a user without taking anything away leaves the terminal open")
    c.post(f"/users/{d1dev.id}/edit", data=_form("darja1", [i for i in _keep_u[2] if i != d1p.id])); db.session.refresh(d1dev)
    ok(term_mod.open_for(d1p.id) is None and root_calls and root_calls[0][0] == "stop", "terminal closing: taking the project away closes the open terminal")
    c.post(f"/users/{d1dev.id}/edit", data=_form("darja1", _keep_u[2])); db.session.refresh(d1dev)
    ok(_open_dev(), "terminal closing: opened again")
    c.post(f"/users/{d1dev.id}/access", data={"on": "0"}); db.session.refresh(d1dev)
    ok(term_mod.open_for(d1p.id) is None and root_calls and root_calls[0][0] == "stop", "terminal closing: access off closes the open terminal")
    d1dev.is_active, d1dev.session_version = True, _keep_u[0]; d1dev.claude_level = "root"; db.session.commit()
    ok(_open_dev(), "terminal closing: a Root level developer's terminal is open")
    c.post(f"/users/{d1dev.id}/edit", data=_form("darja1", _keep_u[2])); db.session.refresh(d1dev)
    ok(term_mod.open_for(d1p.id) is None and any(a_[0] == "unpin" for a_ in d1_calls), "terminal closing: lowering Root to Darja 1 closes it and takes the address rules out")
    d1_calls.clear(); root_calls.clear()
    c.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.9"}); root_calls.clear()
    c.post(f"/users/{d1dev.id}/access", data={"on": "0"}); db.session.refresh(d1dev)
    ok(term_mod.open_for(d1p.id) is not None and not root_calls, "terminal closing: the owner's own terminal is never closed by a change to another user")
    c.post(f"/projects/{d1p.id}/terminal/stop")
    d1dev.is_active, d1dev.session_version, d1dev.claude_level, d1dev.mobile = True, _keep_u[0], _keep_u[1], _keep_u[3]; db.session.commit()
    from app import golive as _gl9, beta_tools as _bt9
    class _J: kind = "go_live"; context = None
    ok(_bt9.tool_list(_J()) == [] and "Go Live has no tools" in open(_gl9.__file__).read(), "Go Live stops with a clear message while it has no tools (it could not change the live site)")
    ok('cc_logins.accounts_for(current_user)]' in open(os.path.join(os.path.dirname(_gl9.__file__), "blueprints", "projects.py")).read(), "the chat's account list also leaves out owner-only accounts")
    # --- git guard (owner 2026-12-25): before git runs as root in a live folder, a setting that would start a program stops it
    from app import gitsafe as _gs, livesync as _ls
    import subprocess as _sp9, shutil as _sh9, tempfile as _tf9
    def _guarded(setup):
        d = _tf9.mkdtemp(dir=TMP)
        _sp9.run("git init -q . && git remote add origin https://github.com/acme/site.git && git config branch.main.remote origin && git config user.name x", shell=True, cwd=d, check=True)
        _sp9.run(setup.replace("MARK", os.path.join(d, "ran")), shell=True, cwd=d, check=True)
        r = _sp9.run(["bash", "-c", "set -euo pipefail\n" + _gs.GUARD.replace('"$(id -u)" = 0', "1 = 1") + "git status --porcelain >/dev/null; echo GIT-RAN"], cwd=d, capture_output=True, text=True)
        out = (r.returncode, r.stdout, r.stderr, os.path.exists(os.path.join(d, "ran"))); _sh9.rmtree(d); return out
    _c, _o, _e, _ran = _guarded("true")
    ok(_c == 0 and "GIT-RAN" in _o and not _e, "git guard: an ordinary checkout (https remote, branch, user) runs as before")
    for _what, _cmd in (("fsmonitor", "git config core.fsmonitor 'touch MARK'"), ("hooksPath", "git config core.hooksPath .h"), ("a filter", "git config filter.x.clean 'touch MARK'"),
                        ("an include", "git config include.path ../x"), ("an ssh command", "git config core.sshCommand 'touch MARK'"), ("an alias", "git config alias.status '!touch MARK'"),
                        ("an ext:: remote", "git config remote.origin.url 'ext::sh -c touch% MARK'"), ("a push address", "git config remote.origin.pushurl 'ext::sh -c x'"),
                        ("a git hook", "printf '#!/bin/sh\\ntouch MARK\\n' > .git/hooks/post-index-change && chmod +x .git/hooks/post-index-change"),
                        ("submodules", "mkdir .git/modules"), ("a .git file", "mv .git real && echo 'gitdir: real' > .git"),
                        ("a committed git repo inside it", "git init -q sub && git -C sub -c user.name=x -c user.email=x@x commit -q --allow-empty -m n && git update-index --add --cacheinfo 160000,$(git -C sub rev-parse HEAD),sub")):
        _c, _o, _e, _ran = _guarded(_cmd)
        ok(_c == 97 and "GIT-RAN" not in _o and not _ran and _gs.message(_e).startswith("git was not run as root"), f"git guard: {_what} stops git, nothing is started, and it says why")
    for _u in ("git@github.com:acme/site.git", "git@github-site:acme/site", "https://x-access-token:abc@github.com/acme/site.git", "ssh://git@github.com/acme/site.git"):
        ok(_guarded(f"git config remote.origin.url '{_u}'")[0] == 0, f"git guard: the normal remote address form {_u.split(':')[0]} is accepted")
    _inner = "git init -q sub && git -C sub -c user.name=x -c user.email=x@x commit -q --allow-empty -m n && git -C sub config filter.x.clean 'touch MARK' && git -C sub config core.fsmonitor 'touch MARK' && echo '* filter=x' > sub/.gitattributes && echo f > sub/f"
    _c, _o, _e, _ran = _guarded(_inner)
    ok(_c == 0 and not _ran, "git guard: an untracked repo inside (a BetaVersion folder) is allowed, and git starts nothing in it")
    _c, _o, _e, _ran = _guarded("git config core.symlinks false && git config branch.main.vscode-merge-base origin/main")
    ok(_c == 0, "git guard: the settings VS Code and a Windows checkout add are ordinary")
    _d = _tf9.mkdtemp(dir=TMP)
    _sp9.run("git init -q . && echo a > a && " + _inner.replace("MARK", _d + ".ran") + " && mkdir n && echo n > n/new", shell=True, cwd=_d, check=True)
    _r9 = _sp9.run(["bash", "-c", "set -eo pipefail\n" + _gs.ADD_ALL + "git diff --cached --name-only"], cwd=_d, capture_output=True, text=True)
    ok(_r9.returncode == 0 and _r9.stdout.split() == ["a", "n/new"] and not os.path.exists(_d + ".ran"), "commit and push: files are added, the repo inside is left out")
    _sh9.rmtree(_d)
    ok(_gs.GUARD in _ls.state_script("/home/x/public_html", "main") and open(_ls.__file__).read().count("gitsafe.GUARD") == 2
       and "gitsafe.GUARD" in open(os.path.join(os.path.dirname(_ls.__file__), "golive.py")).read(), "git guard: the live check, commit and push, and live update all carry it")
    ok(_gs.message("x\nGITGUARD: git was not run as root here: a\ny") == "git was not run as root here: a" and _gs.message("plain error") == "", "git guard: its sentence is picked out of the output")
    # --- "Update live": the repo's own build steps do not run with the server's login (owner 2026-12-26)
    from app.deploy import live_script as _lsc
    class _P:
        def __init__(s, tech, script=""): s.tech_stack, s.deploy_script = [tech], script
    _lv = _lsc(_P("Laravel"), "main"); _root, _rest = _lv.split("runuser -u", 1)
    ok(_lv.index("git checkout") < _lv.index("vhost.conf") < _lv.index("owner=$(stat") < _lv.index("runuser -u") and "composer install" not in _root and "composer install" in _rest and "php artisan migrate" in _rest,
       "update live: git runs as before, composer and artisan run as the folder's user")
    _fl = _lsc(_P("Flask"), "main")
    ok(_fl.rstrip().endswith('sudo systemctl restart $(basename "$PWD")') and "flask db upgrade" in _fl.split("runuser -u", 1)[1], "update live: a Flask project's service restart stays with the server's login")
    ok("runuser" not in _lsc(_P("HTML"), "main") and _lsc(_P("Laravel", "echo {branch}"), "main") == "echo main", "update live: a plain site has no build step, and a project's own script runs as written")
    _d = _tf9.mkdtemp(dir=TMP); os.makedirs(os.path.join(_d, "bin"))
    for _n in ("composer", "php"):
        open(os.path.join(_d, "bin", _n), "w").write("#!/bin/sh\necho RAN $(basename $0)\n"); os.chmod(os.path.join(_d, "bin", _n), 0o755)
    _body = "\n".join(l for l in _lv.splitlines() if not l.startswith(("git ", "chmod 700")))
    _r8 = _sp9.run(["bash", "-c", "set -euo pipefail\ncd " + _d + "\n" + _body], capture_output=True, text=True, env=dict(os.environ, PATH=os.path.join(_d, "bin") + ":" + os.environ["PATH"]))
    ok(_r8.returncode == 0 and "RAN composer" in _r8.stdout and _r8.stdout.count("RAN php") == 5, "update live: the steps are valid shell and all run (a root-owned folder stays with root)")
    _sh9.rmtree(_d)
    ok("gitsafe.GUARD + live_script(project, base)" in open(os.path.join(os.path.dirname(_ls.__file__), "golive.py")).read(), "update live and rollback use these steps")
    # --- owner-only Claude accounts (owner 2026-12-25): a developer in the sandbox is never offered or given one; the owner keeps all
    from app import cc_logins as _cl
    from app.models import ClaudeAccount as _CA
    from app.models.setting import set_setting as _setk
    _mine = _CA(name="Zz owner only account", slug="a91", status="ok"); _theirs = _CA(name="Zz shared account", slug="a92", status="ok")
    db.session.add_all([_mine, _theirs]); db.session.commit()
    _setk(_cl.OWNER_ONLY_SETTING, [_mine.id]); db.session.commit()
    _owner_user = db.session.get(type(d1dev), 1)
    ok(_mine in _cl.accounts_for(_owner_user) and _cl.pick_for(_owner_user, _mine.id) is _mine, "owner-only account: the owner still sees and picks it")
    ok(_cl.pick_for(d1dev, _theirs.id) is _theirs and _cl.pick_for(d1dev, _mine.id) is not _mine, "owner-only account: a developer keeps a chosen allowed account and never gets the owner's one")
    d1_calls.clear(); root_calls.clear(); term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    try:
        d1m.start(d1p, d1dev, _mine, "203.0.113.50"); _refused = False
    except term_mod.TerminalError as e:
        _refused = "not available" in str(e)
    ok(_refused and not d1_calls and term_mod.open_for(d1p.id) is None, "owner-only account: the sandbox start refuses it even when asked directly")
    dv.post(f"/projects/{d1p.id}/terminal/start", data={"account": str(_mine.id)}, environ_overrides={"REMOTE_ADDR": "203.0.113.50"})
    _r = term_mod.open_for(d1p.id)
    ok(_r is not None and _r.get("account_id") != _mine.id, "owner-only account: a forged form value opens on an allowed account instead")
    pg = dv.get(f"/projects/{d1p.id}").data      # the account switcher is on the page only while a terminal is open
    ok(b"Zz owner only account" not in pg and b"Zz shared account" in pg, "owner-only account: a developer's page does not offer it, the other accounts stay")
    dv.post(f"/projects/{d1p.id}/terminal/stop")
    d1dev.claude_level = "root"; db.session.commit()
    ok(_mine in _cl.accounts_for(d1dev), "owner-only account: a developer at level Root is not limited")
    d1dev.claude_level = "darja1"
    _setk(_cl.OWNER_ONLY_SETTING, []); db.session.delete(_mine); db.session.delete(_theirs); db.session.commit()
    # --- the owner's path is unchanged
    d1_calls.clear(); root_calls.clear(); term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    c.post(f"/projects/{d1p.id}/terminal/start", data={}, environ_overrides={"REMOTE_ADDR": "203.0.113.9"})
    orec = term_mod.open_for(d1p.id)
    ok(orec is not None and "sandbox" not in orec and root_calls and root_calls[0][0] == "start" and not d1_calls, "Root regression: the owner's start still goes through the Root helper only, with the old record")
    c.post(f"/projects/{d1p.id}/terminal/ping", environ_overrides={"REMOTE_ADDR": "203.0.113.10"})
    ok(any(a_[0] == "allow" for a_ in root_calls) and not d1_calls, "Root regression: the owner's address change still uses the Root `allow`")
    up3 = c.post(f"/projects/{d1p.id}/terminal/upload", data={"file": (_uio.BytesIO(b"R"), "r.png")}, content_type="multipart/form-data")
    ok("/.shots/terminal/" in (up3.get_json() or {}).get("path", ""), "Root regression: the owner's upload to a Root terminal still lands in the Root upload folder")
    ok("terminal_d1" not in open(os.path.join(os.path.dirname(_dep), "app", "blueprints", "terminal.py")).read().split("def upload")[1].split("@bp.post")[0], "Darja 1: the upload route has no sandbox branch at all (same code for everybody)")
    c.post(f"/projects/{d1p.id}/terminal/stop")
    ok(term_mod.open_for(d1p.id) is None and not d1_calls, "Root regression: the owner's stop still works and never touches the sandbox helper")
    ok(c.get(f"/projects/{d1p.id}/chat/poll").status_code == 200 and c.post(f"/projects/{d1p.id}/terminal/upload", data={}).status_code == 400, "Root regression: the owner's chat and upload routes answer as before")
    _tsrc = open(os.path.join(os.path.dirname(_dep), "app", "terminal.py")).read()
    ok("terminal_d1" not in _tsrc and "darja" not in _tsrc.lower() and "sandbox" not in _tsrc.lower() and "terminal_d1" not in _term_src and "own_session" not in _tsrc, "Root regression: app/terminal.py and the Root helper do not know the sandbox module")
    term_mod.run_helper, term_mod.unit_active, term_mod.LAST_TMPL, d1m.run_d1 = keep_d
    term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    # --- IV CRM backup entries made from the sandbox point only inside the project's own folders (owner 2026-12-25)
    import subprocess as _sp8, sys as _sys8
    _cd = os.path.join(TMP, "crmfake"); os.makedirs(os.path.join(_cd, "bk"), exist_ok=True)
    open(os.path.join(_cd, "database.py"), "w").write("""import sqlite3, os
def get_db():
    c = sqlite3.connect(os.path.join(os.path.dirname(__file__), "crm.db"), isolation_level=None); c.row_factory = sqlite3.Row; return c
""")
    open(os.path.join(_cd, "project_detail.py"), "w").write("""import json
def load_detail(r): return json.loads(r["detail_json"] or "{}")
def merge_detail(a, b): return {**a, **b}
def save_detail(db, pid, d): db.execute("UPDATE projects SET detail_json=? WHERE id=?", (json.dumps(d), pid))
def append_activity(d, a): return d
def empty_detail(): return {}
""")
    import sqlite3 as _sq8
    if os.path.exists(os.path.join(_cd, "crm.db")): os.remove(os.path.join(_cd, "crm.db"))
    _c8 = _sq8.connect(os.path.join(_cd, "crm.db")); _c8.execute("CREATE TABLE projects (id TEXT, code TEXT, name TEXT, status TEXT, detail_json TEXT, updated_at INTEGER)")
    _c8.execute("INSERT INTO projects VALUES ('p_abcd12','C1','Mine','ON', ?, 0)", (json.dumps({"backups": [{"id": "old1", "host": "VPS_SSH", "connHost": "198.51.100.10", "label": "o"}]}),)); _c8.commit(); _c8.close()
    def _crm(*args, folders="/home/mine.example.com,/home/u123456789/domains/hk.example.com", dbs="mine_db"):
        return _sp8.run([_sys8.executable, os.path.join(_dep, "aidash-d1-share", "crm-helper.py"), "--crm-dir", _cd, "--crm-id", "p_abcd12", "--actor", "T (Darja 1)", "--servers", "198.51.100.10",
                         "--backup-dir", os.path.join(_cd, "bk"), "--folders", folders, "--dbs", dbs, *args], capture_output=True, text=True).stdout
    def _add(i, *extra, **kw): return _crm("backup-add", "--id", i, "--label", "x", "--server", "198.51.100.10", *extra, **kw)
    ok('"ok": true' in _add("bk_f10", "--what", "FILES", "--source-path", "/home/mine.example.com/public_html").replace('"ok":true', '"ok": true'), "crm backup: a folder of this project is accepted")
    ok("own folders" in _add("bk_f20", "--what", "FILES", "--source-path", "/home/other.example.com") and "own folders" in _add("bk_f30", "--what", "FILES", "--source-path", "/root")
       and "own folders" in _add("bk_f40", "--what", "FILES", "--source-path", "/home/mine.example.com/../other.example.com") and "own folders" in _add("bk_f50", "--what", "FILES", "--source-path", "/home/mine.example.com-evil")
       and "own folders" in _add("bk_f60", "--what", "FILES", "--source-path", "/home/u123456789"), "crm backup: another site, /root, a .. path, a look-alike name or a whole shared account is refused")
    ok("own databases" in _add("bk_d10", "--what", "DATABASE", "--db-engine", "MYSQL", "--db-name", "other_db") and "own folders" in _add("bk_d20", "--what", "DATABASE", "--db-engine", "SQLITE", "--db-path", "/home/other/x.db"),
       "crm backup: another project's database or database file is refused")
    ok('"bk_d30"' in _add("bk_d30", "--what", "DATABASE", "--db-engine", "MYSQL", "--db-name", "mine_db"), "crm backup: this project's own database is accepted")
    ok("own folders" in _crm("backup-update", "--id", "bk_f10", "--source-path", "/home/other.example.com") and "own databases" in _crm("backup-update", "--id", "bk_d30", "--db-name", "other_db")
       and '"ok"' in _crm("backup-update", "--id", "bk_f10", "--label", "renamed"), "crm backup: changing an entry is held to the same folders; other changes work")
    ok("none recorded" in _add("bk_d40", "--what", "DATABASE", "--db-engine", "MYSQL", "--db-name", "any_db", dbs=""), "crm backup: with no database recorded, no database name is accepted")
    # through the REAL broker: what the helper is started with must reach crm-helper (the first version dropped --folders, so every entry was refused)
    import argparse as _ap8
    _hbs = _ilu.spec_from_file_location("d1_helper_broker", os.path.join(_dep, "aidash-d1-share", "helper-broker.py")); _hb = _ilu.module_from_spec(_hbs); _hbs.loader.exec_module(_hb)
    _br = _hb.Broker(_ap8.Namespace(sock="/x", uid=1, slug="mine", hosts="", actor="T (Darja 1)", crm_id="p_abcd12", servers="198.51.100.10", term_bin="/bin/true", crm_dir="/crm", crm_python="/py",
                                    crm_helper="/helper.py", backup_dir="/bk", link_file="", units="", env=[], log="", folders="/home/mine.example.com", dbs="mine_db"))
    _kind, _cmd = _hb.plan_crm(["backup-add", "--id", "bk_abc", "--what", "FILES"], _br.cfg)
    ok(_cmd[_cmd.index("--folders") + 1] == "/home/mine.example.com" and _cmd[_cmd.index("--dbs") + 1] == "mine_db",
       "helper broker: the project's own folders and databases reach the CRM helper")
    ok(d1m._own_folders(_hp) == ["/home/u890356114/domains/hk.example.com"] and "/home/two.example.com" in d1m._own_folders(_two) and d1m.build_spec(d1p, d1dev)["dbs"] == ["d1spec_db"],
       "crm backup: the allowed folders and database names come from the project's own settings")

    # --- passkeys (Face ID / fingerprint): a software "phone" registers and signs in (owner 2026-12-25, the routes were never joined before)
    import base64 as _pb64, hashlib as _ph, cbor2 as _cbor
    from cryptography.hazmat.primitives.asymmetric import ec as _ec
    from cryptography.hazmat.primitives import hashes as _phash
    from werkzeug.security import generate_password_hash as _gph
    from app.models import User as _PU, WebAuthnCredential as _PC
    from app.models.setting import set_setting as _pset
    _b = lambda x: _pb64.urlsafe_b64encode(x).rstrip(b"=").decode()
    _ORIGIN = "http://localhost"

    class _Phone:
        def __init__(self): self.key, self.cid, self.count = _ec.generate_private_key(_ec.SECP256R1()), os.urandom(16), 0
        def _client(self, typ, challenge, origin): return json.dumps({"type": typ, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()
        def register(self, opts, origin=_ORIGIN):
            n = self.key.public_key().public_numbers()
            cose = _cbor.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
            auth = _ph.sha256(opts["rp"]["id"].encode()).digest() + bytes([0x45]) + bytes(4) + bytes(16) + len(self.cid).to_bytes(2, "big") + self.cid + cose
            return {"id": _b(self.cid), "rawId": _b(self.cid), "type": "public-key",
                    "response": {"clientDataJSON": _b(self._client("webauthn.create", opts["challenge"], origin)), "attestationObject": _b(_cbor.dumps({"fmt": "none", "attStmt": {}, "authData": auth}))}}
        def login(self, opts, origin=_ORIGIN, key=None):
            self.count += 1
            auth = _ph.sha256(opts["rpId"].encode()).digest() + bytes([0x05]) + self.count.to_bytes(4, "big")
            cd = self._client("webauthn.get", opts["challenge"], origin)
            sig = (key or self.key).sign(auth + _ph.sha256(cd).digest(), _ec.ECDSA(_phash.SHA256()))
            return {"id": _b(self.cid), "rawId": _b(self.cid), "type": "public-key", "response": {"clientDataJSON": _b(cd), "authenticatorData": _b(auth), "signature": _b(sig), "userHandle": None}}

    _pu = _PU(name="Passkey Person", email="passkey@demo.test", mobile="9999999999", role="developer", is_active=True, claude_level="darja1",
              password_hash=_gph("demo1234", method="pbkdf2:sha256"))
    db.session.add(_pu); db.session.commit()
    pk = app.test_client()
    ok(pk.post("/passkey/register/options", json={"password": "demo1234"}).status_code in (302, 401), "passkey: nobody signed out can register a device")
    with pk.session_transaction() as _s:
        _s["_user_id"], _s["_fresh"], _s["_last_act"] = _pu.get_id(), True, time.time()
    ok(pk.post("/passkey/register/options", json={"password": "wrong"}).status_code == 403, "passkey: registering needs the current password")
    db.session.refresh(_pu); _pu.failed_logins = 0; db.session.commit()
    _phone = _Phone()
    _ro = pk.post("/passkey/register/options", json={"password": "demo1234"}).get_json()
    _rv = pk.post("/passkey/register/verify", json={"token": _ro.get("token"), "credential": _phone.register(_ro["options"])}).get_json()
    ok(_rv.get("ok") is True and _PC.query.filter_by(user_id=_pu.id).count() == 1, "passkey: a device is registered after password check")

    def _sign_in(phone, **kw):
        cl = app.test_client()
        o = cl.post("/passkey/login/options").get_json()
        body = {"token": o.get("token"), "credential": phone.login(o["options"], **kw)}
        return cl, cl.post("/passkey/login/verify", json=body), body

    _cl, _r, _body = _sign_in(_phone)
    ok(_r.status_code == 200 and _r.get_json().get("ok") and _cl.get("/projects").status_code == 200, "passkey: the registered device signs in and reaches the projects page")
    ok(app.test_client().post("/passkey/login/verify", json=_body).status_code != 200, "passkey: the same answer cannot be used twice")
    ok(_sign_in(_phone, origin="https://evil.example")[1].status_code == 401, "passkey: an answer made for another website is refused")
    ok(_sign_in(_phone, key=_ec.generate_private_key(_ec.SECP256R1()))[1].status_code == 401, "passkey: a signature from another key is refused")
    ok(_sign_in(_Phone())[1].status_code == 401, "passkey: a device that was never registered is refused")
    db.session.refresh(_pu); _pu.failed_logins, _pu.locked_until, _pu.is_active = 0, None, False; db.session.commit()
    ok(_sign_in(_phone)[1].status_code == 403, "passkey: a person whose access is off cannot sign in with it")
    _pu.is_active = True; _row = _PC.query.filter_by(user_id=_pu.id).one(); _row.is_active = False; db.session.commit()
    ok(_sign_in(_phone)[1].status_code == 403, "passkey: a device that was turned off cannot sign in")
    _row.is_active = True; db.session.commit()
    _pset("passkeys_enabled", False); db.session.commit()
    ok(app.test_client().post("/passkey/login/options").status_code == 403, "passkey: the owner's Off switch stops it")
    _pset("passkeys_enabled", True); db.session.commit()
    ok(app.test_client().get("/login").status_code == 200, "passkey: the password login page is as before")
    db.session.delete(_row); db.session.delete(_pu); db.session.commit()

    # PWA: manifest, service worker and offline page are public; pages carry the install pieces; the worker never caches pages
    pc = app.test_client()
    r = pc.get("/manifest.webmanifest")
    ok(r.status_code == 200 and r.mimetype == "application/manifest+json", "PWA manifest is public, right type")
    mf = r.get_json()
    ok(mf["display"] == "standalone" and mf["scope"] == "/" and mf["start_url"].startswith("/"), "manifest: standalone app, whole site")
    ok({(i["sizes"], i["purpose"]) for i in mf["icons"]} >= {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}, "manifest: 192 / 512 / maskable icons")
    ok(all(pc.get(i["src"]).status_code == 200 for i in mf["icons"]), "manifest icons all load")
    r = pc.get("/sw.js")
    ok(r.status_code == 200 and "javascript" in r.mimetype and r.headers["Service-Worker-Allowed"] == "/" and "no-cache" in r.headers["Cache-Control"], "service worker: root scope, never HTTP-cached")
    ok(b'"/offline"' in r.data and b"navigate" in r.data, "service worker has the offline fallback")
    ok(pc.get("/offline").status_code == 200 and b"You are offline" in pc.get("/offline").data, "offline page is public")
    r = pc.get("/login")
    ok(b'rel="manifest"' in r.data and b"apple-touch-icon" in r.data and b"data-install" in r.data and b"js/pwa.js" in r.data, "login page has the PWA head + install button")

    # Claude plan usage (session / week) is the owner's: the route only served the retired chat before
    ok(dv.get("/claude-usage").status_code in (302, 403), "a developer cannot read a Claude account's plan usage")
    ok(c.get("/claude-usage").status_code == 200, "the owner can")

    # reading the plan usage never renews a login (a refresh from a page view once left an account logged out, 2026-12-16)
    from app import cc_logins as _ccl
    class _A:
        name = "Test account"
    class _R:
        returncode = 0
        def __init__(self, exp): self.stdout = f"{int(exp * 1000)}\nsk-ant-oat01-fake\n"
    _calls = []
    _orig = (_ccl._as_runner, _ccl.keep_alive, _ccl.creds_file)
    _ccl.creds_file = lambda a: "/nowhere"
    _ccl.keep_alive = lambda a: _calls.append("renew") or True
    import time as _t
    _ccl._as_runner = lambda *a, **k: _R(_t.time() + 600)                # 10 minutes left: below the 45 minute renewal mark
    ok(_ccl.access_token(_A(), renew=False) == "sk-ant-oat01-fake" and _calls == [], "usage: a token with 10 minutes left is used as it is, nothing is renewed")
    try:
        _ccl.access_token(_A())                                          # the fake file still says 10 minutes after the "renewal": it complains, but it did try
    except Exception:
        pass
    ok(_calls == ["renew"], "the beta-website path still renews a token that is about to run out")
    _calls.clear()
    _ccl._as_runner = lambda *a, **k: _R(_t.time() + 30)                 # nearly expired
    try:
        _ccl.access_token(_A(), renew=False); _failed = False
    except Exception:
        _failed = True
    ok(_failed and _calls == [], "usage: a token that is about to expire is not used and not renewed (the display just stays empty)")
    _ccl._as_runner, _ccl.keep_alive, _ccl.creds_file = _orig

    # the new Claude chat interface: an owner-only design preview with an example conversation (nothing is sent anywhere)
    tpid = Project.query.first().id
    cp = c.get(f"/projects/{tpid}/chat-preview")
    ok(cp.status_code == 200 and b'id="cx-root"' in cp.data and b"chat-demo.js" in cp.data, "the owner can open the chat interface preview")
    ok(dv.get(f"/projects/{tpid}/chat-preview").status_code in (302, 403, 404), "a developer cannot")

    # the terminal helper's chat side (2026-12-16): dialog detection decides whether typed text may be pasted into Claude's screen
    import importlib.machinery as _im, importlib.util as _iu
    def _load(path, name):
        l = _im.SourceFileLoader(name, path); sp = _iu.spec_from_loader(name, l); m = _iu.module_from_spec(sp); l.exec_module(m); return m
    _h = _load(os.path.join(os.path.dirname(__file__), "..", "deploy", "aidash-term"), "aterm_t")
    _prompt = "● PONG\n✻ Brewed for 1s\n────────\n❯ \n────────\n  ⏵⏵ auto mode on (shift+tab to cycle)\n"
    _perm = "Bash command\n touch x\n Do you want to proceed?\n ❯ 1. Yes\n   2. Yes, and always allow\n   4. No\n tab to amend · esc to cancel\n"
    _model = "means the full history gets re-read.\n  ❯ 1. Yes, switch to Sonnet 5.5\n    2. No, go back\n  enter to confirm · esc to cancel\n"
    ok(_h.pane_state(_prompt) == "ready" and _h.pane_state(_perm) == "dialog" and _h.pane_state(_model) == "dialog", "the helper tells an idle prompt from a permission / model dialog on Claude's screen")
    ok(_h.pane_state("older text\n" * 30 + _prompt) == "ready", "an old dialog far up the screen does not block typing")
    ok(_h.RID_RE.match("1797400273244348971") and not _h.RID_RE.match("../x") and "Escape" in _h.CHAT_KEYS and "y" not in _h.CHAT_KEYS, "chat-decide / chat-key only accept a numeric request id and a short list of keys")
    _rb = os.path.join(os.path.dirname(__file__), "..", "deploy", "default-runbook.md")
    _h.RUNBOOK = _rb; _fn = _h.full_note()
    ok(_fn.startswith(_h.OWNER_NOTE) and "AI-DAD DEFAULT RUNBOOK" in _fn and "Live me karun ya preview banau" in _fn and "a way of working" in _fn,
       "every terminal's Claude gets the owner's note PLUS the default runbook (preview first, publish steps, always-rules): no project needs its own copy")
    _h.RUNBOOK = "/nonexistent/runbook.md"
    ok(_h.full_note() == _h.OWNER_NOTE, "a missing runbook file never stops a terminal from starting: it falls back to the plain owner note")
    # PREVIEW LINK (owner 2026-12-17): Claude announces it with the root helper, the dashboard only reads it and shows an "Open preview" button
    import time as _tp
    from app import preview as _pv, chat as _cx2, workspace as _wsp
    _pvroot = _tf.mkdtemp(); _pvstate = _tf.mkdtemp(); os.makedirs(os.path.join(_pvroot, "pv-test"))
    _h.WORK_ROOT, _h.STATE_DIR = _pvroot, _pvstate
    def _helper_call(fn, *args):
        try:
            fn(list(args)); return ""
        except SystemExit as e:
            return str(e)
    ok(_helper_call(_h.cmd_preview, "pv-test", "https://pv.beta2.ivinfotech.com/login", "check", "the", "login") == "" and os.path.exists(os.path.join(_pvstate, "preview-pv-test.json")), "the helper records a preview for a project folder")
    _pj = json.load(open(os.path.join(_pvstate, "preview-pv-test.json")))
    ok(_pj["url"] == "https://pv.beta2.ivinfotech.com/login" and _pj["note"] == "check the login" and oct(os.stat(os.path.join(_pvstate, "preview-pv-test.json")).st_mode & 0o777) == "0o644", "with the note, readable by the dashboard")
    for bad_url in ("http://pv.example.com", "https://user:pw@pv.example.com", "javascript:alert(1)", "https://pv example.com", "https://x.com/<script>", "https://localhost"):
        ok(_helper_call(_h.cmd_preview, "pv-test", bad_url) != "", f"the helper refuses a preview address like {bad_url!r}")
    ok(_helper_call(_h.cmd_preview, "../etc", "https://a.example.com") != "" and _helper_call(_h.cmd_preview, "nofolder", "https://a.example.com") != "", "and a slug that is not a project folder")
    _pp = Project(name="Pv Test", slug="pv-test", client_name="T", tech_stack=[], host_type="vps", github_repo="company-org/new-crm", default_branch="main")
    db.session.add(_pp); db.session.commit()
    _cxk = _cx2.STATE_DIR; _cx2.STATE_DIR = _pvstate
    _rd = _pv.read(_pp)
    ok(_rd and _rd["host"] == "pv.beta2.ivinfotech.com" and _rd["note"] == "check the login", "the dashboard reads the announced preview")
    _pgp = c.get(f"/projects/{_pp.id}").data
    ok(b'id="po-preview"' in _pgp and b'href="https://pv.beta2.ivinfotech.com/login"' in _pgp and b'rel="noopener noreferrer"' in _pgp and b'data-pv="' in _pgp, "the project page has an Open preview button that the page keeps up to date (the dock bar is part of the open terminal)")
    ok(c.get(f"/projects/{_pp.id}/preview.json").get_json()["preview"]["url"] == "https://pv.beta2.ivinfotech.com/login" and dv.get(f"/projects/{_pp.id}/preview.json").status_code == 403, "the page polls the preview, owner only")
    open(os.path.join(_pvstate, "preview-pv-test.json"), "w").write(json.dumps({"url": "javascript:alert(1)", "note": "x", "at": _tp.time()}))
    ok(_pv.read(_pp) is None, "a file with a bad address is ignored by the dashboard even if something wrote it")
    open(os.path.join(_pvstate, "preview-pv-test.json"), "w").write(json.dumps({"url": "https://old.example.com", "note": "x", "at": _tp.time() - 8 * 86400}))
    ok(_pv.read(_pp) is None, "a preview older than 7 days disappears by itself")
    _off = c.get(f"/projects/{_pp.id}").data
    ok(b'id="po-preview"' in _off and b"is-off" in _off and b'aria-disabled="true"' in _off and b"Switches on when Claude has made a preview" in _off and b'href="https://old.example.com' not in _off, "with no preview the button is there but switched off (not clickable), and says when it switches on")
    _helper_call(_h.cmd_preview, "pv-test", "https://again.example.com"); _helper_call(_h.cmd_preview_clear, "pv-test")
    ok(_pv.read(_pp) is None and not os.path.exists(os.path.join(_pvstate, "preview-pv-test.json")), "preview-clear removes it")
    # PREVIEW ADDRESS MADE ONCE AND KEPT: `aidash-term site-ensure` (owner 2026-12-18)
    for _good, _tg in (("goalfoundation-abc.beta.ivinfotech.com", "local"), ("zobpot.beta2.ivinfotech.com", "vps2"), ("a.beta.ivinfotech.com", "local")):
        ok(_h.site_target(_good) == _tg, f"site-ensure accepts {_good} ({_tg})")
    for _bad in ("aided.ivinfotech.com", "x.beta.ivinfotech.com.evil.com", "-x.beta.ivinfotech.com", "a/b.beta.ivinfotech.com", "crm.ivinfotech.ca", "x.beta3.ivinfotech.com", "." + "a" * 50 + ".beta.ivinfotech.com", "x y.beta.ivinfotech.com", ""):
        ok(_h.site_target(_bad) is None, f"site-ensure refuses {_bad!r}")
    _sc = _h.site_script("zz.beta.ivinfotech.com", "8.3")
    ok("cyberpanel createWebsite" in _sc and "--ssl 1" in _sc and "httpd_config.conf.before-site-" in _sc and "OTHERS=" in _sc and "STATE=exists" in _sc and "deleteWebsite" not in _sc and "rm -rf /home" not in _sc and "zz.beta.ivinfotech.com" in _sc,
       "the site script: leaves an existing address alone, backs up the web server config, makes ONE site with SSL, compares every other site afterwards, and never deletes a site")
    class _FakeSp:
        calls = []
        class R:
            returncode = 0
        def run(self, args, input=None, text=None):
            self.calls.append((args, input)); r = self.R(); r.returncode = getattr(self, "rc", 0); return r
    _fsp = _FakeSp(); _sp_keep, _h.subprocess = _h.subprocess, _fsp; _h.SITES_DIR = os.path.join(_pvstate, "sites")
    try:
        _h.cmd_site_ensure(["zz.beta.ivinfotech.com"]); _ex = 0
    except SystemExit as e:
        _ex = e.code
    ok(_ex == 0 and _fsp.calls[-1][0] == ["bash", "-se"] and "zz.beta.ivinfotech.com" in _fsp.calls[-1][1] and os.path.exists(os.path.join(_pvstate, "sites", "zz.beta.ivinfotech.com.json")), "a .beta. address is made on this server and remembered")
    try:
        _h.cmd_site_ensure(["zobpot.beta2.ivinfotech.com", "--php", "8.4"]); _ex = 0
    except SystemExit as e:
        _ex = e.code
    ok(_fsp.calls[-1][0][0] == "ssh" and "root@187.127.130.116" in _fsp.calls[-1][0] and "PHP=8.4" in _fsp.calls[-1][1].replace("'", ""), "a .beta2. address is made on VPS 2 over SSH with the dashboard's key")
    _fsp.rc = 4
    try:
        _h.cmd_site_ensure(["fail.beta.ivinfotech.com"]); _ex = 0
    except SystemExit as e:
        _ex = e.code
    ok(_ex == 4 and not os.path.exists(os.path.join(_pvstate, "sites", "fail.beta.ivinfotech.com.json")), "a failed creation is not remembered and its exit code is passed on")
    _n_calls = len(_fsp.calls)
    ok(all(_helper_call(_h.cmd_site_ensure, *a_) != "" for a_ in (["bad.example.com"], ["x.beta.ivinfotech.com", "--php", "9.9"], ["x.beta.ivinfotech.com", "extra", "args", "here"], [])) and len(_fsp.calls) == _n_calls,
       "bad host, bad PHP version, extra words: refused before anything runs")
    _h.subprocess = _sp_keep

    # APP CHANGE ANNOUNCEMENT + THE PLAN THE APPS TAB FILLS IN (owner 2026-12-18: nothing to select, just Build and Download)
    from app import mobile as _mb
    _cx2.STATE_DIR = _pvstate
    _pp.mobile_apps = [{"dir": "FlutterAppCode", "name": "abc_online"}]; db.session.commit()
    ok(_helper_call(_h.cmd_app_change, "pv-test", "preview/map-colors", "FlutterAppCode", "--api", "goalfoundation.org.in", "Map", "colours", "changed") == ""
       and oct(os.stat(os.path.join(_pvstate, "appchange-pv-test.json")).st_mode & 0o777) == "0o644", "the helper records an app change (branch, app folder, the API the app talks to, a note)")
    for bad_args in (("pv-test", "bad branch;x", "FlutterAppCode"), ("pv-test", "ok", "../etc"), ("pv-test", "ok", "App", "--api", "http://x"), ("pv-test", "ok", "App", "--backend", "maybe"), ("nofolder", "ok", "App"), ("pv-test",)):
        ok(_helper_call(_h.cmd_app_change, *bad_args) != "", f"the helper refuses {bad_args!r}")
    _ac = _pv.app_change(_pp)
    ok(_ac["branch"] == "preview/map-colors" and _ac["app_dir"] == "FlutterAppCode" and _ac["api"] == "goalfoundation.org.in" and _ac["note"] == "Map colours changed", "the dashboard reads the announcement")
    _pl = _mb.plan(_pp)
    ok(_pl["app_dir"] == "FlutterAppCode" and _pl["branch"] == "preview/map-colors" and _pl["target"] == "live" and _pl["api_host"] == "goalfoundation.org.in" and _pl["fresh"] and not _pl["blocked"] and not _pl["choose_app"],
       "plan: the app and the branch Claude announced, and with no preview running it talks to the live API (nothing to choose)")
    _pg_ap = c.get(f"/projects/{_pp.id}").data
    ok(b"Claude changed the app. It is ready to build." in _pg_ap and b"preview/map-colors" in _pg_ap and b"goalfoundation.org.in" in _pg_ap and b'value="beta"' not in _pg_ap and b"Build test app" in _pg_ap,
       "the Apps tab shows what to build and where it points, with no 'Preview' option while no preview is running")
    open(os.path.join(_pvstate, "preview-pv-test.json"), "w").write(json.dumps({"url": "https://pv.beta.ivinfotech.com/", "note": "x", "at": _tp.time()}))
    _pl = _mb.plan(_pp)
    ok(_pl["target"] == "beta" and _pl["preview"]["host"] == "pv.beta.ivinfotech.com" and b'value="beta"' in c.get(f"/projects/{_pp.id}").data, "with a preview running the app talks to it by default and the Preview option appears")
    _helper_call(_h.cmd_app_change, "pv-test", "preview/map-colors", "FlutterAppCode", "--backend", "live"); _pl = _mb.plan(_pp)
    ok(_pl["target"] == "live", "Claude saying the app uses the live API wins over a running preview")
    _helper_call(_h.cmd_app_change, "pv-test", "feature/x", "FlutterAppCode", "--backend", "preview"); os.unlink(os.path.join(_pvstate, "preview-pv-test.json")); _pl = _mb.plan(_pp)
    ok(_pl["blocked"] and "no preview is running" in _pl["blocked"], "if Claude says the app needs the preview backend and there is none, the Apps tab says so instead of building against nothing")
    r = c.post(f"/projects/{_pp.id}/apps/build", data={}, follow_redirects=True)
    ok(b"needs the preview backend" in r.data, "and a Build press is refused until a preview exists (or the owner ticks 'live anyway')")
    _pp.mobile_apps = [{"dir": "FlutterAppCode", "name": "a"}, {"dir": "beta/FlutterAppCode_Saas", "name": "b"}]; db.session.commit()
    _helper_call(_h.cmd_app_change_clear, "pv-test"); _pl = _mb.plan(_pp)
    ok(_pl["choose_app"] and not _pl["from_claude"] and _pl["branch"] == "main" and not _pl["fresh"], "several apps and nothing announced: the owner is asked which app (the only time he has to choose), the main branch is the default")
    _pp.mobile_apps = []; db.session.commit()
    ok(_pv.app_change(_pp) is None, "after app-change-clear the announcement is gone")
    open(os.path.join(_pvstate, "appchange-pv-test.json"), "w").write(json.dumps({"branch": "x; rm -rf /", "app_dir": "App", "at": _tp.time()}))
    ok(_pv.app_change(_pp) is None, "an announcement file with a bad branch is ignored")
    _cx2.STATE_DIR = _cxk
    _hk = _load(os.path.join(os.path.dirname(__file__), "..", "deploy", "aidash-chat-hook"), "achook_t")
    _pd = _tf.mkdtemp(); open(os.path.join(_pd, "ping"), "w").close()
    _pc = _hk.prompt_context(_pd, {"prompt": "explain rebase"})
    ok(_pc and "**Summary**" in _pc["hookSpecificOutput"]["additionalContext"] and "Hinglish" in _pc["hookSpecificOutput"]["additionalContext"] and _pc["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit",
       "while the chat page is open the hook adds the 'end with a Hinglish > **Summary** block' note to the prompt")
    ok(_hk.prompt_context(_pd, {"prompt": "/compact"}) is None, "no summary note for a slash command")
    os.utime(os.path.join(_pd, "ping"), (0, 0))
    ok(_hk.prompt_context(_pd, {"prompt": "explain rebase"}) is None, "chat closed (ping old): the terminal's Claude gets no extra note, the terminal stays as plain as before")
    _um = os.umask(0o077); _hd = _tf.mkdtemp(); _hs = os.path.join(_hd, "s.jsonl")
    open(_hs, "w").write(""); _hk.TRANSCRIPT_ROOTS = (_hd,); _hk.sync_transcript(_hd, _hs)
    open(_hs, "a").write(json.dumps({"type": "assistant", "uuid": "z", "timestamp": "2026-12-16T05:01:00.000Z", "message": {"content": [{"type": "text", "text": "hi"}]}}) + "\n")
    _hk.sync_transcript(_hd, _hs); os.umask(_um)
    ok(os.path.exists(os.path.join(_hd, "transcript.jsonl")) and oct(os.stat(os.path.join(_hd, "transcript.jsonl")).st_mode & 0o777) == "0o644", "the hook's transcript copy is world-readable even when Claude runs with umask 077 (the chat got a PermissionError once)")
    # another project's transcript left over from an earlier terminal on the same port must never show up (owner 2026-12-17: Wire Soldering's chat in Rosenthal's page)
    import pwd as _pw, time as _tt
    _xd = _tf.mkdtemp(); _hk.TRANSCRIPT_ROOTS = (_xd,)
    _old = os.path.join(_xd, "-srv-workspaces-wire-soldering"); _new = os.path.join(_xd, "-srv-workspaces-rosenthal"); os.makedirs(_old); os.makedirs(_new)
    _oldf = os.path.join(_old, "e60d.jsonl")
    open(_oldf, "w").write(json.dumps({"type": "user", "timestamp": "2020-01-01T00:00:00.000Z", "message": {"content": "wire soldering question"}}) + "\n"
                           + json.dumps({"type": "assistant", "uuid": "w1", "timestamp": "2099-01-01T00:00:00.000Z", "message": {"content": [{"type": "text", "text": "secret wire soldering answer"}]}}) + "\n")
    _pdir = os.path.join(_xd, "chat-7681"); os.makedirs(_pdir)
    open(os.path.join(_pdir, "events.jsonl"), "w").write(json.dumps({"ev": "SessionStart", "t": _tt.time(), "p": {"transcript_path": os.path.join(_new, "364d.jsonl")}}) + "\n")
    open(os.path.join(_pdir, "tr.state"), "w").write(json.dumps({"path": _oldf, "off": 0}))
    ok(_hk.history(_pdir) == [], "a saved transcript path from ANOTHER project's earlier terminal gives no history")
    _hk.sync_transcript(_pdir)
    ok(not os.path.exists(os.path.join(_pdir, "transcript.jsonl")) or open(os.path.join(_pdir, "transcript.jsonl")).read() == "", "and its new messages are not copied into this chat either")
    _same = os.path.join(_new, "364d.jsonl")
    open(_same, "w").write(json.dumps({"type": "user", "timestamp": "2020-01-01T00:00:00.000Z", "message": {"content": "rosenthal question"}}) + "\n")
    open(os.path.join(_pdir, "tr.state"), "w").write(json.dumps({"path": _same, "off": 0}))
    ok([h["text"] for h in _hk.history(_pdir) if h["type"] == "user"] == ["rosenthal question"], "the same project's own earlier conversation is still shown (a resumed session)")
    _h.STATE_DIR = _xd; _h.DASH_USER = _pw.getpwuid(os.getuid()).pw_name
    open(os.path.join(_pdir, "tr.state"), "w").write(json.dumps({"path": _oldf, "off": 5}))
    _h.prep_chat(7681)
    ok(not os.path.exists(os.path.join(_pdir, "tr.state")) and os.path.getsize(os.path.join(_pdir, "events.jsonl")) == 0, "a new terminal on a port forgets which transcript the previous one followed")
    _st = json.load(open(os.path.join(_pdir, "settings.json")))
    _allow = _st.get("permissions", {}).get("allow", [])
    ok(len(_allow) == 10 and all(r.startswith("Bash(") and r.endswith(":*)") for r in _allow)
       and {r.split(" ")[-1].rstrip(":*)") for r in _allow} == {"preview", "preview-clear", "app-change", "app-change-clear", "site-ensure"}
       and all("aidash-term " in r for r in _allow) and not any(x in " ".join(_allow) for x in ("Bash(*)", "Bash(:*)", " rm", "ssh", "sudo", "cyberpanel", "git ")) and set(_st.keys()) == {"hooks", "permissions"} and "deny" not in _st["permissions"],
       "a new terminal's settings pre-approve ONLY the helper's five announce / preview-address commands (both ways of writing the path), nothing broader")
    ok(len(_hk.clip("x" * 50000)) < 20100 and _hk.clip({"a": ["y" * 30000]})["a"][0].endswith("[cut]"), "the hook cuts huge tool outputs before they are written")

    # ---------- the chat interface's server side: hook events + transcript copy -> chat events; messages / answers go to the root helper ----------
    from app import chat as chat_mod, terminal as _tm
    import tempfile as _tf
    _cd = _tf.mkdtemp(); _port_dir = os.path.join(_cd, "chat-7681"); os.makedirs(_port_dir)
    for _f in ("settings.json", "events.jsonl", "transcript.jsonl", "ping"):
        open(os.path.join(_port_dir, _f), "w").write("{}" if _f == "settings.json" else "")
    _saved = (chat_mod.STATE_DIR, _tm.open_for, _tm.run_helper_input, dict(chat_mod._FEEDS))
    chat_mod.STATE_DIR = _cd; chat_mod._FEEDS.clear()
    _chp = Project.query.first()
    _tm.open_for = lambda pid: {"project_id": _chp.id, "port": 7681, "token": "t" * 48}
    _calls = []
    _hist = {"data": [{"type": "user", "text": "earlier question"}, {"type": "assistant", "text": "earlier answer"}, {"type": "tool", "name": "Bash", "input": {"command": "ls"}, "status": "done", "summary": "ok", "output": "a"}]}
    _pane = {"text": "❯ \n────\n  ⏸ manual mode on · ? for shortcuts\n", "rc": 0}      # (the screen agrees with the "default" mode the fake hooks report)
    def _fake_helper(args, data="", timeout=30):
        _calls.append((list(args), data))
        if args[0] == "chat-pane": return 0, _pane["text"]
        if args[0] == "chat-history": return 0, json.dumps(_hist["data"])
        if args[0] == "chat-send" and _pane["rc"] == 3: return 3, "Claude is waiting in a dialog; answer it first"
        return 0, "sent"
    _tm.run_helper_input = _fake_helper
    def _ev(ev, t, p, rid=None):
        open(os.path.join(_port_dir, "events.jsonl"), "a").write(json.dumps({"ev": ev, "t": t, "rid": rid or str(int(t * 1000)), "p": p}) + "\n")
    def _tr(rec):
        open(os.path.join(_port_dir, "transcript.jsonl"), "a").write(json.dumps(rec) + "\n")
    def _poll(**q):
        return c.get(f"/projects/{_chp.id}/chat/poll", query_string=q).get_json()
    _ev("SessionStart", 1, {"session_id": "s1", "model": "claude-sonnet-5-5"})
    _ev("UserPromptSubmit", 2, {"prompt": "Run echo hi", "permission_mode": "default", "prompt_id": "pp1"})
    _ev("PreToolUse", 3, {"tool_name": "Bash", "tool_use_id": "T1", "tool_input": {"command": "echo hi"}})
    _ev("PermissionRequest", 3.1, {"tool_name": "Bash", "tool_input": {"command": "echo hi"}}, rid="1000000000000000001")
    j = _poll()
    kinds = [(e["type"], e.get("state") or e.get("status")) for e in j["events"]]
    ok(j["supported"] and kinds == [("user", None), ("tool", "run"), ("permission", "wait")] and j["status"]["state"] == "wait", "chat poll: a prompt, a running tool and a permission request become user / tool / permission events and the status 'waiting'")
    ok([h["type"] for h in j["history"]] == ["user", "assistant", "tool"] and j["reset"], "the first poll of a session also brings the conversation that was already in it (history)")
    ok([e for e in j["events"] if e["type"] == "permission"][0]["canAuto"], "in 'ask each time' mode a permission card offers 'Allow & use Auto mode'")
    ok(j["meta"]["model"] == "claude-sonnet-5-5" and j["meta"]["mode"] == "default", "chat poll: model and permission mode come from the hook payloads")
    ok(os.path.exists(os.path.join(_port_dir, "ping")), "chat poll touches the ping file (that is what makes the hooks wait for the chat)")
    r = c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000001", "behavior": "allow"})
    dec = [d for a, d in _calls if a[0] == "chat-decide"]
    ok(r.status_code == 200 and dec and json.loads(dec[-1]) == {"behavior": "allow"} and _calls[-1][0][2] == "1000000000000000001", "answering allow sends {behavior: allow} for that request id to the helper")
    ok(c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000001", "behavior": "allow"}).status_code == 409, "an already answered request cannot be answered twice")
    _ev("PostToolUse", 4, {"tool_name": "Bash", "tool_use_id": "T1", "tool_input": {"command": "echo hi"}, "tool_response": {"stdout": "hi\n", "stderr": "", "interrupted": False}})
    _tr({"k": "text", "t": 4.5, "id": "uu:0", "text": "Done, it printed hi."})
    _tr({"k": "usage", "t": 4.6, "used": 50000})
    _ev("Stop", 5, {"last_assistant_message": "Done, it printed hi.", "permission_mode": "default", "effort": {"level": "high"}, "context_window": {"context_window_size": 200000}})
    j2 = _poll(after=j["seq"], epoch=j["epoch"], hist=1)
    ok(j2["history"] == [] and not j2["reset"], "later polls (the chat says hist=1) do not repeat the history")
    k2 = [(e["type"], e["id"][:1]) for e in j2["events"]]
    ok([e for e in j2["events"] if e["type"] == "permission"][0]["state"] == "allowed", "the answered permission card is marked allowed")
    tool_done = [e for e in j2["events"] if e["type"] == "tool"][-1]
    ok(tool_done["status"] == "done" and tool_done["summary"] == "1 line of output" and "hi" in tool_done["output"], "a finished Bash tool carries its summary and output")
    ok(sum(1 for e in j2["events"] if e["type"] == "assistant") == 1 and any(e["type"] == "turn" and e["text"] == "Brewed for 3s" for e in j2["events"]), "the answer text comes once (from the transcript copy, not again from Stop) and the turn ends with 'Brewed for 3s'")
    ok(j2["status"]["state"] == "idle" and j2["meta"]["effort"] == "high" and j2["meta"]["ctx"] == {"used": 50000, "total": 200000}, "status goes idle at Stop; effort and the context use are reported")
    ok(_poll(after=j["seq"], epoch="other")["reset"] and len(_poll(after=j["seq"], epoch="other")["events"]) == j2["seq"], "a different epoch gets the whole history again")
    # a question from Claude: answered through updatedInput.answers
    _q = [{"question": "Which colour?", "header": "Colour", "options": [{"label": "Red", "description": ""}, {"label": "Blue", "description": ""}], "multiSelect": False}]
    _ev("UserPromptSubmit", 6, {"prompt": "ask me", "permission_mode": "default"})
    _ev("PermissionRequest", 6.5, {"tool_name": "AskUserQuestion", "tool_input": {"questions": _q}}, rid="1000000000000000002")
    j3 = _poll(after=j2["seq"], epoch=j2["epoch"])
    ok([e["type"] for e in j3["events"]] == ["user", "question"] and j3["events"][1]["questions"][0]["question"] == "Which colour?", "a question of Claude's becomes a question card (no tool row)")
    c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000002", "behavior": "allow", "answers": {"Which colour?": "Blue"}})
    dq = json.loads([d for a, d in _calls if a[0] == "chat-decide"][-1])
    ok(dq["behavior"] == "allow" and dq["updatedInput"]["answers"] == {"Which colour?": "Blue"} and dq["updatedInput"]["questions"] == _q, "the answer goes to Claude as updatedInput with the original questions plus answers")
    _ev("PermissionRequest", 7, {"tool_name": "Bash", "tool_input": {"command": "rm x"}}, rid="1000000000000000003")
    _poll(after=j3["seq"], epoch=j3["epoch"])
    c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000003", "behavior": "deny"})
    ok(json.loads([d for a, d in _calls if a[0] == "chat-decide"][-1])["behavior"] == "deny", "deny sends a deny decision")
    # history asked too early (the hook has not written its state yet) is asked AGAIN instead of being taken as "no history" for ever
    _f = chat_mod.feed_for(7681); _f.history = None; _f.history_at = 0.0; _f.first_t = time.time(); _hist["data"] = []
    _jh1 = _poll(after=_f.seq, epoch=_f.epoch, hist=0)
    ok(_jh1["history_ready"] is False and _jh1["history"] == [], "history asked right after the session started and still empty: 'not ready', not 'none'")
    _hist["data"] = [{"type": "user", "text": "the old question"}]; _f.history_at = 0.0
    _jh2 = _poll(after=_f.seq, epoch=_f.epoch, hist=0)
    ok(_jh2["history_ready"] and [h["text"] for h in _jh2["history"]] == ["the old question"], "...and arrives on a later poll once it exists")
    # the screen is the truth for the permission mode and fills model / effort before a hook has said them
    _pane["text"] = " ▐▛███▛█   Claude Code v2\n▝▜██████▀  Haiku 5.5 with high effort · Claude Pro\n❯ \n  ⏸ manual mode on · ? for shortcuts\n"
    _f.meta["model"] = ""; _f.meta["effort"] = ""; _f.look(force=True)
    ok(_f.meta["model"] == "haiku" and _f.meta["effort"] == "high" and _f.meta["mode"] == "default", "model, effort and permission mode are read from the screen when no hook has told them (and the mode follows shift+tab pressed in the terminal)")
    _pane["text"] = "❯ \n  ⏵⏵ auto mode on (shift+tab to cycle)\n"; _f.look(force=True)
    ok(_f.meta["mode"] == "auto", "the mode chip follows the terminal's status line")
    # the same answer must not appear twice: Stop is read first (fallback text), the transcript copy of that text arrives a moment later
    _ev("UserPromptSubmit", 7.2, {"prompt": "say hi", "permission_mode": "default"})
    _ev("Stop", 7.3, {"last_assistant_message": "Hi there!", "permission_mode": "default"})
    _jr1 = _poll()
    _tr({"k": "text", "t": 7.25, "id": "late:0", "text": "Hi there!"})
    _jr2 = _poll()
    _all = [e for e in chat_mod.feed_for(7681).events if e["type"] == "assistant" and e["text"] == "Hi there!"]
    ok(len(_all) == 1, "an answer taken from the Stop hook and the same text arriving from the transcript afterwards show up once")
    # "Allow & use Auto mode": allow the request and press shift+tab until Auto (ask each time -> auto = 3 presses)
    _ev("PermissionRequest", 7.5, {"tool_name": "Bash", "tool_input": {"command": "make"}, "permission_mode": "default"}, rid="1000000000000000004")
    _poll(); _n0 = len(_calls)
    c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000004", "behavior": "allow", "autoMode": True})
    _after = _calls[_n0:]
    ok([a[0][0:3] for a in _after if a[0][0] == "chat-key"] == [["chat-key", "7681", "BTab"]] * 3 and json.loads([d for a, d in _after if a[0] == "chat-decide"][0]) == {"behavior": "allow"}, "'Allow & use Auto mode' sends allow, then three shift+tab presses")
    ok(any(e.get("auto") for e in _poll()["events"] if e["type"] == "permission"), "the card then says it switched to Auto mode")
    # the chat's "Send answer" sends {behavior: allow, answers}; answers WITHOUT a behavior are an allow too (the first real run turned them into a deny)
    _ev("PermissionRequest", 7.8, {"tool_name": "AskUserQuestion", "tool_input": {"questions": _q}}, rid="1000000000000000008")
    _poll()
    c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000008", "answers": {"Which colour?": "Blue"}})
    _dq2 = json.loads([d for a, d in _calls if a[0] == "chat-decide"][-1])
    ok(_dq2["behavior"] == "allow" and _dq2["updatedInput"]["answers"] == {"Which colour?": "Blue"}, "answers sent without an explicit behavior are an allow, not a deny")
    # a denied tool never gets a PostToolUse: its row must not stay on "Running..." (found in the first real test run)
    _ev("PreToolUse", 8.0, {"tool_name": "Bash", "tool_use_id": "T9", "tool_input": {"command": "rm y"}})
    _ev("PermissionRequest", 8.1, {"tool_name": "Bash", "tool_input": {"command": "rm y"}}, rid="1000000000000000009")
    _poll()
    c.post(f"/projects/{_chp.id}/chat/answer", json={"id": "1000000000000000009", "behavior": "deny"})
    _jden = [e for e in chat_mod.feed_for(7681).events if e["type"] == "tool" and e["id"] == "tT9"]
    ok(_jden[0]["status"] == "run" and _jden[-1]["status"] == "skip" and _jden[-1]["summary"] == "Denied", "a denied tool row becomes 'Denied' instead of staying on Running")
    _ev("PreToolUse", 8.5, {"tool_name": "Read", "tool_use_id": "T10", "tool_input": {"file_path": "/x"}})
    _ev("Stop", 9.0, {"last_assistant_message": "stopped", "permission_mode": "default"})
    _poll()
    _jst = [e for e in chat_mod.feed_for(7681).events if e["type"] == "tool" and e["id"] == "tT10"]
    ok(_jst[-1]["status"] == "skip" and _jst[-1]["summary"] == "Not run", "a tool that never finished is closed when the turn ends")
    # typing into the terminal
    ok(c.post(f"/projects/{_chp.id}/chat/send", data={"text": "hello Claude"}).status_code == 200 and _calls[-1] == (["chat-send", "7681"], "hello Claude"), "a chat message is typed into the terminal through chat-send")
    _pane["rc"] = 3
    rs = c.post(f"/projects/{_chp.id}/chat/send", data={"text": "again"})
    ok(rs.status_code == 409 and rs.get_json()["busy"], "while Claude waits in a dialog the message is refused (the helper's check) and the chat is told")
    _pane["rc"] = 0
    ok(c.post(f"/projects/{_chp.id}/chat/send", data={"text": "  "}).status_code == 400, "an empty message is refused")
    c.post(f"/projects/{_chp.id}/chat/stop"); ok(_calls[-1][0] == ["chat-key", "7681", "Escape"], "Stop presses Escape")
    c.post(f"/projects/{_chp.id}/chat/meta", json={"kind": "effort", "value": "high"}); ok(_calls[-1] == (["chat-send", "7681"], "/effort high"), "changing the effort types /effort high")
    c.post(f"/projects/{_chp.id}/chat/meta", json={"kind": "model", "value": "sonnet"}); ok(_calls[-1] == (["chat-send", "7681"], "/model sonnet"), "changing the model types /model sonnet")
    ok(c.post(f"/projects/{_chp.id}/chat/meta", json={"kind": "model", "value": "x; rm -rf /"}).status_code == 400 and chat_mod.mode_presses("auto", "plan") == 3 and chat_mod.mode_presses("plan", "auto") == 1, "model names are checked; permission mode = the right number of shift+tab presses")
    ok(c.post(f"/projects/{_chp.id}/chat/key", json={"key": "y"}).status_code == 400, "only a short list of keys can be pressed")
    # a menu no hook reports (first-run notice): shown as a dialog with its numbered options
    _pane["text"] = "Selected text auto-copies to your clipboard\n ❯ 1. Yes, try it\n   2. Not now\n enter to confirm · esc to cancel\n"
    chat_mod.feed_for(7681).look(force=True)
    _jd = _poll()
    ok(_jd["dialog"] and [o["key"] for o in _jd["dialog"]["options"]] == ["1", "2"] and "auto-copies" in _jd["dialog"]["title"], "a menu that only shows on the screen becomes a dialog card with its numbered options")
    _acct = ("✻ Cogitated for 1s · done 9:51 AM\n" + "▔" * 80 + "\n  This session belongs to another account\n\n  Started as    another account         \n  Logged in as  me@example.com    \n\n"
             "  ❯ Exit Claude Code\n    Change login    \n    Copy to me@example.com and continue                                   \n\n\n  enter to confirm · esc to exit        \n")
    _pd = chat_mod.parse_dialog(_acct)
    ok(_pd and _pd["kind"] == "menu" and [o["label"] for o in _pd["options"]] == ["Exit Claude Code", "Change login", "Copy to me@example.com and continue"] and _pd["selected"] == 0,
       "the REAL 'this session belongs to another account' screen is parsed into its three entries with the highlighted one")
    ok(_pd["title"] == "This session belongs to another account" and "Logged in as me@example.com" in _pd["detail"] and "Cogitated" not in _pd["title"] + _pd["detail"] and _pd["primary"] == 2 and _pd["hint"],
       "its title is the menu's own heading (not a line of the conversation above), the details follow, and 'Copy to … and continue' is the recommended entry")
    _acct2 = ("✻ Cogitated for 1s · done 9:51 AM\n" + "▔" * 80 + "\n  Copy this session to me@example.com?\n\n  Continuing this conversation in a new account shares its history, including\n  the files that Claude read, with that account.\n\n"
              "    Continue        \n  ❯ Go Back                                                 \n\n\n  enter to confirm · esc to cancel      \n")
    _pd2 = chat_mod.parse_dialog(_acct2)
    ok(_pd2["title"] == "Copy this session to me@example.com?" and [o["label"] for o in _pd2["options"]] == ["Continue", "Go Back"] and _pd2["selected"] == 1 and _pd2["primary"] == 0,
       "the REAL second confirmation ('Copy this session to …?', Go Back is highlighted) is parsed too; Continue is the recommended entry")
    _pane["text"] = _acct; chat_mod.feed_for(7681).look(force=True); _n1 = len(_calls)
    c.post(f"/projects/{_chp.id}/chat/choose", json={"index": 2})
    ok([a[0][2] for a in _calls[_n1:] if a[0][0] == "chat-key"] == ["Down", "Down", "Enter"], "choosing the third entry presses Down, Down, Enter")
    ok(c.post(f"/projects/{_chp.id}/chat/choose", json={"index": 1}).status_code == 409, "a menu that is gone cannot be chosen from")
    _pane["text"] = "❯ \n"; chat_mod.feed_for(7681).look(force=True)
    # Esc: no Stop hook — the transcript copy says "interrupted"
    _pane["text"] = "❯ \n"
    _ev("UserPromptSubmit", 20, {"prompt": "long job", "permission_mode": "default"})
    _tr({"k": "interrupt", "t": 21})
    chat_mod.feed_for(7681).look(force=True)
    _ji = _poll()
    ok(any(e["type"] == "note" and e["text"] == "Interrupted" for e in _ji["events"]) and _ji["status"]["state"] == "idle", "an interrupted turn (no Stop hook) shows 'Interrupted' and the chat goes idle")
    ok(dv.get(f"/projects/{_chp.id}/chat/poll").status_code in (302, 403, 404) and dv.post(f"/projects/{_chp.id}/chat/send", data={"text": "x"}).status_code in (302, 403, 404), "a developer can neither read nor type into the chat")
    c.post(f"/projects/{_chp.id}/chat/poll") ; _ping = os.path.join(_port_dir, "ping"); os.utime(_ping, None)
    c.post(f"/projects/{_chp.id}/chat/leave")
    ok(os.path.getmtime(_ping) == 0, "leaving the chat view makes `ping` old at once, so a waiting permission hook gives the terminal's own dialog back")
    os.remove(os.path.join(_port_dir, "transcript.jsonl")); os.mkdir(os.path.join(_port_dir, "transcript.jsonl")); chat_mod._FEEDS.clear()   # unreadable: a directory where the file should be
    _jbad = _poll()
    ok(_jbad["ok"] and "cannot read" in _jbad["problem"], "an unreadable transcript copy is reported as a problem, the poll does not fail")
    os.rmdir(os.path.join(_port_dir, "transcript.jsonl")); open(os.path.join(_port_dir, "transcript.jsonl"), "w").close()
    os.remove(os.path.join(_port_dir, "settings.json")); chat_mod._FEEDS.clear()
    ok(_poll().get("supported") is False and c.post(f"/projects/{_chp.id}/chat/send", data={"text": "x"}).status_code == 409, "a terminal opened before the chat existed says so instead of failing")
    _tm.open_for = lambda pid: None
    ok(_poll().get("running") is False, "no terminal open: running is false")
    chat_mod.STATE_DIR, _tm.open_for, _tm.run_helper_input = _saved[0], _saved[1], _saved[2]
    chat_mod._FEEDS.clear()

    # terminal records (2026-12-16): a concurrent poll at an account switch once deleted the NEW terminal's record; a running terminal must never become invisible
    from app import workspace as _ws
    _ap = Project(name="Adopt Me", slug="adopt-me", client_name="T", tech_stack=[], host_type="vps"); db.session.add(_ap); db.session.commit()
    _keep_recs = term_mod.get_setting(term_mod.KEY); term_mod.set_setting(term_mod.KEY, {}); db.session.commit()
    _orig_t = (term_mod.unit_active, term_mod.unit_gone, term_mod._unit_info)
    _real_gone = term_mod.unit_gone      # (already the test's own stub by now; the real logic is checked through systemd_says_gone)
    class _RC:
        def __init__(self, rc): self.returncode = rc
    _real_run = term_mod.subprocess.run
    term_mod.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(OSError("fork failed"))
    ok(term_mod.systemd_says_gone(7683) is False, "a failed systemctl check is NOT taken as 'the terminal ended'")
    term_mod.subprocess.run = lambda *a, **k: _RC(3)
    ok(term_mod.systemd_says_gone(7683) is True, "systemd saying 'not active' is")
    term_mod.subprocess.run = _real_run
    term_mod.unit_active = lambda port=7681: port == 7683
    term_mod.unit_gone = lambda port=7681: port != 7683
    term_mod._unit_info = lambda port: ("b" * 48, str(_ws.root_for(_ap)), "a2") if port == 7683 else None
    term_mod._adopt_checked.clear()
    _sad = term_mod.open_for(_ap.id)
    ok(_sad and _sad["port"] == 7683 and _sad["token"] == "b" * 48 and _sad.get("adopted"), "a terminal that runs but has no record is adopted from its systemd unit (token, port, folder)")
    term_mod.finish({"project_id": _ap.id, "token": "c" * 48, "port": 7683, "at": 1})
    ok(term_mod.open_for(_ap.id)["token"] == "b" * 48, "finishing an OLD record (other token) does not delete the newer terminal's record")
    term_mod.unit_active, term_mod.unit_gone, term_mod._unit_info = _orig_t[0], _real_gone, _orig_t[2]
    term_mod.set_setting(term_mod.KEY, _keep_recs or {}); db.session.commit()

    # CSRF is on outside tests
    app.config["WTF_CSRF_ENABLED"] = True
    ok(app.test_client().post("/login", data={"login": "x", "password": "y"}).status_code == 400, "POST without CSRF token is refused")
    ok(app.test_client().post("/a/not-a-real-link", data={"decision": "approved"}).status_code == 200, "client approval link works without a session/CSRF cookie")
    ok(app.test_client().post("/changes/1/send").status_code in (400, 302, 401), "owner send still needs login/CSRF")

import shutil
shutil.rmtree(TMP, ignore_errors=True)
if FAILED:
    print(f"{len(FAILED)} check(s) FAILED, {len(PASSED)} passed:")
    for f_ in FAILED:
        print("  -", f_)
    sys.exit(1)
print(f"OK — {len(PASSED)} checks passed")
