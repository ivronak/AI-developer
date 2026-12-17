/* Files tab (2026-12-17): read-only file manager of the live folder. Lists a folder, views a text file or a picture, downloads. No edit, no delete. */
(function () {
  "use strict";
  var box = document.getElementById("fm"); if (!box) return;
  var URLS = { list: box.getAttribute("data-list"), view: box.getAttribute("data-view"), dl: box.getAttribute("data-dl") };
  var ROOT = (box.getAttribute("data-root") || "").replace(/\/+$/, ""), ROOT_NAME = ROOT.split("/").pop() || "/";
  var panel = document.getElementById("files"), crumbs = document.getElementById("fm-crumbs"), list = document.getElementById("fm-list"), statusEl = document.getElementById("fm-status");
  var more = document.getElementById("fm-more"), q = document.getElementById("fm-q"), dlg = document.getElementById("fm-dlg");
  var path = "", entries = [], loaded = false, token = 0;

  var ICON = {
    dir: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
    file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>',
    image: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m21 16-5-5-8 8"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
    link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>'
  };
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function size(b) { if (b == null) return ""; if (b < 1024) return b + " B"; var u = ["KB", "MB", "GB", "TB"], i = -1; do { b /= 1024; i++; } while (b >= 1024 && i < 3); return (b >= 100 ? Math.round(b) : b.toFixed(1)) + " " + u[i]; }
  function ago(ts) {
    var s = Math.max(0, Date.now() / 1000 - ts); if (s < 60) return "just now"; if (s < 3600) return Math.floor(s / 60) + " min ago"; if (s < 86400) return Math.floor(s / 3600) + " h ago";
    if (s < 86400 * 45) return Math.floor(s / 86400) + " d ago"; return new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
  function enc(p) { return encodeURIComponent(p); }
  function say(text, bad, retry) {
    statusEl.hidden = !text; statusEl.className = "fm-status" + (bad ? " is-bad" : ""); statusEl.textContent = text || "";
    if (text && retry) { var b = el("button", "btn btn-sm", "Try again"); b.type = "button"; b.addEventListener("click", function () { load(path); }); statusEl.appendChild(b); }
  }
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.error || "The dashboard could not do that."); return j; }); });
  }

  function drawCrumbs() {
    crumbs.textContent = "";
    var parts = path ? path.split("/") : [], acc = "";
    var add = function (label, p, cur) {
      var b = el("button", "", label); b.type = "button"; if (cur) b.setAttribute("aria-current", "page"); else b.addEventListener("click", function () { load(p); }); crumbs.appendChild(b);
    };
    add(ROOT_NAME, "", parts.length === 0);
    parts.forEach(function (seg, i) { crumbs.appendChild(el("span", "fm-sep", "/")); acc += (acc ? "/" : "") + seg; add(seg, acc, i === parts.length - 1); });
  }

  function row(e) {
    var full = (path ? path + "/" : "") + e.name;
    var li = el("li", "fm-row" + (e.dir ? " is-dir" : ""));
    var name = el("button", "fm-name"); name.type = "button";
    var ic = el("span", "fm-ic"); ic.innerHTML = e.secret ? ICON.lock : e.dir ? ICON.dir : e.image ? ICON.image : e.link ? ICON.link : ICON.file; ic.setAttribute("aria-hidden", "true");
    name.appendChild(ic); name.appendChild(el("span", "fm-n", e.name));
    li.appendChild(name); li.appendChild(el("span", "fm-size", e.dir ? "" : size(e.size))); li.appendChild(el("span", "fm-when", ago(e.mtime)));
    var acts = el("span", "fm-acts");
    if (e.secret) { name.disabled = true; name.title = "Keys and .env files are not shown here"; acts.appendChild(el("span", "fm-lock", "Hidden for safety")); }
    else if (e.dir) { name.addEventListener("click", function () { load(full); }); }
    else {
      name.addEventListener("click", function () { openFile(full, e); });
      var v = el("button", "fm-act", "View"); v.type = "button"; v.addEventListener("click", function () { openFile(full, e); }); acts.appendChild(v);
      var d = el("a", "fm-act", "Download"); d.href = URLS.dl + "?path=" + enc(full); d.setAttribute("download", e.name); acts.appendChild(d);
    }
    li.appendChild(acts); return li;
  }

  function draw() {
    var f = (q.value || "").toLowerCase(), shown = 0; list.textContent = "";
    entries.forEach(function (e) { if (f && e.name.toLowerCase().indexOf(f) === -1) return; list.appendChild(row(e)); shown++; });
    if (!entries.length) say("This folder is empty.", false); else if (!shown) say("Nothing here matches “" + q.value + "”.", false); else say("");
  }

  function load(p) {
    var my = ++token; path = p || ""; q.value = ""; drawCrumbs(); more.hidden = true;
    list.textContent = ""; for (var i = 0; i < 4; i++) list.appendChild(el("li", "fm-skel")); say("");
    getJSON(URLS.list + "?path=" + enc(path)).then(function (j) {
      if (my !== token) return; loaded = true; entries = j.entries || []; draw();
      if (j.total > entries.length) { more.hidden = false; more.textContent = "Showing the first " + entries.length.toLocaleString() + " of " + j.total.toLocaleString() + " items. Use the filter or download what you need by name."; }
    }).catch(function (e) { if (my !== token) return; list.textContent = ""; say(e.message, true, true); });
  }

  function openFile(full, e) {
    var name = full.split("/").pop(), body = document.getElementById("fm-dlg-b"), dl = document.getElementById("fm-dlg-dl");
    document.getElementById("fm-dlg-t").textContent = name; document.getElementById("fm-dlg-m").textContent = size(e.size) + " · " + ago(e.mtime);
    dl.href = URLS.dl + "?path=" + enc(full); dl.setAttribute("download", name); body.textContent = ""; body.appendChild(el("div", "fm-msg", "Loading…"));
    if (!dlg.open) dlg.showModal();
    if (e.image) { body.textContent = ""; var im = el("img", "fm-img"); im.alt = name; im.src = URLS.dl + "?path=" + enc(full) + "&inline=1"; body.appendChild(im); return; }
    getJSON(URLS.view + "?path=" + enc(full)).then(function (j) {
      body.textContent = "";
      if (j.binary) { body.appendChild(el("div", "fm-msg", "This is not a text file. Use Download to get it.")); return; }
      var pre = el("pre", "fm-pre"); pre.textContent = j.text || "(empty file)"; body.appendChild(pre);
      if (j.truncated) body.appendChild(el("div", "fm-cut", "Only the first " + Math.round(400000 / 1000) + " KB are shown. Use Download for the whole file."));
    }).catch(function (err) { body.textContent = ""; body.appendChild(el("div", "fm-msg", err.message)); });
  }

  document.getElementById("fm-dlg-x").addEventListener("click", function () { dlg.close(); });
  dlg.addEventListener("click", function (ev) { if (ev.target === dlg) dlg.close(); });
  q.addEventListener("input", draw);
  document.getElementById("fm-refresh").addEventListener("click", function () { load(path); });

  function maybeLoad() { if (!loaded && panel && !panel.hidden) load(""); }
  if (panel) new MutationObserver(maybeLoad).observe(panel, { attributes: true, attributeFilter: ["hidden"] });
  maybeLoad();
})();
