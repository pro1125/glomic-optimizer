(function () {
  const { el, fmtBytes, badge, toast, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.games = {
    async render(root) {
      const list = el("div", { class: "grid g2" }, UI.skeleton(3)), bench = el("div", {});
      const disc = el("button", { class: "btn" }, "Discover Steam/Epic games"), add = el("button", { class: "btn primary" }, App.words().addGame);
      let games = [];
      async function load() {
        const r = await Api.list_games(); if (r.status !== "success") return list.replaceChildren(UI.errorState(r.message, load));
        games = r.games;
        list.replaceChildren(...(games.length ? games.map(card) : [UI.empty("No games yet", "Discover installed games or add an executable. Nothing is read from game files.")]));
        drawBench(r.fps);
      }
      function card(g) {
        const pr = el("select", { "aria-label": "Priority for " + g.name }, el("option", { value: "normal" }, "Normal"), el("option", { value: "above_normal" }, "Above Normal"));
        pr.value = g.profile.priority; const pp = el("input", { type: "checkbox", "aria-label": "Use High performance power plan" }); pp.checked = g.profile.power_plan;
        const save = async () => toastResult(await Api.set_game_profile(g.id, { priority: pr.value, power_plan: pp.checked }));
        return el("div", { class: "card hover" }, el("div", { class: "row" }, el("b", {}, g.name), el("span", { class: "badge b-info" }, g.source), el("span", { class: "spacer" }), badge(g.running ? "success" : "info"), el("span", { class: "small" }, g.running ? "Running" : "Not running")),
          el("div", { class: "xs mono", style: "margin:4px 0" }, g.exe || g.install_dir),
          g.running ? el("div", { class: "small" }, `PID ${g.pid} · ${fmtBytes(g.memory_bytes)} RAM · CPU ${g.cpu_percent == null ? "measuring…" : g.cpu_percent.toFixed(1) + "%"}`) : null,
          el("div", { class: "row", style: "margin:10px 0" }, el("label", { class: "f" }, "Priority profile", pr), el("label", { class: "row small" }, pp, "High performance power plan"), el("button", { class: "btn sm", onclick: save }, "Save profile")),
          el("div", { class: "row" },
            el("button", { class: "btn sm", onclick: async () => toastResult(await Api.launch_game(g.id)) }, "Launch"),
            el("button", { class: "btn sm primary", onclick: () => {
              const reqs = []; if (pp.checked) reqs.push({ key: "power_plan", params: { target: "high_performance" } });
              if (pr.value === "above_normal") { if (g.running) reqs.push({ key: "game_priority", params: { pid: g.pid, create_time: g.create_time, level: "above_normal" } }); else toast("Start the game to apply its priority.", "partial"); }
              if (!reqs.length) return toast("This profile has nothing to apply right now.", "info"); UI.Review.open(reqs, { onDone: load }); } }, "Review & apply profile…"),
            el("button", { class: "btn sm danger", onclick: async () => { if (await UI.confirmDialog({ title: "Remove from library?", body: el("p", {}, "Only the entry is removed. Game files are not touched."), confirmText: "Remove" })) { toastResult(await Api.remove_game(g.id)); load(); } } }, "Remove")));
      }
      async function drawBench(fps) {
        const r = await Api.list_benchmarks(), runs = r.runs || [];
        const gSel = el("select", { "aria-label": "Game" }, games.map((g) => el("option", { value: g.id }, g.name))), lab = el("select", { "aria-label": "Label" }, el("option", { value: "baseline" }, "baseline"), el("option", { value: "after" }, "after")),
          res = el("input", { type: "text", placeholder: "2560x1440", value: "1920x1080", style: "width:110px", "aria-label": "Resolution" }), note = el("input", { type: "text", placeholder: "Settings note (e.g. Ultra, DLSS off)", "aria-label": "Settings note", maxlength: 100 });
        const a = el("select", { "aria-label": "Baseline run" }, runs.map((x) => el("option", { value: x.id }, `${x.label} · ${x.avg_fps} FPS · ${x.file}`))), b = el("select", { "aria-label": "Compare run" }, runs.map((x) => el("option", { value: x.id }, `${x.label} · ${x.avg_fps} FPS · ${x.file}`)));
        const cmp = el("div", {});
        bench.replaceChildren(el("div", { class: "card" }, el("h2", {}, "Frame rate"), UI.note((fps && fps.message) || "FPS measurement unavailable.", true),
          el("h3", { style: "margin-top:14px" }, "Import a real capture (PresentMon / CapFrameX CSV)"),
          el("div", { class: "row" }, gSel, lab, res, note, el("button", { class: "btn", disabled: !games.length, onclick: async () => { const x = await Api.import_benchmark(gSel.value, lab.value, res.value.trim(), note.value); if (x.status !== "cancelled") toastResult(x); drawBench(fps); } }, "Choose CSV…")),
          runs.length ? el("div", { class: "scroll", style: "margin-top:12px;max-height:240px" }, el("table", {}, el("thead", {}, el("tr", {}, ["When", "Label", "Game", "Res.", "Avg FPS", "1% low", "Frames", "Seconds"].map((h) => el("th", {}, h)))),
            el("tbody", {}, runs.map((x) => el("tr", {}, el("td", {}, UI.fmtTs(x.ts)), el("td", {}, x.label), el("td", {}, (games.find((g) => g.id === x.game_id) || { name: "removed" }).name), el("td", {}, x.resolution), el("td", {}, x.avg_fps), el("td", {}, x.p1_low_fps), el("td", {}, x.frames), el("td", {}, x.duration_s)))))) : null,
          runs.length > 1 ? el("div", { class: "row", style: "margin-top:12px" }, a, el("span", {}, "vs"), b, el("button", { class: "btn", onclick: async () => {
            const c = await Api.compare_benchmarks(a.value, b.value);
            cmp.replaceChildren(c.comparable ? el("div", { class: "note" }, `Average FPS ${c.avg_fps_delta >= 0 ? "+" : ""}${c.avg_fps_delta}, 1% low ${c.p1_low_delta >= 0 ? "+" : ""}${c.p1_low_delta}. ${c.caveat}`) : UI.note((c.message || "Not comparable.") + " Reasons: " + (c.reasons || []).join("; "), true)); } }, "Compare")) : null, cmp,
          el("div", { class: "xs", style: "margin-top:8px" }, (r.method || ""))));
      }
      disc.onclick = async () => { disc.disabled = true; toastResult(await Api.discover_games()); disc.disabled = false; load(); };
      add.onclick = async () => { const r = await Api.add_game_dialog(); if (r.status !== "cancelled") toastResult(r); load(); };
      root.replaceChildren(App.pageHeader("Games", "Library, per-game profiles and real frame-time imports. No injection, no overlays, no anti-cheat interaction.", disc, add), list, el("div", { style: "height:16px" }), bench);
      await load();
    },
  };
})();
