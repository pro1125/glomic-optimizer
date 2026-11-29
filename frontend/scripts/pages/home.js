(function () {
  const { el, fmtBytes, fmtPct, fmtTs, badge } = UI; window.Pages = window.Pages || {};
  const stat = (label, value, src) => el("div", { class: "card stat" }, el("div", { class: "label" }, label), el("div", { class: "value" }, value), el("div", { class: "src" }, src || ""));

  Pages.home = {
    async render(root) {
      const analyze = el("button", { class: "btn" }, "Analyze PC"), optimize = el("button", { class: "btn primary" }, "Optimize…");
      const cards = el("div", { class: "grid g3" }, UI.skeleton(2));
      const cpuV = el("div", { class: "big" }, "—"), ramV = el("div", { class: "big" }, "—"), chartNote = el("div", { class: "xs" }),
        canvas = el("canvas", { class: "chart", role: "img", "aria-label": "CPU and RAM usage history for this session" }), liveStamp = el("div", { class: "xs" });
      const gpuBox = el("div", { class: "small muted" }, "Checking for a GPU sensor source…");
      const live = el("div", { class: "card" }, el("div", { class: "row" }, el("h2", { style: "margin:0" }, "Live usage"), el("span", { class: "badge b-info" }, "current reading"), el("span", { class: "spacer" }), liveStamp),
        el("div", { class: "grid g3", style: "margin:12px 0" },
          el("div", {}, el("div", { class: "xs" }, "CPU"), cpuV), el("div", {}, el("div", { class: "xs" }, "RAM"), ramV), el("div", {}, el("div", { class: "xs" }, "GPU sensors"), gpuBox)),
        canvas, chartNote);
      const recent = el("div", {}, UI.skeleton(2)), findings = el("div", { class: "stack" });
      root.replaceChildren(App.pageHeader("Home", "System overview from real measurements, never demo data.", analyze, optimize), cards, el("div", { style: "height:16px" }), live,
        el("div", { style: "height:16px" }), el("div", { class: "grid g2" },
          el("div", { class: "card" }, el("h2", {}, "Recent actions & warnings"), recent),
          el("div", { class: "card" }, el("h2", {}, "Frame rate"), UI.note("FPS measurement unavailable. Glomic does not read frame data from games and never estimates FPS from CPU/GPU load. Import a real PresentMon/CapFrameX capture on the Games tab."))), findings);

      const draw = () => Charts.line(canvas, [{ color: "--accent", pts: App.history.map((s) => [s.t, s.cpu_percent]) }, { color: "--accent-2", pts: App.history.map((s) => [s.t, s.ram_percent]) }]);
      const onSample = (s) => {
        cpuV.textContent = fmtPct(s.cpu_percent); ramV.textContent = fmtPct(s.ram_percent);
        liveStamp.textContent = "Updated " + new Date(s.t * 1000).toLocaleTimeString();
        chartNote.textContent = `History (this session only): CPU (violet) and RAM (cyan), ${App.history.length} samples, one every ${(App.settings.poll_interval_ms / 1000).toFixed(0)} s. RAM now: ${fmtBytes(s.ram_used)} of ${fmtBytes(s.ram_total)}.`;
        if (!document.hidden) draw();
      };
      if (App.history.length) onSample(App.history[App.history.length - 1]);
      const unsub = App.live.subscribe(onSample);

      Api.get_system_static().then((r) => {
        if (r.status !== "success") return cards.replaceChildren(UI.errorState(r.message));
        const i = r.info, gp = i.gpus;
        cards.replaceChildren(
          stat("Operating system", i.os.os + (i.os.build ? ` (build ${i.os.build})` : ""), i.os.supported ? "Supported" : i.os.reason),
          stat("CPU", i.cpu.name, `${i.cpu.physical || "?"} cores / ${i.cpu.logical || "?"} threads`),
          stat("Memory", fmtBytes(i.ram_total), "installed RAM (psutil)"),
          stat("Storage free", i.disk ? `${fmtBytes(i.disk.free)} of ${fmtBytes(i.disk.total)}` : "unavailable", i.disk ? "Drive " + i.disk.drive : ""),
          stat("GPU", gp.available ? gp.gpus.map((g) => g.name).join(", ") : "unavailable", gp.available ? "Source: " + gp.source : gp.reason),
          stat("Power plan", i.power_plan || "unavailable", "Source: powercfg · read " + fmtTs(i.read_at)));
      });
      const pollGpu = async () => {
        const g = await Api.get_gpu_sensors(), s = g.sensors;
        if (!s || !s.available) { gpuBox.textContent = "Unavailable: " + ((s && s.reason) || g.message); return false; }
        gpuBox.replaceChildren(...s.gpus.map((x) => el("div", {}, `${x.name}: ${x.util_percent ?? "?"}% load, ${x.temp_c ?? "?"} °C`)), el("div", { class: "xs" }, "Source: nvidia-smi"));
        return true;
      };
      let gpuTimer = null; pollGpu().then((ok) => { if (ok) gpuTimer = setInterval(() => !document.hidden && pollGpu(), 5000); });

      Api.get_logs({ limit: 6 }).then((r) => {
        recent.replaceChildren(r.status === "success" && r.rows.length ? el("div", {}, r.rows.map((x) => el("div", { class: "item" }, badge(x.status), el("div", {}, el("div", {}, x.operation), el("div", { class: "xs" }, fmtTs(x.ts)))))) : UI.empty("Nothing yet", "Actions and scans you run will be listed here."));
      });

      const run = async () => {
        analyze.disabled = optimize.disabled = true; findings.replaceChildren(UI.skeleton(3));
        const r = await Api.analyze_pc(); analyze.disabled = optimize.disabled = false;
        if (r.status !== "success") { findings.replaceChildren(UI.errorState(r.message)); return null; }
        findings.replaceChildren(el("div", { class: "card" }, el("h2", {}, "Scan results (read-only)"), r.findings.map((f) => el("div", { class: "item" }, badge(f.severity), el("div", {}, el("b", {}, f.title), el("div", { class: "small muted" }, f.detail))))));
        return r;
      };
      analyze.onclick = run;
      optimize.onclick = async () => {
        const r = await run(); if (!r) return;
        const reqs = r.findings.filter((f) => f.action).map((f) => f.action);
        if (!reqs.length) return UI.dialog({ title: "No changes recommended", body: el("p", {}, "The scan found nothing Glomic can safely change. You can still review individual options on the Optimizer tab."), hideConfirm: true, cancelText: "Close" });
        UI.Review.open(reqs);
      };
      return () => { unsub(); clearInterval(gpuTimer); };
    },
  };
})();
