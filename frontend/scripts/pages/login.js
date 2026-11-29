(function () {
  const { el, toast, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.login = {
    async render(root) {
      let timer = null, view = "signin", pending = "", wait = 0, busy = false;
      const stop = () => { clearInterval(timer); timer = null; };
      const refreshAccount = async (check) => { const r = await Api.account_status(check); App.account = r.account || null; return App.account; };
      let acc = await refreshAccount(false);
      const mode = () => (App.settings.profile || {}).mode || "guest";
      const setMode = async (m) => { const r = await Api.set_profile({ ...App.settings.profile, mode: m }); toastResult(r); await App.refreshInfo(); draw(); };
      const logo = (title, sub) => el("div", { class: "auth-head" }, el("img", { src: "assets/logo.png", alt: "Glomic Optimizer logo" }), el("h2", {}, title), sub ? el("div", { class: "small muted" }, sub) : null);
      const field = (label, attrs) => { const i = el("input", attrs); return [el("label", { class: "f" }, label, i), i]; };
      const err = el("div", { role: "alert" });
      const showErr = (m) => err.replaceChildren(m ? UI.note(m, true) : "");
      const run = async (btn, fn) => { if (busy) return; busy = true; btn.disabled = true; showErr(""); try { await fn(); } finally { busy = false; btn.disabled = false; } };

      function signedIn() {
        const u = acc.user;
        return el("div", { class: "auth" }, el("div", { class: "card" }, logo(u.username, u.email),
          UI.note("You're signed in. Your optimizations, logs, plans and settings still live only on this PC; the account is used to sign in to the Glomic website."),
          el("div", { class: "row", style: "margin-top:12px" },
            el("button", { class: "btn primary", onclick: () => Api.open_external("glomic_account") }, "Open my account on the website"),
            el("button", { class: "btn", onclick: async (e) => { e.target.disabled = true; const r = await Api.account_logout(); toastResult(r); await refreshAccount(false); await App.refreshInfo(); draw(); } }, "Sign out"))));
      }

      function signIn() {
        const [e1, email] = field("Email", { type: "email", autocomplete: "email", required: true, maxlength: 254 });
        const [p1, pass] = field("Password", { type: "password", autocomplete: "current-password", required: true, maxlength: 128 });
        const go = el("button", { class: "btn primary", type: "submit" }, "Sign in");
        const form = el("form", { onsubmit: (ev) => { ev.preventDefault(); run(go, async () => {
          const r = await Api.account_login(email.value, pass.value); pass.value = "";
          if (r.status !== "success") return showErr(r.message);
          toast(r.message, "success"); await refreshAccount(false); await App.refreshInfo(); draw(); }); } }, e1, p1, err, go);
        return el("div", { class: "card" }, logo("Sign in to Glomic", "Use the account you created in the app or on the website."), tabs(), form);
      }

      function signUp() {
        const [e1, email] = field("Email (we'll send a verification code here)", { type: "email", autocomplete: "email", required: true, maxlength: 254 });
        const [u1, user] = field("Username (3\u201320 letters, numbers or _)", { type: "text", autocomplete: "username", required: true, minlength: 3, maxlength: 20, pattern: "[A-Za-z0-9_]{3,20}" });
        const [p1, pass] = field("Password (8 or more characters)", { type: "password", autocomplete: "new-password", required: true, minlength: 8, maxlength: 128 });
        const [c1, conf] = field("Confirm password", { type: "password", autocomplete: "new-password", required: true, minlength: 8, maxlength: 128 });
        const go = el("button", { class: "btn primary", type: "submit" }, "Send verification code");
        const form = el("form", { onsubmit: (ev) => { ev.preventDefault(); run(go, async () => {
          if (pass.value !== conf.value) return showErr("The two passwords do not match.");
          const r = await Api.account_register(email.value, user.value, pass.value); pass.value = conf.value = "";
          if (r.status !== "success") return showErr(r.message);
          pending = email.value.trim().toLowerCase(); view = "verify"; startWait(r.resend_after || 60); toast(r.message, "success"); draw(); }); } }, e1, u1, p1, c1, err, go);
        return el("div", { class: "card" }, logo("Create your Glomic account", "A 6-digit code is emailed to you to confirm the address."), tabs(), form);
      }

      function verify() {
        const [c1, code] = field("6-digit verification code", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6, pattern: "\\d{6}", required: true, class: "code-input" });
        const go = el("button", { class: "btn primary", type: "submit" }, "Verify & create account");
        const resend = el("button", { class: "btn", type: "button", disabled: wait > 0 }, wait > 0 ? `Resend code (${wait}s)` : "Resend code");
        resend.id = "resend-btn";
        resend.onclick = () => run(resend, async () => { const r = await Api.account_resend(pending); if (r.status !== "success") return showErr(r.message); startWait(r.resend_after || 60); toast(r.message, "success"); draw(); });
        const form = el("form", { onsubmit: (ev) => { ev.preventDefault(); run(go, async () => {
          const r = await Api.account_verify(pending, code.value);
          if (r.status !== "success") return showErr(r.message);
          stop(); toast(r.message, "success"); await refreshAccount(false); await App.refreshInfo(); view = "signin"; draw(); }); } }, c1, err, go);
        return el("div", { class: "card" }, logo("Check your email", `We sent a 6-digit code to ${pending}. It expires in 10 minutes. Check spam if you don't see it.`), form,
          el("div", { class: "row between", style: "margin-top:12px" }, resend, el("button", { class: "btn", type: "button", onclick: () => { stop(); view = "signup"; draw(); } }, "Use a different email")));
      }

      function startWait(s) { wait = s; stop(); timer = setInterval(() => { wait = Math.max(0, wait - 1); const b = document.getElementById("resend-btn"); if (b) { b.disabled = wait > 0; b.textContent = wait > 0 ? `Resend code (${wait}s)` : "Resend code"; } if (!wait) stop(); }, 1000); }

      function tabs() {
        return el("div", { class: "tabs", role: "tablist" }, [["signin", "Sign in"], ["signup", "Create account"]].map(([k, l]) =>
          el("button", { class: "tab", role: "tab", type: "button", "aria-selected": String(view === k), onclick: () => { view = k; draw(); } }, l)));
      }

      function guestCard() {
        return el("div", { class: "card", style: "margin-top:16px" }, el("h3", { style: "margin-top:0" }, "Prefer no account?"),
          el("p", { class: "small muted" }, "Glomic works fully without one. Pick how it should show you on this PC:"),
          el("div", { class: "row" },
            el("button", { class: "btn" + (mode() === "guest" ? "" : " primary"), disabled: mode() === "guest", onclick: () => setMode("guest") }, mode() === "guest" ? "Guest mode (active)" : "Use guest mode"),
            el("button", { class: "btn" + (mode() === "local" ? "" : " primary"), disabled: mode() === "local", onclick: () => setMode("local") }, mode() === "local" ? "Local profile (active)" : "Use local profile"),
            el("a", { href: "#/profile", class: "small" }, "Edit profile")));
      }

      function draw() {
        showErr("");
        const body = acc && acc.logged_in ? signedIn() : view === "verify" ? verify() : view === "signup" ? signUp() : signIn();
        root.replaceChildren(App.pageHeader("Login", "Optional online account for glomicoptimizer.netlify.app. Everything in the app works without it."),
          el("div", { class: "auth" }, body, acc && acc.logged_in ? null : guestCard(),
            acc && acc.logged_in ? null : UI.note("Only your email, username and a password hash are stored by the Glomic website. Your game list, logs and settings never leave this PC. The password is sent over HTTPS once and is never saved by the app.")));
      }
      draw();
      if (acc && acc.logged_in) refreshAccount(true).then((a) => { if (a && !a.logged_in) { acc = a; draw(); toast("Your session expired. Please sign in again.", "info"); } });
      return stop;
    },
  };
})();
