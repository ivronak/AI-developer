"""Chat interface routes (owner only): poll what the owner's Claude terminal did, type a message / answer / stop into it.
Everything goes through app/chat.py and the root helper (`aidash-term chat-*`); the old dashboard chat is not involved."""
import json

from flask import Blueprint, jsonify, request
from flask_login import login_required

from app import chat, terminal
from app.auth import log, project_or_404, terminal_access_required
from app.extensions import db

bp = Blueprint("chat", __name__)

KEYS = {"Escape", "Enter", "Up", "Down", "Tab", "1", "2", "3", "4", "5", "6", "7", "8", "9"}


def _session(project_id):
    """(project, terminal record, Feed) or an error response."""
    p = project_or_404(project_id)
    s = terminal.open_for(p.id)
    if s is None:
        return p, None, None, (jsonify(ok=False, error="No Claude terminal is open on this project."), 409)
    feed = chat.feed_for(int(s.get("port") or terminal.PORT))
    if not feed.available():
        return p, s, None, (jsonify(ok=False, error="This terminal was opened before the chat existed. Close it and open it again.", supported=False), 409)
    return p, s, feed, None


@bp.get("/projects/<int:project_id>/chat/poll")
@login_required
@terminal_access_required
def poll(project_id):
    p = project_or_404(project_id)
    s = terminal.open_for(p.id)
    if s is None:
        return jsonify(ok=True, running=False)
    feed = chat.feed_for(int(s.get("port") or terminal.PORT))
    if not feed.available():
        return jsonify(ok=True, running=True, supported=False)
    chat.touch_ping(feed.port)                                  # the hooks only wait for the chat while this keeps moving
    feed.update()
    feed.look()
    epoch = request.args.get("epoch", "")
    after = request.args.get("after", type=int) or 0
    reset = epoch != feed.epoch
    if reset:
        after = 0                                               # another session (or the server restarted): send everything again
    hist = None if request.args.get("hist") == "1" and not reset else feed.load_history()
    return jsonify(history=hist or [], history_ready=hist is not None, ok=True, running=True, supported=True, epoch=feed.epoch, reset=reset, seq=feed.seq, problem=feed.problem,
                   events=[e for e in feed.events if e["seq"] > after], status=feed.status, meta=feed.public_meta(), dialog=feed.pane["dialog"])


@bp.post("/projects/<int:project_id>/chat/leave")
@login_required
@terminal_access_required
def leave(project_id):
    """The chat view was hidden or the page closed: stop being "open" for the permission hooks right now."""
    p = project_or_404(project_id)
    s = terminal.open_for(p.id)
    if s is not None:
        chat.release_ping(int(s.get("port") or terminal.PORT))
    return jsonify(ok=True)


def _helper(args, data=""):
    rc, out = terminal.run_helper_input(args, data)
    if rc == 0:
        return jsonify(ok=True)
    return jsonify(ok=False, error=(out or "The terminal did not answer.")[-300:], busy=rc == 3), 409 if rc == 3 else 400


@bp.post("/projects/<int:project_id>/chat/send")
@login_required
@terminal_access_required
def send(project_id):
    p, s, feed, err = _session(project_id)
    if err:
        return err
    text = (request.form.get("text") or (request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text or len(text) > 20000:
        return jsonify(ok=False, error="Write a message first (up to 20 000 characters)."), 400
    feed.pane["at"] = 0.0                                       # look at the screen again soon
    log("Claude chat message", project_id=p.id, details=f"{len(text)} characters")
    db.session.commit()
    return _helper(["chat-send", str(feed.port)], text)


@bp.post("/projects/<int:project_id>/chat/stop")
@login_required
@terminal_access_required
def stop(project_id):
    p, s, feed, err = _session(project_id)
    if err:
        return err
    feed.pane["at"] = 0.0
    return _helper(["chat-key", str(feed.port), "Escape"])


@bp.post("/projects/<int:project_id>/chat/key")
@login_required
@terminal_access_required
def key(project_id):
    """Fallback for a menu the hooks do not report (first-run notice, /model confirm): press one of its numbers / Enter / Escape."""
    p, s, feed, err = _session(project_id)
    if err:
        return err
    k = str((request.get_json(silent=True) or {}).get("key") or request.form.get("key") or "")
    if k not in KEYS:
        return jsonify(ok=False, error="That key is not allowed."), 400
    if feed.open:
        return jsonify(ok=False, error="Answer Claude's open question first."), 409
    feed.pane["at"] = 0.0
    return _helper(["chat-key", str(feed.port), k])


@bp.post("/projects/<int:project_id>/chat/choose")
@login_required
@terminal_access_required
def choose(project_id):
    """Pick an entry of an un-numbered menu on Claude's screen: Up / Down presses from the highlighted line, then Enter."""
    p, s, feed, err = _session(project_id)
    if err:
        return err
    dlg = feed.pane.get("dialog")
    idx = (request.get_json(silent=True) or {}).get("index")
    if not dlg or dlg.get("kind") != "menu" or not isinstance(idx, int) or not 0 <= idx < len(dlg["options"]):
        return jsonify(ok=False, error="That menu is not on the screen any more."), 409
    delta = idx - int(dlg.get("selected") or 0)
    keys = (["Down"] * delta if delta > 0 else ["Up"] * -delta) + ["Enter"]
    for k in keys:
        rc, out = terminal.run_helper_input(["chat-key", str(feed.port), k], "")
        if rc != 0:
            return jsonify(ok=False, error=(out or "The key was not accepted.")[-200:]), 400
    feed.pane["at"] = 0.0
    feed.pane["dialog"] = None
    return jsonify(ok=True)


@bp.post("/projects/<int:project_id>/chat/answer")
@login_required
@terminal_access_required
def answer(project_id):
    """Allow / deny a permission request, or answer a question, that Claude's hook is waiting on."""
    p, s, feed, err = _session(project_id)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    answers = d.get("answers") if isinstance(d.get("answers"), dict) else None
    rid, behavior = str(d.get("id") or ""), "allow" if (d.get("behavior") == "allow" or (answers and d.get("behavior") != "deny")) else "deny"
    dec = chat.decision_for(feed, rid, behavior, answers)
    if dec is None:
        return jsonify(ok=False, error="That request is not open any more (answered in the terminal?)."), 409
    o = feed.open[rid]
    auto = bool(d.get("autoMode")) and behavior == "allow" and o.get("canAuto")
    resp = _helper(["chat-decide", str(feed.port), rid], json.dumps(dec))
    out = resp[0] if isinstance(resp, tuple) else resp
    if out.status_code == 200:
        n = chat.mode_presses(feed.meta.get("mode") or "auto", "auto") if auto else 0
        for _ in range(n or 0):                                 # "Allow & use Auto mode": the same shift+tab presses as the mode chip
            terminal.run_helper_input(["chat-key", str(feed.port), "BTab"], "")
        if auto:
            feed.meta["mode"] = "auto"
        feed.answered(rid, behavior, answers, auto)
        log("Claude chat answer", project_id=p.id, details=f"{o['tool']}: {behavior}")
        db.session.commit()
    return resp


@bp.post("/projects/<int:project_id>/chat/meta")
@login_required
@terminal_access_required
def meta(project_id):
    """Model / effort / permission mode of the running Claude, changed the way the owner would: /model, /effort, shift+tab."""
    p, s, feed, err = _session(project_id)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    kind, value = str(d.get("kind") or ""), str(d.get("value") or "")
    feed.pane["at"] = 0.0
    if kind == "model" and chat.MODEL_RE.match(value):
        return _helper(["chat-send", str(feed.port)], f"/model {value}")
    if kind == "effort" and value in chat.EFFORTS:
        return _helper(["chat-send", str(feed.port)], f"/effort {value}")
    if kind == "mode":
        n = chat.mode_presses(feed.meta.get("mode") or "auto", value)
        if n is None:
            return jsonify(ok=False, error="Unknown mode."), 400
        last = None
        for _ in range(n):
            last = _helper(["chat-key", str(feed.port), "BTab"])
            if (last[0] if isinstance(last, tuple) else last).status_code != 200:
                return last
        return last or jsonify(ok=True)
    return jsonify(ok=False, error="Unknown setting."), 400
