/* Sign-in page behaviour (2026-12-15): the Lottie animation + a Caps Lock hint. Everything else (passkeys, trust box, recovery) stays in login.html / passkey.js. */
(function () {
  "use strict";

  // ---- Caps Lock hint under the password field ----
  var pw = document.getElementById("login-pw"), hint = document.getElementById("caps-hint");
  if (pw && hint) {
    var sync = function (e) {
      var on = !!(e.getModifierState && e.getModifierState("CapsLock"));
      hint.hidden = !on;
    };
    pw.addEventListener("keydown", sync);
    pw.addEventListener("keyup", sync);
    pw.addEventListener("blur", function () { hint.hidden = true; });
  }


  // ---- inline validation (the server still checks everything) + a busy state on the button ----
  function fieldErr(input, text) {
    var err = document.getElementById(input.id + "-err");
    if (text) { input.setAttribute("aria-invalid", "true"); if (err) { err.textContent = text; err.hidden = false; } input.setAttribute("aria-describedby", err ? err.id : ""); }
    else { input.removeAttribute("aria-invalid"); input.removeAttribute("aria-describedby"); if (err) { err.hidden = true; err.textContent = ""; } }
  }
  var form = document.querySelector(".lg-card form");
  if (form) {
    var checks = [
      ["login-id", function (v) { return v.trim() ? "" : "Enter your email or mobile number."; }],
      ["login-pw", function (v) { return v ? "" : "Enter your password."; }],
      ["code", function (v, el) {
        if (!v.trim()) return "Enter the code.";
        if (el.classList.contains("otp-input") && !/^\d{6}$/.test(v)) return "The code has 6 digits.";
        return "";
      }]
    ];
    checks.forEach(function (c) {
      var el = document.getElementById(c[0]); if (!el) return;
      el.addEventListener("input", function () { if (el.getAttribute("aria-invalid")) fieldErr(el, c[1](el.value, el)); });
    });
    form.addEventListener("submit", function (e) {
      var first = null;
      checks.forEach(function (c) {
        var el = document.getElementById(c[0]); if (!el) return;
        var msg = c[1](el.value, el); fieldErr(el, msg);
        if (msg && !first) first = el;
      });
      if (first) { e.preventDefault(); first.focus(); return; }
      var btn = form.querySelector(".lg-btn-primary[type=submit]");
      if (btn) setTimeout(function () { btn.classList.add("is-loading"); btn.setAttribute("aria-busy", "true"); }, 0);
    });
  }

  // ---- Lottie: a padlock opens and a green check appears (static/anim/login-lock.json, 30 fps, 180 frames loop) ----
  var host = document.getElementById("lg-anim");
  if (!host || !window.lottie) return;
  var reduce = false;
  try { reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) {}
  var poster = host.firstElementChild;
  var anim;
  try {
    anim = window.lottie.loadAnimation({
      container: host, renderer: "svg", loop: true, autoplay: false, path: host.getAttribute("data-src"),
      rendererSettings: { preserveAspectRatio: "xMidYMid meet" }
    });
  } catch (e) { return; }
  anim.addEventListener("DOMLoaded", function () {
    if (poster && poster.parentNode === host) host.removeChild(poster);
    if (reduce) { anim.goToAndStop(100, true); return; }          // still picture: the open lock with the check
    // second step (code): the password was accepted, so start at the moment the lock opens
    if (host.getAttribute("data-step") === "code" || host.getAttribute("data-step") === "setup") anim.playSegments([[34, 180], [0, 180]], true);
    else anim.play();
  });
  anim.addEventListener("data_failed", function () { /* keep the static poster */ });
  document.addEventListener("visibilitychange", function () {
    if (reduce) return;
    if (document.hidden) anim.pause(); else anim.play();
  });
})();
