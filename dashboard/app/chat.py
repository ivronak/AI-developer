"""Claude chat interface, server side (2026-12-16): turns what the owner's REAL Claude terminal does into chat events, and types the owner's
messages / answers back into it. Nothing here starts Claude and nothing here is the old dashboard chat.

Where the data comes from (written by root, only READ here): /var/lib/aidash-term/chat-<port>/
  events.jsonl      every Claude Code hook event of the terminal's session  {"ev", "t", "rid", "p": payload}   (deploy/aidash-chat-hook)
  transcript.jsonl  the finished assistant text / thinking blocks, token use, "interrupted"  (copied from Claude's root-only transcript)
  ping              the ONE file the dashboard user owns: touching it says "the chat page is open" (otherwise permission hooks do not wait)
Where it types / answers (always through the root helper, which checks everything again): terminal.run_helper_input("chat-send" ...).

The event format at the top of static/js/chat.js is what poll() returns."""
import json
import os
import re
import secrets
import time

from app import terminal

STATE_DIR = "/var/lib/aidash-term"
HIDDEN_TOOLS = {"ToolSearch", "AskUserQuestion", "ExitPlanMode"}          # shown as question / plan cards instead of tool rows
MODE_MAP = {"auto": "auto", "default": "default", "acceptEdits": "edits", "plan": "plan", "bypassPermissions": "auto"}
MODE_ORDER = ["auto", "default", "edits", "plan"]                          # shift+tab cycles in this order
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,40}$")
MAX_EVENTS = 4000
PANE_EVERY = 4.0                                                           # seconds between two looks at the terminal's screen
STALE_WORKING = 8.0                                                        # "working" without any event for this long -> look at the screen
DIALOG_RE = re.compile(r"(esc to cancel|enter to confirm|enter to select|tab to amend|esc to go back)|^\s*[❯>]\s*\d+\.\s", re.I | re.M)
OPT_RE = re.compile(r"^\s*[❯>]?\s*(\d)\.\s+(.*?)\s*$")


def clip(s, n=6000):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[:n] + "\n… (cut)"


def summarize(name, inp, resp):
    """(summary, output, status) for a finished tool, from Claude's tool_response (shapes seen in real events; unknown shapes fall back)."""
    inp = inp if isinstance(inp, dict) else {}
    resp = resp if isinstance(resp, dict) else {"text": resp} if resp is not None else {}
    if name == "Bash":
        out = (resp.get("stdout") or "") + (("\n" + resp["stderr"]) if resp.get("stderr") else "")
        n = len([l for l in out.splitlines() if l.strip()])
        if resp.get("interrupted"):
            return "Interrupted", clip(out), "error"
        return (f"{n} line{'' if n == 1 else 's'} of output" if n else "No output"), clip(out), "done"
    if name == "Read":
        f = resp.get("file") if isinstance(resp.get("file"), dict) else {}
        n = f.get("numLines") or f.get("totalLines")
        return (f"Read {n} lines" if n else "Read"), "", "done"
    if name in ("Write", "Edit", "MultiEdit"):
        return ("Wrote the file" if name == "Write" else ""), "", "done"
    if name in ("Grep", "Glob"):
        files = resp.get("filenames") if isinstance(resp.get("filenames"), list) else []
        n = resp.get("numFiles", len(files))
        return f"{n} file{'' if n == 1 else 's'}", clip("\n".join(str(x) for x in files[:200])), "done"
    if name in ("WebFetch", "WebSearch"):
        return ("Fetched" if name == "WebFetch" else "Searched"), clip(resp.get("result") or resp.get("text") or ""), "done"
    return "", clip(json.dumps(resp, ensure_ascii=False)[:3000]) if resp else "", "done"


SEL_RE = re.compile(r"^\s*[❯>]\s+(\S.*?)\s*$")
DIVIDER_RE = re.compile(r"^\s*[─╌━▔▁═\-_]{8,}\s*$")


def _menu_head(lines_before):
    """Title + detail of a menu from the lines above its options: only what comes AFTER the last divider line (the conversation above it
    is not part of the menu), blanks and decoration dropped, runs of spaces folded. -> (title, detail)"""
    cut = max((i for i, l in enumerate(lines_before) if DIVIDER_RE.match(l)), default=-1)
    keep = [re.sub(r"\s+", " ", re.sub(r"[─╌━│▔▁]+", "", l)).strip() for l in lines_before[cut + 1:]]
    keep = [l for l in keep if re.search(r"[A-Za-z]{3}", l)][-6:]
    detail = ""
    for l in keep[1:]:                                   # a line that goes on in lower case is a wrapped sentence: join with a space; else a new fact: " · "
        detail += (" " if detail and not re.search(r"[.?!:]$", detail) and l[:1].islower() else " · " if detail else "") + l
    return (keep[0] if keep else "")[:200], detail[:300]


def _menu_hint(title, options):
    """For menus whose right choice is obvious in this dashboard: (hint text, index of the recommended entry)."""
    pick = lambda pre: next((i for i, o in enumerate(options) if o["label"].lower().startswith(pre)), None)
    if re.search(r"belongs to another account", title, re.I):
        return "To carry on this same conversation with the account you opened now, choose the “Copy to … and continue” entry.", pick("copy to")
    if re.search(r"^copy this session to", title, re.I):
        return "Choose Continue to carry on; Go Back cancels.", pick("continue")
    return "", None


def parse_dialog(text):
    """A menu on Claude's screen that no hook reported (first-run notices, /model confirm, "this session belongs to another account"):
    {"title", "options": [{"key", "label"}], "kind": "keys" | "menu", "selected": n}. Numbered options are answered with their digit ("keys");
    an un-numbered list (the highlighted line starts with ❯) is answered with Up / Down presses and Enter ("menu", key "m<index>"). Or None."""
    raw = [l.rstrip() for l in str(text or "").splitlines()]
    while raw and not raw[-1].strip():
        raw.pop()
    tail = raw[-26:]
    if not DIALOG_RE.search("\n".join(l for l in tail if l.strip())):
        return None
    lines = [l for l in tail if l.strip()]
    opts = [{"key": m.group(1), "label": m.group(2)} for m in (OPT_RE.match(l) for l in lines[-22:]) if m]
    if opts:
        first = next(i for i, l in enumerate(lines[-22:]) if OPT_RE.match(l))
        t, det = _menu_head(lines[-22:][:first])
        return {"title": t, "detail": det, "hint": "", "primary": None, "options": opts[:9], "kind": "keys", "selected": 0}
    # un-numbered menu: blocks are separated by blank lines; the block that holds the highlighted line is the option list
    blocks, cur = [], []
    for l in tail + [""]:
        if l.strip():
            cur.append(l)
        elif cur:
            blocks.append(cur)
            cur = []
    for bi, blk in enumerate(blocks):
        sel = next((i for i, l in enumerate(blk) if SEL_RE.match(l)), None)
        if sel is None or len(blk) < 2 or any(re.search(r"enter to|esc to", l, re.I) for l in blk):
            continue
        options = [{"key": f"m{i}", "label": re.sub(r"\s+", " ", (SEL_RE.match(l).group(1) if SEL_RE.match(l) else l.strip()))} for i, l in enumerate(blk)]
        t, det = _menu_head([l for b in blocks[:bi] for l in b])
        hint, primary = _menu_hint(t, options[:9])
        return {"title": t, "detail": det, "hint": hint, "primary": primary, "options": options[:9], "kind": "menu", "selected": sel}
    return None


class Feed:
    """The live view of ONE terminal's session. Single gunicorn worker: kept in memory, rebuilt from the files when the session changes."""

    def __init__(self, port):
        self.port = int(port)
        self.dir = os.path.join(STATE_DIR, f"chat-{self.port}")
        self.reset()

    def reset(self):
        self.epoch = secrets.token_hex(4)
        self.ev_off = self.tr_off = self.seq = 0
        self.events = []
        self.status = {"state": "idle", "label": "", "since": 0}
        self.meta = {"model": "", "effort": "", "mode": "", "ctx_used": 0, "ctx_total": 0}
        self.open = {}                     # rid -> {"tool", "input", "kind"}  requests Claude waits on
        self.running = {}                  # tool_use_id -> {"name", "input"}
        self.saw_text = False
        self.fallback = {}                 # text -> event id of an answer taken from the Stop hook; the transcript may deliver the same text a moment later
        self.turn_start = 0.0
        self.last_t = 0.0
        self.sid = None
        self.pane = {"at": 0.0, "dialog": None, "working": False, "label": ""}
        self.problem = ""
        self.history = None                # chat events of the conversation that was in the session before the terminal opened (None = not known yet)
        self.history_at = 0.0
        self.first_t = 0.0                 # time of the session's first hook event

    def load_history(self):
        """Once per session: what the conversation already contained (root reads the transcript; see `aidash-term chat-history`)."""
        if self.history is not None:
            return self.history
        now = time.time()
        if now - self.history_at < 3:
            return None
        self.history_at = now
        data = []
        rc, out = terminal.run_helper_input(["chat-history", str(self.port)], "")
        if rc == 0:
            try:
                d = json.loads(out)
                if isinstance(d, list):
                    data = [x for x in d if isinstance(x, dict) and x.get("type") in ("user", "assistant", "tool", "note")][:300]
            except ValueError:
                pass
        # an empty answer right after the terminal opened only means "the hook has not written its state yet": ask again for a while
        if data or (self.first_t and now - self.first_t > 30) or (not self.first_t and now - self.history_at > 30):
            self.history = data
        return self.history

    def available(self):
        return os.path.isfile(os.path.join(self.dir, "settings.json")) and os.path.exists(os.path.join(self.dir, "events.jsonl"))

    # ---- reading ----
    def _read(self, name, off):
        path = os.path.join(self.dir, name)
        try:
            size = os.path.getsize(path)
        except OSError:
            return [], off, False
        if size < off:
            return [], 0, True                 # the file was started again: a new session
        if size == off:
            return [], off, False
        try:
            with open(path, "rb") as f:
                f.seek(off)
                chunk = f.read(4_000_000)
        except OSError as e:                  # e.g. permission denied: say so in the chat instead of failing every poll
            self.problem = f"The chat cannot read {name} ({e.__class__.__name__})."
            return [], off, False
        self.problem = ""
        cut = chunk.rfind(b"\n")
        if cut < 0:
            return [], off, False
        rows = []
        for raw in chunk[:cut + 1].splitlines():
            try:
                rows.append(json.loads(raw))
            except ValueError:
                pass
        return rows, off + cut + 1, False

    def update(self):
        ev_rows, ev_off, ev_reset = self._read("events.jsonl", self.ev_off)
        tr_rows, tr_off, tr_reset = self._read("transcript.jsonl", self.tr_off)
        if ev_reset or tr_reset:
            self.reset()
            ev_rows, ev_off, _ = self._read("events.jsonl", 0)
            tr_rows, tr_off, _ = self._read("transcript.jsonl", 0)
        self.ev_off, self.tr_off = ev_off, tr_off
        merged = [(float(r.get("t") or 0), 0, r) for r in ev_rows] + [(float(r.get("t") or 0), 1, r) for r in tr_rows]
        for _t, kind, r in sorted(merged, key=lambda x: (x[0], x[1])):
            (self._hook if kind == 0 else self._transcript)(r)

    # ---- mapping ----
    def _emit(self, ev):
        self.seq += 1
        ev["seq"] = self.seq
        self.events.append(ev)
        if len(self.events) > MAX_EVENTS:
            del self.events[:len(self.events) - MAX_EVENTS]

    def _status(self, state, label="", t=None):
        self.status = {"state": state, "label": label, "since": int((t or time.time()) * 1000)}

    def _take_meta(self, p):
        if p.get("model"):
            self.meta["model"] = str(p["model"])
        eff = p.get("effort")
        if isinstance(eff, dict) and eff.get("level"):
            self.meta["effort"] = str(eff["level"])
        if p.get("permission_mode"):
            self.meta["mode"] = MODE_MAP.get(str(p["permission_mode"]), "auto")
        cw = p.get("context_window")
        if isinstance(cw, dict) and cw.get("context_window_size"):
            self.meta["ctx_total"] = int(cw["context_window_size"])

    def _skip_running(self, reason, name=None, inp=None):
        """Tool rows whose PostToolUse never comes (the request was denied, Esc, the turn ended): mark them instead of leaving "Running…"."""
        for tid, t in list(self.running.items()):
            if name is not None and not (t["name"] == name and (inp is None or t["input"] == inp)):
                continue
            self.running.pop(tid)
            self._emit({"type": "tool", "id": "t" + tid, "name": t["name"], "input": t["input"], "status": "skip", "summary": reason, "output": ""})
            if name is not None:
                return

    def _close_open(self, how="terminal"):
        for rid, o in list(self.open.items()):
            self._emit(self._resolved(rid, o, "allowed", how))
        self.open.clear()

    def _resolved(self, rid, o, state, how="terminal"):
        if o["kind"] == "question":
            return {"type": "question", "id": rid, "state": "done", "questions": o["questions"], "answers": o.get("answers") or {}}
        return {"type": "permission", "id": rid, "state": state, "tool": o["tool"], "input": o["input"], "description": o["description"], "via": how,
                "auto": bool(o.get("auto")), "canAuto": False}

    def _transcript(self, r):
        k = r.get("k")
        if k == "text":
            self.saw_text = True
            if self.fallback.pop(str(r.get("text", "")).strip(), None):      # already shown from the Stop hook: not a second answer
                return
            self._emit({"type": "assistant", "id": "a" + str(r.get("id")), "text": r.get("text", "")})
        elif k == "thinking":
            self._emit({"type": "thinking", "id": "k" + str(r.get("id")), "text": r.get("text", "")})
        elif k == "usage":
            self.meta["ctx_used"] = int(r.get("used") or 0)
        elif k == "interrupt":
            self._skip_running("Stopped")
            self._close_open()
            self._emit({"type": "note", "id": "i" + str(r.get("t")), "text": "Interrupted"})
            self._status("idle", t=r.get("t"))

    def _hook(self, r):
        ev, p, t, rid = r.get("ev"), (r.get("p") or {}), float(r.get("t") or 0), str(r.get("rid") or "")
        self.last_t = max(self.last_t, t)
        self._take_meta(p)
        if ev == "SessionStart":
            self.first_t = self.first_t or t
            sid = p.get("session_id")
            if self.sid and sid and sid != self.sid:                       # /clear or a new conversation in the same terminal
                self.running.clear()
                self.open.clear()
                self._emit({"type": "note", "id": "c" + rid, "text": "New conversation"})
            self.sid = sid or self.sid
            self._status("idle", t=t)
        elif ev == "UserPromptSubmit":
            self.turn_start, self.saw_text = t, False
            self._emit({"type": "user", "id": "u" + rid, "text": str(p.get("prompt") or "")})
            self._status("working", "Working", t)
        elif ev == "PreToolUse":
            name, tid = str(p.get("tool_name") or ""), str(p.get("tool_use_id") or "")
            if name in HIDDEN_TOOLS:
                return
            self.running[tid] = {"name": name, "input": p.get("tool_input") or {}}
            self._emit({"type": "tool", "id": "t" + tid, "name": name, "input": p.get("tool_input") or {}, "status": "run"})
        elif ev == "PostToolUse":
            name = str(p.get("tool_name") or "")
            tid = str(p.get("tool_use_id") or "")
            if not tid or tid not in self.running:                           # the payload may not carry the id: match the oldest running tool of that name
                tid = next((k for k, v in self.running.items() if v["name"] == name), tid)
            tool = self.running.pop(tid, None)
            if name not in HIDDEN_TOOLS and tool is not None:
                summary, output, status = summarize(name, tool["input"], p.get("tool_response"))
                self._emit({"type": "tool", "id": "t" + tid, "name": name, "input": tool["input"], "status": status, "summary": summary, "output": output})
            rid_open = next((k for k, v in self.open.items() if v["tool"] == name), None)
            if rid_open:                                                      # answered in the terminal (or by the chat, which removed it already)
                self._emit(self._resolved(rid_open, self.open.pop(rid_open), "allowed", "terminal"))
            self._status("working", "Working", t)
        elif ev == "PermissionRequest":
            name, inp = str(p.get("tool_name") or "Tool"), p.get("tool_input") or {}
            if name == "AskUserQuestion":
                o = {"kind": "question", "tool": name, "input": inp, "description": "", "questions": inp.get("questions") or []}
                self.open[rid] = o
                self._emit({"type": "question", "id": rid, "state": "wait", "questions": o["questions"]})
            else:
                desc = "Claude has a plan. Approve it to let Claude start working?" if name == "ExitPlanMode" else f"Claude wants to use {name}."
                if name == "ExitPlanMode":
                    self._emit({"type": "assistant", "id": "plan" + rid, "text": str(inp.get("plan") or "")[:20000]})
                can_auto = name != "ExitPlanMode" and (self.meta.get("mode") or "auto") != "auto"     # the TUI's own option 3: "Yes, and switch to auto mode"
                self.open[rid] = {"kind": "permission", "tool": name, "input": inp, "description": desc, "canAuto": can_auto}
                self._emit({"type": "permission", "id": rid, "state": "wait", "tool": name, "input": inp, "description": desc, "canAuto": can_auto})
            self._status("wait", "Waiting for you", t)
        elif ev == "Stop":
            self._skip_running("Not run")
            self._close_open()
            if not self.saw_text and p.get("last_assistant_message"):
                self.fallback[str(p["last_assistant_message"]).strip()] = "s" + rid
                self._emit({"type": "assistant", "id": "s" + rid, "text": str(p["last_assistant_message"])})
            if self.turn_start:
                self._emit({"type": "turn", "id": "n" + rid, "text": f"Brewed for {max(1, int(t - self.turn_start))}s"})
            self._status("idle", t=t)
        elif ev == "SessionEnd":
            self._skip_running("Not run")
            self._close_open()
            self._status("ended", t=t)

    # ---- answers from the chat ----
    def answered(self, rid, behavior, answers=None, auto=False):
        o = self.open.pop(rid, None)
        if o is None:
            return False
        o["answers"], o["auto"] = answers or {}, auto
        if behavior != "allow" and o.get("kind") == "permission":
            self._skip_running("Denied", o["tool"], o["input"])
        self._emit(self._resolved(rid, o, "allowed" if behavior == "allow" else "denied", "chat"))
        self._status("working", "Working")
        return True

    # ---- the screen (only what hooks do not tell) ----
    def look(self, force=False):
        now = time.time()
        if not force and now - self.pane["at"] < PANE_EVERY:
            return
        self.pane["at"] = now
        rc, text = terminal.run_helper_input(["chat-pane", str(self.port)], "")
        if rc != 0:
            return
        self.update()                                                        # chat-pane also brought the transcript copy up to date
        dlg = None if self.open else parse_dialog(text)
        self.pane["dialog"] = dlg
        mm = re.search(r"(Opus|Sonnet|Haiku)[\w. ]*?(?: with (\w+) effort)? · ", text)
        if mm and not self.meta["model"]:
            self.meta["model"] = mm.group(1).lower()
        if mm and mm.group(2) and not self.meta["effort"]:
            self.meta["effort"] = mm.group(2)
        mo = re.findall(r"(auto mode|manual mode|plan mode|accept edits) on", text)
        if mo:                                                    # the status line under the prompt: also follows a shift+tab pressed in the terminal
            self.meta["mode"] = {"auto mode": "auto", "manual mode": "default", "plan mode": "plan", "accept edits": "edits"}[mo[-1]]
        m = re.search(r"([A-Z][a-zé]+)…\s*\((?:[^)]*?)esc to interrupt", text)
        self.pane["working"], self.pane["label"] = bool(m) or "esc to interrupt" in text, (m.group(1) if m else "")
        if self.status["state"] == "working" and not self.pane["working"] and now - self.last_t > STALE_WORKING and not dlg:
            self._status("idle")                                             # Esc (or a crash) fires no Stop hook
        elif self.status["state"] == "idle" and self.pane["working"]:
            self._status("working", self.pane["label"] or "Working")
        elif self.status["state"] == "working" and self.pane["label"]:
            self.status["label"] = self.pane["label"]
        if dlg and self.status["state"] != "wait":
            self._status("wait", "Waiting for you")
        elif not dlg and self.status["state"] == "wait" and not self.open:
            self._status("working" if self.pane["working"] else "idle")

    def public_meta(self):
        m = self.meta
        return {"model": m["model"], "effort": m["effort"], "mode": m["mode"] or "auto",
                "ctx": {"used": m["ctx_used"], "total": m["ctx_total"]} if m["ctx_total"] else None}


_FEEDS = {}


def feed_for(port):
    f = _FEEDS.get(int(port))
    if f is None:
        f = _FEEDS[int(port)] = Feed(port)
    return f


def touch_ping(port):
    try:
        os.utime(os.path.join(STATE_DIR, f"chat-{int(port)}", "ping"))
    except OSError:
        pass


def release_ping(port):
    """The chat view was closed: make `ping` old at once, so a permission hook stops waiting and the terminal's own dialog shows."""
    try:
        os.utime(os.path.join(STATE_DIR, f"chat-{int(port)}", "ping"), (0, 0))
    except OSError:
        pass


def decision_for(feed, rid, behavior, answers=None):
    """The decision JSON the hook hands to Claude for an open request, or None when there is no such request."""
    o = feed.open.get(rid)
    if o is None:
        return None
    if behavior != "allow":
        return {"behavior": "deny", "message": "The owner said no in the chat."}
    if o["kind"] == "question":
        return {"behavior": "allow", "updatedInput": dict(o["input"], answers=answers or {})}
    return {"behavior": "allow"}


def mode_presses(current, target):
    """How many shift+tab presses go from one permission mode to another (the TUI cycles auto → ask → accept edits → plan → auto)."""
    if current not in MODE_ORDER or target not in MODE_ORDER:
        return None
    return (MODE_ORDER.index(target) - MODE_ORDER.index(current)) % len(MODE_ORDER)
