/* PWA: registers the service worker and shows an "Install app" button / banner.
   Chrome / Edge / Android: the browser's own install prompt (beforeinstallprompt). iPhone / iPad Safari: no prompt exists,
   so a short "Share → Add to Home Screen" hint is shown instead. Nothing is shown once the app is installed / running as an app. */
(function () {
  var KEY = "apd.pwa.dismissed";
  var DAYS = 14;
  var deferred = null;

  var standalone = (window.matchMedia && (matchMedia("(display-mode: standalone)").matches || matchMedia("(display-mode: minimal-ui)").matches)) || window.navigator.standalone === true;
  if (standalone) document.documentElement.classList.add("is-standalone");

  var ua = navigator.userAgent || "";
  var isIOS = /iphone|ipad|ipod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  var isSafari = isIOS && /safari/i.test(ua) && !/crios|fxios|edgios|opios/i.test(ua);

  /* browser colour (status bar / title bar) follows the page's theme, incl. the manual light / dark switch */
  function paintThemeColor() {
    try {
      var bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim() || "#fafafa";
      var old = document.querySelectorAll('meta[name="theme-color"]');
      for (var i = 0; i < old.length; i++) old[i].remove();
      var m = document.createElement("meta"); m.name = "theme-color"; m.content = bg;
      document.head.appendChild(m);
    } catch (e) {}
  }
  document.addEventListener("DOMContentLoaded", function () {
    paintThemeColor();
    new MutationObserver(paintThemeColor).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  });

  /* service worker */
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }

  function dismissed() {
    try { var t = parseInt(localStorage.getItem(KEY) || "0", 10); return t && Date.now() - t < DAYS * 864e5; } catch (e) { return false; }
  }
  function setButtons(on) {
    var b = document.querySelectorAll("[data-install]");
    for (var i = 0; i < b.length; i++) b[i].hidden = !on;
  }
  function removeBanner() { var b = document.getElementById("pwa-banner"); if (b) b.remove(); }

  var ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M7 10l5 5 5-5M4 20h16"/></svg>';
  function showBanner(ios) {
    if (standalone || dismissed() || document.getElementById("pwa-banner")) return;
    var el = document.createElement("div");
    el.id = "pwa-banner"; el.className = "pwa-banner"; el.setAttribute("role", "region"); el.setAttribute("aria-label", "Install app");
    el.innerHTML =
      '<img src="/static/icons/icon-192.png" alt="" width="40" height="40">' +
      '<div class="pwa-txt"><strong>Install AI Dashboard</strong><span>' +
      (ios ? 'Tap <b>Share</b>, then <b>Add to Home Screen</b>.' : 'Opens full screen like an app, one tap from your home screen.') + '</span></div>' +
      (ios ? '' : '<button type="button" class="btn btn-primary pwa-go">' + ICON + 'Install</button>') +
      '<button type="button" class="pwa-x" aria-label="Not now">&times;</button>';
    document.body.appendChild(el);
    el.querySelector(".pwa-x").addEventListener("click", function () {
      try { localStorage.setItem(KEY, String(Date.now())); } catch (e) {}
      removeBanner();
    });
    var go = el.querySelector(".pwa-go");
    if (go) go.addEventListener("click", install);
  }

  function install() {
    if (!deferred) return;
    var p = deferred; deferred = null;
    p.prompt();
    p.userChoice.then(function (r) {
      if (r && r.outcome === "accepted") { setButtons(false); removeBanner(); }
      else setButtons(false);
    }).catch(function () {});
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    if (standalone) return;
    setButtons(true);
    var run = function () { showBanner(false); };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
  });

  window.addEventListener("appinstalled", function () {
    deferred = null; setButtons(false); removeBanner();
    if (window.UI && UI.toast) UI.toast("App installed — open it from your home screen.");
  });

  document.addEventListener("DOMContentLoaded", function () {
    var b = document.querySelectorAll("[data-install]");
    for (var i = 0; i < b.length; i++) b[i].addEventListener("click", function () {
      if (deferred) install();
      else if (isSafari) { try { localStorage.removeItem(KEY); } catch (e) {} showBanner(true); }
    });
    if (isSafari && !standalone) { setButtons(true); showBanner(true); }       // iPhone / iPad: hint only
  });
})();
