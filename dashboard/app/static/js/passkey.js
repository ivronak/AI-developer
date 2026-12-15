/* Face ID / Touch ID / Fingerprint sign-in (WebAuthn), ported cleanly for Flask. */
(function () {
  function b64uToBuf(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out.buffer;
  }
  function bufToB64u(buf) {
    var b = new Uint8Array(buf), s = "";
    for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute("content") : "";
  }
  function post(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "Server error." }; });
    });
  }
  function supported() {
    return !!(window.PublicKeyCredential && navigator.credentials && window.isSecureContext);
  }
  function platformReady() {
    if (!supported()) return Promise.resolve(false);
    if (!PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable) return Promise.resolve(true);
    return PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable().catch(function () { return false; });
  }
  function label() {
    var ua = navigator.userAgent || "";
    if (/iPhone|iPod/.test(ua)) return "Face ID";
    if (/iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "Face ID / Touch ID";
    if (/Macintosh/.test(ua)) return "Touch ID";
    return "fingerprint";
  }
  function explain() {
    var ua = navigator.userAgent || "";
    var standalone = !!(navigator.standalone || (window.matchMedia && matchMedia("(display-mode: standalone)").matches));
    if (!window.isSecureContext) {
      return Promise.resolve("Biometric unlock works only on HTTPS.");
    }
    if (!window.PublicKeyCredential || !navigator.credentials) {
      var inapp = /FBAN|FBAV|Instagram|Line\/|WhatsApp|GSA\/|Snapchat|; wv\)/.test(ua);
      return Promise.resolve(
        standalone ? label() + " is not available inside the Home Screen app here. Open in Safari."
        : inapp ? "Open this page in Safari or Chrome to use " + label() + "."
        : "This browser cannot use " + label() + ". Try Safari or Chrome."
      );
    }
    return platformReady().then(function (ok) {
      return ok ? null : "No Face ID / Touch ID or device passcode is available on this browser.";
    });
  }
  function niceError(e) {
    if (e && (e.name === "NotAllowedError" || e.name === "AbortError")) return "Cancelled or timed out. Please try again.";
    if (e && e.name === "InvalidStateError") return "This device is already registered.";
    return (e && e.message) || "Something went wrong.";
  }

  /* Prefetch options BEFORE the user tap — Safari/iOS refuses biometric prompts if a network call sits between tap and prompt. */
  function prefetcher(url) {
    var st = { ready: null, at: 0, busy: null, err: null, disabled: false };
    function load() {
      st.ready = null;
      st.busy = post(url, {}).then(function (r) {
        st.busy = null;
        if (!r.ok) {
          st.err = r.error;
          st.disabled = !!r.disabled;
          return null;
        }
        st.err = null; st.disabled = false; st.ready = r; st.at = Date.now();
        return r;
      });
      return st.busy;
    }
    return {
      load: load,
      take: function () {
        var r = st.ready;
        if (r && Date.now() - st.at < 90000) { st.ready = null; return r; }
        if (!st.busy) load();
        return null;
      },
      error: function () { return st.err; },
      disabled: function () { return st.disabled; }
    };
  }
  var logPre = prefetcher("/passkey/login/options");

  /* Step 1 of adding a device: the server checks password + PIN and only then gives options,
     so a wrong value can never leave a passkey on the phone that the server did not save. */
  function prepareRegister(password, code) {
    return post("/passkey/register/options", { password: password, code: code }).then(function (r) {
      if (!r.ok) throw new Error(r.error || "Could not start.");
      r.at = Date.now();
      return r;
    });
  }

  /* Step 2: must run straight inside a tap (Safari blocks Face ID after a network wait). */
  function register(r, devLabel) {
    var o = r.options;
    o.challenge = b64uToBuf(o.challenge);
    o.user.id = b64uToBuf(o.user.id);
    (o.excludeCredentials || []).forEach(function (c) { c.id = b64uToBuf(c.id); });
    return navigator.credentials.create({ publicKey: o }).then(function (cred) {
      var res = cred.response;
      return post("/passkey/register/verify", {
        token: r.token,
        label: devLabel,
        credential: {
          id: cred.id,
          rawId: bufToB64u(cred.rawId),
          type: cred.type,
          response: {
            clientDataJSON: bufToB64u(res.clientDataJSON),
            attestationObject: bufToB64u(res.attestationObject),
            transports: res.getTransports ? res.getTransports() : []
          },
          clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {}
        }
      });
    }).then(function (r2) { if (!r2.ok) throw new Error(r2.error); return true; });
  }

  function login() {
    var r = logPre.take();
    if (!r) return Promise.reject(new Error(logPre.error() || "Getting ready — please tap once more."));
    var o = r.options;
    o.challenge = b64uToBuf(o.challenge);
    (o.allowCredentials || []).forEach(function (c) { c.id = b64uToBuf(c.id); });
    var cred_id = null;
    return navigator.credentials.get({ publicKey: o }).then(function (cred) {
      var res = cred.response;
      cred_id = cred.id;
      return post("/passkey/login/verify", {
        token: r.token,
        credential: {
          id: cred.id,
          rawId: bufToB64u(cred.rawId),
          type: cred.type,
          response: {
            clientDataJSON: bufToB64u(res.clientDataJSON),
            authenticatorData: bufToB64u(res.authenticatorData),
            signature: bufToB64u(res.signature),
            userHandle: res.userHandle ? bufToB64u(res.userHandle) : null
          },
          clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {}
        }
      });
    }).then(
      function (r2) {
        if (!r2.ok) {
          // Passkey on this phone the server never saved: ask the phone to delete it (Safari 26+ / Chrome 132+).
          if (r2.unknown && PublicKeyCredential.signalUnknownCredential) {
            PublicKeyCredential.signalUnknownCredential({ rpId: r2.rp_id, credentialId: cred_id }).catch(function () {});
          }
          logPre.load();
          throw new Error(r2.error);
        }
        return r2.next || "/projects";
      },
      function (e) { logPre.load(); throw e; }
    );
  }

  function initManage() {
    var btn = document.getElementById("pk-btn");
    var msg = document.getElementById("pk-msg");
    function say(t, ok) { if (!msg) return; msg.textContent = t; msg.style.color = ok ? "var(--ok)" : "var(--bad)"; }
    if (btn) {
      btn.textContent = label() === "Face ID" ? "Add Face ID for this iPhone" : "Add " + label() + " for this device";
      var startText = btn.textContent, ready = null;
      platformReady().then(function (ok) {
        if (ok) return;
        var u = document.getElementById("pk-unsupported");
        var add = document.getElementById("pk-add");
        if (u) { explain().then(function (m) { if (m) u.textContent = m; }); u.hidden = false; }
        if (add) add.hidden = true;
      });
      var pwBox = document.getElementById("pk-pw");
      var otpBox = document.getElementById("pk-otp");
      if (pwBox) { pwBox.value = ""; setTimeout(function () { pwBox.value = ""; }, 400); }
      if (otpBox) {
        otpBox.value = "";
        otpBox.addEventListener("input", function () { otpBox.value = otpBox.value.replace(/\D/g, "").slice(0, 6); });
      }
      function reset(errText) {
        ready = null;
        btn.textContent = startText;
        btn.disabled = false;
        if (pwBox) pwBox.value = "";
        if (otpBox) otpBox.value = "";
        if (errText) say(errText);
      }
      btn.addEventListener("click", function () {
        // Tap 2: options are ready (server took the password) -> Face ID right inside this tap.
        if (ready && Date.now() - ready.at < 100000) {
          var lbl = (document.getElementById("pk-label") || {}).value || "";
          var r = ready;
          ready = null;
          btn.disabled = true;
          say("Waiting for " + label() + "…", true);
          register(r, lbl).then(function () {
            try { localStorage.setItem("apd.fp", "1"); } catch (e) {}
            say("Device added! Reloading…", true);
            setTimeout(function () { location.reload(); }, 600);
          }).catch(function (e) { reset(niceError(e)); });
          return;
        }
        // Tap 1: check password + PIN on the server first.
        var pw = pwBox ? pwBox.value : "";
        var otp = otpBox ? otpBox.value.trim() : "";
        if (!pw) { say("Enter your current password first."); return; }
        if (otpBox && !/^\d{6}$/.test(otp)) { say("Enter your current 6-digit Google Authenticator PIN."); return; }
        btn.disabled = true;
        say("Checking…", true);
        prepareRegister(pw, otp).then(function (r) {
          ready = r;
          btn.disabled = false;
          btn.textContent = "Tap here to use " + label();
          say("Password OK. Now tap the button again.", true);
        }).catch(function (e) { reset(niceError(e)); });
      });
    }
    document.addEventListener("click", function (e) {
      var t = e.target.closest(".pk-toggle");
      if (t) {
        t.disabled = true;
        post("/passkey/toggle/" + t.getAttribute("data-id"), { on: t.getAttribute("data-on") === "1" }).then(function (r) {
          if (r.ok) location.reload();
          else { say(r.error || "Could not update."); t.disabled = false; }
        });
        return;
      }
      var rm = e.target.closest(".pk-remove");
      if (rm) {
        if (!confirm("Remove this biometric device? It will no longer unlock with Face ID / fingerprint.")) return;
        rm.disabled = true;
        post("/passkey/remove/" + rm.getAttribute("data-id"), {}).then(function (r) {
          if (r.ok) { try { localStorage.removeItem("apd.fp"); } catch (err) {} location.reload(); }
          else { say(r.error || "Could not remove."); rm.disabled = false; }
        });
      }
    });
  }

  window.Passkey = {
    supported: supported,
    platformReady: platformReady,
    login: login,
    register: register,
    prepareLogin: function () { return logPre.load(); },
    loginDisabled: function () { return logPre.disabled(); },
    niceError: niceError,
    initManage: initManage,
    label: label,
    explain: explain
  };
})();
