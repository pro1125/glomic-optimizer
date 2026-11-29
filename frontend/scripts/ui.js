/* UI helpers. Everything is built with textContent/DOM APIs, never innerHTML with data. */
(function () {
  const W = () => (window.App && App.words ? App.words() : { os: "Windows", prompt: "Windows permission prompt", elevateWhat: "administrator rights" });
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid == null || kid === false) continue;
      n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }
  const NS = "http://www.w3.org/2000/svg";
  const ICONS = {
    home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10", optimizer: "M13 2L4 14h7l-1 8 9-12h-7z",
    logs: "M4 5h16M4 10h16M4 15h10M4 20h7", plans: "M4 6h16v4H4zM4 14h16v4H4z",
    wifi: "M2 9a15 15 0 0 1 20 0M5 13a10 10 0 0 1 14 0M8.5 16.5a5 5 0 0 1 7 0M12 20h.01",
    storage: "M4 7c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 7v10c0 1.7 3.6 3 8 3s8-1.3 8-3V7",
    games: "M6 8h12a4 4 0 0 1 4 4v2a3 3 0 0 1-5.2 2L15 14H9l-1.8 2A3 3 0 0 1 2 14v-2a4 4 0 0 1 4-4zM8 10v3M6.5 11.5h3M16 11h.01M18 13h.01",
    settings: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9L7 7M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1",
    profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 3.6-7 8-7s8 3 8 7",
    login: "M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4M10 17l5-5-5-5M15 12H3",
  };
  function icon(name, size = 18) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", size); s.setAttribute("height", size);
    s.setAttribute("fill", "none"); s.setAttribute("stroke", "currentColor"); s.setAttribute("stroke-width", "1.8");
    s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round"); s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(NS, "path"); p.setAttribute("d", ICONS[name] || ""); s.append(p); return s;
  }
  const fmtBytes = (n) => {
    if (n == null) return "unavailable";
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(n >= 100 ? 0 : 1) : n) + " " + u[i];
  };
  const fmtPct = (n) => (n == null ? "unavailable" : n.toFixed(0) + "%");
  const fmtTs = (iso) => { try { return new Date(iso).toLocaleString(); } catch (e) { return String(iso || ""); } };
  const LABEL = { success: "Success", failed: "Failed", partial: "Partial", cancelled: "Cancelled", unsupported: "Unsupported",
    needs_admin: "Needs admin", applied: "Applied", rolled_back: "Rolled back", not_owned: "Changed since", rollback_failed: "Rollback failed",
    irreversible: "Not undoable", suggest: "Suggestion", warn: "Attention", info: "Info" };
  const badge = (s) => el("span", { class: "badge b-" + s }, LABEL[s] || s);
  const skeleton = (n = 3) => el("div", { "aria-busy": "true", "aria-label": "Loading" }, Array.from({ length: n }, (_, i) => el("div", { class: "skel", style: `width:${90 - i * 12}%` })));
  const empty = (title, msg) => el("div", { class: "empty" }, el("b", {}, title), msg ? el("div", { class: "small" }, msg) : null);
  const errorState = (msg, retry) => el("div", { class: "err", role: "alert" }, el("b", {}, "Something went wrong"), el("div", { class: "small" }, msg || "Unknown error"),
    retry ? el("button", { class: "btn sm", style: "margin-top:8px", onclick: retry }, "Try again") : null);
  const note = (text, warn) => el("div", { class: "note" + (warn ? " warn" : "") }, text);

  function toast(message, kind = "info") {
    const quiet = window.App && App.settings && App.settings.notifications === false && kind !== "failed";
    if (quiet) return;
    const t = el("div", { class: "toast " + kind, role: "status" }, message);
    document.getElementById("toasts").append(t);
    setTimeout(() => t.remove(), kind === "failed" ? 8000 : 4500);
  }
  function toastResult(r) { toast(r.message || r.status, r.status); }

  function dialog({ title, body, confirmText = "Confirm", cancelText = "Cancel", danger = false, hideConfirm = false, requireText = null, raw = false, extraButtons = [] }) {
    return new Promise((resolve) => {
      const d = el("dialog", { "aria-labelledby": "dlg-t" });
      let input = null;
      const ok = el("button", { class: "btn " + (danger ? "danger solid" : "primary"), onclick: () => { d.close("ok"); } }, confirmText);
      if (requireText) {
        input = el("input", { type: "text", "aria-label": `Type ${requireText} to confirm`, placeholder: `Type ${requireText}` });
        ok.disabled = true; input.addEventListener("input", () => (ok.disabled = input.value !== requireText));
      }
      d.append(el("div", { class: "dlg-body" }, el("h2", { id: "dlg-t" }, title), body, input ? el("div", { style: "margin-top:12px" }, input) : null),
        el("div", { class: "dlg-foot" }, el("button", { class: "btn", onclick: () => d.close("cancel") }, cancelText), extraButtons, hideConfirm ? null : ok));
      d.addEventListener("close", () => { d.remove(); resolve(raw ? d.returnValue : d.returnValue === "ok"); });
      document.body.append(d); d.showModal();
    });
  }
  const confirmDialog = (o) => dialog(o);

  /* ---- Review & apply: preview first, then apply with the server-issued token ---- */
  const Review = {
    async open(requests, opts = {}) {
      const pv = await Api.preview_actions(requests);
      if (pv.status !== "success") { toastResult(pv); return null; }
      const list = el("div", {});
      let valid = 0, blocked = 0;
      pv.items.forEach((it, idx) => {
        const ok = it.status === "success" && !it.noop;
        const bad = it.status !== "success";
        if (ok) valid++;
        if (bad) blocked++;
        const info = it.info || {};
        list.append(el("div", { class: "card", style: "margin-bottom:10px" },
          el("div", { class: "row" }, el("b", {}, info.title || it.key), badge(it.status === "success" && it.noop ? "info" : it.status),
            it.noop ? el("span", { class: "small muted" }, "no change needed") : null, el("span", { class: "spacer" }),
            bad ? el("button", { class: "btn sm", title: "Leave this one out and continue with the rest",
              onclick: (e) => e.target.closest("dialog").close("skip-" + idx) }, "Skip") : null),
          el("div", { class: "small", style: "margin:6px 0" }, it.target || it.message),
          it.lines && it.lines.length ? el("div", { class: "xs mono", style: "margin:0 0 6px" }, it.lines.map((l) => el("div", {}, l))) : null,
          bad ? el("div", { class: "note warn" }, it.message + " You can skip this item and continue without it.") : null,
          el("dl", { class: "kv" },
            el("dt", {}, "What changes"), el("dd", {}, info.what || ""), el("dt", {}, "Why it might help"), el("dd", {}, info.why || ""),
            el("dt", {}, "Risks / tradeoffs"), el("dd", {}, info.risks || ""), el("dt", {}, "Effect"), el("dd", {}, info.effect || ""),
            el("dt", {}, "Restart needed"), el("dd", {}, info.restart ? "Yes" : "No"),
            el("dt", {}, "Undo"), el("dd", {}, info.undo ? "Available (verified rollback)" : "Not available"),
            el("dt", {}, "Admin rights"), el("dd", {}, { no: "Not needed", sometimes: "Only for elevated targets", yes: "Required" }[info.admin] || ""))));
      });
      list.append(note("Glomic never promises an FPS gain. Results depend on your hardware, game, drivers and what is the actual bottleneck."));
      // Some changes (DNS) need administrator rights. Offer to get them with a Windows (UAC) prompt, without closing Glomic.
      const needsElevation = !pv.admin_now && pv.items.some((it) => it.status === "success" && !it.noop && it.needs_admin && (it.info || {}).elevatable);
      const grantBtn = needsElevation ? el("button", { class: "btn primary", title: `${W().os} will ask you to approve one step. Glomic stays open.`,
        onclick: (e) => e.target.closest("dialog").close("elevate") }, "Grant admin permission & apply") : null;
      const skipAll = blocked > 0 ? el("button", { class: "btn", onclick: (e) => e.target.closest("dialog").close("skip-all") }, valid ? `Skip ${blocked} unavailable & continue` : "Skip unavailable") : null;
      if (needsElevation) list.append(note(`This change needs ${W().elevateWhat}. Choose \u201cGrant admin permission & apply\u201d and approve the ${W().prompt} \u2014 only that step runs elevated and Glomic stays open. Without it, those items are skipped.`, true));
      if (opts.intro) list.prepend(note(opts.intro));
      const rv = await dialog({ title: opts.title || "Review selected changes", body: list, raw: true, extraButtons: [skipAll, grantBtn].filter(Boolean),
        confirmText: valid ? (needsElevation ? "Apply without admin" : (opts.confirmText || `Apply ${valid} change${valid > 1 ? "s" : ""}`)) : "Nothing to apply", hideConfirm: valid === 0, cancelText: valid ? "Cancel" : "Close" });
      if (typeof rv === "string" && rv.startsWith("skip-")) {
        const drop = rv === "skip-all" ? new Set(pv.items.map((it, i) => (it.status !== "success" ? i : -1)).filter((i) => i >= 0)) : new Set([Number(rv.slice(5))]);
        const rest = requests.filter((_, i) => !drop.has(i));
        if (!rest.length) { toast("Nothing left to apply.", "info"); return null; }
        toast(`Skipped ${drop.size} item${drop.size > 1 ? "s" : ""}. Review the rest.`, "info");
        return Review.open(rest, opts);
      }
      if (rv !== "ok" && rv !== "elevate") return null;
      let elevate = rv === "elevate";
      let toApply = requests, token = pv.token, res;
      for (;;) {
        if (elevate) toast(`Waiting for the ${W().prompt}\u2026`, "info");
        res = await Api.apply_actions(toApply, token, opts.owner_plan || null, elevate);
        const rows = res.results || [{ status: res.status, message: res.message, key: "" }];
        const out = el("div", {});
        rows.forEach((r) => out.append(el("div", { class: "item" }, badge(r.status), el("div", {}, el("b", {}, r.target || r.key), el("div", { class: "small muted" }, r.message),
          r.summary && r.summary.length ? el("div", { class: "xs mono", style: "margin-top:4px" }, r.summary.map((l) => el("div", {}, l))) : null))));
        const retryIdx = elevate ? [] : rows.map((r, i) => (r.status === "needs_admin" && r.can_elevate ? i : -1)).filter((i) => i >= 0);
        const retryBtn = retryIdx.length ? el("button", { class: "btn primary", title: `${W().os} will ask you to approve one step. Glomic stays open.`,
          onclick: (e) => e.target.closest("dialog").close("retry") }, "Grant permission & retry") : null;
        if (retryBtn) out.append(note(`Administrator permission is needed for the item above. Grant it with the ${W().prompt} \u2014 no restart needed.`, true));
        const rr = await dialog({ title: opts.resultTitle || "Result", body: out, raw: true, confirmText: "Done", hideConfirm: true, cancelText: "Close", extraButtons: retryBtn ? [retryBtn] : [] });
        if (rr !== "retry") break;
        // Same request, fresh single-use token. The Windows prompt itself is the final confirmation.
        const retryReqs = retryIdx.map((i) => toApply[i]);
        const pv2 = await Api.preview_actions(retryReqs);
        if (pv2.status !== "success") { toastResult(pv2); break; }
        toApply = retryReqs; token = pv2.token; elevate = true;
      }
      if (opts.onDone) opts.onDone(res);
      return res;
    },
  };

  /* Undo a tracked change; if Windows needs administrator rights, offer a permission prompt instead of making the user restart the app. */
  async function rollbackWithPermission(id) {
    let r = await Api.rollback_change(id);
    if (r.status === "needs_admin" && r.can_elevate) {
      const go = await dialog({ title: "Administrator permission needed",
        body: el("div", {}, el("p", {}, r.message), el("p", { class: "small muted" }, `Click Grant permission and ${W().os} will ask you to approve this one step. Glomic stays open; only that one restore runs with administrator rights.`)),
        confirmText: "Grant permission", cancelText: "Not now" });
      if (go) { toast(`Waiting for the ${W().prompt}\u2026`, "info"); r = await Api.rollback_change(id, true); }
    }
    return r;
  }

  window.UI = { el, icon, fmtBytes, fmtPct, fmtTs, badge, skeleton, empty, errorState, note, toast, toastResult, dialog, confirmDialog, Review, rollbackWithPermission };
})();
