/* Claude chat interface (2026-12-16): a chat skin for the REAL Claude terminal. This file only DRAWS; whatever feeds it (later: hooks + transcript of the
   terminal's tmux session, today: chat-demo.js) calls chat.push(event). Nothing here talks to the server.

   EVENTS  chat.push({type, id, ...})  (the same id again updates that row)
     user        {text, files:[{name}]}
     assistant   {text (markdown), streaming:bool}
     thinking    {text}
     tool        {name, input:{...}, status:"run"|"done"|"error", summary:"Read 120 lines", output:"text"}
                 Bash {command} · Read/Write {file_path} · Edit {file_path, old_string, new_string} · Grep/Glob {pattern} · WebFetch {url} · TodoWrite {todos:[{content,status}]}
     permission  {tool, input, description, state:"wait"|"allowed"|"denied", always:bool}      -> opts.onAnswer(id, {behavior:"allow"|"deny", always})
     question    {questions:[{question, header, options:[{label,description}], multiSelect}], state:"wait"|"done"} -> opts.onAnswer(id, {answers:{question: label | [labels]}})
     note        {text}                 turn   {text:"Brewed for 14s"}
   chat.setStatus({state:"idle"|"working"|"wait", label, since})   chat.setMeta({model, effort, mode, ctx:{used,total}})
   opts: models, efforts, modes, commands, onSend(text, files), onStop(), onAnswer(id, payload), onCommand(text), onMeta(kind, value) */
(function (global) {
  "use strict";
  var I = {
    spark: '<path d="M12 3v5M12 16v5M3 12h5M16 12h5M5.6 5.6l3.5 3.5M14.9 14.9l3.5 3.5M18.4 5.6l-3.5 3.5M9.1 14.9l-3.5 3.5"/>',
    chev: '<path d="M9 6l6 6-6 6"/>', down: '<path d="M6 9l6 6 6-6"/>', check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', x: '<path d="M18 6L6 18M6 6l12 12"/>',
    clip: '<path d="M21 11.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/>',
    up: '<path d="M12 19V5M5 12l7-7 7 7"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
    alert: '<path d="M12 3l9.5 16.5h-19zM12 10v4M12 17v.5"/>', ask: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17v.5"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.2 7.8-8 9-4.8-1.2-8-4.5-8-9V6z"/>', bolt: '<path d="M13 3L5 14h6l-1 7 8-11h-6z"/>',
    plan: '<path d="M5 4h14v16H5zM9 9h6M9 13h6M9 17h3"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>', cpu: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
    gauge: '<path d="M4 16a8 8 0 1 1 16 0M12 16l4-5"/>'
  };
  function svg(name, cls) { return '<svg class="' + (cls || "") + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + I[name] + "</svg>"; }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

  /* ---- small, safe Markdown: everything is escaped first, only a few tags are added back ---- */
  function inline(s) {
    s = esc(s);
    s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>").replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    return s;
  }
  /* GitHub-style tables: a header row, a |---|---| line, then rows */
  function cells(ln) { return ln.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(function (c) { return c.trim(); }); }
  function isSep(ln) { return ln.indexOf("-") > -1 && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(ln); }
  function table(head, sep, rows) {
    var al = cells(sep).map(function (c) { return /^:-+:$/.test(c) ? " class=\"al-c\"" : /-:$/.test(c) ? " class=\"al-r\"" : ""; }), n = al.length;
    var th = cells(head).slice(0, n).map(function (c, k) { return "<th" + (al[k] || "") + ">" + inline(c) + "</th>"; }).join("");
    var body = rows.map(function (r) { var cs = cells(r); while (cs.length < n) cs.push(""); return "<tr>" + cs.slice(0, n).map(function (c, k) { return "<td" + (al[k] || "") + ">" + inline(c) + "</td>"; }).join("") + "</tr>"; }).join("");
    return '<div class="cx-tbl" tabindex="0" role="region" aria-label="Table"><table><thead><tr>' + th + "</tr></thead><tbody>" + body + "</tbody></table></div>";
  }
  function md(src) {
    var lines = String(src || "").replace(/\r/g, "").split("\n"), out = [], i = 0, para = [];
    function flush() { if (para.length) { out.push("<p>" + inline(para.join(" ")) + "</p>"); para = []; } }
    while (i < lines.length) {
      var ln = lines[i], m;
      if ((m = /^```\s*([\w+-]*)\s*$/.exec(ln))) {
        flush(); var code = []; i++;
        while (i < lines.length && !/^```\s*$/.test(lines[i])) code.push(lines[i++]);
        i++; out.push('<div class="cx-pre"><div class="cx-pre-h"><span>' + esc(m[1] || "code") + '</span><button type="button" class="cx-copy" data-copy>Copy</button></div><pre><code>' + esc(code.join("\n")) + "</code></pre></div>");
        continue;
      }
      if ((m = /^(#{1,3})\s+(.*)$/.exec(ln))) { flush(); var h = m[1].length + 3; out.push("<h" + h + ">" + inline(m[2]) + "</h" + h + ">"); i++; continue; }
      if (/^\s*([-*_])\1\1+\s*$/.test(ln)) { flush(); out.push("<hr>"); i++; continue; }
      if (ln.indexOf("|") > -1 && i + 1 < lines.length && isSep(lines[i + 1]) && cells(ln).length === cells(lines[i + 1]).length) {
        flush(); var trs = [], hd = ln, sp = lines[i + 1]; i += 2;
        while (i < lines.length && lines[i].trim() && lines[i].indexOf("|") > -1) trs.push(lines[i++]);
        out.push(table(hd, sp, trs)); continue;
      }
      if (/^\s*>\s?/.test(ln)) { flush(); var q = []; while (i < lines.length && /^\s*>\s?/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, "")); out.push("<blockquote>" + inline(q.join(" ")) + "</blockquote>"); continue; }
      if (/^\s*([-*]|\d+[.)])\s+/.test(ln)) {
        flush(); var ord = /^\s*\d/.test(ln), items = [];
        while (i < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[i])) items.push("<li>" + inline(lines[i++].replace(/^\s*([-*]|\d+[.)])\s+/, "")) + "</li>");
        out.push((ord ? "<ol>" : "<ul>") + items.join("") + (ord ? "</ol>" : "</ul>")); continue;
      }
      if (!ln.trim()) { flush(); i++; continue; }
      para.push(ln.trim()); i++;
    }
    flush(); return out.join("");
  }
  /* "> **Summary**" + "> - …" at the END of an answer (the terminal's Claude writes it while the chat is open) becomes a card of its own */
  var SUM_RE = /(?:^|\n)[ \t]*>[ \t]*\*\*(?:Summary|Saar|Sar)[^\n*]*\*\*[^\n]*((?:\n[ \t]*>[^\n]*)*)[ \t\n]*$/i;
  function splitSummary(text) {
    var m = SUM_RE.exec(text);
    if (!m) return { body: text, items: null };
    var items = m[1].split("\n").map(function (l) { return l.replace(/^[ \t]*>[ \t]?/, "").replace(/^[-*•]\s+/, "").trim(); }).filter(Boolean);
    return items.length ? { body: text.slice(0, m.index).replace(/\s+$/, ""), items: items.slice(0, 6) } : { body: text, items: null };
  }
  function short(p) { p = String(p || ""); var parts = p.split("/"); return parts.length > 3 ? "…/" + parts.slice(-2).join("/") : p; }
  function lc(s) { return String(s || "").split("\n").length; }

  function CxChat(root, opts) {
    var self = this; opts = opts || {};
    this.root = root; this.opts = opts; this.nodes = {}; this.files = []; this.meta = { model: "", effort: "", mode: "auto", ctx: null }; this.state = "idle"; this.timer = null; this.since = 0;
    root.classList.add("cx");
    root.innerHTML =
      '<div class="cx-scroll" id="cx-scroll"><div class="cx-list" id="cx-list"></div><button type="button" class="cx-jump" id="cx-jump">' + svg("down") + 'Latest</button></div>' +
      '<div class="cx-status" id="cx-status" role="status" aria-live="polite"><span class="cx-star">✻</span><span id="cx-status-t"></span><button type="button" class="cx-status-x" id="cx-stop-link">Stop (Esc)</button></div>' +
      '<form class="cx-comp" id="cx-comp" autocomplete="off">' +
        '<div class="cx-menu" id="cx-menu" role="listbox" hidden></div>' +
        '<div class="cx-box" id="cx-box"><div class="cx-tiles" id="cx-tiles"></div>' +
          '<textarea class="cx-ta" id="cx-ta" rows="1" placeholder="Message Claude…" aria-label="Message Claude"></textarea>' +
          '<div class="cx-bar"><button type="button" class="cx-ic" id="cx-attach" title="Add pictures or files (or paste / drop)" aria-label="Add pictures or files">' + svg("clip") + '</button>' +
            '<input type="file" id="cx-file" multiple hidden>' +
            '<button type="button" class="cx-chip is-mode" id="cx-mode" aria-haspopup="listbox" aria-expanded="false"></button>' +
            '<button type="button" class="cx-chip" id="cx-model" aria-haspopup="listbox" aria-expanded="false"></button>' +
            '<button type="button" class="cx-chip" id="cx-effort" aria-haspopup="listbox" aria-expanded="false"></button>' +
            '<span class="cx-sp"></span><svg class="cx-ring" id="cx-ring" viewBox="0 0 26 26"><circle class="bg" cx="13" cy="13" r="10"/><circle class="fg" cx="13" cy="13" r="10" stroke-dasharray="62.8" stroke-dashoffset="62.8"/></svg>' +
            '<button type="submit" class="cx-send" id="cx-send" aria-label="Send" disabled>' + svg("up") + "</button></div></div>" +
        '<div class="cx-hint">Enter to send · Shift+Enter for a new line · / for commands</div></form>';
    var $ = function (id) { return root.querySelector("#" + id); };
    this.scroll = $("cx-scroll"); this.list = $("cx-list"); this.jump = $("cx-jump"); this.status = $("cx-status"); this.ta = $("cx-ta"); this.send = $("cx-send");
    this.menu = $("cx-menu"); this.tiles = $("cx-tiles"); this.box = $("cx-box"); this.ring = $("cx-ring");
    this.showEmpty();
    this.scroll.addEventListener("scroll", function () { self.jump.classList.toggle("is-on", !self.nearBottom()); });
    this.jump.addEventListener("click", function () { self.toBottom(true); });
    root.addEventListener("click", function (e) { self.onClick(e); });
    root.addEventListener("keydown", function (e) { if (e.key === "Escape" && !self.menu.hidden) { self.closeMenu(); e.stopPropagation(); } });
    $("cx-comp").addEventListener("submit", function (e) { e.preventDefault(); self.submit(); });
    this.ta.addEventListener("input", function () { self.grow(); self.updateSend(); self.slash(); });
    this.ta.addEventListener("keydown", function (e) { self.key(e); });
    $("cx-stop-link").addEventListener("click", function () { self.stop(); });
    $("cx-attach").addEventListener("click", function () { $("cx-file").click(); });
    $("cx-file").addEventListener("change", function (e) { self.addFiles(e.target.files); e.target.value = ""; });
    this.ta.addEventListener("paste", function (e) { var fs = e.clipboardData && e.clipboardData.files; if (fs && fs.length) { e.preventDefault(); self.addFiles(fs); } });
    ["dragenter", "dragover"].forEach(function (n) { self.box.addEventListener(n, function (e) { e.preventDefault(); self.box.classList.add("drag"); }); });
    ["dragleave", "drop"].forEach(function (n) { self.box.addEventListener(n, function (e) { e.preventDefault(); self.box.classList.remove("drag"); if (n === "drop") self.addFiles(e.dataTransfer.files); }); });
    $("cx-mode").addEventListener("click", function (e) { e.stopPropagation(); self.pick("mode"); });
    $("cx-model").addEventListener("click", function (e) { e.stopPropagation(); self.pick("model"); });
    $("cx-effort").addEventListener("click", function (e) { e.stopPropagation(); self.pick("effort"); });
    document.addEventListener("click", function (e) { if (!self.menu.hidden && !self.menu.contains(e.target)) self.closeMenu(); });
    this.setMeta({});
  }
  var P = CxChat.prototype;
  P.showEmpty = function () {
    this.list.innerHTML = '<div class="cx-empty" id="cx-empty"><span class="cx-spark">' + svg("spark").replace("<svg ", '<svg style="width:30px;height:30px" ') + "</span><b>What should Claude do?</b><span>Write here what you would type in the terminal. Claude's answers, questions and permission requests show up in this chat.</span></div>";
  };
  P.nearBottom = function () { var s = this.scroll; return s.scrollHeight - s.scrollTop - s.clientHeight < 90; };
  P.toBottom = function (smooth) { var s = this.scroll; if (!smooth) { var b = s.style.scrollBehavior; s.style.scrollBehavior = "auto"; s.scrollTop = s.scrollHeight; s.style.scrollBehavior = b; } else s.scrollTop = s.scrollHeight; };

  /* ---- rows ---- */
  P.push = function (ev) {
    var stick = this.nearBottom(), emp = this.list.querySelector("#cx-empty"); if (emp) emp.remove();
    var node = ev.id && this.nodes[ev.id], fresh = !node;
    var fn = { user: this.rUser, assistant: this.rAsst, thinking: this.rThink, tool: this.rTool, permission: this.rPerm, question: this.rAsk, note: this.rNote, turn: this.rTurn }[ev.type];
    if (!fn) return;
    node = fn.call(this, ev, node);
    if (fresh) { this.list.appendChild(node); if (ev.id) this.nodes[ev.id] = node; }
    if (stick || ev.type === "user") this.toBottom(false); else this.jump.classList.add("is-on");
    return node;
  };
  /* the earlier conversation, put IN FRONT of the rows that are already shown (it can arrive after the first live events) */
  P.history = function (items, label) {
    var anchor = this.list.firstChild, emp = this.list.querySelector("#cx-empty"); if (emp) { emp.remove(); anchor = this.list.firstChild; }
    var self = this, made = [];
    items.forEach(function (h, i) { made.push(self.push(Object.assign({}, h, { id: "h" + i, type: h.type })) ); });
    var sep = this.push({ type: "note", id: "h-end", text: label || "Earlier messages are above" }); made.push(sep);
    made.forEach(function (n) { if (n && anchor) self.list.insertBefore(n, anchor); });
    if (anchor === null) return;
  };
  P.rUser = function (ev, n) {
    n = n || el("div", "cx-msg cx-user");
    var text = String(ev.text == null ? "" : ev.text), files = (ev.files || []).slice();
    var lead = /^((?:@\/\S+\s+)+)/.exec(text);                       // attachments are typed into the terminal as "@/path/name.png "
    if (lead && !files.length) {
      lead[1].trim().split(/\s+/).forEach(function (t) { files.push({ name: t.slice(1).split("/").pop().replace(/^\d{8,}[-_]/, "") }); });
      text = text.slice(lead[1].length);
    }
    n.innerHTML = (text ? esc(text) : "") + (files.length ? '<div class="cx-atts">' + files.map(function (f) { return '<span class="cx-att">' + svg("clip") + esc(f.name) + "</span>"; }).join("") + "</div>" : "");
    return n;
  };
  P.rAsst = function (ev, n) {
    if (!n) { n = el("div", "cx-msg cx-asst", '<div class="cx-dot"><i></i></div><div class="cx-body"></div>'); }
    var b = n.querySelector(".cx-body"), sp = splitSummary(String(ev.text == null ? "" : ev.text));
    b.innerHTML = (sp.body ? md(sp.body) : "") + (sp.items ? '<aside class="cx-sum" aria-label="Summary"><div class="cx-sum-h">' + svg("spark") + 'Summary</div><ul>' + sp.items.map(function (i) { return "<li>" + inline(i) + "</li>"; }).join("") + "</ul></aside>" : "");
    if (ev.streaming && !sp.items) { var last = b.lastElementChild; if (last) last.classList.add("cx-caret"); }
    return n;
  };
  P.rThink = function (ev, n) {
    if (!n) n = el("div", "cx-msg cx-think", '<div class="cx-dot"><i></i></div><div><button type="button" class="cx-think-h" data-think>' + svg("chev", "") + 'Thinking</button><div class="cx-think-b"></div></div>');
    n.querySelector(".cx-think-b").textContent = ev.text || ""; return n;
  };
  P.rNote = function (ev, n) { n = n || el("div", "cx-msg cx-note"); n.textContent = ev.text; return n; };
  P.rTurn = function (ev, n) { n = n || el("div", "cx-msg cx-turn"); n.textContent = ev.text; return n; };

  function toolArg(name, inp) {
    inp = inp || {};
    if (name === "Bash") return String(inp.command || "").split("\n")[0];
    if (inp.file_path) return short(inp.file_path);
    if (inp.pattern) return inp.pattern; if (inp.url) return inp.url; if (inp.query) return inp.query; if (inp.description) return inp.description;
    for (var k in inp) if (typeof inp[k] === "string") return inp[k].slice(0, 80);
    return "";
  }
  function diffHtml(inp) {
    var del = String(inp.old_string || "").split("\n"), add = String(inp.new_string || "").split("\n"), rows = [];
    if (inp.old_string) del.forEach(function (l) { rows.push('<div class="cx-dl del"><b>−</b><span>' + esc(l) + "</span></div>"); });
    add.forEach(function (l) { rows.push('<div class="cx-dl add"><b>+</b><span>' + esc(l) + "</span></div>"); });
    var more = rows.length > 24;
    return '<div class="cx-diff"><div class="cx-diff-f">' + esc(inp.file_path || "") + "</div>" + rows.slice(0, 24).join("") + (more ? '<div class="cx-hide" hidden>' + rows.slice(24).join("") + '</div><button type="button" class="cx-more" data-more>Show ' + (rows.length - 24) + " more lines</button>" : "") + "</div>";
  }
  P.rTool = function (ev, n) {
    var name = ev.name || "Tool", inp = ev.input || {};
    if (name === "TodoWrite") return this.rTodo(ev, n);
    var open = n && n.classList.contains("is-open");
    if (!n) n = el("div", "cx-msg cx-tool");
    n.className = "cx-msg cx-tool is-" + (ev.status || "done") + (open ? " is-open" : "");
    var res = ev.summary || "";
    if (!res && name === "Edit") res = "+" + lc(inp.new_string) + " −" + (inp.old_string ? lc(inp.old_string) : 0);
    var detail = "";
    if (name === "Bash") detail = '<code class="cx-cmd">' + esc(inp.command || "") + "</code>" + (ev.output ? '<pre class="cx-out">' + esc(ev.output) + "</pre>" : "");
    else if (name === "Edit" || name === "Write" || name === "MultiEdit") detail = diffHtml(name === "Write" ? { file_path: inp.file_path, new_string: inp.content } : inp);
    else if (ev.output) detail = '<pre class="cx-out">' + esc(ev.output) + "</pre>";
    else detail = '<pre class="cx-out">' + esc(JSON.stringify(inp, null, 2)) + "</pre>";
    n.innerHTML = '<div class="cx-dot"><i></i></div><div class="cx-body"><button type="button" class="cx-tool-h" data-tool><span class="cx-tool-n">' + esc(name) + '</span><span class="cx-tool-a">' + esc(toolArg(name, inp)) + "</span>" + svg("chev", "cx-tool-c") + "</button>" +
      (res ? '<div class="cx-tool-r">' + (ev.status === "error" ? "Failed · " : "") + esc(res) + "</div>" : (ev.status === "run" ? '<div class="cx-tool-r">Running…</div>' : "")) + '<div class="cx-tool-d">' + detail + "</div></div>";
    return n;
  };
  P.rTodo = function (ev, n) {
    n = n || el("div", "cx-msg cx-todo");
    var todos = (ev.input && ev.input.todos) || [], done = todos.filter(function (t) { return t.status === "completed"; }).length;
    n.innerHTML = '<div class="cx-dot"><i></i></div><div class="cx-body"><div class="cx-todo-t">Plan · ' + done + " of " + todos.length + " done</div><ul>" + todos.map(function (t) {
      var c = t.status === "completed" ? "done" : t.status === "in_progress" ? "doing" : "";
      return '<li class="' + c + '"><i>' + (c === "done" ? svg("check") : "") + "</i><span>" + esc(t.content) + "</span></li>"; }).join("") + "</ul></div>";
    return n;
  };
  P.rPerm = function (ev, n) {
    var self = this, inp = ev.input || {}, name = ev.tool || "Tool";
    n = n || el("div", "cx-msg cx-perm");
    var body = name === "Bash" ? '<code class="cx-cmd">' + esc(inp.command || "") + "</code>" : '<div class="cx-diff-f" style="border:1px solid var(--line);border-radius:10px">' + esc(toolArg(name, inp)) + "</div>";
    var wait = (ev.state || "wait") === "wait";
    n.innerHTML = '<div class="cx-dot"><i></i></div><div class="cx-card"><div class="cx-card-h">' + svg("shield") + (wait ? "Claude needs your permission" : "Permission") + "</div><p>" + esc(ev.description || ("Claude wants to use " + name + ".")) + "</p>" + body +
      (wait ? '<div class="cx-acts"><button type="button" class="cx-btn primary" data-perm="allow">Allow</button>' + (ev.canAuto ? '<button type="button" class="cx-btn" data-perm="auto">Allow &amp; use Auto mode</button>' : "") + '<button type="button" class="cx-btn danger" data-perm="deny">Deny</button></div>'
            : '<div class="cx-done ' + (ev.state === "denied" ? "no" : "ok") + '">' + svg(ev.state === "denied" ? "x" : "check") + (ev.state === "denied" ? "Denied" : (ev.auto ? "Allowed, and switched to Auto mode" : "Allowed")) + "</div>") + "</div>";
    n.dataset.id = ev.id; return n;
  };
  P.rAsk = function (ev, n) {
    n = n || el("div", "cx-msg cx-ask"); var wait = (ev.state || "wait") === "wait", qs = ev.questions || [];
    n.innerHTML = '<div class="cx-dot"><i></i></div><div class="cx-card"><div class="cx-card-h">' + svg("ask") + "Claude has a question</div>" + qs.map(function (q, qi) {
      var multi = !!q.multiSelect;
      return '<div class="cx-q" data-q="' + qi + '">' + (q.header ? '<span class="cx-q-h">' + esc(q.header) + "</span>" : "") + '<p class="cx-q-t">' + esc(q.question) + '</p><div class="cx-opts">' +
        (q.options || []).map(function (o, oi) { return '<label class="cx-opt"><input type="' + (multi ? "checkbox" : "radio") + '" name="q' + qi + '" value="' + esc(o.label) + '"' + (wait ? "" : " disabled") + '><span><b>' + esc(o.label) + "</b>" + (o.description ? "<small>" + esc(o.description) + "</small>" : "") + "</span></label>"; }).join("") +
        '<label class="cx-opt"><input type="' + (multi ? "checkbox" : "radio") + '" name="q' + qi + '" value="__other"' + (wait ? "" : " disabled") + '><span><b>Something else</b><input class="cx-other" type="text" placeholder="Type your answer" ' + (wait ? "" : "disabled") + "></span></label></div></div>"; }).join("") +
      (wait ? '<div class="cx-acts"><button type="button" class="cx-btn primary" data-ask>Send answer</button></div>' : '<div class="cx-done ok">' + svg("check") + "Answered</div>") + "</div>";
    n.dataset.id = ev.id;
    if (ev.answers) n.querySelectorAll(".cx-q").forEach(function (qn) {
      var q = qn.querySelector(".cx-q-t").textContent, a = ev.answers[q], arr = Array.isArray(a) ? a : [a], known = false;
      qn.querySelectorAll(".cx-opt").forEach(function (lab) {
        var inp = lab.querySelector("input[type=radio],input[type=checkbox]"), v = inp.value;
        if (v !== "__other" && arr.indexOf(v) > -1) { inp.checked = true; lab.classList.add("is-on"); known = true; }
      });
      if (!known && a) { var o = qn.querySelector(".cx-other"); o.value = arr[0]; var li = o.closest(".cx-opt"); li.classList.add("is-on"); li.querySelector("input[type=radio],input[type=checkbox]").checked = true; }
    });
    return n;
  };

  /* a menu that only the terminal screen shows (first-run notice, /model confirm): {title, options:[{key,label}]} or null */
  P.setDialog = function (d) {
    var id = "cx-dialog", n = this.nodes[id], sig = d ? JSON.stringify(d) : "";
    if (!d) { if (n) { n.remove(); delete this.nodes[id]; } return; }
    if (n && n._sig === sig) return;
    var stick = this.nearBottom(), emp = this.list.querySelector("#cx-empty"); if (emp) emp.remove();
    if (!n) { n = el("div", "cx-msg cx-perm"); this.list.appendChild(n); this.nodes[id] = n; }
    n._sig = sig;
    n.innerHTML = '<div class="cx-dot"><i></i></div><div class="cx-card"><div class="cx-card-h">' + svg("ask") + "Claude shows a menu</div>" +
      (d.title ? '<p class="cx-d-t"><b>' + esc(d.title) + "</b></p>" : "") + (d.detail ? "<p>" + esc(d.detail) + "</p>" : "") + (d.hint ? '<p class="cx-d-hint">' + esc(d.hint) + "</p>" : "") +
      '<div class="cx-acts" style="flex-direction:column;align-items:stretch">' + d.options.map(function (o, i) { return '<button type="button" class="cx-btn' + (d.primary === i ? " primary" : "") + '" data-dkey="' + esc(o.key) + '">' + esc((/^\d$/.test(o.key) ? o.key + ". " : "") + o.label) + "</button>"; }).join("") + "</div></div>";
    if (stick) this.toBottom(false);
  };

  /* ---- clicks inside the stream ---- */
  P.onClick = function (e) {
    var t = e.target, self = this, b;
    if ((b = t.closest("[data-dkey]"))) { b.closest(".cx-acts").querySelectorAll("button").forEach(function (x) { x.disabled = true; }); if (this.opts.onKey) this.opts.onKey(b.getAttribute("data-dkey")); return; }
    if ((b = t.closest("[data-tool]"))) { b.closest(".cx-tool").classList.toggle("is-open"); return; }
    if ((b = t.closest("[data-think]"))) { b.closest(".cx-think").classList.toggle("is-open"); return; }
    if ((b = t.closest("[data-more]"))) { var h = b.parentNode.querySelector(".cx-hide"); if (h) { h.hidden = false; h.style.display = "contents"; } b.remove(); return; }
    if ((b = t.closest("[data-copy]"))) { var code = b.closest(".cx-pre").querySelector("code").textContent; try { navigator.clipboard.writeText(code); } catch (x) {} b.textContent = "Copied"; setTimeout(function () { b.textContent = "Copy"; }, 1500); return; }
    if ((b = t.closest("[data-perm]"))) {
      var card = b.closest(".cx-perm"), id = card.dataset.id, kind = b.getAttribute("data-perm"), ev = { id: id, type: "permission" };
      var old = this.nodes[id]; var tool = old && old._ev; ev = Object.assign({}, tool || {}, { id: id, type: "permission", state: kind === "deny" ? "denied" : "allowed", auto: kind === "auto" });
      this.push(ev); this.nodes[id]._ev = ev;
      if (this.opts.onAnswer) this.opts.onAnswer(id, { behavior: kind === "deny" ? "deny" : "allow", autoMode: kind === "auto" });
      return;
    }
    if ((b = t.closest("[data-ask]"))) {
      var c = b.closest(".cx-ask"), ans = {}, aid = c.dataset.id, ok = true;
      c.querySelectorAll(".cx-q").forEach(function (qn) {
        var q = qn.querySelector(".cx-q-t").textContent, picked = [];
        qn.querySelectorAll("input[type=radio]:checked, input[type=checkbox]:checked").forEach(function (i) { picked.push(i.value === "__other" ? (qn.querySelector(".cx-other").value.trim() || "") : i.value); });
        picked = picked.filter(Boolean); if (!picked.length) ok = false; ans[q] = qn.querySelector("input[type=checkbox]") ? picked : picked[0];
      });
      if (!ok) { b.textContent = "Pick an answer first"; setTimeout(function () { b.textContent = "Send answer"; }, 1600); return; }
      var ev2 = Object.assign({}, this.nodes[aid]._ev || {}, { id: aid, type: "question", state: "done", answers: ans }); this.push(ev2); this.nodes[aid]._ev = ev2;
      if (this.opts.onAnswer) this.opts.onAnswer(aid, { behavior: "allow", answers: ans });
      return;
    }
    var o = t.closest(".cx-opt"); if (o) { var grp = o.parentNode; setTimeout(function () { grp.querySelectorAll(".cx-opt").forEach(function (x) { x.classList.toggle("is-on", x.querySelector("input[type=radio],input[type=checkbox]").checked); }); }, 0); }
  };
  /* keep the original event on the node so a later update (answered) can redraw it */
  var rawPush = P.push;
  P.push = function (ev) { var n = rawPush.call(this, ev); if (n && ev.id && (ev.type === "permission" || ev.type === "question")) n._ev = ev; return n; };

  /* ---- status line ---- */
  P.setStatus = function (s) {
    var self = this; this.state = s.state || "idle"; clearInterval(this.timer);
    var on = this.state !== "idle"; this.status.classList.toggle("is-on", on); this.status.classList.toggle("is-wait", this.state === "wait");
    this.send.classList.toggle("is-stop", this.state === "working"); this.send.innerHTML = svg(this.state === "working" ? "stop" : "up");
    this.send.setAttribute("aria-label", this.state === "working" ? "Stop" : "Send"); this.updateSend();
    if (!on) return;
    this.since = s.since || Date.now(); var t = this.root.querySelector("#cx-status-t");
    this.root.querySelector("#cx-stop-link").style.visibility = s.label === "Sending" ? "hidden" : "";
    var draw = function () { var sec = Math.max(0, Math.round((Date.now() - self.since) / 1000)); t.innerHTML = "<b>" + esc(s.label || (self.state === "wait" ? "Waiting for you" : "Working")) + "…</b> (" + sec + "s" + (self.state === "working" ? " · esc to interrupt" : "") + ")"; };
    draw(); this.timer = setInterval(draw, 1000);
  };

  /* ---- composer ---- */
  P.grow = function () { var t = this.ta; t.style.height = "auto"; t.style.height = Math.min(220, t.scrollHeight) + "px"; };
  P.updateSend = function () { this.send.disabled = this.state !== "working" && !(this.ta.value.trim() || this.files.length); };
  P.submit = function () {
    if (this.state === "working") { this.stop(); return; }
    var text = this.ta.value.trim(); if (!text && !this.files.length) return;
    var files = this.files.map(function (f) { return f.file; }), names = files.map(function (f) { return { name: f.name }; });
    this.ta.value = ""; this.grow(); this.files = []; this.drawTiles(); this.closeMenu(); this.updateSend();
    if (text.charAt(0) === "/" && !names.length) { if (this.opts.onCommand) this.opts.onCommand(text); return; }
    if (this.opts.onSend) this.opts.onSend(text, files, names);
  };
  P.stop = function () { if (this.opts.onStop) this.opts.onStop(); };
  P.key = function (e) {
    var open = !this.menu.hidden && this.menu.dataset.kind === "slash";
    if (open && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); this.moveMenu(e.key === "ArrowDown" ? 1 : -1); return; }
    if (open && (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey))) { var cur = this.menu.querySelector(".is-on"); if (cur) { e.preventDefault(); this.ta.value = cur.dataset.cmd + " "; this.closeMenu(); this.grow(); this.updateSend(); return; } }
    if (e.key === "Escape") { if (!this.menu.hidden) { this.closeMenu(); return; } if (this.state === "working") { e.preventDefault(); this.stop(); } return; }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.submit(); }
  };
  P.addFiles = function (fl) { var self = this; Array.prototype.forEach.call(fl, function (f) { self.files.push({ file: f, url: URL.createObjectURL(f) }); }); this.drawTiles(); this.updateSend(); };
  P.drawTiles = function () {
    var self = this; this.tiles.innerHTML = "";
    this.files.forEach(function (it, i) {
      var t = el("div", "cx-tile"); if (it.file.type.indexOf("image/") === 0) t.innerHTML = '<img src="' + it.url + '" alt="">'; else t.textContent = it.file.name;
      var x = el("button", "", "×"); x.type = "button"; x.setAttribute("aria-label", "Remove " + it.file.name); x.onclick = function () { URL.revokeObjectURL(it.url); self.files.splice(i, 1); self.drawTiles(); self.updateSend(); };
      t.appendChild(x); self.tiles.appendChild(t);
    });
  };

  /* ---- menus: slash commands, mode, model, effort ---- */
  P.closeMenu = function () { this.menu.hidden = true; this.menu.dataset.kind = ""; ["cx-mode", "cx-model", "cx-effort"].forEach(function (id) { var b = this.root.querySelector("#" + id); if (b) b.setAttribute("aria-expanded", "false"); }, this); };
  P.moveMenu = function (d) { var items = [].slice.call(this.menu.querySelectorAll("button")), i = items.findIndex(function (b) { return b.classList.contains("is-on"); }); items.forEach(function (b) { b.classList.remove("is-on"); }); var n = items[(i + d + items.length) % items.length]; if (n) n.classList.add("is-on"); };
  P.slash = function () {
    var v = this.ta.value; if (v.charAt(0) !== "/" || v.indexOf(" ") > -1 || v.indexOf("\n") > -1) { if (this.menu.dataset.kind === "slash") this.closeMenu(); return; }
    var cmds = (this.opts.commands || []).filter(function (c) { return c.cmd.indexOf(v.toLowerCase()) === 0; }); if (!cmds.length) { this.closeMenu(); return; }
    var self = this; this.menu.innerHTML = '<div class="cx-menu-h">Commands</div>' + cmds.map(function (c, i) { return '<button type="button" data-cmd="' + esc(c.cmd) + '" class="' + (i === 0 ? "is-on" : "") + '"><span><code>' + esc(c.cmd) + "</code><small>" + esc(c.desc) + "</small></span></button>"; }).join("");
    this.menu.dataset.kind = "slash"; this.menu.hidden = false;
    this.menu.onclick = function (e) { var b = e.target.closest("button"); if (!b) return; self.ta.value = b.dataset.cmd + " "; self.closeMenu(); self.ta.focus(); self.grow(); self.updateSend(); };
  };
  P.pick = function (kind) {
    var self = this, o = this.opts, list = kind === "model" ? o.models : kind === "effort" ? o.efforts : o.modes, cur = this.meta[kind];
    if (!this.menu.hidden && this.menu.dataset.kind === kind) { this.closeMenu(); return; }
    this.closeMenu(); if (!list) return;
    var title = kind === "model" ? "Model · also saved as your default for new sessions" : kind === "effort" ? "Effort (how long Claude thinks) · also saved as your default" : "How Claude asks for permission";
    this.menu.innerHTML = '<div class="cx-menu-h">' + title + "</div>" + list.map(function (m) { return '<button type="button" data-v="' + esc(m.id) + '" class="' + (m.id === cur ? "is-cur" : "") + '" role="option" aria-selected="' + (m.id === cur) + '"><span><b>' + esc(m.label) + "</b>" + (m.sub ? "<small>" + esc(m.sub) + "</small>" : "") + "</span>" + svg("check", "tick") + "</button>"; }).join("");
    this.menu.dataset.kind = kind; this.menu.hidden = false; this.root.querySelector("#cx-" + kind).setAttribute("aria-expanded", "true");
    this.menu.onclick = function (e) { var b = e.target.closest("button"); if (!b) return; self.closeMenu(); var v = b.dataset.v; if (self.opts.onMeta) self.opts.onMeta(kind, v); };
  };
  P.setMeta = function (m) {
    Object.assign(this.meta, m); var o = this.opts, me = this.meta, root = this.root;
    function find(list, id) { return (list || []).filter(function (x) { return x.id === id; })[0]; }
    var mode = find(o.modes, me.mode), model = find(o.models, me.model), eff = find(o.efforts, me.effort);
    var bm = root.querySelector("#cx-mode"); bm.className = "cx-chip is-mode m-" + me.mode; bm.innerHTML = svg(me.mode === "plan" ? "plan" : me.mode === "auto" ? "bolt" : me.mode === "edits" ? "edit" : "shield") + '<span class="cx-chip-t">' + esc(mode ? mode.label : me.mode) + "</span>";
    root.querySelector("#cx-model").innerHTML = svg("cpu") + '<span class="cx-chip-t">' + esc(model ? model.label : me.model || "Model") + "</span>";
    root.querySelector("#cx-effort").innerHTML = svg("gauge") + '<span class="cx-chip-t">' + esc(eff ? eff.label : me.effort || "Effort") + "</span>";
    var ring = this.ring, fg = ring.querySelector(".fg");
    if (me.ctx && me.ctx.total) { var pct = Math.min(1, me.ctx.used / me.ctx.total); fg.style.strokeDashoffset = String(62.8 * (1 - pct)); ring.setAttribute("class", "cx-ring" + (pct > .9 ? " bad" : pct > .7 ? " warn" : "")); ring.style.display = ""; ring.setAttribute("aria-label", Math.round(pct * 100) + "% of the context window used"); var t = ring.querySelector("title"); if (!t) { t = document.createElementNS("http://www.w3.org/2000/svg", "title"); ring.appendChild(t); } t.textContent = Math.round(pct * 100) + "% of the context window used"; }
    else ring.style.display = "none";
  };

  global.CxChat = CxChat;
})(window);
