(function () {
  const { el, badge, toast, toastResult } = UI; window.Pages = window.Pages || {};
  const PL = { balanced: "Balanced", gaming: "Gaming", custom: "Custom" };
  const POWER_WIN = { balanced: "Balanced", high_performance: "High performance", power_saver: "Power saver", ultimate: "Ultimate Performance" };
  const POWER_MAC = { balanced: "Balanced (Low Power Mode off)", high_performance: "High performance (Low Power Mode off)", power_saver: "Power saver (Low Power Mode on)" };
  const powerLabels = () => (App.platform() === "mac" ? POWER_MAC : POWER_WIN);
  Pages.plans = {
    async render(root) {
      const d0 = await Api.get_plans(); if (d0.status !== "success") return root.replaceChildren(UI.errorState(d0.message));
      const gl = await Api.list_games(); const games = gl.games || [];
      let data = d0, view = d0.active, draft = JSON.parse(JSON.stringify(d0.plans[view].actions));
      const holder = el("div"); let found = null;
      const label = (a) => a.key === "game_graphics" ? `Tune the graphics settings file for "${(games.find((g) => g.id === a.params.game_id) || { name: "removed game" }).name}" (auto-detected, backed up, game must be closed)` : a.key === "power_plan" ? `Switch power plan to ${powerLabels()[a.params.target]}` :
        a.key === "game_priority" ? `Set "${(games.find((g) => g.id === a.params.game_id) || { name: "removed game" }).name}" priority to ${a.params.level.replace("_", " ")} (only while it is running)` :
        `Set DNS preset ${a.params.preset} on adapter ${a.params.adapter_index}`;
      function draw() {
        const tabs = el("div", { class: "tabs", role: "tablist" }, Object.keys(PL).map((k) => el("button", { class: "tab", role: "tab", "aria-selected": String(k === view), onclick: () => { view = k; draft = JSON.parse(JSON.stringify(data.plans[k].actions)); draw(); } }, PL[k] + (data.active === k ? " (selected)" : ""))));
        const pSel = el("select", { "aria-label": "Power plan" }, Object.entries(powerLabels()).map(([k, v]) => el("option", { value: k }, v)));
        const gSel = el("select", { "aria-label": "Game" }, games.length ? games.map((g) => el("option", { value: g.id }, g.name)) : [el("option", { value: "" }, "No games in library")]);
        const lSel = el("select", { "aria-label": "Priority level" }, el("option", { value: "above_normal" }, "Above Normal"), el("option", { value: "normal" }, "Normal"));
        const dirty = JSON.stringify(draft) !== JSON.stringify(data.plans[view].actions);
        holder.replaceChildren(tabs, el("div", { class: "card" }, el("p", { class: "muted" }, data.descriptions[view]),
          el("h3", {}, "Exact actions in this plan"),
          draft.length ? draft.map((a, i) => el("div", { class: "item" }, el("div", {}, label(a)), el("span", { class: "spacer" }), el("button", { class: "btn sm", onclick: () => { draft.splice(i, 1); draw(); } }, "Remove"))) : UI.empty("No actions", "This plan only inspects. Add actions below if you want it to change something."),
          el("div", { class: "row", style: "margin-top:12px" }, pSel, el("button", { class: "btn sm", onclick: () => { draft.push({ key: "power_plan", params: { target: pSel.value } }); draw(); } }, "Add power plan")),
          el("div", { class: "row", style: "margin-top:8px" }, gSel, lSel, el("button", { class: "btn sm", disabled: !games.length, onclick: () => { if (gSel.value) { draft.push({ key: "game_priority", params: { game_id: gSel.value, level: lSel.value } }); draw(); } } }, "Add game priority")),
          el("div", { class: "row", style: "margin-top:8px" }, el("button", { class: "btn sm", disabled: !games.length, onclick: async () => { found = await Api.find_graphics_configs(); draw(); } }, "Find game graphics settings"),
            el("span", { class: "small muted" }, "Looks in Unreal Engine and Unity games from your library. Save games are never touched.")),
          found ? el("div", { style: "margin-top:8px" }, found.status !== "success" ? UI.note(found.message, true) : found.configs.length ? found.configs.map((c) =>
            el("div", { class: "item" }, el("div", {}, el("b", {}, c.game_name), el("div", { class: "xs" }, `${c.kind === "unreal" ? "Unreal Engine settings" : "Unity quality level"} \u00b7 ${c.label}`)), el("span", { class: "spacer" }),
              el("button", { class: "btn sm", disabled: draft.some((a) => a.key === "game_graphics" && a.params.game_id === c.game_id), onclick: () => { draft.push({ key: "game_graphics", params: { game_id: c.game_id } }); draw(); } }, "Add to plan"))) : UI.note(found.message)) : null,
          el("div", { class: "row", style: "margin-top:16px" },
            el("button", { class: "btn", disabled: !dirty, onclick: async () => { const r = await Api.save_plan(view, draft); toastResult(r); if (r.status === "success") { data = r; draft = JSON.parse(JSON.stringify(r.plans[view].actions)); draw(); } } }, "Save plan"),
            el("button", { class: "btn", disabled: data.active === view, onclick: select }, "Select this plan (applies nothing)"),
            el("button", { class: "btn primary", disabled: dirty, title: dirty ? "Save the plan first" : "", onclick: apply }, "Review & apply…"))),
          UI.note("Plans never promise FPS gains. Selecting a plan changes nothing; applying always goes through a preview and your confirmation."));
      }
      async function select() {
        const old = data.active, ch = ((await Api.list_changes()).changes || []).filter((c) => c.owner_plan === old && c.status === "applied" && c.reversible);
        if (ch.length && await UI.confirmDialog({ title: `Restore changes from the ${PL[old]} plan?`, confirmText: "Restore them", cancelText: "Keep them",
          body: el("div", {}, el("p", {}, "These changes were applied by that plan. Glomic only restores one if it can verify nothing else has changed it since."), ch.map((c) => el("div", { class: "item" }, c.target))) })) {
          for (const c of ch) toastResult(await UI.rollbackWithPermission(c.id));
        }
        const r = await Api.set_active_plan(view); toastResult(r); if (r.status === "success") { data = r; draw(); }
      }
      async function apply() {
        const r = await Api.plan_requests(view); if (r.status !== "success") return toastResult(r);
        r.skipped.forEach((s) => toast(s.reason, "partial"));
        if (!r.requests.length) return UI.dialog({ title: "Nothing to apply", body: el("p", {}, r.skipped.length ? "Every action was skipped (see the notices)." : "This plan has no actions; it is inspection only."), hideConfirm: true, cancelText: "Close" });
        UI.Review.open(r.requests, { owner_plan: view });
      }
      root.replaceChildren(App.pageHeader("Plans", "Editable profiles, saved locally as versioned JSON."), holder); draw();
    },
  };
})();
