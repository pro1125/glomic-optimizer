/* Thin wrapper over the pywebview bridge. No demo data: if the backend is missing, calls fail visibly. */
(function () {
  const ready = new Promise((res) => {
    if (window.pywebview && window.pywebview.api) return res(true);
    window.addEventListener("pywebviewready", () => res(true));
    setTimeout(() => res(!!(window.pywebview && window.pywebview.api)), 2500);
  });
  async function call(name, ...args) {
    await ready;
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api[name] !== "function")
      return { status: "failed", disconnected: true, message: "Backend not connected. Run the desktop app (python app.py) instead of opening this file in a browser." };
    try {
      const r = await api[name](...args);
      return r || { status: "failed", message: "The backend returned nothing." };
    } catch (e) {
      return { status: "failed", message: "Bridge error: " + ((e && e.message) || e) };
    }
  }
  window.Api = new Proxy({}, { get: (_, name) => (...a) => call(name, ...a) });
})();
