/* Apps tab (2026-12-17): the "Build from branch" box is a dropdown filled from GitHub (default branch first, then preview/* branches), not a text field. */
(function () {
  "use strict";
  var box = document.getElementById("ap-box"), panel = document.getElementById("apps"); if (!box || !panel) return;
  var loaded = false;
  function fill(j) {
    document.querySelectorAll("select.ap-branch").forEach(function (sel) {
      var cur = sel.value; sel.textContent = "";
      (j.branches || []).forEach(function (n) {
        var o = document.createElement("option"); o.value = n === j.default ? "" : n; o.textContent = n === j.default ? n + " (default)" : n; sel.appendChild(o);
      });
      if (!sel.options.length) { var d = document.createElement("option"); d.value = ""; d.textContent = j.default + " (default)"; sel.appendChild(d); }
      sel.value = cur && Array.prototype.some.call(sel.options, function (o) { return o.value === cur; }) ? cur : "";
    });
    document.querySelectorAll(".ap-bh").forEach(function (h) { h.textContent = (j.branches || []).length > 1 ? "Branches Claude pushed for a preview start with preview/." : ""; });
  }
  function load() {
    if (loaded || panel.hidden) return; loaded = true;
    fetch(box.getAttribute("data-branches"), { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (j) {
      if (j.error) throw new Error(j.error); fill(j);
    }).catch(function (e) { loaded = false; document.querySelectorAll(".ap-bh").forEach(function (h) { h.textContent = "Could not load the branches (" + e.message + "). The default branch will be used."; }); });
  }
  new MutationObserver(load).observe(panel, { attributes: true, attributeFilter: ["hidden"] });
  load();
})();
