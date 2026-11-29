/* App shell: navigation, settings application, light-weight live polling. */
(function () {
  const { el, icon } = UI;
  const NAV = [["home", "Home"], ["optimizer", "Optimizer"], ["logs", "Logs"], ["plans", "Plans"], ["wifi", "Wi-Fi Optimizer"],
    ["storage", "Storage Optimizer"], ["games", "Games"], ["settings", "Settings"], ["profile", "Profile"], ["login", "Login"]];
  const App = (window.App = { settings: null, info: null, static: null, history: [], MAX_HIST: 150 });

  /* ---- live data: one poller, paused while the window is hidden ---- */
  const subs = new Set(); let timer = null;
  App.live = { subscribe(fn) { subs.add(fn); return () => subs.delete(fn); } };
  async function tick() {
    if (document.hidden) return;
    const r = await Api.get_live_sample();
    if (r.status === "success") {
      App.history.push(r.sample); if (App.history.length > App.MAX_HIST) App.history.shift();
      subs.forEach((f) => f(r.sample));
    }
  }
  function startPolling() { clearInterval(timer); timer = setInterval(tick, (App.settings && App.settings.poll_interval_ms) || 2000); tick(); }
  document.addEventListener("visibilitychange", () => document.documentElement.classList.toggle("is-hidden", document.hidden));

  App.applySettings = function (s) {
    App.settings = s; const r = document.documentElement;
    r.dataset.theme = s.theme; r.dataset.accent = s.accent; r.dataset.motion = s.animation;
    startPolling(); renderFoot();
  };

  /* ---- nav & routing ---- */
  const nav = document.getElementById("nav"), page = document.getElementById("page");
  nav.append(el("div", { class: "brand" }, el("img", { src: "assets/logo.png", alt: "Glomic logo" }), el("div", {}, el("b", {}, "Glomic"), el("small", {}, "Game Optimizer V2.0"))));
  NAV.forEach(([k, label], i) => {
    if (i === 8) nav.append(el("div", { class: "nav-sep" }));
    nav.append(el("a", { class: "nav-item", href: "#/" + k, "data-k": k }, icon(k), el("span", {}, label)));
  });
  const foot = el("div", { class: "nav-foot" }); nav.append(foot);
  function renderFoot() {
    const p = App.settings && App.settings.profile;
    const acc = App.account && App.account.logged_in && App.account.user;
    foot.replaceChildren(el("div", {}, acc ? acc.username : (p && p.mode === "local" && p.display_name ? p.display_name : "Guest mode")),
      el("div", {}, acc ? "Signed in · no telemetry" : "Works offline · no telemetry"), el("div", {}, App.info ? (App.info.is_admin ? "Running as administrator" : "Standard user") : "Backend not connected"));
  }

  let cleanup = null, token = 0;
  async function route() {
    const key = (location.hash.replace(/^#\//, "") || "home").split("?")[0];
    const def = window.Pages[key] || window.Pages.home, k = window.Pages[key] ? key : "home";
    nav.querySelectorAll(".nav-item").forEach((a) => (a.dataset.k === k ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
    if (cleanup) { try { cleanup(); } catch (e) {} cleanup = null; }
    const my = ++token, root = el("section", { class: "page" }, UI.skeleton(4));
    page.replaceChildren(root);
    try { const c = await def.render(root); if (my === token) cleanup = c || null; else if (c) c(); }
    catch (e) { root.replaceChildren(UI.errorState(String((e && e.message) || e), route)); }
    document.getElementById("main").scrollTop = 0;
  }
  window.addEventListener("hashchange", route);

  async function boot() {
    const info = await Api.get_app_info();
    const banner = document.getElementById("banner");
    if (info.status !== "success") {
      banner.hidden = false; banner.textContent = info.message || "Backend not connected.";
      App.applySettings({ theme: "dark", accent: "violet", animation: "full", poll_interval_ms: 2000, notifications: true, profile: { mode: "guest", display_name: "", color: "#8b5cf6" } });
    } else {
      App.info = info; App.account = info.account || null;
      if (!info.os.supported) { banner.hidden = false; banner.textContent = "Limited mode: " + info.os.reason; }
      App.applySettings(info.settings);
      window.__glomicBooted = true;  // read by the built-app self-test (GLOMIC_SELFTEST)
    }
    route();
  }
  App.refreshInfo = async () => { const i = await Api.get_app_info(); if (i.status === "success") { App.info = i; App.account = i.account || null; App.applySettings(i.settings); } };
  window.Pages = window.Pages || {};
  window.addEventListener("DOMContentLoaded", boot);
  /* Platform-specific words, so Mac users never read "Windows" and vice versa. */
  window.App.platform = () => (App.info && App.info.os && App.info.os.platform) || "windows";
  window.App.words = () => (App.platform() === "mac"
    ? { os: "macOS", prompt: "macOS password prompt", settings: "System Settings", startup: "Start at login", startupNote: "Off by default. Installed app only; writes one LaunchAgent file in your user folder.", registry: "a few per-user macOS preference values", addGame: "Add game (.app)…", elevateWhat: "administrator rights (your password)" }
    : { os: "Windows", prompt: "Windows permission prompt", settings: "Windows Settings", startup: "Start with Windows", startupNote: "Off by default. Installed build only; writes one HKCU Run value.", registry: "a few Windows registry values for your user account only", addGame: "Add game (.exe)…", elevateWhat: "administrator rights" });
  window.App.pageHeader = (title, sub, ...actions) => el("div", { class: "page-head" }, el("div", {}, el("h1", {}, title), sub ? el("p", { class: "sub" }, sub) : null), el("div", { class: "row" }, actions));
})();