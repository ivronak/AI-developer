/* Premium layer behaviour (2026-12-15): numbers count up once. No-ops under prefers-reduced-motion. */
(function () {
  "use strict";
  var reduce = false;
  try { reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) {}
  if (reduce) return;

  function countUp(el) {
    var txt = (el.textContent || "").trim();
    if (!/^\d{1,6}$/.test(txt)) return;
    var end = parseInt(txt, 10); if (!end) return;
    var t0 = null, dur = 750;
    el.textContent = "0";
    function step(ts) {
      if (t0 === null) t0 = ts;
      var p = Math.min(1, (ts - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      el.textContent = String(Math.round(end * e));
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  document.addEventListener("DOMContentLoaded", function () {
    Array.prototype.forEach.call(document.querySelectorAll(".pl-n, .po-num"), function (el) {
      if (el.children.length === 0) countUp(el);
      else if (el.firstChild && el.firstChild.nodeType === 3) {           // "36<small>ms</small>": animate the leading text node only
        var n = el.firstChild, txt = (n.nodeValue || "").trim();
        if (/^\d{1,6}$/.test(txt)) { var end = parseInt(txt, 10), t0 = null; (function step(ts) { if (t0 === null) t0 = ts; var p = Math.min(1, (ts - t0) / 750); n.nodeValue = String(Math.round(end * (1 - Math.pow(1 - p, 3)))); if (p < 1) requestAnimationFrame(step); })(performance.now()); }
      }
    });
  });

})();
