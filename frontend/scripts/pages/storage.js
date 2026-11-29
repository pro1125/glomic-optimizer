(function () {
  const { el, fmtBytes, badge, toastResult } = UI; window.Pages = window.Pages || {};
  Pages.storage = {
    async render(root) {
      const diskBox = el("div", {}), list = el("div", {}, UI.empty("No scan yet", "Run a scan to preview what can be cleaned. Nothing is deleted by scanning.")), res = el("div", {});
      const diskSel = el("select", { "aria-label": "Disk to scan" }); let disks = [];
      const scanBtn = el("button", { class: "btn primary" }, "Scan"), cleanBtn = el("button", { class: "btn danger", disabled: true }, "Clean selected…");
      let scan = null; const chosen = new Set();
      const drawDisk = (d) => diskBox.replaceChildren(el("div", { class: "row" }, el("b", {}, `Drive ${d.drive}`), el("span", { class: "muted small" }, `${fmtBytes(d.free)} free of ${fmtBytes(d.total)}`)), el("div", { class: "bar", style: "margin-top:8px" }, el("i", { style: `width:${(100 * d.used / d.total).toFixed(1)}%` })));
      scanBtn.onclick = async () => {
        scanBtn.disabled = true; list.replaceChildren(UI.skeleton(4)); res.replaceChildren(); chosen.clear();
        const r = await Api.scan_storage(diskSel.value || null); scanBtn.disabled = false;
        if (r.status !== "success") return list.replaceChildren(UI.errorState(r.message, scanBtn.onclick));
        scan = r; drawDisk(r.disk);
        list.replaceChildren(el("table", {}, el("thead", {}, el("tr", {}, ["", "Category", "Files", "Estimated size", "Notes"].map((h) => el("th", {}, h)))),
          el("tbody", {}, Object.values(r.categories).map((c) => el("tr", {},
            el("td", {}, el("label", { class: "switch" }, el("input", { type: "checkbox", disabled: !c.available || !c.files, "aria-label": "Include " + c.label, onchange: (e) => { e.target.checked ? chosen.add(c.key) : chosen.delete(c.key); cleanBtn.disabled = !chosen.size; } }), el("i"))),
            el("td", {}, el("b", {}, c.label), c.admin ? el("div", { class: "xs" }, "needs administrator rights") : null),
            el("td", {}, c.available ? String(c.files) + (c.truncated ? "+" : "") : "—"), el("td", {}, c.available ? fmtBytes(c.bytes) : "—"),
            el("td", { class: "small muted" }, c.available ? c.note : c.reason, c.top && c.top.length ? el("details", {}, el("summary", {}, "Largest files"), c.top.map((t) => el("div", { class: "xs mono" }, `${fmtBytes(t.bytes)}  ${t.path}`))) : null))))), el("div", { class: "xs" }, r.note));
      };
      cleanBtn.onclick = async () => {
        const cats = [...chosen], names = cats.map((c) => scan.categories[c]);
        const ok = await UI.confirmDialog({ title: "Permanently delete these files?", danger: true, confirmText: "Delete files", body: el("div", {},
          el("p", {}, "These are temporary/cache files from fixed Glomic-approved folders. Deletion is permanent (not sent to the Recycle Bin). Files in use or changed since the scan are skipped."),
          names.map((c) => el("div", { class: "item" }, el("b", {}, c.label), el("span", { class: "spacer" }), `~${fmtBytes(c.bytes)} (estimate)`))) });
        if (!ok) return; cleanBtn.disabled = true;
        const r = await Api.cleanup_storage(scan.scan_id, cats, true); toastResult(r);
        if (r.categories) {
          res.replaceChildren(el("div", { class: "card" }, el("div", { class: "row" }, el("h3", { style: "margin:0" }, "Measured result"), badge(r.status)),
            el("dl", { class: "kv" }, el("dt", {}, "Bytes removed"), el("dd", {}, fmtBytes(r.bytes_freed) + ` (${r.bytes_freed} B)`), el("dt", {}, "Free before"), el("dd", {}, fmtBytes(r.free_before)),
              el("dt", {}, "Free after"), el("dd", {}, fmtBytes(r.free_after)), el("dt", {}, "Change in free space"), el("dd", {}, (r.free_delta_bytes < 0 ? "−" : "") + fmtBytes(Math.abs(r.free_delta_bytes)))),
            Object.entries(r.categories).map(([k, v]) => el("div", { class: "small" }, `${scan.categories[k].label}: ${v.deleted} deleted, ${v.skipped} skipped, ${fmtBytes(v.bytes_freed)} removed`)), UI.note(r.note)));
          await loadDisks(diskSel.value);
        } else res.replaceChildren(UI.errorState(r.message));
        chosen.clear(); scanBtn.onclick();
      };
      async function loadDisks(keep) {
        const r = await Api.list_disks(); disks = r.disks || [];
        diskSel.replaceChildren(...disks.map((d) => el("option", { value: d.drive }, `${d.drive}${d.is_system ? " (system)" : ""}${d.removable ? " (removable)" : ""} \u2014 ${fmtBytes(d.free)} free of ${fmtBytes(d.total)}`)));
        const pick = disks.find((d) => d.drive === keep) || disks.find((d) => d.is_system) || disks[0];
        if (pick) { diskSel.value = pick.drive; drawDisk(pick); } else diskBox.replaceChildren(UI.note("Disk information unavailable.", true));
      }
      diskSel.onchange = () => {
        const d = disks.find((x) => x.drive === diskSel.value); if (d) drawDisk(d);
        scan = null; chosen.clear(); cleanBtn.disabled = true; res.replaceChildren();
        list.replaceChildren(UI.empty("No scan yet", "Press Scan to preview what can be cleaned on this disk. Nothing is deleted by scanning."));
      };
      root.replaceChildren(App.pageHeader("Storage Optimizer", "Choose a disk, scan, and review first. Only allowlisted temp/cache folders are ever touched.", scanBtn, cleanBtn),
        el("div", { class: "card" }, el("label", { class: "f" }, "Disk to scan", diskSel), el("div", { style: "height:10px" }), diskBox), el("div", { style: "height:16px" }), el("div", { class: "card" }, list), el("div", { style: "height:16px" }), res);
      await loadDisks();
    },
  };
})();
