/* Claude chat, LIVE (2026-12-16): feeds CxChat (chat.js) from the dashboard's /chat/poll and sends what the owner does back to the real terminal.
   window.cxLive.start() when the chat view is shown, .stop() when it is hidden (the server then stops making permission hooks wait for the chat). */
(function () {
  "use strict";
  var MODELS = [{ id: "opus", label: "Opus 5.5", sub: "Most capable, slower" }, { id: "sonnet", label: "Sonnet 5.5", sub: "Balanced, the usual choice" }, { id: "haiku", label: "Haiku 5.5", sub: "Fastest, for small things" }];
  var EFFORTS = [{ id: "low", label: "Low", sub: "Quick answers" }, { id: "medium", label: "Medium", sub: "Default" }, { id: "high", label: "High", sub: "Thinks longer on hard problems" }];
  var MODES = [{ id: "auto", label: "Auto", sub: "Claude decides which actions need your OK" }, { id: "default", label: "Ask each time", sub: "Every command and edit asks first" },
               { id: "edits", label: "Accept edits", sub: "File edits go through, commands ask" }, { id: "plan", label: "Plan", sub: "Claude only plans, changes nothing" }];
  var CMDS = [{ cmd: "/model", desc: "Switch the model" }, { cmd: "/effort", desc: "How long Claude thinks" }, { cmd: "/compact", desc: "Summarise the conversation to free up context" },
              { cmd: "/clear", desc: "Start a fresh conversation" }, { cmd: "/cost", desc: "Show what this session used" }, { cmd: "/resume", desc: "Pick an earlier conversation" }];
  var pendingModel = null, lastDialog = null;
  var cfg, chat, note, timer = null, running = false, epoch = "", after = 0, pending = [], seqN = 0, lastStatus = "", lastMeta = "", busy = false, gone = false;

  function post(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": cfg.csrf }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { j.httpOk = r.ok; j.code = r.status; return j; }); });
  }
  function say(text, warn) { if (!note) return; note.textContent = text || ""; note.hidden = !text; note.classList.toggle("is-bad", !!warn); }
  function modelId(m) { m = String(m || "").toLowerCase(); return m.indexOf("opus") > -1 ? "opus" : m.indexOf("sonnet") > -1 ? "sonnet" : m.indexOf("haiku") > -1 ? "haiku" : m; }

  function apply(ev) {
    if (ev.type === "user") {                                    // the bubble the chat showed at once is the same message: keep it, give it the server id
      var i = pending.findIndex(function (p) { return p.text === ev.text; });
      if (i > -1) { var p = pending.splice(i, 1)[0]; chat.nodes[ev.id] = chat.nodes[p.id]; delete chat.nodes[p.id]; return; }
    }
    chat.push(ev);
  }
  function handle(j) {
    if (!j.ok) return;
    slow = !j.running;
    if (!j.running) { say("The terminal is closed. Open it again to chat with Claude."); return; }
    if (j.supported === false) { say("This terminal was opened before the chat existed. Close it and open it again (Close, then Open terminal).", true); running = false; return; }
    say(j.problem || "", !!j.problem);
    if (j.reset) { chat.list.innerHTML = ""; chat.nodes = {}; chat.showEmpty(); pending = []; lastStatus = ""; lastMeta = ""; }
    epoch = j.epoch;
    if (j.reset && j.history && j.history.length) { j.history.forEach(function (h, i) { chat.push(Object.assign({}, h, { id: "h" + i })); }); chat.push({ type: "note", id: "h-end", text: "Earlier messages are above" }); }
    (j.events || []).forEach(apply); after = j.seq;
    var sig = JSON.stringify([j.status.state, j.status.label, j.status.since]);
    if (sig !== lastStatus) { lastStatus = sig; chat.setStatus(j.status.state === "ended" ? { state: "idle" } : j.status); }
    var ms = JSON.stringify(j.meta);
    if (ms !== lastMeta) { lastMeta = ms; chat.setMeta({ model: modelId(j.meta.model), effort: j.meta.effort, mode: j.meta.mode, ctx: j.meta.ctx }); }
    chat.setDialog(j.dialog || null); lastDialog = j.dialog || null;
    if (pendingModel && !j.dialog && Date.now() - pendingModel.at > 6000) pendingModel = null;       // the menu never came / was closed in the terminal
  }
  var slow = false, fails = 0;
  function tick() {
    if (!running || busy) return;
    if (document.hidden) { timer = setTimeout(tick, 1000); return; }          // a hidden page must not keep the chat "open" for the permission hooks
    busy = true;
    fetch(cfg.poll + "?after=" + after + "&epoch=" + encodeURIComponent(epoch), { credentials: "same-origin" })
      .then(function (r) { return r.json(); }).then(function (j) { fails = 0; handle(j); }).catch(function () { if (++fails >= 2) say("Lost the connection to the dashboard. Trying again…", true); })
      .then(function () { busy = false; if (running) timer = setTimeout(tick, slow ? 3000 : 450); });
  }

  function upload(files) {
    var paths = [];
    return files.reduce(function (p, f) {
      return p.then(function () { var fd = new FormData(); fd.append("file", f); fd.append("csrf_token", cfg.csrf);
        return fetch(cfg.upload, { method: "POST", body: fd, credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (j) { if (j.path) paths.push("@" + j.path); else throw new Error(j.error || "Upload failed"); }); });
    }, Promise.resolve()).then(function () { return paths; });
  }
  function send(text, files, names) {
    var id = "p" + (++seqN), shown = text;
    chat.push({ type: "user", id: id, text: text, files: names });
    pending.push({ id: id, text: text }); chat.setStatus({ state: "working", label: "Sending", since: Date.now() }); lastStatus = "";      // the next poll's status replaces "Sending"
    var go = files && files.length ? upload(files) : Promise.resolve([]);
    go.then(function (paths) {
      var full = (paths.length ? paths.join(" ") + " " : "") + text;
      if (paths.length) { pending[pending.length - 1].text = full; }
      return post(cfg.send, { text: full });
    }).then(function (j) {
      if (j && j.httpOk) return;
      var n = chat.nodes[id]; if (n) n.remove(); delete chat.nodes[id]; pending = pending.filter(function (p) { return p.id !== id; });
      chat.setStatus({ state: "idle" }); lastStatus = "";
      chat.push({ type: "note", id: "e" + id, text: j && j.busy ? "Claude is waiting for you in a menu. Answer it first, then send again." : (j && j.error) || "The message was not sent." });
      chat.ta.value = shown; chat.grow(); chat.updateSend();
    }).catch(function (e) {
      var n = chat.nodes[id]; if (n) n.remove(); delete chat.nodes[id]; pending = pending.filter(function (p) { return p.id !== id; });
      chat.setStatus({ state: "idle" }); lastStatus = "";
      chat.push({ type: "note", id: "e" + id, text: String(e && e.message || "The message was not sent.") }); chat.ta.value = shown; chat.grow(); chat.updateSend();
    });
  }

  function build() {
    chat = new CxChat(document.getElementById("cx-root"), {
      models: MODELS, efforts: EFFORTS, modes: MODES, commands: CMDS,
      onSend: send,
      onStop: function () { post(cfg.stop); },
      onKey: function (k) {
        var opt = lastDialog && lastDialog.options.filter(function (o) { return o.key === k; })[0];       // "Yes, switch to Haiku" confirms the model chip change
        if (pendingModel) { if (opt && /^yes/i.test(opt.label)) chat.setMeta({ model: pendingModel.v }); pendingModel = null; }
        (k.charAt(0) === "m" ? post(cfg.choose, { index: parseInt(k.slice(1), 10) }) : post(cfg.key, { key: k })).then(function (j) { if (!j.httpOk) chat.push({ type: "note", id: "k" + Date.now(), text: j.error || "That key was not accepted." }); }); },
      onAnswer: function (id, payload) {
        post(cfg.answer, Object.assign({ id: id }, payload)).then(function (j) {
          if (!j.httpOk) { chat.push({ type: "note", id: "a" + Date.now(), text: j.error || "The answer was not accepted." }); after = 0; epoch = ""; }
        });
      },
      onCommand: function (text) { chat.push({ type: "note", id: "c" + Date.now(), text: "Command: " + text }); post(cfg.send, { text: text }).then(function (j) { if (!j.httpOk) chat.push({ type: "note", id: "ce" + Date.now(), text: j.error || "Not sent." }); }); },
      onMeta: function (kind, v) {
        if (kind === "model") pendingModel = { v: v, at: Date.now() };                                   // not applied before the confirmation
        else chat.setMeta((function () { var m = {}; m[kind] = v; return m; })());
        post(cfg.meta, { kind: kind, value: v }).then(function (j) { if (!j.httpOk) chat.push({ type: "note", id: "m" + Date.now(), text: j.error || "That could not be changed right now." }); });
      }
    });
    chat.setMeta({ model: "", effort: "", mode: "auto" });
  }

  function leave() { try { var fd = new FormData(); fd.append("csrf_token", cfg.csrf); if (navigator.sendBeacon) navigator.sendBeacon(cfg.leave, fd); else post(cfg.leave); } catch (e) {} }

  window.cxLive = {
    start: function () {
      var box = document.getElementById("tchat"); if (!box || running) return;
      if (!cfg) { cfg = { poll: box.dataset.poll, send: box.dataset.send, stop: box.dataset.stop, key: box.dataset.key, choose: box.dataset.choose, answer: box.dataset.answer, meta: box.dataset.meta, leave: box.dataset.leave, upload: box.dataset.upload, csrf: box.dataset.csrf }; note = document.getElementById("tchat-note"); build(); }
      running = true; clearTimeout(timer); tick();
    },
    stop: function () { if (!running) return; running = false; clearTimeout(timer); post(cfg.leave); },
    leaveNow: function () { if (running) leave(); }
  };
  document.addEventListener("visibilitychange", function () { if (document.hidden && running) post(cfg.leave); });
  window.addEventListener("pagehide", function () { if (running) leave(); });
})();
