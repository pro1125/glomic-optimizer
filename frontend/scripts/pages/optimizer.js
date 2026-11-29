(function () {
  const { el, fmtBytes, badge, toast } = UI; window.Pages = window.Pages || {};
  Pages.optimizer = {
    async render(root) {
      const selected = new Map();
      const reviewBtn = el("button", { class: "btn primary", disabled: true }, "Review selected changes");
      const scanBtn = el("button", { class: "btn" }, "Scan");
      const optBtn = el("button", { class: "btn primary", title: "Checks your PC, shows exactly what it will change, and asks your permission first." }, "Optimize");
      const findings = el("div", { class: "stack" }, UI.empty("No scan yet", "Press Scan to run a read-only check. Nothing changes until you review and approve it."));
      const procBox = el("div", {}, UI.skeleton(3)), gpuBox = el("div", {}, UI.skeleton(2));
      const upd = () => { reviewBtn.disabled = selected.size === 0; reviewBtn.textContent = selected.size ? `Review selected changes (${selected.size})` : "Review selected changes"; };
      const toggle = (id, req, label) => {
        const cb = el("input", { type: "checkbox", "aria-label": label, onchange: () => { cb.checked ? selected.set(id, req) : selected.delete(id); upd(); } });
        cb.checked = selected.has(id); return el("label", { class: "switch" }, cb, el("i"));
      };
      const infoKv = (i) => i ? el("dl", { class: "kv", style: "margin-top:8px" }, el("dt", {}, "What changes"), el("dd", {}, i.what), el("dt", {}, "Why it might help"), el("dd", {}, i.why),
        el("dt", {}, "Risks / tradeoffs"), el("dd", {}, i.risks), el("dt", {}, "Effect category"), el("dd", {}, i.effect), el("dt", {}, "Restart"), el("dd", {}, i.restart ? "Yes" : "No"),
        el("dt", {}, "Undo"), el("dd", {}, i.undo ? "Available" : "Not available")) : null;

      scanBtn.onclick = async () => {
        scanBtn.disabled = true; findings.replaceChildren(UI.skeleton(4));
        const r = await Api.analyze_pc(); scanBtn.disabled = false;
        if (r.status !== "success") return findings.replaceChildren(UI.errorState(r.message, scanBtn.onclick));
        findings.replaceChildren(...r.findings.map((f) => el("div", { class: "card" },
          el("div", { class: "row" }, el("b", {}, f.title), badge(f.severity), f.recommended ? el("span", { class: "badge b-suggest" }, "Recommended") : null, el("span", { class: "spacer" }),
            f.action ? el("span", { class: "row" }, el("span", { class: "small muted" }, "Include"), toggle(f.id, f.action, "Include " + f.title)) : null),
          el("div", { class: "small muted", style: "margin-top:4px" }, f.detail), infoKv(f.info && f.action ? f.info : null),
          f.startup && f.startup.length ? el("div", { class: "scroll", style: "margin-top:8px;max-height:180px" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Scope"), el("th", {}, "Entry"), el("th", {}, "Command"))),
            el("tbody", {}, f.startup.map((s) => el("tr", {}, el("td", {}, s.scope), el("td", {}, s.name), el("td", { class: "mono" }, s.command)))))) : null,
          f.settings_page ? el("button", { class: "btn sm", style: "margin-top:8px", onclick: async () => UI.toastResult(await Api.open_settings_page(f.settings_page)) }, "Open in " + App.words().settings) : null,
          f.link ? el("a", { class: "btn sm", style: "margin-top:8px;display:inline-block;text-decoration:none", href: "#/" + f.link }, "Go to " + f.link) : null)));
      };
      optBtn.onclick = async () => {
        optBtn.disabled = true; const r = await Api.analyze_pc(); optBtn.disabled = false;
        if (r.status !== "success") return UI.toastResult(r);
        const reqs = r.findings.filter((f) => f.action && f.recommended).map((f) => f.action);
        if (!reqs.length) return toast("Nothing recommended right now: this PC already matches Glomic's recommended settings.", "success");
        UI.Review.open(reqs, { title: `Allow Glomic to optimize this ${App.platform() === "mac" ? "Mac" : "PC"}?`, confirmText: "Allow & Optimize", resultTitle: "What Glomic changed",
          intro: `Glomic will change only the settings listed below, including ${App.words().registry}. Each change is verified by reading it back, logged, and can be undone from Settings > Tracked changes. Nothing is changed until you click Allow & Optimize.`,
          onDone: () => { selected.clear(); upd(); scanBtn.onclick(); } });
      };
      reviewBtn.onclick = () => UI.Review.open([...selected.values()], { onDone: () => { selected.clear(); upd(); loadProcs(); } });

      const sortSel = el("select", { "aria-label": "Sort processes by" }, el("option", { value: "cpu" }, "Sort: CPU"), el("option", { value: "memory" }, "Sort: memory"));
      async function loadProcs() {
        const r = await Api.list_processes(sortSel.value);
        if (r.status !== "success") return procBox.replaceChildren(UI.errorState(r.message, loadProcs));
        procBox.replaceChildren(el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "App"), el("th", {}, "CPU"), el("th", {}, "Memory"), el("th", {}, "Close?"))),
          el("tbody", {}, r.processes.map((p) => el("tr", {}, el("td", {}, p.name, el("div", { class: "xs" }, "PID " + p.pid)), el("td", {}, p.cpu_percent == null ? "—" : p.cpu_percent.toFixed(1) + "%"), el("td", {}, fmtBytes(p.memory_bytes)),
            el("td", {}, p.protected ? el("span", { class: "small muted", title: p.protected_reason }, "Protected: " + p.protected_reason)
              : toggle("close:" + p.pid, { key: "close_process", params: { pid: p.pid, create_time: p.create_time } }, "Select " + p.name + " to close"))))))), el("div", { class: "xs" }, r.note));
      }
      sortSel.onchange = loadProcs;

      async function loadGpu() {
        const r = await Api.get_graphics_info(); if (r.status !== "success") return gpuBox.replaceChildren(UI.errorState(r.message, loadGpu));
        const g = r.gpus, dx = el("div", {}), dxBtn = el("button", { class: "btn sm" }, "Run DirectX diagnostics (read-only)");
        dxBtn.onclick = async () => {
          dxBtn.disabled = true; dx.replaceChildren(UI.skeleton(2)); const d = await Api.run_dxdiag(); dxBtn.disabled = false;
          if (d.status !== "success") return dx.replaceChildren(UI.note(d.message || "dxdiag unavailable.", true));
          const rep = d.report;
          dx.replaceChildren(el("div", { class: "small" }, "DirectX: " + (rep.directx_version || "unknown")), el("div", { class: "xs" }, `${rep.source} · ${UI.fmtTs(rep.read_at)}`),
            ...(rep.devices.length ? rep.devices.map((x) => el("dl", { class: "kv", style: "margin-top:6px" }, ...Object.entries(x).flatMap(([k, v]) => [el("dt", {}, k.replace(/_/g, " ")), el("dd", {}, v)]))) : [UI.note(rep.note || "No devices parsed.")]));
        };
        gpuBox.replaceChildren(
          g.available ? el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "GPU"), el("th", {}, "Vendor"), el("th", {}, "Driver"), el("th", {}, "Date"))),
            el("tbody", {}, g.gpus.map((x) => el("tr", {}, el("td", {}, x.name), el("td", {}, x.vendor), el("td", {}, x.driver_version || "?"), el("td", {}, x.driver_date || "?"))))) : UI.note("GPU details unavailable: " + g.reason, true),
          el("div", { class: "xs" }, g.available ? `Source: ${g.source} · read ${UI.fmtTs(g.read_at)}. ${g.note}` : ""),
          ...(App.platform() === "mac" ? [UI.note("Graphics drivers on a Mac are part of macOS and update with macOS. Glomic does not download or change drivers.")] : [
          el("h3", { style: "margin-top:12px" }, "Vendor tools"), el("div", { class: "small" }, Object.entries(r.vendor_tools).map(([k, v]) => el("div", {}, el("b", {}, k + ": "), v.available ? "available — " + v.tool : v.note))),
          el("div", { class: "row", style: "margin-top:10px" }, dxBtn, ...[["nvidia_drivers", "NVIDIA drivers"], ["amd_drivers", "AMD support"], ["intel_drivers", "Intel drivers"], ["directx_runtime", "DirectX runtime"]].map(([k, l]) => el("button", { class: "btn sm", onclick: () => Api.open_external(k) }, l))),
          dx, UI.note("DirectX is a graphics API/runtime, not an FPS switch. Glomic never downloads drivers; links open the official vendor pages.")
          ]));
      }
      root.replaceChildren(App.pageHeader("Optimizer", "Press Optimize for Glomic's recommended settings, or scan and pick changes yourself. Every change is verified and can be rolled back.", optBtn, scanBtn, reviewBtn), findings,
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("div", { class: "row" }, el("h2", { style: "margin:0" }, "Background apps"), el("span", { class: "spacer" }), sortSel, el("button", { class: "btn sm", onclick: loadProcs }, "Refresh")),
          UI.note("Closing asks one app to quit politely; unsaved work can be lost and it is never force-killed. Security, system, anti-cheat and driver processes are protected.", true), procBox),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "GPU & Drivers"), gpuBox));
      loadProcs(); loadGpu();
      if (!App.autoScanned) { App.autoScanned = true; scanBtn.onclick(); }  // read-only; once per session so recommendations are visible immediately
    },
  };
})();
