/* Chat preview (2026-12-16): plays an example conversation into CxChat so the design can be judged before the backend exists. Sends nothing anywhere. */
(function () {
  "use strict";
  var MODELS = [{ id: "opus", label: "Opus 5.5", sub: "Most capable, slower" }, { id: "sonnet", label: "Sonnet 5.5", sub: "Balanced, the usual choice" }, { id: "haiku", label: "Haiku 5.5", sub: "Fastest, for small things" }];
  var EFFORTS = [{ id: "low", label: "Low", sub: "Quick answers" }, { id: "medium", label: "Medium", sub: "Default" }, { id: "high", label: "High", sub: "Thinks longer on hard problems" }];
  var MODES = [{ id: "auto", label: "Auto", sub: "Claude decides which actions need your OK" }, { id: "default", label: "Ask each time", sub: "Every command and edit asks first" },
               { id: "edits", label: "Accept edits", sub: "File edits go through, commands ask" }, { id: "plan", label: "Plan", sub: "Claude only plans, changes nothing" }];
  var CMDS = [{ cmd: "/model", desc: "Switch the model" }, { cmd: "/effort", desc: "How long Claude thinks" }, { cmd: "/compact", desc: "Summarise the conversation to free up context" },
              { cmd: "/clear", desc: "Start a fresh conversation" }, { cmd: "/cost", desc: "Show what this session used" }, { cmd: "/resume", desc: "Pick an earlier conversation" }];
  var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var chat, gen = 0, pending = {};

  async function type(id, text, step) {
    var out = "";
    for (var i = 0; i < text.length; i += 3) { out = text.slice(0, i + 3); chat.push({ type: "assistant", id: id, text: out, streaming: true }); await wait(step || 14); }
    chat.push({ type: "assistant", id: id, text: text });
  }
  function ask(id, ev) { return new Promise(function (res) { pending[id] = res; chat.push(Object.assign({ id: id }, ev)); }); }

  async function play() {
    var my = ++gen; pending = {}; chat.list.innerHTML = ""; chat.nodes = {}; chat.showEmpty(); chat.setStatus({ state: "idle" });
    var alive = function () { return my === gen; };
    await wait(500); if (!alive()) return;
    chat.push({ type: "user", id: "u1", text: "Make the “Latest openings” heading on the home page bigger, then run the build to check nothing broke." });
    chat.setStatus({ state: "working", label: "Cooking", since: Date.now() }); await wait(700); if (!alive()) return;
    chat.push({ type: "thinking", id: "t1", text: "The heading is probably in the home view. Search for the text first, then read the file around it before touching anything." }); await wait(800);
    await type("a1", "I'll find where that heading is rendered, then change it.", 18); if (!alive()) return;
    chat.push({ type: "tool", id: "g1", name: "Grep", input: { pattern: "Latest openings" }, status: "run" }); await wait(900);
    chat.push({ type: "tool", id: "g1", name: "Grep", input: { pattern: "Latest openings" }, status: "done", summary: "Found 2 matches in 1 file", output: "resources/views/home.blade.php:88:  <h2 class=\"sec-title\">Latest openings</h2>\nresources/views/home.blade.php:92:  <!-- Latest openings: recently posted jobs -->" }); await wait(500);
    chat.push({ type: "tool", id: "r1", name: "Read", input: { file_path: "/srv/sites/zobpot/resources/views/home.blade.php" }, status: "run" }); await wait(700);
    chat.push({ type: "tool", id: "r1", name: "Read", input: { file_path: "/srv/sites/zobpot/resources/views/home.blade.php" }, status: "done", summary: "Read 214 lines", output: "(file contents)" }); await wait(500);
    var todos = [{ content: "Make the heading bigger", status: "in_progress" }, { content: "Run the build", status: "pending" }, { content: "Report back", status: "pending" }];
    chat.push({ type: "tool", id: "td", name: "TodoWrite", input: { todos: todos } }); await wait(900);
    chat.push({ type: "tool", id: "e1", name: "Edit", status: "run", input: { file_path: "/srv/sites/zobpot/resources/views/home.blade.php", old_string: "  <h2 class=\"sec-title\">Latest openings</h2>", new_string: "  <h2 class=\"sec-title sec-title--lg\">Latest openings</h2>\n  <!-- bigger heading, 2026-12-16 -->" } }); await wait(900);
    chat.push({ type: "tool", id: "e1", name: "Edit", status: "done", input: { file_path: "/srv/sites/zobpot/resources/views/home.blade.php", old_string: "  <h2 class=\"sec-title\">Latest openings</h2>", new_string: "  <h2 class=\"sec-title sec-title--lg\">Latest openings</h2>\n  <!-- bigger heading, 2026-12-16 -->" } });
    todos = [{ content: "Make the heading bigger", status: "completed" }, { content: "Run the build", status: "in_progress" }, { content: "Report back", status: "pending" }];
    chat.push({ type: "tool", id: "td", name: "TodoWrite", input: { todos: todos } }); await wait(700); if (!alive()) return;
    chat.setStatus({ state: "wait", label: "Waiting for your OK", since: Date.now() });
    var ans = await ask("p1", { type: "permission", tool: "Bash", description: "Claude wants to run the production build to check the change.", input: { command: "npm run build" }, state: "wait", canAuto: true });
    if (!alive()) return;
    if (ans.behavior === "deny") {
      chat.setStatus({ state: "working", label: "Thinking", since: Date.now() }); await wait(600);
      await type("a2", "Okay, I won't run the build. The heading is changed in `home.blade.php`; run the build yourself when you are ready.", 14);
    } else {
      chat.setStatus({ state: "working", label: "Building", since: Date.now() });
      chat.push({ type: "tool", id: "b1", name: "Bash", status: "run", input: { command: "npm run build" } }); await wait(1400); if (!alive()) return;
      chat.push({ type: "tool", id: "b1", name: "Bash", status: "done", summary: "Built in 12.4 s · 0 errors", input: { command: "npm run build" }, output: "> zobpot@1.0.0 build\n> vite build\n\nvite v5.4.2 building for production...\n✓ 148 modules transformed.\npublic/build/assets/app-3f9a1c.css   48.12 kB │ gzip: 9.80 kB\npublic/build/assets/app-91ab77.js   212.40 kB │ gzip: 68.3 kB\n✓ built in 12.4s" });
      todos = [{ content: "Make the heading bigger", status: "completed" }, { content: "Run the build", status: "completed" }, { content: "Report back", status: "in_progress" }];
      chat.push({ type: "tool", id: "td", name: "TodoWrite", input: { todos: todos } }); await wait(600);
      await type("a2", "Done. The heading now uses the larger style and the build passes.\n\n**What changed**\n\n| File | Line | Before | After |\n|---|---|---|---|\n| `home.blade.php` | 88 | `sec-title` | `sec-title--lg` |\n| `home.blade.php` | 92 | comment | note added |\n| Build | all | 0 errors | 2 assets rebuilt |\n\nThe new rule is already in your stylesheet:\n\n```css\n.sec-title--lg {\n  font-size: clamp(28px, 4vw, 40px);\n  line-height: 1.15;\n}\n```\n\nI have not pushed anything. Say the word and I will commit it.\n\n> **Summary**\n> - Aapne heading bada karne aur build check karne ko kaha tha.\n> - Maine home page ki heading ka size badhaya.\n> - Build pass hua, 0 errors.\n> - Abhi kuch push nahi kiya, bolo to commit kar dun.", 8);
    }
    if (!alive()) return; await wait(500);
    chat.setStatus({ state: "wait", label: "Waiting for your answer", since: Date.now() });
    var a2 = await ask("q1", { type: "question", state: "wait", questions: [{ header: "Mobile", question: "Should the same bigger heading apply on phones too?", multiSelect: false, options: [{ label: "Yes, everywhere", description: "Use the same size on every screen" }, { label: "Desktop only", description: "Keep phones as they are" }] }] });
    if (!alive()) return;
    chat.setStatus({ state: "working", label: "Brewing", since: Date.now() }); await wait(700);
    await type("a3", "Got it: **" + (a2.answers[Object.keys(a2.answers)[0]]) + "**. I'll apply that and tell you when it's done.", 16);
    chat.push({ type: "turn", id: "tn", text: "Brewed for 21s" }); chat.setStatus({ state: "idle" });
    chat.setMeta({ ctx: { used: 41000, total: 200000 } });
  }

  var started = false;
  function init() {
    if (started) return; var root = document.getElementById("cx-root"); if (!root) return; started = true;
    chat = new CxChat(root, {
      models: MODELS, efforts: EFFORTS, modes: MODES, commands: CMDS,
      onSend: function (text, files, names) {
        chat.push({ type: "user", id: "u" + Date.now(), text: text, files: names });
        chat.setStatus({ state: "working", label: "Thinking", since: Date.now() });
        setTimeout(function () { var id = "a" + Date.now(); type(id, "This is only a preview, so nothing was sent to Claude. In the real chat your message would be typed into the terminal and Claude's answer would stream in here.", 12).then(function () { chat.setStatus({ state: "idle" }); }); }, 700);
      },
      onStop: function () { chat.setStatus({ state: "idle" }); chat.push({ type: "note", id: "n" + Date.now(), text: "Interrupted" }); },
      onAnswer: function (id, payload) { var r = pending[id]; delete pending[id]; chat.setStatus({ state: "working", label: "Thinking", since: Date.now() }); if (r) r(payload); },
      onCommand: function (text) { chat.push({ type: "note", id: "n" + Date.now(), text: "Command: " + text }); },
      onMeta: function (kind, v) { var m = {}; m[kind] = v; chat.setMeta(m); var list = { model: MODELS, effort: EFFORTS, mode: MODES }[kind], f = list.filter(function (x) { return x.id === v; })[0]; chat.push({ type: "note", id: "n" + Date.now(), text: (kind === "mode" ? "Permission mode" : kind === "model" ? "Model" : "Effort") + ": " + (f ? f.label : v) }); }
    });
    chat.setMeta({ model: "sonnet", effort: "medium", mode: "auto", ctx: { used: 6000, total: 200000 } });
    window.cxChat = chat;
    var rp = document.getElementById("cxp-replay"); if (rp) rp.addEventListener("click", play);
    document.querySelectorAll("[data-cxw]").forEach(function (b) { b.addEventListener("click", function () {
      document.querySelectorAll("[data-cxw]").forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      document.getElementById("cxp-frame").style.width = b.getAttribute("data-cxw"); }); });
    play();
  }
  window.cxDemo = { init: init };
  document.addEventListener("DOMContentLoaded", function () { if (document.getElementById("cxp-frame")) init(); });   // the preview page; in the dock it starts when "Chat" is opened
})();
