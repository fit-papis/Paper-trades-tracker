// Candlestick charts for the Live Desk: today's 5-minute candles (from /api/candles) with the live ticks folded
// into the candle that is forming, grouped to 15 minutes on request, and your price lines drawn across:
// trigger, buy limit, stop, sell range, VWAP, pre-market high. Drawing only; no network here.
"use strict";
(function () {
  const BAR5 = 300;
  const SLOT_MIN = 6, SLOT_MAX = 13;          // px per candle
  const PAD = {top: 8, right: 96, bottom: 18, left: 6};
  const TAG_H = 16, VOL_SHARE = 0.16;
  const PRE_KEEP = 6;      // once the session has 6 candles, keep only the last 6 pre-market ones so today gets the width
  const STRETCH = 1.2;     // your lines can widen the price scale by at most 1.2x the candles' own range each way;
                           // a line further out is pinned to the edge with an arrow instead of squashing the candles
  const OPEN_MIN = 9 * 60 + 30;
  const nyFmt = new Intl.DateTimeFormat("en-US", {timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
  const nyMin = (t) => { const [h, m] = nyFmt.format(new Date(t * 1000)).split(":").map(Number); return h * 60 + m; };
  const hm = (min) => `${Math.floor(min / 60)}:${String(min % 60).padStart(2, "0")}`;

  /**
   * Fold live ticks into the 5-minute candles: they extend the forming candle or start the next one.
   * @param {Array<number[]>} bars [t, o, h, l, c, v] rows, oldest first
   * @param {Array<number[]>} ticks [t, price] rows, oldest first
   * @returns {Array<number[]>} a new array; the input is not changed
   */
  function merge(bars, ticks) {
    const out = bars.map((b) => b.slice());
    const lastT = out.length ? out[out.length - 1][0] : -Infinity;
    (ticks || []).forEach(([t, p]) => {
      const start = Math.floor(t / BAR5) * BAR5;
      if (start < lastT || p == null) return;           // older than the newest candle: already in it
      const cur = out[out.length - 1];
      if (cur && cur[0] === start) {
        cur[2] = Math.max(cur[2], p); cur[3] = Math.min(cur[3], p); cur[4] = p;
      } else if (!cur || start > cur[0]) {
        out.push([start, p, p, p, p, 0]);
      }
    });
    return out;
  }

  /** 5-minute candles grouped into `sec`-second candles (900 = 15 minutes), aligned to the clock. */
  function group(bars, sec) {
    if (sec === BAR5) return bars;
    const out = [];
    bars.forEach(([t, o, h, l, c, v]) => {
      const start = Math.floor(t / sec) * sec, cur = out[out.length - 1];
      if (cur && cur[0] === start) { cur[2] = Math.max(cur[2], h); cur[3] = Math.min(cur[3], l); cur[4] = c; cur[5] += v; }
      else out.push([start, o, h, l, c, v]);
    });
    return out;
  }

  /** Spread price tags so none overlap; keeps their order. */
  function spread(tags, top, bottom) {
    const s = tags.slice().sort((a, b) => a.y - b.y).map((t) => ({...t, ty: t.y}));
    for (let k = 1; k < s.length; k++) s[k].ty = Math.max(s[k].ty, s[k - 1].ty + TAG_H + 1);
    const over = s.length ? s[s.length - 1].ty + TAG_H / 2 - bottom : 0;
    if (over > 0) s.forEach((t) => { t.ty -= over; });
    for (let k = s.length - 2; k >= 0; k--) s[k].ty = Math.min(s[k].ty, s[k + 1].ty - TAG_H - 1);
    s.forEach((t) => { t.ty = Math.max(top + TAG_H / 2, t.ty); });
    return s;
  }

  /**
   * Draw one chart.
   * @param {HTMLCanvasElement} cv
   * @param {{bars: Array<number[]>, sec: number, live: boolean, lines: Array<{price:number,color:string,label:string,dash?:number[],key?:boolean}>,
   *          band?: {lo:number, hi:number, color:string}, price?: number, empty?: string}} o
 *   A line with off: true is listed in the corner when it is outside the price range.
   */
  function draw(cv, o) {
    const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h) return;
    cv.width = w * dpr; cv.height = h * dpr;
    const g = cv.getContext("2d"); g.scale(dpr, dpr);
    const css = getComputedStyle(document.documentElement), col = (n) => css.getPropertyValue(n).trim() || n;
    const mono = col("--mono");
    const bars = o.bars || [];
    if (!bars.length) {
      g.fillStyle = col("--dim"); g.font = "12px " + mono; g.fillText(o.empty || "Loading candles…", 12, h / 2 + 4); return;
    }
    const x0 = PAD.left, x1 = w - PAD.right, y0 = PAD.top, y1 = h - PAD.bottom, plotW = x1 - x0;
    const slot = Math.max(SLOT_MIN, Math.min(SLOT_MAX, plotW / bars.length));
    const session = bars.filter((b) => nyMin(b[0]) >= OPEN_MIN).length;
    const pre = bars.length - session;
    const trimmed = session >= PRE_KEEP && pre > PRE_KEEP ? bars.slice(pre - PRE_KEEP) : bars;
    const show = trimmed.slice(-Math.floor(plotW / slot));
    const lines = (o.lines || []).filter((l) => l.price != null && isFinite(l.price));

    // price range: the candles, then your key lines (trigger, limit, stop, sell range) and the sell band as long as
    // they don't squash the candles; one further out is pinned to the top or bottom edge with an arrow
    const cy = show.flatMap((b) => [b[2], b[3]]).concat(o.price != null ? [o.price] : []);
    const cLo = Math.min(...cy), cHi = Math.max(...cy), reach = Math.max(cHi - cLo, cHi * 0.004) * STRETCH;
    const fits = (p) => p >= cLo - reach && p <= cHi + reach;
    const ys = cy.concat(lines.filter((l) => l.key && fits(l.price)).map((l) => l.price));
    if (o.band) ys.push(...[o.band.lo, o.band.hi].filter(fits));
    let lo = Math.min(...ys), hi = Math.max(...ys);
    const pad = (hi - lo) * 0.06 || hi * 0.002; lo -= pad; hi += pad;
    const Y = (p) => y1 - (p - lo) / (hi - lo) * (y1 - y0);
    const X = (k) => x0 + k * slot + slot / 2;
    const inView = (p) => p >= lo && p <= hi;

    // pre-market shading and faint grid
    const firstOpen = show.findIndex((b) => nyMin(b[0]) >= OPEN_MIN);
    if (firstOpen !== 0) {
      g.fillStyle = "rgba(56,217,245,.045)";
      g.fillRect(x0, y0, (firstOpen < 0 ? show.length : firstOpen) * slot, y1 - y0);
    }
    g.strokeStyle = "rgba(255,255,255,.04)"; g.lineWidth = 1;
    for (let k = 1; k < 4; k++) { const y = Math.round(y0 + (y1 - y0) * k / 4) + .5; g.beginPath(); g.moveTo(x0, y); g.lineTo(x1, y); g.stroke(); }

    // sell range band
    if (o.band) {
      const a = Math.max(y0, Y(o.band.hi)), b = Math.min(y1, Y(o.band.lo));
      g.fillStyle = col(o.band.color) + "22"; g.fillRect(x0, a, plotW, b - a);
    }

    // volume
    const vmax = Math.max(...show.map((b) => b[5] || 0));
    if (vmax > 0) {
      const vh = (y1 - y0) * VOL_SHARE;
      show.forEach((b, k) => {
        const bh = (b[5] || 0) / vmax * vh;
        g.fillStyle = b[4] >= b[1] ? "rgba(34,227,154,.16)" : "rgba(255,77,94,.16)";
        g.fillRect(X(k) - slot * .35, y1 - bh, slot * .7, bh);
      });
    }

    // your lines
    lines.forEach((l) => {
      if (!inView(l.price)) return;
      const y = Math.round(Y(l.price)) + .5;
      g.strokeStyle = col(l.color); g.setLineDash(l.dash || [6, 4]); g.lineWidth = l.key ? 1.4 : 1;
      g.beginPath(); g.moveTo(x0, y); g.lineTo(x1, y); g.stroke();
    });
    g.setLineDash([]);

    // candles
    const up = col("--buy"), down = col("--sell");
    const bodyW = Math.max(1, Math.min(slot * .68, slot - 2));
    show.forEach((b, k) => {
      const [, op, hh, ll, cl] = b, c = cl >= op ? up : down, x = Math.round(X(k)) + .5;
      const pre = nyMin(b[0]) < OPEN_MIN;
      g.globalAlpha = pre ? .55 : 1;
      g.strokeStyle = c; g.lineWidth = 1;
      g.beginPath(); g.moveTo(x, Y(hh)); g.lineTo(x, Y(ll)); g.stroke();
      const top = Y(Math.max(op, cl)), bh = Math.max(1.2, Math.abs(Y(op) - Y(cl)));
      g.fillStyle = c; g.fillRect(x - bodyW / 2, top, bodyW, bh);
      if (o.live && k === show.length - 1) {          // the candle that is still forming
        g.globalAlpha = 1; g.strokeStyle = col("--ink"); g.lineWidth = 1;
        g.strokeRect(x - bodyW / 2 - 1.5, top - 1.5, bodyW + 3, bh + 3);
      }
    });
    g.globalAlpha = 1;

    // time axis
    g.fillStyle = col("--dim"); g.font = "11px " + mono; g.textAlign = "center";
    const every = o.sec >= 900 ? 60 : 30;
    let lastX = -1e9;
    show.forEach((b, k) => {
      const m = nyMin(b[0]);
      if (m % every || X(k) - lastX < 44 || X(k) < x0 + 18) return;   // skip one that would be cut off at the left edge
      g.fillText(hm(m), X(k), h - 5); lastX = X(k);
    });

    // price tags on the right edge
    const tags = lines.filter((l) => inView(l.price)).map((l) => ({y: Y(l.price), text: `${l.label} ${l.price.toFixed(2)}`, color: col(l.color)}))
      .concat(lines.filter((l) => l.key && !inView(l.price)).map((l) => ({y: l.price > hi ? y0 : y1, color: col(l.color), pinned: true,
        text: `${l.price > hi ? "↑" : "↓"} ${l.label} ${l.price.toFixed(2)}`})));
    if (o.price != null) {
      const last = show[show.length - 1];
      tags.push({y: Y(o.price), text: `NOW ${o.price.toFixed(2)}`, color: last[4] >= last[1] ? up : down, now: true});
    }
    g.font = "700 11px " + mono; g.textAlign = "left";
    spread(tags, y0, y1).forEach((t) => {
      const tw = Math.min(PAD.right - 4, g.measureText(t.text).width + 10), tx = x1 + 3;
      g.fillStyle = t.color; g.globalAlpha = t.pinned ? .8 : 1; g.beginPath();
      g.moveTo(t.pinned ? tx : x1, t.pinned ? t.ty : t.y); g.lineTo(tx, t.ty - TAG_H / 2); g.lineTo(tx + tw, t.ty - TAG_H / 2);
      g.lineTo(tx + tw, t.ty + TAG_H / 2); g.lineTo(tx, t.ty + TAG_H / 2); g.closePath(); g.fill();
      if (t.now) { g.strokeStyle = t.color; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(x0, t.y); g.lineTo(x1, t.y); g.stroke(); g.setLineDash([]); }
      g.globalAlpha = 1; g.fillStyle = "#06090d"; g.fillText(t.text, tx + 5, t.ty + 4, tw - 8);
    });

    // levels that don't fit, named in the top-left corner so they aren't silently missing
    const off = lines.filter((l) => l.off && !l.key && !inView(l.price)).sort((a, b) => b.price - a.price)
      .map((l) => `${l.price > hi ? "↑" : "↓"} ${l.label} ${l.price.toFixed(2)}`);
    if (off.length) {
      g.font = "10px " + mono; g.textAlign = "left"; g.fillStyle = col("--muted");
      g.fillText("Off chart: " + off.join(" · "), x0 + 4, y0 + 10, plotW - 8);
    }
  }

  window.Candles = {merge, group, draw, BAR5};
})();
