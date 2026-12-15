/* Projects overview behaviour: filters (KPI tiles + chips), search, card/list view, pagination,
   Approvals tabs, and the Owner's approve / reject dialog. */
document.addEventListener("DOMContentLoaded", function () {
  var $ = function (id) { return document.getElementById(id); };
  var PER_PAGE = 12;
  var filter = "all", view = "list", page = 1;
  try { view = localStorage.getItem("apd.view") === "grid" ? "grid" : "list"; } catch (e) {}

  var TESTS = {
    all: function () { return true; },
    bad: function (el) { return el.getAttribute("data-level") === "bad"; },
    warn: function (el) { return el.getAttribute("data-level") === "warn"; },
    approval: function (el) { return Number(el.getAttribute("data-waiting")) > 0; },
    open: function (el) { return Number(el.getAttribute("data-open")) > 0; },
    active: function (el) { return el.getAttribute("data-active") === "1"; },
    ok: function (el) { return el.getAttribute("data-level") === "ok"; }
  };

  function renderPager(total, totalPages) {
    var pager = $("pager");
    if (!pager) return;
    if (total <= PER_PAGE) {
      pager.hidden = true;
      pager.textContent = "";
      return;
    }
    pager.hidden = false;
    var start = (page - 1) * PER_PAGE + 1;
    var end = Math.min(total, page * PER_PAGE);
    var html = '<span class="ov-pager-info">Showing ' + start + '–' + end + ' of ' + total + '</span><div class="ov-pager-btns">';
    html += '<button type="button" class="ov-pg-btn" data-page="' + (page - 1) + '"' + (page <= 1 ? ' disabled' : '') + '>← Prev</button>';
    for (var p = 1; p <= totalPages; p++) {
      html += '<button type="button" class="ov-pg-btn' + (p === page ? ' is-on' : '') + '" data-page="' + p + '">' + p + '</button>';
    }
    html += '<button type="button" class="ov-pg-btn" data-page="' + (page + 1) + '"' + (page >= totalPages ? ' disabled' : '') + '>Next →</button></div>';
    pager.innerHTML = html;
  }

  function render() {
    var q = ($("q").value || "").trim().toLowerCase();
    var allGrid = Array.from(document.querySelectorAll("#grid [data-item]"));
    var allList = Array.from(document.querySelectorAll("#list [data-item]"));
    var matchGrid = [], matchList = [];
    for (var i = 0; i < allGrid.length; i++) {
      var g = allGrid[i], l = allList[i];
      var ok = TESTS[filter](g) && (!q || g.getAttribute("data-name").indexOf(q) !== -1);
      g.hidden = true;
      if (l) l.hidden = true;
      if (ok) {
        matchGrid.push(g);
        if (l) matchList.push(l);
      }
    }
    var total = matchGrid.length;
    var totalPages = Math.max(1, Math.ceil(total / PER_PAGE));
    if (page > totalPages) page = totalPages;
    if (page < 1) page = 1;
    var startIdx = (page - 1) * PER_PAGE;
    var endIdx = startIdx + PER_PAGE;
    for (var j = startIdx; j < endIdx && j < total; j++) {
      matchGrid[j].hidden = false;
      if (matchList[j]) matchList[j].hidden = false;
    }

    $("grid").hidden = view !== "grid";
    $("list").hidden = view !== "list";
    $("empty").hidden = total > 0;
    renderPager(total, totalPages);

    var b = document.querySelectorAll("[data-filter]");
    for (var k = 0; k < b.length; k++) b[k].setAttribute("aria-pressed", String(b[k].getAttribute("data-filter") === filter));
    var v = document.querySelectorAll("[data-view]");
    for (var m = 0; m < v.length; m++) v[m].setAttribute("aria-pressed", String(v[m].getAttribute("data-view") === view));
  }

  document.addEventListener("click", function (e) {
    var pg = e.target.closest("[data-page]");
    if (pg && !pg.disabled) {
      page = Number(pg.getAttribute("data-page")) || 1;
      render();
      var bar = document.querySelector(".pl-tools");
      if (bar) bar.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    if (e.target.closest("[data-clear]")) { filter = "all"; $("q").value = ""; page = 1; render(); return; }
    var f = e.target.closest("[data-filter]");
    if (f) { var nf = f.getAttribute("data-filter"); filter = (filter === nf && nf !== "all") ? "all" : nf; page = 1; render(); return; }
    var v = e.target.closest("[data-view]");
    if (v) { view = v.getAttribute("data-view"); try { localStorage.setItem("apd.view", view); } catch (err) {} render(); return; }
    var t = e.target.closest("[data-appr]");
    if (t) {
      var key = t.getAttribute("data-appr");
      var tabs = document.querySelectorAll("[data-appr]");
      for (var i = 0; i < tabs.length; i++) tabs[i].setAttribute("aria-pressed", String(tabs[i] === t));
      var lists = document.querySelectorAll("[data-appr-list]");
      for (var j = 0; j < lists.length; j++) lists[j].hidden = lists[j].getAttribute("data-appr-list") !== key;
      return;
    }
    var a = e.target.closest("[data-answer]");
    if (a) {
      var yes = a.getAttribute("data-decision") === "approved";
      $("answer-form").action = a.getAttribute("data-answer");
      $("answer-decision").value = a.getAttribute("data-decision");
      $("answer-title").textContent = (yes ? "Approve" : "Reject") + " for the client";
      $("answer-change").textContent = a.getAttribute("data-title");
      $("answer-project").textContent = a.getAttribute("data-project");
      $("answer-label").textContent = yes ? "How did the client approve? (kept in the activity log)" : "What does the client want changed?";
      $("answer-note").value = "";
      $("answer-note").placeholder = yes ? "e.g. Client said OK on a phone call" : "e.g. Search should also find old entries";
      $("answer-go").textContent = yes ? "Approve" : "Reject";
      $("answer-go").className = "btn " + (yes ? "btn-primary" : "btn-danger");
      $("dlg-answer").showModal();
      return;
    }
    var s = e.target.closest("[data-soon]");
    if (s) UI.toast(s.getAttribute("data-soon"));
  });
  $("q").addEventListener("input", function () { page = 1; render(); });
  if (window.location.hash === "#find") $("q").focus();
  render();

  // ---- open Claude terminals: the tile opens a list, each terminal can be closed from here ----
  var tbtn = $("pl-term-btn"), pop = $("pl-pop"), termBox = $("pl-term");
  function setTermCount(n) {
    var a = $("pl-term-n"), b = $("pl-pop-n"); if (a) a.textContent = String(n); if (b) b.textContent = String(n);
    var small = tbtn && tbtn.querySelector("small"); if (small) small.textContent = n ? "open now. Click to manage" : "none open";
    var empty = $("pl-pop-empty"); if (empty) empty.hidden = n > 0;
  }
  function popOpen(open) { if (!pop) return; pop.hidden = !open; tbtn.setAttribute("aria-expanded", String(open)); }
  if (tbtn && pop) {
    tbtn.addEventListener("click", function (e) { e.stopPropagation(); popOpen(pop.hidden); });
    document.addEventListener("click", function (e) { if (!pop.hidden && !e.target.closest("#pl-term")) popOpen(false); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !pop.hidden) { popOpen(false); tbtn.focus(); } });
    pop.addEventListener("click", function (e) {
      var b = e.target.closest("[data-term-close]"); if (!b) return;
      var li = b.closest("li"); b.disabled = true; b.classList.add("is-busy");
      fetch(b.getAttribute("data-term-close"), { method: "POST", credentials: "same-origin", headers: { "X-Fetch": "1", "X-CSRFToken": termBox.getAttribute("data-csrf") } })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok && d.ok, d: d }; }); })
        .then(function (res) {
          if (!res.ok) { b.disabled = false; b.classList.remove("is-busy"); if (window.UI && UI.toast) UI.toast((res.d && res.d.error) || "Could not close it."); return; }
          if (li) li.remove();
          setTermCount($("pl-pop-list").children.length);
          if (window.UI && UI.toast) UI.toast("Closed the terminal of " + (res.d.name || "the project") + ".");
        }).catch(function () { b.disabled = false; b.classList.remove("is-busy"); if (window.UI && UI.toast) UI.toast("Could not reach the server."); });
    });
  }

  // ---- the little guard in the health tile (Lottie; the colours come from CSS) ----
  var botHost = $("pl-bot");
  if (botHost && window.lottie) {
    var calm = false; try { calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (err) {}
    var bot = window.lottie.loadAnimation({ container: botHost, renderer: "svg", loop: true, autoplay: !calm, path: botHost.getAttribute("data-src"), rendererSettings: { preserveAspectRatio: "xMidYMid meet" } });
    if (calm) bot.addEventListener("DOMLoaded", function () { bot.goToAndStop(30, true); });
  }
});
