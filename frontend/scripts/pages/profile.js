(function () {
  const { el, fmtBytes, fmtTs, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.profile = {
    async render(root) {
      const r = await Api.get_profile_stats(); if (r.status !== "success") return root.replaceChildren(UI.errorState(r.message));
      const p = r.profile, name = el("input", { type: "text", value: p.display_name, maxlength: 32, "aria-label": "Display name" }), color = el("input", { type: "color", value: p.color, "aria-label": "Avatar color" });
      const av = el("div", { class: "avatar", style: `background:${p.color}`, "aria-hidden": "true" }, (p.display_name || "G")[0].toUpperCase());
      color.oninput = () => (av.style.background = color.value);
      const stat = (l, v) => el("div", { class: "card stat" }, el("div", { class: "label" }, l), el("div", { class: "value" }, v));
      root.replaceChildren(App.pageHeader("Profile", "A local profile. No account is created and nothing is uploaded."),
        el("div", { class: "card" }, el("div", { class: "row" }, av, el("label", { class: "f" }, "Display name (optional)", name), el("label", { class: "f" }, "Color", color),
          el("button", { class: "btn primary", onclick: async () => { const x = await Api.set_profile({ mode: p.mode === "guest" && name.value ? "local" : p.mode, display_name: name.value, color: color.value }); toastResult(x); App.refreshInfo(); } }, "Save"))),
        el("div", { style: "height:16px" }), el("div", { class: "grid g3" }, stat("Log entries", r.total_entries), stat("Changes applied", r.changes_applied), stat("Changes rolled back", r.changes_rolled_back), stat("Storage freed (measured)", fmtBytes(r.bytes_freed_total)),
          stat("Network tests", r.by_category.network || 0), stat("Failed operations", r.by_status.failed || 0)),
        el("p", { class: "xs" }, r.note + (r.first ? ` Activity from ${fmtTs(r.last)} to ${fmtTs(r.first)}.` : " No activity recorded yet.")),
        el("div", { class: "card" }, el("h2", {}, "Your data"), el("p", { class: "small muted" }, "Export saves settings, plans and game profiles (no logs, no file paths). Deleting all local data is on the Settings page."), el("button", { class: "btn", onclick: async () => { const x = await Api.export_profile(); if (x.status !== "cancelled") toastResult(x); } }, "Export profile…")));
    },
  };
})();
