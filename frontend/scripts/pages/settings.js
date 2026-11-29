(function () {
  const { el, badge, toastResult, fmtTs } = UI; window.Pages = window.Pages || {};
  const sw = (checked, onchange, label) => { const i = el("input", { type: "checkbox", "aria-label": label, onchange: () => onchange(i.checked) }); i.checked = checked; return el("label", { class: "switch" }, i, el("i")); };
  const row = (title, desc, ctl) => el("div", { class: "item" }, el("div", {}, el("b", {}, title), el("div", { class: "small muted" }, desc)), el("span", { class: "spacer" }), ctl);
  Pages.settings = {
    async render(root) {
      const info = await Api.get_app_info(); if (info.status !== "success") return root.replaceChildren(UI.errorState(info.message));
      let s = info.settings;
      const save = async (patch) => { const r = await Api.update_settings(patch); if (r.status === "success") { s = r.settings; App.applySettings(s); } else toastResult(r); return r; };
      const sel = (key, opts) => { const x = el("select", { "aria-label": key, onchange: () => save({ [key]: x.value }) }, opts.map(([v, l]) => el("option", { value: v }, l))); x.value = s[key]; return x; };
      const poll = el("input", { type: "range", min: 1000, max: 10000, step: 1000, value: s.poll_interval_ms, "aria-label": "Polling interval", onchange: () => save({ poll_interval_ms: Number(poll.value) }) }), pv = el("span", { class: "small" }, s.poll_interval_ms / 1000 + " s");
      poll.oninput = () => (pv.textContent = poll.value / 1000 + " s");
      const ret = el("input", { type: "number", min: 1, max: 3650, value: s.log_retention_days, style: "width:90px", "aria-label": "Log retention days", onchange: () => save({ log_retention_days: Number(ret.value) }) });
      const host = el("input", { type: "text", value: s.test_host, "aria-label": "Default test host", onchange: async () => { const r = await save({ test_host: host.value.trim() }); if (r.status !== "success") host.value = s.test_host; } });
      const auto = sw(s.autostart, async (v) => { const r = await Api.set_autostart(v); toastResult(r); if (r.status !== "success") { auto.querySelector("input").checked = !v; } }, App.words().startup);
      const perms = el("div", {}, UI.skeleton(2)), changes = el("div", {}, UI.skeleton(2));
      Api.get_permissions().then((p) => perms.replaceChildren(el("p", {}, "Current session: ", badge(p.is_admin ? "success" : "info"), " ", p.is_admin ? "Administrator" : "Standard user"), el("table", {}, el("thead", {}, el("tr", {}, ["Feature", "Admin needed?", "Notes"].map((h) => el("th", {}, h)))), el("tbody", {}, p.table.map((t) => el("tr", {}, el("td", {}, t.feature), el("td", {}, t.admin), el("td", { class: "small muted" }, t.note)))))));
      async function loadChanges() {
        const r = await Api.list_changes(); if (r.status !== "success") return changes.replaceChildren(UI.errorState(r.message, loadChanges));
        changes.replaceChildren(r.changes.length ? el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ["When", "Change", "Status", ""].map((h) => el("th", {}, h)))),
          el("tbody", {}, r.changes.map((c) => el("tr", {}, el("td", {}, fmtTs(c.ts)), el("td", {}, c.target, c.note ? el("div", { class: "xs" }, c.note) : null), el("td", {}, badge(c.status)),
            el("td", {}, c.status === "applied" && c.reversible ? el("button", { class: "btn sm", onclick: async () => { toastResult(await UI.rollbackWithPermission(c.id)); loadChanges(); } }, "Restore") : null)))))) : UI.empty("No tracked changes", "Changes applied by Glomic appear here with rollback status."));
      }
      loadChanges();
      const del = el("button", { class: "btn danger", onclick: async () => {
        let typed = false; const ok = await UI.confirmDialog({ title: "Delete all local Glomic data?", danger: true, confirmText: "Delete", requireText: "DELETE", body: el("div", {}, el("p", {}, "Removes settings, plans, game library, benchmarks, change history and logs from this PC."), el("p", { class: "small muted" }, "Changes already applied to Windows stay in effect, but Glomic will no longer be able to roll them back.")) });
        if (ok) { const r = await Api.delete_local_data("DELETE"); toastResult(r); App.refreshInfo(); } } }, "Delete local data…");
      root.replaceChildren(App.pageHeader("Settings", "Everything is stored per-user on this PC."),
        el("div", { class: "grid g2" },
          el("div", { class: "card" }, el("h2", {}, "Appearance"), row("Theme", "Dark by default", sel("theme", [["dark", "Dark"], ["light", "Light"]])), row("Accent color", "", sel("accent", [["violet", "Violet"], ["cyan", "Cyan"], ["green", "Green"], ["rose", "Rose"]])),
            row("Animations", "Reduced/off also stops decorative motion", sel("animation", [["full", "Full"], ["reduced", "Reduced"], ["off", "Off"]])), row("Notifications", "In-app toast messages (errors always show)", sw(s.notifications, (v) => save({ notifications: v }), "Notifications"))),
          el("div", { class: "card" }, el("h2", {}, "Monitoring & logs"), row("Polling interval", "Longer is lighter while gaming", el("div", { class: "row" }, poll, pv)), row("Log retention (days)", "Older entries are pruned at startup", ret),
            row("Default test host", "Used by Wi-Fi tests; tests contact only this host", host), row(App.words().startup, App.words().startupNote, auto))),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "Permissions & status"), perms),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "Restore changes"), changes),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "Data & privacy"), el("p", { class: "small muted" }, "No telemetry. No account. Data location: ", el("span", { class: "mono" }, info.data_dir)),
          el("div", { class: "row" }, el("button", { class: "btn", onclick: async () => toastResult(await Api.open_data_folder()) }, "Open data folder"), del)));
    },
  };
})();
