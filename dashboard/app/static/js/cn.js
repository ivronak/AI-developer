/* Project Settings → Server card (2026-12-16): the owner picks only the server; /auto-setup finds the site, folder and database. */
(function () {
  "use strict";
  var box = document.getElementById("set-connect"); if (!box) return;
  var statusEl = document.getElementById("cn-status"), pickEl = document.getElementById("cn-pick"), serversEl = document.getElementById("cn-servers");
  var busy = false;

  function say(text, kind, spin) {
    statusEl.hidden = !text; statusEl.className = "cn-status" + (kind ? " is-" + kind : ""); statusEl.textContent = "";
    if (spin) { var s = document.createElement("span"); s.className = "cn-spin"; s.setAttribute("aria-hidden", "true"); statusEl.appendChild(s); }
    statusEl.appendChild(document.createTextNode(text || ""));
  }
  function lock(on, id) { busy = on; box.querySelectorAll(".cn-srv, #cn-again, .cn-site").forEach(function (b) { b.disabled = on; if (b.classList.contains("cn-srv")) b.setAttribute("aria-busy", on && b.getAttribute("data-server") === String(id) ? "true" : "false"); }); }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }

  function showPick(d, serverId) {
    pickEl.hidden = false; pickEl.textContent = "";
    pickEl.appendChild(el("p", "cn-pick-h", "I could not tell by myself which one is this project. Pick its site on " + d.server + ":"));
    d.sites.forEach(function (s) {
      var b = el("button", "cn-site"); b.type = "button"; b.disabled = !!s.taken;
      b.appendChild(el("span", "cn-site-d", s.domain));
      if (s.stack) b.appendChild(el("span", "pill", s.stack));
      b.appendChild(el("span", "cn-site-m mono", s.path + (s.db ? " · " + s.db : "")));
      if (s.why) b.appendChild(el("span", "cn-site-w", s.why));
      b.addEventListener("click", function () { run(serverId, s.domain); });
      pickEl.appendChild(b);
    });
  }

  function run(serverId, domain) {
    if (busy) return;
    var name = (box.querySelector('.cn-srv[data-server="' + serverId + '"] .cn-srv-n') || {}).textContent || "the server";
    pickEl.hidden = true; lock(true, serverId); say("Looking at " + name + "… this takes a few seconds.", "", true);
    var fd = new FormData(); fd.append("csrf_token", box.getAttribute("data-csrf")); fd.append("server", serverId); if (domain) fd.append("domain", domain);
    fetch(box.getAttribute("data-url"), { method: "POST", body: fd, credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      lock(false);
      if (d.error) { say(d.error, "bad"); return; }
      if (d.done === false) { say("", ""); showPick(d, serverId); return; }
      say("Found " + d.site.domain + " on " + d.server + ". Saved.", "ok");
      setTimeout(function () { location.hash = "#settings"; location.reload(); }, 900);
    }).catch(function () { lock(false); say("Could not reach the dashboard. Try again.", "bad"); });
  }

  box.querySelectorAll(".cn-srv").forEach(function (b) { b.addEventListener("click", function () { run(b.getAttribute("data-server")); }); });
  var again = document.getElementById("cn-again"); if (again) again.addEventListener("click", function () { run(again.getAttribute("data-server")); });
  var edit = document.getElementById("cn-edit");      /* the live-site fields sit in Advanced and stay hidden while the server card already shows them */
  if (edit) edit.addEventListener("click", function () {
    var adv = document.getElementById("set-advanced"), sec = document.getElementById("pf-live"); if (!sec) return;
    if (adv) adv.open = true; sec.hidden = false;
    sec.scrollIntoView({ block: "center" }); var f = document.getElementById("live-path"); if (f) f.focus({ preventScroll: true });
  });
  var reset = box.querySelector(".cn-reset");          /* ask once before forgetting the connection */
  if (reset) reset.addEventListener("submit", function (e) { if (!window.confirm(reset.getAttribute("data-confirm"))) e.preventDefault(); });
  var change = document.getElementById("cn-change"); if (change) change.addEventListener("click", function () { serversEl.hidden = !serversEl.hidden; });
})();

