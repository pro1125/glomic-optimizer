(function () {
  const { el, badge, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.wifi = {
    async render(root) {
      const o = await Api.get_network_overview(); if (o.status !== "success") return root.replaceChildren(UI.errorState(o.message));
      const host = el("input", { type: "text", value: o.test_defaults.host, "aria-label": "Test host" }), port = el("input", { type: "number", value: o.test_defaults.port, min: 1, max: 65535, style: "width:90px", "aria-label": "Port" }),
        count = el("input", { type: "number", value: o.test_defaults.count, min: 3, max: 50, style: "width:80px", "aria-label": "Probe count" });
      const out = el("div", {}), run = el("button", { class: "btn primary" }, "Run test"), cancel = el("button", { class: "btn", disabled: true }, "Cancel");
      run.onclick = async () => {
        run.disabled = true; cancel.disabled = false; out.replaceChildren(UI.skeleton(3));
        const r = await Api.run_network_test(host.value.trim(), Number(port.value), Number(count.value)); run.disabled = false; cancel.disabled = true;
        if (!["success", "cancelled"].includes(r.status) && !r.host) return out.replaceChildren(UI.errorState(r.message));
        const l = r.latency, dn = r.dns;
        out.replaceChildren(el("div", { class: "card" }, el("div", { class: "row" }, el("h3", { style: "margin:0" }, "Result"), badge(r.status)), el("p", { class: "small muted" }, r.message),
          el("dl", { class: "kv" }, el("dt", {}, "Target"), el("dd", {}, `${r.host}:${r.port}`), el("dt", {}, "Probes"), el("dd", {}, `${r.probes_sent} sent (${r.failures} failed) · loss ${r.loss_percent}%`),
            el("dt", {}, "Latency"), el("dd", {}, l ? `min ${l.min_ms} / avg ${l.avg_ms} / max ${l.max_ms} ms · jitter ${l.jitter_ms} ms` : "unavailable (no successful probe)"),
            el("dt", {}, "DNS lookup"), el("dd", {}, dn && dn.available ? `first ${dn.first_ms} ms` + (dn.later_median_ms != null ? ` · later median ${dn.later_median_ms} ms (may be cached)` : "") : "unavailable: " + (dn ? dn.reason : "")),
            el("dt", {}, "Method"), el("dd", {}, r.method), el("dt", {}, "Time"), el("dd", {}, UI.fmtTs(r.timestamp))), UI.note(r.caveat, true)));
      };
      cancel.onclick = () => Api.cancel_network_test();
      const adapters = o.adapters.filter((a) => a.interface_index);
      const aSel = el("select", { "aria-label": "Adapter" }, adapters.length ? adapters.map((a) => el("option", { value: a.interface_index }, `${a.name} (${a.ipv4})`)) : [el("option", { value: "" }, "No adapter details available")]);
      const pSel = el("select", { "aria-label": "DNS preset" }, o.dns_presets.map((p) => el("option", { value: p }, p)));
      const dnsBtn = el("button", { class: "btn", disabled: !adapters.length, title: adapters.length ? "" : "No adapter details were available from the system", onclick: () => UI.Review.open([{ key: "dns_servers", params: { adapter_index: Number(aSel.value), preset: pSel.value } }]) }, "Review DNS change…");
      const w = o.wifi;
      root.replaceChildren(App.pageHeader("Wi-Fi Optimizer", "Real diagnostics. Glomic does not “boost” Wi-Fi with commands."),
        el("div", { class: "grid g2" },
          el("div", { class: "card" }, el("h2", {}, "Active adapters"), o.adapters.length ? el("table", {}, el("thead", {}, el("tr", {}, ["Adapter", "IPv4", "Link speed", "Type"].map((h) => el("th", {}, h)))),
            el("tbody", {}, o.adapters.map((a) => el("tr", {}, el("td", {}, a.name, a.up ? "" : " (down)"), el("td", {}, a.ipv4), el("td", {}, a.link_speed_text || (a.speed_mbps ? a.speed_mbps + " Mbps" : "unavailable")), el("td", {}, a.is_wifi_guess ? "Wi-Fi (guessed from name)" : "Other"))))) : UI.empty("No active network adapter found"),
            el("div", { class: "xs" }, o.note + " Read " + UI.fmtTs(o.read_at))),
          el("div", { class: "card" }, el("h2", {}, "Wi-Fi link"), w.available ? el("dl", { class: "kv" }, Object.entries(w).filter(([k]) => !["available", "source"].includes(k)).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])) : UI.note("Unavailable: " + w.reason, true), w.source ? el("div", { class: "xs" }, w.source) : null)),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "Latency, packet loss & DNS test"),
          el("div", { class: "row" }, el("label", { class: "f" }, "Host", host), el("label", { class: "f" }, "Port", port), el("label", { class: "f" }, "Probes", count), run, cancel),
          UI.note("Uses TCP connections to the host you choose (default is a public site). Results vary and do not equal ping to any game server."), el("div", { style: "margin-top:12px" }, out)),
        el("div", { style: "height:16px" }), el("div", { class: "card" }, el("h2", {}, "DNS server (optional, reversible)"), el("div", { class: "row" }, aSel, pSel, dnsBtn),
          UI.note(`Changing DNS needs administrator rights (Glomic asks ${App.words().os} for permission for this one step, no restart needed), shows a preview first, records your previous setting, and verifies the result. It can only change name-lookup time, not game ping.`, true)));
    },
  };
})();
