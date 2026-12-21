"""Mobile apps (CHANGES Step 10): Flutter apps in a project's repo get TEST builds on Codemagic that talk to the
beta — never to live.

How a test build is made:
1. The dashboard's checkout of the change's branch (or the default branch) gets a `codemagic.yaml` and is pushed as
   its own branch `aidash/app-…` — the change branch and the default branch are never touched.
2. Codemagic builds that branch. Before building, the app's live address (e.g. http://eyenosis.com/api) is replaced
   with the beta's (https://<slug>.beta…), and the build stops if the live address is still there.
3. The dashboard reads the build state (page view + the 5-minute monitor timer) and, when it is ready, keeps a public
   download link (7 days) — shown with a QR code to open on a phone."""
import os
import re
from datetime import timedelta
from pathlib import Path

from app import codemagic
from app import workspace as ws
from app.alerts import raise_alert
from app.auth import log
from app.clock import now
from app.extensions import db
from app.models import AppBuild

SKIP_DIRS = {".git", "vendor", "node_modules", ".dart_tool", "build", ".idea", "ios", "android", "storage", "public"}
DIR_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$")
RUNNING = ("queued", "building")


class MobileError(Exception):
    pass


def find_apps(root):
    """Flutter apps in a checkout: folders (up to 3 deep) with a pubspec.yaml that uses the Flutter SDK + an android/ folder."""
    found = []
    root = str(root)
    for top, dirs, files in os.walk(root):
        rel = os.path.relpath(top, root)
        depth = 0 if rel == "." else rel.count("/") + 1
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")] if depth < 3 else []
        if "pubspec.yaml" in files and os.path.isdir(os.path.join(top, "android")):
            try:
                text = open(os.path.join(top, "pubspec.yaml"), encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if "sdk: flutter" not in text:
                continue
            m = re.search(r"^name:\s*([\w-]+)", text, re.M)
            d = "." if rel == "." else rel
            if DIR_RE.match(d) or d == ".":
                found.append({"dir": d, "name": m.group(1) if m else os.path.basename(top)})
    return sorted(found, key=lambda a: a["dir"])


def workflow_id(app_dir):
    return "aidash_android_" + re.sub(r"\W", "_", "root" if app_dir == "." else app_dir)


_FLUTTER_RELEASES = {}


def flutter_pin(root, app_dir):
    """The Flutter version to build with. "stable" moves on every few weeks and soon needs a newer Gradle / Java than the app was
    made for (pawcount, 2026-12-03: Flutter 3.50 wants Gradle 9.3, the app has 8.14). So pin the newest stable Flutter whose Dart is the
    one in the app's pubspec.lock (its lowest Dart). Falls back to "stable" when it can't be worked out."""
    import json as _json
    try:
        lock = (Path(str(root)) / app_dir / "pubspec.lock").read_text()
        m = re.search(r'^\s*dart:\s*"[>=^\s]*(\d+)\.(\d+)\.', lock, re.M)
        if not m:
            return "stable"
        want = f"{m.group(1)}.{m.group(2)}."
        if not _FLUTTER_RELEASES:
            import requests
            r = requests.get("https://storage.googleapis.com/flutter_infra_release/releases/releases_linux.json", timeout=15)
            _FLUTTER_RELEASES["rows"] = [x for x in r.json().get("releases", []) if x.get("channel") == "stable"]
        for x in _FLUTTER_RELEASES["rows"]:           # newest first
            if str(x.get("dart_sdk_version") or "").startswith(want):
                return x["version"]
    except Exception:
        pass
    return "stable"


def yaml_for(apps):
    """codemagic.yaml with one Android test workflow per app. LIVE_HOST / BETA_HOST come in as build variables."""
    out = ["# Made by the AI Project Dashboard on its own build branch — TEST builds only.",
           "# The app is pointed at the beta before it is built; a build that still has the live address stops.",
           "workflows:"]
    for a in apps:
        d = a["dir"]
        art = ("" if d == "." else d + "/") + "build/app/outputs/flutter-apk/*.apk"
        out += [f"  {workflow_id(d)}:",
                f"    name: Test APK - {a['name']} (beta)",
                "    instance_type: mac_mini_m2",
                "    max_build_duration: 60",
                "    environment:",
                f"      flutter: {a.get('flutter') or 'stable'}",
                "      java: 17",
                "    scripts:",
                "      - name: Point the app at the beta (never live)",
                "        script: |",
                f"          cd \"{d}\"",
                "          if [ \"${KEEP_LIVE:-}\" = \"1\" ]; then",
                "            echo \"This test app talks to the LIVE API (the owner chose that); the address is left as it is\"",
                "          else",
                "          LIVE_RE=$(printf '%s' \"$LIVE_HOST\" | sed 's/[.]/\\\\./g')",
                "          for f in $(grep -rlE \"https?://(www\\.)?$LIVE_RE\" lib assets 2>/dev/null || true); do",
                "            perl -pi -e \"s#https?://(www\\.)?\\Q$LIVE_HOST\\E(?![\\w-]|\\.\\w)#https://$BETA_HOST#g\" \"$f\"",
                "            echo \"beta address in $f\"",
                "          done",
                "          if grep -rqE \"//(www\\.)?$LIVE_RE\" lib assets 2>/dev/null; then echo \"The live address is still in the app\"; exit 1; fi",
                "          fi",
                "      - name: Build the test APK",
                "        script: |",
                f"          cd \"{d}\"",
                "          flutter config --jdk-dir=\"$JAVA_HOME\"",     # Flutter picks its own (newer) Java otherwise; Gradle 8 can't run on it
                "          java -version",
                # a release build reads android/key.properties (the real signing key is never in git): a throw-away key signs the TEST apk
                "          if [ -d android ] && [ ! -f android/key.properties ]; then",
                "            keytool -genkeypair -keystore /tmp/aidash-test.jks -storepass aidashtest -keypass aidashtest -alias test -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=AI Dashboard test build' >/dev/null 2>&1",
                "            printf 'storePassword=aidashtest\\nkeyPassword=aidashtest\\nkeyAlias=test\\nstoreFile=/tmp/aidash-test.jks\\n' > android/key.properties",
                "          fi",
                "          flutter pub get",
                "          flutter build apk --release",
                "    artifacts:",
                f"      - {art}"]
    return "\n".join(out) + "\n"


def _tgit(cwd, *args, auth=False):
    """git for the build's OWN short-lived clone (nobody else can write there, so `workspace.git`'s clean-up of .git/config, which would also drop the
    sparse / partial-clone settings, is not needed). Same safe flags, same token handling (a one-command header, never stored)."""
    import subprocess
    cmd = ["git"] + ws.GIT_SAFE + (ws._auth_args() if auth else []) + list(args)
    try:
        r = subprocess.run(cmd, cwd=str(cwd), env=ws._env(), capture_output=True, text=True, timeout=ws.GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ws.WorkspaceError(f"git {args[0]} took too long.")
    if r.returncode != 0:
        raise ws.WorkspaceError(f"git {args[0]} failed: {((r.stderr or r.stdout).strip().splitlines() or ['unknown error'])[-1][:200]}")
    return r.stdout


BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,98}$")


def _hosts(project, target="beta"):
    """(live host, host the test app is pointed at). target 'beta' = the project's preview (when Claude announced one) or the beta address; 'live' = the live API itself."""
    from app import preview
    from app.betas import _hosts as hosts
    live, beta = hosts(project)
    if target == "live":
        if not live:
            raise MobileError("Set the live address first.")
        return live, live
    pv = preview.read(project)
    if pv:
        beta = pv["host"]
    if not live or not beta or live == beta:
        raise MobileError("Set the live and beta addresses first — the test app is pointed at the beta.")
    return live, beta


def scan(project):
    """Look for Flutter apps on the default branch and remember them on the project. Reads the repo through the GitHub API: no clone, the project's
    workspace (where Claude may be working) is never touched."""
    from app import github
    base = project.default_branch or "main"
    try:
        project.mobile_apps = github.find_flutter_apps(project.github_repo, base)
    except github.GitHubError as e:
        raise MobileError(f"Could not read the repo: {e}")
    db.session.commit()
    return project.mobile_apps


def start(project, app_dir, user, change=None, branch=None, target="beta"):
    """Start a test build (Android APK) of one app — from the change's branch, from `branch`, or the default branch. It is made from its OWN short-lived
    clone in /var/tmp, so the project's workspace (and a terminal open on it) is never touched. target 'beta' points the app at the preview / beta, 'live' leaves the live API."""
    import shutil
    import tempfile
    apps = {a["dir"]: a for a in (project.mobile_apps or [])}
    if app_dir not in apps:
        raise MobileError("That app folder is not one of this project's apps — press “Look for apps” first.")
    if target not in ("beta", "live"):
        raise MobileError("Pick what the test app should talk to.")
    live_host, beta_host = _hosts(project, target)
    base = project.default_branch or "main"
    branch = (branch or "").strip()
    if branch and not BRANCH_RE.match(branch):
        raise MobileError("That branch name is not valid.")
    source = branch or (change.branch if change is not None and change.branch else base)
    build_branch = f"aidash/app-{'change-' + str(change.id) if change is not None else re.sub(r'[^A-Za-z0-9-]', '-', source).strip('-')[:40] or 'main'}"
    try:
        app_id = codemagic.app_id_for(project.github_repo, private=bool(project.repo_private))      # first: a Codemagic app that cannot read the repo is told before anything is pushed
    except codemagic.CodemagicError as e:
        raise MobileError(str(e))
    tmp = Path(tempfile.mkdtemp(prefix="aidash-app-", dir="/var/tmp"))
    dest = tmp / "repo"
    try:
        # a SPARSE, shallow clone: only the app folders + the root files are checked out (a repo may hold GBs of images: Goalfoundation has 5 GB tracked)
        _tgit(tmp, "clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout", "--branch", source, ws.remote_url(project), str(dest), auth=True)
        _tgit(dest, "sparse-checkout", "set", "--cone", *[a["dir"] for a in apps.values() if a["dir"] != "."])
        _tgit(dest, "checkout", "--quiet", source, auth=True)
        _tgit(dest, "checkout", "-B", build_branch, "--quiet")
        pinned = [dict(a, flutter=flutter_pin(dest, a["dir"])) for a in apps.values()]
        open(os.path.join(str(dest), "codemagic.yaml"), "w").write(yaml_for(pinned))
        _tgit(dest, "add", "codemagic.yaml")
        if _tgit(dest, "status", "--porcelain").strip():
            _tgit(dest, "commit", "--quiet", "-m", "AI Project Dashboard: test build settings (codemagic.yaml)")
        _tgit(dest, "push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{build_branch}", auth=True)
    except ws.WorkspaceError as e:
        raise MobileError(f"Could not prepare the build branch: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    variables = {"LIVE_HOST": live_host, "BETA_HOST": beta_host}
    if target == "live":
        variables["KEEP_LIVE"] = "1"
    try:
        build_id = codemagic.start_build(app_id, workflow_id(app_dir), build_branch, variables)
    except codemagic.CodemagicError as e:
        raise MobileError(str(e))
    b = AppBuild(project_id=project.id, change_id=change.id if change is not None else None, app_dir=app_dir,
                 branch=build_branch, cm_build_id=build_id, status="building", by_user_id=user.id if user else None, target=target, source=source)
    db.session.add(b)
    log("App build", project_id=project.id, user=user,
        details=f"Test APK of {app_dir} started (from {source}) → " + ("the LIVE API" if target == "live" else f"preview / beta {beta_host}"))
    db.session.commit()
    return b


def refresh(build):
    """Read a running build's state from Codemagic; when ready keep a 7-day download link and tell the owner."""
    if build.status not in RUNNING or not build.cm_build_id:
        return build
    try:
        state, files, raw = codemagic.build_state(build.cm_build_id)
    except codemagic.CodemagicError as e:
        build.error = str(e)[:255]
        db.session.commit()
        return build
    if state == "building":
        return build
    build.finished_at = now()
    if state == "ready" and files:
        try:
            url, expires = codemagic.public_url(files[0]["url"])
        except codemagic.CodemagicError as e:
            build.status, build.error = "failed", f"Built, but no download link: {e}"[:255]
            db.session.commit()
            return build
        build.status, build.file_url = "ready", url
        build.file_name = str(files[0].get("name") or "app.apk")[:200]
        build.url_expires_at = now() + timedelta(seconds=max(0, expires - int(__import__("time").time())))
        db.session.commit()
        raise_alert("approval", f"{build.project.name}: test app {build.app_dir} is ready (talks to the beta) — open the project to install it",
                    build.project)
    else:
        build.status = "canceled" if state == "canceled" else "failed"
        why = raw or state
        if "Authentication failed" in why or "Cannot access the repository" in why:
            why = "Codemagic cannot read the repo (no GitHub access for its app): delete the app in Codemagic and add it again with Add application → GitHub"
        build.error = ("Built, but no app file came out." if state == "ready" else f"Codemagic: {why}")[:255]
        db.session.commit()
        raise_alert("error", f"{build.project.name}: test app {build.app_dir} did not build ({build.error})", build.project)
    return build


def refresh_due():
    """Monitor timer: every running build once."""
    for b in AppBuild.query.filter(AppBuild.status.in_(RUNNING)).all():
        refresh(b)


def touched_apps(project, change):
    dirs = [a["dir"] for a in (project.mobile_apps or [])]
    files = [str(f.get("path") if isinstance(f, dict) else f) for f in (change.files or [])]
    return [d for d in dirs if d == "." and files or any(f == d or f.startswith(d.rstrip("/") + "/") for f in files)]


def qr_svg(url):
    """A QR code (inline SVG) so the download link opens straight on a phone."""
    import qrcode
    import qrcode.image.svg
    from markupsafe import Markup
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=6, border=2)
    return Markup(img.to_string(encoding="unicode"))


FREE_MINUTES = 500


def month_usage():
    """Codemagic build minutes the dashboard started this month, from its own records (all projects: the free 500 minutes belong to the whole Codemagic account).
    An estimate: finished - started per build (a running build counts up to now); failed builds count too. -> {minutes, builds, limit, level}."""
    t = now()
    start = t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    mins, n = 0.0, 0
    for b in AppBuild.query.filter(AppBuild.created_at >= start).all():
        end = b.finished_at or (t if b.status in RUNNING else b.created_at)
        mins += max(0.0, (end - b.created_at).total_seconds() / 60)
        n += 1
    level = "bad" if mins >= FREE_MINUTES else ("warn" if mins >= FREE_MINUTES * 0.8 else "ok")
    return {"minutes": round(mins), "builds": n, "limit": FREE_MINUTES, "level": level}


def plan(project):
    """What the Apps tab pre-fills so the owner only presses Build (owner 2026-12-18): the app, the branch Claude announced, and what the test app talks to
    (the preview when one is running, else the live API). {app_dir, branch, target, preview, api_host, note, from_claude, fresh, blocked, choose_app}."""
    from app import preview
    dirs = [a["dir"] for a in (project.mobile_apps or [])]
    ac = preview.app_change(project)
    app_dir = ac["app_dir"] if ac and ac["app_dir"] in dirs else (dirs[0] if len(dirs) == 1 else "")
    pv = preview.read(project)
    backend = ac["backend"] if ac else ""
    try:
        live_host = _hosts(project, "live")[0]
    except MobileError:
        live_host = ""
    built = False
    if ac:
        for b in AppBuild.query.filter_by(project_id=project.id).order_by(AppBuild.id.desc()).limit(10).all():
            if b.created_at.timestamp() > ac["at"] and (not app_dir or b.app_dir == app_dir):
                built = True
                break
    return {"app_dir": app_dir, "branch": ac["branch"] if ac else (project.default_branch or "main"), "preview": pv,
            "target": "beta" if pv and backend != "live" else "live", "api_host": (ac["api"] if ac and ac["api"] else live_host), "live_host": live_host,
            "note": ac["note"] if ac else "", "from_claude": bool(ac), "fresh": bool(ac) and not built, "built": built,
            "blocked": ("Claude says this change needs the preview backend, but no preview is running yet. Ask Claude to make one, or tick the box below to build against the live API anyway."
                        if backend == "preview" and not pv else ""),
            "choose_app": not app_dir and len(dirs) > 1}


def needs_build(project, change):
    """App folders this change touched that have no test build since Claude's last edit — the page highlights them
    (owner, 2026-10-22: builds are started by hand, after checking the web on beta)."""
    if change is None:
        return []
    last_claude = max((m.created_at for m in change.messages if m.sender == "claude"), default=None)
    out = []
    for d in touched_apps(project, change):
        b = AppBuild.query.filter_by(project_id=project.id, change_id=change.id, app_dir=d).order_by(AppBuild.id.desc()).first()
        if b is None or (last_claude is not None and b.created_at < last_claude) or b.status in ("failed", "canceled"):
            out.append(d)
    return out


def download_token(build):
    """Short secret for the phone link (the Codemagic link is ~400 characters — too dense to scan as a QR code)."""
    import hashlib
    import hmac
    from flask import current_app
    key = (current_app.config.get("SECRET_KEY") or "").encode()
    return hmac.new(key, f"apk:{build.id}:{build.file_url}".encode(), hashlib.sha256).hexdigest()[:24]
