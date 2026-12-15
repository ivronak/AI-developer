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
