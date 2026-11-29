/* Thin wrapper over the pywebview bridge. No demo data: if the backend is missing, calls fail visibly.
   The bridge is injected AFTER the page loads (and on a Mac, while the app is still starting up), so every call
   waits until its function really exists instead of giving up after a couple of seconds. */
(function () {
  const WAIT_MS = 45000;
  const hasApi = () => !!(window.pywebview && window.pywebview.api);
  const hasFn = (n) => hasApi() && typeof window.pywebview.api[n] === "function";

  function waitFor(name) {
    return new Promise((resolve) => {
      if (hasFn(name)) return resolve(true);
      const t0 = Date.now();
      const done = (v) => { window.removeEventListener("pywebviewready", onReady); resolve(v); };
      const onReady = () => { if (hasFn(name)) done(true); };
      window.addEventListener("pywebviewready", onReady);
      (function tick() {
        if (hasFn(name)) return done(true);
        if (Date.now() - t0 > WAIT_MS) return done(false);
        setTimeout(tick, 100);
      })();
    });
  }

  function diagnose() {
    const n = hasApi() ? Object.keys(window.pywebview.api).filter((k) => typeof window.pywebview.api[k] === "function").length : 0;
    return "Backend not connected after " + WAIT_MS / 1000 + " seconds (bridge: " + (window.pywebview ? "present" : "missing") + ", functions: " + n + "). " +
      "If you opened this file in a browser, run the desktop app instead (python app.py). " +
      "If this is the installed app, quit and reopen it; if it keeps happening, open the file startup.log in the Glomic data folder " +
      "(Mac: ~/Library/Application Support/GlomicOptimizer, Windows: %APPDATA%\\GlomicOptimizer) and send it to support.";
  }

  async function call(name, ...args) {
    if (!(await waitFor(name))) return { status: "failed", disconnected: true, message: diagnose() };
    try {
      const r = await window.pywebview.api[name](...args);
      return r || { status: "failed", message: "The backend returned nothing." };
    } catch (e) {
      return { status: "failed", message: "Bridge error: " + ((e && e.message) || e) };
    }
  }
  window.Api = new Proxy({}, { get: (_, name) => (...a) => call(name, ...a) });
})();