(function () {
  const { el, badge, fmtTs, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.logs = {
    async render(root) {
      const f = { search: el("input", { type: "text", placeholder: "Search…", "aria-label": "Search logs" }),
        category: el("select", { "aria-label": "Category" }, el("option", { value: "" }, "All categories"), ...["optimizer", "scan", "storage", "storage_cleanup", "network", "games", "graphics", "plans", "settings", "benchmark", "logs", "profile", "app"].map((c) => el("option", { value: c }, c))),
        status: el("select", { "aria-label": "Status" }, el("option", { value: "" }, "All statuses"), ...["success", "partial", "failed", "cancelled", "unsupported", "needs_admin"].map((c) => el("option", { value: c }, c))),
        from: el("input", { type: "date", "aria-label": "From date" }), to: el("input", { type: "date", "aria-label": "To date" }) };
      const body = el("div", {}, UI.skeleton(4)), count = el("span", { class: "small muted" });
      async function load() {
        const r = await Api.get_logs({ search: f.search.value, category: f.category.value, status: f.status.value, date_from: f.from.value, date_to: f.to.value, limit: 300 });
        if (r.status !== "success") return body.replaceChildren(UI.errorState(r.message, load));
        count.textContent = `${r.rows.length} shown · ${r.total} stored`;
        body.replaceChildren(r.rows.length ? el("div", { class: "scroll", style: "max-height:62vh" }, el("table", {}, el("thead", {}, el("tr", {}, ["Time", "ID", "Category", "Operation / target", "Before → after", "Status", "Rollback"].map((h) => el("th", {}, h)))),
          el("tbody", {}, r.rows.map((x) => el("tr", {}, el("td", {}, fmtTs(x.ts)), el("td", { class: "mono" }, x.action_id), el("td", {}, x.category),
            el("td", {}, x.operation, x.target ? el("div", { class: "xs" }, x.target) : null, x.error ? el("div", { class: "small", style: "color:var(--bad)" }, x.error) : null),
            el("td", { class: "mono xs" }, x.before || x.after ? `${x.before || "—"} → ${x.after || "—"}` : x.details || ""), el("td", {}, badge(x.status)), el("td", {}, x.rollback_status || "—")))))) : UI.empty("No log entries", "Entries appear when the backend completes real operations."));
      }
      [f.search, f.category, f.status, f.from, f.to].forEach((n) => n.addEventListener(n === f.search ? "input" : "change", () => { clearTimeout(load.t); load.t = setTimeout(load, 200); }));
      const exp = el("button", { class: "btn", onclick: async () => { const r = await Api.export_logs(); if (r.status !== "cancelled") toastResult(r); } }, "Export…");
      const clr = el("button", { class: "btn danger", onclick: async () => {
        if (await UI.confirmDialog({ title: "Clear all logs?", body: el("p", {}, "This permanently deletes the local log. Applied changes stay in effect, and the change history used for rollback is kept."), confirmText: "Clear logs", danger: true })) { toastResult(await Api.clear_logs(true)); load(); } } }, "Clear…");
      root.replaceChildren(App.pageHeader("Logs", "Every entry comes from a real backend result. Secrets and user names in paths are redacted.", exp, clr),
        el("div", { class: "row", style: "margin-bottom:12px" }, f.search, f.category, f.status, f.from, f.to, el("span", { class: "spacer" }), count), el("div", { class: "card" }, body));
      load();
    },
  };
})();
