/* Minimal canvas line chart. Draws only real samples; axes and timestamps are labelled. */
(function () {
  function css(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
  function line(canvas, series, { max = 100, unit = "%" } = {}) {
    const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const c = canvas.getContext("2d"); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
    const L = 40, R = 8, T = 8, B = 22, pw = w - L - R, ph = h - T - B;
    c.font = "11px " + css("--font"); c.fillStyle = css("--muted"); c.strokeStyle = css("--line"); c.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = T + ph - (ph * i) / 4; c.beginPath(); c.moveTo(L, y); c.lineTo(w - R, y); c.stroke();
      c.textAlign = "right"; c.fillText(Math.round((max * i) / 4) + unit, L - 6, y + 4);
    }
    const all = series.flatMap((s) => s.pts); if (all.length < 2) { c.textAlign = "center"; c.fillText("Collecting samples…", w / 2, h / 2); return; }
    const t0 = all.reduce((m, p) => Math.min(m, p[0]), Infinity), t1 = all.reduce((m, p) => Math.max(m, p[0]), -Infinity);
    const X = (t) => L + (pw * (t - t0)) / Math.max(1, t1 - t0), Y = (v) => T + ph - (ph * Math.min(v, max)) / max;
    const ts = (t) => new Date(t * 1000).toLocaleTimeString();
    c.textAlign = "left"; c.fillText(ts(t0), L, h - 6); c.textAlign = "right"; c.fillText(ts(t1), w - R, h - 6);
    for (const s of series) {
      c.strokeStyle = css(s.color); c.lineWidth = 2; c.beginPath();
      s.pts.forEach((p, i) => (i ? c.lineTo(X(p[0]), Y(p[1])) : c.moveTo(X(p[0]), Y(p[1])))); c.stroke();
    }
  }
  window.Charts = { line };
})();
