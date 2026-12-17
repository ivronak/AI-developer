/* Preview link (2026-12-17): Claude announces a preview with `aidash-term preview ...`; this shows / hides the "Open preview" button on the page header and in the terminal dock. */
(function () {
  "use strict";
  var po = document.querySelector("[data-pv]"); if (!po) return;
  var url = po.getAttribute("data-pv"), btn = document.getElementById("po-preview"), bar = document.getElementById("tpreview"), barA = document.getElementById("tpreview-a"), barN = document.getElementById("tpreview-note");
  var last = "";
  function show(pv) {
    var key = pv ? pv.url + "|" + pv.at : ""; if (key === last) return; last = key;
    if (btn) { btn.hidden = !pv; if (pv) { btn.href = pv.url; btn.title = pv.note || ""; } }
    if (bar) { bar.hidden = !pv; if (pv) { barA.href = pv.url; barN.textContent = pv.note || "Claude made a preview of the change."; } }
  }
  function tick() {
    if (document.hidden) return;
    fetch(url, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (j) { if (j) show(j.preview); }).catch(function () {});
  }
  setInterval(tick, 6000); document.addEventListener("visibilitychange", tick);
})();
