"""Standalone HTML dashboard renderer.

Hard constraint from the spec: **zero external dependencies**. No CDN, no font
host, no chart library. Everything - layout, palette, the scaling plot, the
hover crosshair, the severity filter - ships inside the single ``report.html``
file, so it opens from a file:// path, an artifact download or a Pages deploy
with byte-identical results and no network.

Visual direction: a tactical instrument panel. Gunmetal ground, glass panels
over it, hairline rules, brass accent, and every number set in a tabular
monospace face. Character comes from the typographic treatment rather than a
downloaded display face, because a downloaded face would break the constraint
above.
"""

from __future__ import annotations

import html
import json

from .complexity import BASIS
from .formatting import bytes_human, count_human, frame_label, seconds_human, short_path
from .models import SEVERITIES, BenchmarkReport

GRADE_TONE = {"A": "ok", "B": "ok", "C": "warn", "D": "crit", "F": "crit"}
CONFIDENCE_TONE = {"high": "ok", "medium": "warn", "low": "crit"}

CSS = """
:root{
  --ground:#0C0F10; --ground-2:#101415; --ground-3:#151A1B;
  --glass:rgba(226,235,232,.045); --glass-2:rgba(226,235,232,.028);
  --line:rgba(226,235,232,.10); --line-strong:rgba(226,235,232,.20);
  --ink:#E3E8E5; --ink-dim:#8B9591; --ink-faint:#5A6461;
  --sand:#C9BFA6; --sand-dim:rgba(201,191,166,.22);
  --ok:#7FA98D; --warn:#C7A362; --crit:#BF6F66;
  --mono:ui-monospace,"SF Mono","Cascadia Mono","Segoe UI Mono",Consolas,"Liberation Mono",monospace;
  --sans:"IBM Plex Sans","Segoe UI",Roboto,-apple-system,Helvetica,Arial,sans-serif;
  --cond:"IBM Plex Sans Condensed","Roboto Condensed","Avenir Next Condensed","Segoe UI",var(--sans);
  --r:3px;
  color-scheme:dark;
}
*{box-sizing:border-box}
body{
  margin:0; background:var(--ground); color:var(--ink);
  font-family:var(--sans); font-size:14px; line-height:1.55;
  -webkit-font-smoothing:antialiased;
  background-image:
    radial-gradient(900px 460px at 12% -8%, rgba(201,191,166,.055), transparent 62%),
    radial-gradient(760px 420px at 92% 4%, rgba(127,169,141,.04), transparent 60%);
  background-attachment:fixed;
}
.wrap{max-width:1180px;margin:0 auto;padding:34px 26px 72px}
code,kbd,pre,.mono,.num{font-family:var(--mono);font-variant-numeric:tabular-nums}

/* ---------------------------------------------------------------- type */
.eyebrow{
  font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.18em;
  text-transform:uppercase;color:var(--ink-faint);
}
h1{font-family:var(--cond);font-size:28px;font-weight:700;letter-spacing:-.01em;margin:6px 0 0;text-wrap:balance}
h2{font-family:var(--cond);font-size:13px;font-weight:700;letter-spacing:.15em;text-transform:uppercase;
   color:var(--ink-dim);margin:0}
h3{font-family:var(--cond);font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;
   color:var(--ink-faint);margin:0 0 10px}
p{margin:0 0 10px}

/* --------------------------------------------------------------- shell */
.rail{display:flex;flex-wrap:wrap;gap:22px;align-items:flex-end;justify-content:space-between;
      padding-bottom:20px;border-bottom:1px solid var(--line-strong)}
.rail-meta{display:flex;flex-wrap:wrap;gap:6px 18px;font-family:var(--mono);font-size:11px;color:var(--ink-faint)}
.rail-meta b{color:var(--ink-dim);font-weight:400}
.target{font-family:var(--mono);font-size:12px;color:var(--sand);word-break:break-all}

.sigil{display:flex;align-items:center;gap:14px}
.grade{
  width:64px;height:64px;flex:none;display:grid;place-items:center;border-radius:var(--r);
  font-family:var(--cond);font-size:34px;font-weight:700;line-height:1;
  border:1px solid var(--line-strong);background:var(--glass);
}
.grade[data-tone=ok]{color:var(--ok);border-color:rgba(127,169,141,.45);box-shadow:inset 0 0 26px rgba(127,169,141,.10)}
.grade[data-tone=warn]{color:var(--warn);border-color:rgba(199,163,98,.45);box-shadow:inset 0 0 26px rgba(199,163,98,.10)}
.grade[data-tone=crit]{color:var(--crit);border-color:rgba(191,111,102,.45);box-shadow:inset 0 0 26px rgba(191,111,102,.10)}
.grade small{display:block;font-family:var(--mono);font-size:9px;letter-spacing:.1em;color:var(--ink-faint);margin-top:2px}

.chips{display:flex;flex-wrap:wrap;gap:7px}
.chip{
  display:inline-flex;align-items:center;gap:7px;padding:4px 10px;border-radius:999px;
  border:1px solid var(--line);background:var(--glass-2);
  font-family:var(--mono);font-size:11px;color:var(--ink-dim);white-space:nowrap;
}
.chip b{color:var(--ink);font-weight:500}
.chip .dot{width:6px;height:6px;border-radius:50%;background:var(--ink-faint);flex:none}
.chip[data-tone=ok] .dot{background:var(--ok)} .chip[data-tone=warn] .dot{background:var(--warn)}
.chip[data-tone=crit] .dot{background:var(--crit)} .chip[data-tone=accent] .dot{background:var(--sand)}

/* --------------------------------------------------------------- panels */
.grid{display:grid;gap:14px}
.gauges{grid-template-columns:repeat(4,1fr);margin:26px 0 14px}
.split{grid-template-columns:7fr 5fr;align-items:start}
.panel{
  border:1px solid var(--line);border-radius:var(--r);background:var(--glass);
  backdrop-filter:blur(14px) saturate(120%);-webkit-backdrop-filter:blur(14px) saturate(120%);
  padding:16px 18px;position:relative;overflow:hidden;
}
.panel::before{content:"";position:absolute;inset:0 0 auto;height:1px;
  background:linear-gradient(90deg,transparent,rgba(226,235,232,.22),transparent)}
.panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:14px}
.panel-head .note{font-family:var(--mono);font-size:10px;color:var(--ink-faint)}

.gauge .k{font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.16em;
  text-transform:uppercase;color:var(--ink-faint)}
.gauge .v{font-family:var(--mono);font-size:25px;letter-spacing:-.02em;margin:6px 0 3px;color:var(--ink)}
.gauge .v small{font-size:13px;color:var(--ink-dim)}
.gauge .s{font-family:var(--mono);font-size:10px;color:var(--ink-faint)}

.meter{height:3px;border-radius:2px;background:rgba(226,235,232,.09);overflow:hidden;margin-top:11px}
.meter i{display:block;height:100%;width:0;background:var(--sand);transition:width .8s cubic-bezier(.2,.7,.2,1)}
.meter i[data-tone=ok]{background:var(--ok)} .meter i[data-tone=warn]{background:var(--warn)}
.meter i[data-tone=crit]{background:var(--crit)}

/* ---------------------------------------------------------------- chart */
.chart-tabs{display:flex;gap:4px}
.tab{
  font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;
  padding:4px 10px;border-radius:2px;border:1px solid transparent;background:none;color:var(--ink-faint);cursor:pointer;
}
.tab:hover{color:var(--ink-dim)}
.tab[aria-selected=true]{color:var(--ground);background:var(--sand);border-color:var(--sand)}
.tab:focus-visible,.fbtn:focus-visible,summary:focus-visible{outline:2px solid var(--sand);outline-offset:2px}
#plot{display:block;width:100%;height:auto;touch-action:none}
.axis-line{stroke:var(--line);stroke-width:1}
.grid-line{stroke:rgba(226,235,232,.055);stroke-width:1}
.tick{fill:var(--ink-faint);font-family:var(--mono);font-size:9px}
.fit-path{fill:none;stroke:var(--ink-faint);stroke-width:1.25;stroke-dasharray:3 4;opacity:.85}
.data-area{fill:url(#fillGrad)}
.data-path{fill:none;stroke:var(--sand);stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.pt{fill:var(--ground);stroke:var(--sand);stroke-width:1.5}
.pt-last{fill:var(--sand)}
.cross{stroke:var(--line-strong);stroke-width:1;stroke-dasharray:2 3}
.readout{display:flex;gap:16px;flex-wrap:wrap;margin-top:10px;font-family:var(--mono);font-size:11px;color:var(--ink-faint);
  border-top:1px solid var(--line);padding-top:10px;min-height:34px}
.readout b{color:var(--ink);font-weight:400}
.legend{display:flex;gap:14px;font-family:var(--mono);font-size:10px;color:var(--ink-faint);margin-top:2px}
.legend i{display:inline-block;width:14px;height:0;border-top:2px solid var(--sand);vertical-align:middle;margin-right:5px}
.legend .dash{border-top:1px dashed var(--ink-faint)}

/* ---------------------------------------------------------------- tables */
.tbl{width:100%;border-collapse:collapse;font-size:12px}
.tbl th{font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;
  color:var(--ink-faint);text-align:left;padding:0 10px 8px 0;border-bottom:1px solid var(--line)}
.tbl td{padding:7px 10px 7px 0;border-bottom:1px solid rgba(226,235,232,.05);vertical-align:baseline}
.tbl tr:last-child td{border-bottom:none}
.tbl .n{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.tbl .name{font-family:var(--mono);color:var(--ink-dim);word-break:break-all}
.tbl .name.own{color:var(--sand)}
.scroll{overflow-x:auto;margin:0 -18px;padding:0 18px}
.share{position:relative;min-width:96px}
.share i{position:absolute;left:0;top:50%;transform:translateY(-50%);height:9px;background:var(--sand-dim);
  border-radius:1px;width:0;transition:width .8s cubic-bezier(.2,.7,.2,1)}
.share span{position:relative;font-family:var(--mono);font-size:11px}

.kv{display:grid;grid-template-columns:auto 1fr;gap:7px 16px;font-size:12px}
.kv dt{font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;
  color:var(--ink-faint);white-space:nowrap;align-self:center}
.kv dd{margin:0;font-family:var(--mono);color:var(--ink);text-align:right}

/* -------------------------------------------------------------- findings */
.filters{display:flex;gap:6px;flex-wrap:wrap}
.fbtn{font-family:var(--mono);font-size:10px;letter-spacing:.06em;padding:3px 9px;border-radius:999px;cursor:pointer;
  border:1px solid var(--line);background:none;color:var(--ink-faint)}
.fbtn[aria-pressed=true]{border-color:var(--line-strong);color:var(--ink);background:var(--glass)}
.fbtn:hover{color:var(--ink-dim)}
.finds{display:flex;flex-direction:column;gap:8px;margin-top:14px}
.find{display:grid;grid-template-columns:2px 1fr;gap:14px;border:1px solid var(--line);border-radius:var(--r);
  background:var(--glass-2);padding:0;overflow:hidden}
.find[hidden]{display:none}
.find .stripe{background:var(--ink-faint)}
.find[data-sev=critical] .stripe{background:var(--crit)}
.find[data-sev=high] .stripe{background:var(--crit);opacity:.75}
.find[data-sev=medium] .stripe{background:var(--warn)}
.find[data-sev=low] .stripe{background:var(--sand);opacity:.6}
.find[data-sev=info] .stripe{background:var(--ink-faint)}
.find-body{padding:12px 16px 13px 2px}
.find-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-bottom:5px}
.sev{font-family:var(--cond);font-size:9px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;
  padding:2px 7px;border-radius:2px;border:1px solid currentColor}
.sev-critical,.sev-high{color:var(--crit)} .sev-medium{color:var(--warn)}
.sev-low{color:var(--sand)} .sev-info{color:var(--ink-faint)}
.find-head code{font-size:11px;color:var(--ink-dim)}
.find-head .loc{font-family:var(--mono);font-size:11px;color:var(--ink-faint);margin-left:auto}
.find-msg{margin:0;font-size:13px}
.find pre{margin:9px 0 0;padding:8px 11px;border-left:1px solid var(--line-strong);background:rgba(0,0,0,.24);
  font-size:11px;color:var(--ink-dim);overflow-x:auto;white-space:pre}
.find .hint{margin:9px 0 0;font-size:12px;color:var(--ink-dim)}
.find .hint b{font-family:var(--cond);font-size:10px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;
  color:var(--sand);margin-right:7px}
.empty{font-family:var(--mono);font-size:12px;color:var(--ink-faint);padding:14px 0}

details{border-top:1px solid var(--line);margin-top:14px;padding-top:10px}
summary{cursor:pointer;font-family:var(--cond);font-size:11px;font-weight:700;letter-spacing:.12em;
  text-transform:uppercase;color:var(--ink-faint)}
summary:hover{color:var(--ink-dim)}
details pre{margin:10px 0 0;padding:11px 13px;background:rgba(0,0,0,.28);border:1px solid var(--line);
  border-radius:var(--r);font-size:11px;color:var(--ink-dim);overflow-x:auto;max-height:340px}
.rationale{list-style:none;padding:0;margin:12px 0 0;display:flex;flex-direction:column;gap:7px}
.rationale li{position:relative;padding-left:16px;font-size:12px;color:var(--ink-dim)}
.rationale li::before{content:"";position:absolute;left:0;top:.62em;width:7px;height:1px;background:var(--sand)}

.foot{margin-top:34px;padding-top:16px;border-top:1px solid var(--line);
  font-family:var(--mono);font-size:10px;color:var(--ink-faint);display:flex;flex-wrap:wrap;gap:8px 22px;
  justify-content:space-between}
.banner{border:1px solid rgba(191,111,102,.45);background:rgba(191,111,102,.08);border-radius:var(--r);
  padding:12px 16px;margin:20px 0 0;font-family:var(--mono);font-size:12px;color:var(--crit)}

@media (max-width:940px){
  .gauges{grid-template-columns:repeat(2,1fr)}
  .split{grid-template-columns:1fr}
}
@media (max-width:560px){
  .wrap{padding:22px 16px 48px}
  .gauges{grid-template-columns:1fr}
  h1{font-size:22px}
}
@media (prefers-reduced-motion:reduce){
  *{transition:none!important;animation:none!important}
}
"""

JS = """
(function(){
  "use strict";
  var D = window.__PBH__;
  var BASIS = {
    "O(1)":       function(n){ return 1; },
    "O(log n)":   function(n){ return n > 1 ? Math.log2(n) : 0; },
    "O(n)":       function(n){ return n; },
    "O(n log n)": function(n){ return n > 1 ? n * Math.log2(n) : 0; },
    "O(n^2)":     function(n){ return n * n; },
    "O(n^3)":     function(n){ return n * n * n; },
    "O(2^n)":     function(n){ return Math.pow(2, Math.min(n, 60)); }
  };

  /* ---------------------------------------------------------- meters */
  requestAnimationFrame(function(){
    var bars = document.querySelectorAll("[data-fill]");
    for (var i = 0; i < bars.length; i++) bars[i].style.width = bars[i].getAttribute("data-fill");
  });

  /* ----------------------------------------------------------- chart */
  var plot = document.getElementById("plot");
  if (plot && D.scaling.length >= 2) {
    var W = 720, H = 300, M = { t: 16, r: 14, b: 34, l: 62 };
    var iw = W - M.l - M.r, ih = H - M.t - M.b;
    var series = "time", hoverIdx = -1;

    function values(){
      return D.scaling.map(function(p){ return series === "time" ? p.t : p.mem; });
    }
    function fmtTime(v){
      if (v >= 1) return v.toFixed(3) + " s";
      if (v >= 1e-3) return (v * 1e3).toFixed(2) + " ms";
      return (v * 1e6).toFixed(1) + " us";
    }
    function fmtBytes(v){
      var u = ["B","KB","MB","GB"], k = 0;
      while (v >= 1024 && k < u.length - 1) { v /= 1024; k++; }
      return (k ? v.toFixed(2) : v.toFixed(0)) + " " + u[k];
    }
    /* Axis ticks follow the selected series; the readout always shows both. */
    function fmt(v){ return series === "time" ? fmtTime(v) : fmtBytes(v); }
    function esc(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;"); }

    function render(){
      var ns = D.scaling.map(function(p){ return p.n; });
      var vs = values();
      var nMin = Math.min.apply(null, ns), nMax = Math.max.apply(null, ns);
      var vMax = Math.max.apply(null, vs) * 1.14 || 1;
      var x = function(n){ return M.l + (nMax === nMin ? iw / 2 : (n - nMin) / (nMax - nMin) * iw); };
      var y = function(v){ return M.t + ih - (v / vMax) * ih; };
      var s = [];

      s.push('<defs><linearGradient id="fillGrad" x1="0" y1="0" x2="0" y2="1">' +
             '<stop offset="0%" stop-color="#C9BFA6" stop-opacity=".20"/>' +
             '<stop offset="100%" stop-color="#C9BFA6" stop-opacity="0"/></linearGradient></defs>');

      for (var g = 0; g <= 4; g++) {
        var gy = M.t + (ih / 4) * g;
        s.push('<line class="grid-line" x1="' + M.l + '" y1="' + gy + '" x2="' + (W - M.r) + '" y2="' + gy + '"/>');
        s.push('<text class="tick" x="' + (M.l - 9) + '" y="' + (gy + 3) + '" text-anchor="end">' +
               esc(fmt(vMax * (1 - g / 4))) + '</text>');
      }
      s.push('<line class="axis-line" x1="' + M.l + '" y1="' + (M.t + ih) + '" x2="' + (W - M.r) +
             '" y2="' + (M.t + ih) + '"/>');

      /* fitted model curve, drawn behind the measured line */
      if (D.fit && BASIS[D.fit.label] && series === "time") {
        var f = BASIS[D.fit.label], seg = [];
        for (var i = 0; i <= 60; i++) {
          var nn = nMin + (nMax - nMin) * (i / 60);
          var pv = D.fit.a * f(nn) + D.fit.b;
          if (!isFinite(pv)) continue;
          seg.push((i ? "L" : "M") + x(nn).toFixed(1) + " " + y(Math.max(0, pv)).toFixed(1));
        }
        if (seg.length) s.push('<path class="fit-path" d="' + seg.join(" ") + '"/>');
      }

      var line = [], area = [];
      for (var j = 0; j < ns.length; j++) {
        var px = x(ns[j]).toFixed(1), py = y(vs[j]).toFixed(1);
        line.push((j ? "L" : "M") + px + " " + py);
        area.push((j ? "L" : "M") + px + " " + py);
      }
      area.push("L" + x(ns[ns.length - 1]).toFixed(1) + " " + (M.t + ih));
      area.push("L" + x(ns[0]).toFixed(1) + " " + (M.t + ih) + "Z");
      s.push('<path class="data-area" d="' + area.join(" ") + '"/>');
      s.push('<path class="data-path" d="' + line.join(" ") + '"/>');

      for (var k = 0; k < ns.length; k++) {
        var cx = x(ns[k]), cy = y(vs[k]);
        var last = k === ns.length - 1;
        s.push('<circle class="pt' + (last ? " pt-last" : "") + '" cx="' + cx.toFixed(1) +
               '" cy="' + cy.toFixed(1) + '" r="' + (k === hoverIdx ? 5 : 3.2) + '"/>');
        s.push('<text class="tick" x="' + cx.toFixed(1) + '" y="' + (M.t + ih + 16) +
               '" text-anchor="middle">' + esc(ns[k].toLocaleString()) + '</text>');
      }
      s.push('<text class="tick" x="' + (M.l + iw / 2) + '" y="' + (H - 4) +
             '" text-anchor="middle" style="letter-spacing:.14em">INPUT SIZE  n  (HARNESS_N)</text>');

      if (hoverIdx >= 0) {
        var hx = x(ns[hoverIdx]).toFixed(1);
        s.push('<line class="cross" x1="' + hx + '" y1="' + M.t + '" x2="' + hx + '" y2="' + (M.t + ih) + '"/>');
      }

      plot.innerHTML = s.join("");
      var out = document.getElementById("readout");
      if (hoverIdx >= 0) {
        var p = D.scaling[hoverIdx];
        var prev = hoverIdx > 0 ? D.scaling[hoverIdx - 1] : null;
        var growth = prev && prev.t > 0 ? (p.t / prev.t).toFixed(2) + "x vs n=" + prev.n.toLocaleString() : "baseline";
        out.innerHTML = "n <b>" + p.n.toLocaleString() + "</b>" +
                        "<span>wall <b>" + esc(fmtTime(p.t)) + "</b></span>" +
                        "<span>peak <b>" + esc(fmtBytes(p.mem)) + "</b></span>" +
                        "<span>growth <b>" + esc(growth) + "</b></span>";
      } else {
        out.innerHTML = D.fit
          ? 'Measured <b>' + esc(D.scaling.length) + ' sizes</b><span>best fit <b>' + esc(D.fit.label) +
            '</b> (R&#178; ' + D.fit.r2.toFixed(4) + ')</span><span>hover a point for detail</span>'
          : 'Hover a point for detail.';
      }
    }

    function nearest(evt){
      var r = plot.getBoundingClientRect();
      var px = (evt.clientX - r.left) / r.width * W;
      var ns = D.scaling.map(function(p){ return p.n; });
      var nMin = Math.min.apply(null, ns), nMax = Math.max.apply(null, ns);
      var best = -1, bestD = Infinity;
      for (var i = 0; i < ns.length; i++) {
        var xx = M.l + (nMax === nMin ? iw / 2 : (ns[i] - nMin) / (nMax - nMin) * iw);
        var d = Math.abs(xx - px);
        if (d < bestD) { bestD = d; best = i; }
      }
      return bestD < 46 ? best : -1;
    }
    plot.addEventListener("mousemove", function(e){
      var i = nearest(e);
      if (i !== hoverIdx) { hoverIdx = i; render(); }
    });
    plot.addEventListener("mouseleave", function(){ hoverIdx = -1; render(); });

    var tabs = document.querySelectorAll(".tab");
    for (var t = 0; t < tabs.length; t++) {
      tabs[t].addEventListener("click", function(){
        series = this.getAttribute("data-series");
        for (var q = 0; q < tabs.length; q++)
          tabs[q].setAttribute("aria-selected", String(tabs[q] === this));
        hoverIdx = -1; render();
      });
    }
    render();
  }

  /* -------------------------------------------------------- findings */
  var active = null;
  var btns = document.querySelectorAll(".fbtn");
  for (var b = 0; b < btns.length; b++) {
    btns[b].addEventListener("click", function(){
      var sev = this.getAttribute("data-sev");
      active = (active === sev) ? null : sev;
      for (var q = 0; q < btns.length; q++)
        btns[q].setAttribute("aria-pressed", String(btns[q].getAttribute("data-sev") === active));
      var rows = document.querySelectorAll(".find"), shown = 0;
      for (var r = 0; r < rows.length; r++) {
        var hit = !active || rows[r].getAttribute("data-sev") === active;
        rows[r].hidden = !hit;
        if (hit) shown++;
      }
      var none = document.getElementById("no-match");
      if (none) none.hidden = shown > 0;
    });
  }
})();
"""


# --------------------------------------------------------------------- helpers
def e(value) -> str:
    """HTML-escape any value."""
    return html.escape(str(value), quote=True)


def _chip(label, value, tone="") -> str:
    attr = ' data-tone="%s"' % e(tone) if tone else ""
    return '<span class="chip"%s><i class="dot"></i>%s <b>%s</b></span>' % (
        attr, e(label), e(value)
    )


def _meter(fraction: float, tone: str = "") -> str:
    pct = max(0.0, min(1.0, float(fraction))) * 100
    attr = ' data-tone="%s"' % e(tone) if tone else ""
    return '<div class="meter"><i%s data-fill="%.1f%%"></i></div>' % (attr, pct)


def _gauge(key, value, sub, fraction, tone="") -> str:
    return (
        '<div class="panel gauge"><div class="k">%s</div>'
        '<div class="v">%s</div><div class="s">%s</div>%s</div>'
    ) % (e(key), value, e(sub), _meter(fraction, tone))


def _split_value(text: str) -> str:
    """`12.40 ms` -> big number + small unit."""
    parts = str(text).rsplit(" ", 1)
    if len(parts) == 2:
        return "%s<small> %s</small>" % (e(parts[0]), e(parts[1]))
    return e(text)


# ------------------------------------------------------------------ sections
def _rail(r: BenchmarkReport) -> str:
    c = r.complexity
    tone = GRADE_TONE.get(r.grade, "warn")
    chips = [
        _chip("COMPLEXITY", c.verdict, "accent"),
        _chip("CONFIDENCE", c.confidence.upper(), CONFIDENCE_TONE.get(c.confidence, "")),
        _chip("STATUS", r.profile.status.upper(), "ok" if r.profile.ok else "crit"),
        _chip("FINDINGS", str(len(r.static.findings)),
              "crit" if r.static.worst_severity in ("critical", "high") else "warn"),
    ]
    return (
        '<header class="rail">'
        '<div><div class="eyebrow">py-benchmark-harness &middot; profiling run</div>'
        '<h1>%s</h1><div class="target">%s</div>'
        '<div class="chips" style="margin-top:12px">%s</div></div>'
        '<div class="sigil"><div class="grade" data-tone="%s">%s<small>%d/100</small></div>'
        '<div class="rail-meta"><div><b>generated</b> %s</div><div><b>python</b> %s</div>'
        '<div><b>platform</b> %s</div><div><b>harness</b> v%s</div>'
        '<div><b>duration</b> %s</div></div></div>'
        '</header>'
    ) % (
        e(r.target_name), e(r.target), "".join(chips),
        e(tone), e(r.grade), r.score,
        e(r.generated_at), e(r.python_version), e(r.platform), e(r.tool_version),
        e(seconds_human(r.duration)),
    )


def _gauges(r: BenchmarkReport) -> str:
    """Four headline tiles.

    Every meter encodes a real ratio. Where a budget was declared it shows
    consumption of that budget; otherwise it shows the most informative ratio
    available for that metric - never the value measured against itself.
    """
    p = r.profile

    def tone(frac):
        return "crit" if frac > 0.9 else ("warn" if frac > 0.7 else "ok")

    # 1. Wall time - budget consumption, else how much of it was CPU-bound.
    if r.budgets.get("time"):
        time_frac = p.wall_time / r.budgets["time"]
        time_note = "%.0f%% of the %s budget" % (
            time_frac * 100, seconds_human(r.budgets["time"]))
        time_tone = tone(time_frac)
    else:
        time_frac = (p.cpu_time / p.wall_time) if p.wall_time > 0 else 0.0
        time_note = "%.0f%% CPU-bound, %s off-CPU" % (
            time_frac * 100, seconds_human(max(0.0, p.wall_time - p.cpu_time)))
        time_tone = "ok"

    # 2. Peak memory - budget consumption, else how much survived to exit.
    if r.budgets.get("memory"):
        mem_frac = p.peak_memory / r.budgets["memory"]
        mem_note = "%.0f%% of the %s budget" % (
            mem_frac * 100, bytes_human(r.budgets["memory"]))
        mem_tone = tone(mem_frac)
    else:
        mem_frac = (p.current_memory / p.peak_memory) if p.peak_memory else 0.0
        mem_note = "%s still held at exit (%.0f%%)" % (
            bytes_human(p.current_memory), mem_frac * 100)
        mem_tone = "warn" if mem_frac > 0.75 else "ok"

    # 3. Call volume - how much of the profiled time was your code, not libraries.
    own_time = sum(f.tottime for f in p.hot_functions if f.is_target)
    own_frac = (own_time / p.profiled_time) if p.profiled_time > 0 else 0.0
    call_note = "%.0f%% of profiled time in %s" % (own_frac * 100, r.target_name)

    # 4. Findings - severity of the worst one.
    worst = (max(r.static.findings, key=lambda f: f.weight).severity
             if r.static.findings else "clean")
    sev_frac = {"critical": 1.0, "high": .8, "medium": .55, "low": .3,
                "info": .12, "clean": .06}.get(worst, .1)

    return '<div class="grid gauges">%s%s%s%s</div>' % (
        _gauge("Wall time", _split_value(seconds_human(p.wall_time)),
               time_note, time_frac, time_tone),
        _gauge("Peak memory", _split_value(bytes_human(p.peak_memory)),
               mem_note, mem_frac, mem_tone),
        _gauge("Function calls", _split_value(count_human(p.total_calls)),
               call_note, own_frac, "ok"),
        _gauge("Static findings", _split_value(str(len(r.static.findings))),
               "worst severity: %s" % worst, sev_frac,
               "crit" if worst in ("critical", "high") else
               ("warn" if worst == "medium" else "ok")),
    )


def _chart_panel(r: BenchmarkReport) -> str:
    if len(r.scaling) < 2:
        return (
            '<section class="panel"><div class="panel-head"><h2>Scaling sweep</h2></div>'
            '<p class="empty">No sweep was run. Pass <code>--scale</code> and read '
            '<code>HARNESS_N</code> in the target to plot growth against input size.</p>'
            '</section>'
        )
    return (
        '<section class="panel">'
        '<div class="panel-head"><h2>Growth curve</h2>'
        '<div class="chart-tabs" role="tablist">'
        '<button class="tab" role="tab" data-series="time" aria-selected="true">Wall time</button>'
        '<button class="tab" role="tab" data-series="mem" aria-selected="false">Peak memory</button>'
        '</div></div>'
        '<svg id="plot" viewBox="0 0 720 300" role="img" '
        'aria-label="Wall time plotted against input size"></svg>'
        '<div class="legend"><span><i></i>measured</span>'
        '<span><i class="dash"></i>fitted %s</span></div>'
        '<div class="readout" id="readout"></div>'
        '</section>'
    ) % e(r.complexity.empirical_estimate or "model")


def _complexity_panel(r: BenchmarkReport) -> str:
    c = r.complexity
    rows = "".join(
        '<tr><td class="name">%s</td><td class="n">%.4f</td>'
        '<td class="share"><i data-fill="%.1f%%"></i><span>%.0f%%</span></td></tr>'
        % (e(f.label), f.r_squared, f.r_squared * 100, f.r_squared * 100)
        for f in c.fits[:7]
    )
    fits_block = (
        '<h3 style="margin-top:18px">Candidate model fits</h3>'
        '<table class="tbl"><thead><tr><th>Model</th><th class="n">R&#178;</th>'
        '<th>Quality of fit</th></tr></thead><tbody>%s</tbody></table>' % rows
    ) if rows else ""

    rationale = "".join("<li>%s</li>" % e(line) for line in c.rationale)
    return (
        '<section class="panel">'
        '<div class="panel-head"><h2>Complexity</h2>'
        '<span class="note">AST + curve fit</span></div>'
        '<dl class="kv">'
        '<dt>Static</dt><dd>%s</dd>'
        '<dt>Empirical</dt><dd>%s</dd>'
        '<dt>Log-log slope</dt><dd>%s</dd>'
        '<dt>Loop depth</dt><dd>%d</dd>'
        '<dt>Agreement</dt><dd>%s</dd>'
        '<dt>Verdict</dt><dd style="color:var(--sand)">%s</dd>'
        '</dl><ul class="rationale">%s</ul>%s</section>'
    ) % (
        e(c.static_estimate),
        e(c.empirical_estimate or "not measured"),
        ("%.2f" % c.empirical_exponent) if c.empirical_exponent is not None else "&mdash;",
        r.static.max_loop_depth,
        e(c.agreement),
        e(c.verdict),
        rationale, fits_block,
    )


def _hotpath_panel(r: BenchmarkReport) -> str:
    rows = r.profile.hot_functions[:12]
    if not rows:
        return ""
    body = "".join(
        '<tr><td class="name%s">%s</td><td class="n">%s</td><td class="n">%s</td>'
        '<td class="n">%s</td><td class="share"><i data-fill="%.1f%%"></i>'
        '<span>%.1f%%</span></td></tr>'
        % (
            " own" if f.is_target else "",
            e(frame_label(f.filename, f.lineno, f.name)),
            e(count_human(f.ncalls)),
            e(seconds_human(f.tottime)),
            e(seconds_human(f.cumtime)),
            f.share * 100, f.share * 100,
        )
        for f in rows
    )
    return (
        '<section class="panel"><div class="panel-head"><h2>Hot path</h2>'
        '<span class="note">cProfile &middot; top %d by cumulative time &middot; '
        'brass = your file</span></div>'
        '<div class="scroll"><table class="tbl"><thead><tr><th>Frame</th>'
        '<th class="n">Calls</th><th class="n">tottime</th><th class="n">cumtime</th>'
        '<th>Share of total</th></tr></thead><tbody>%s</tbody></table></div></section>'
    ) % (len(rows), body)


def _alloc_panel(r: BenchmarkReport) -> str:
    sites = r.profile.alloc_sites[:8]
    if not sites:
        return ""
    biggest = max((s.size for s in sites), default=1) or 1
    body = "".join(
        '<tr><td class="name">%s:%d</td><td class="n">%s</td>'
        '<td class="share"><i data-fill="%.1f%%"></i><span>%s</span></td></tr>'
        % (e(short_path(s.filename)), s.lineno, e(count_human(s.count)),
           s.size / biggest * 100, e(bytes_human(s.size)))
        for s in sites
    )
    return (
        '<section class="panel"><div class="panel-head"><h2>Allocation sites</h2>'
        '<span class="note">tracemalloc</span></div>'
        '<div class="scroll"><table class="tbl"><thead><tr><th>Location</th>'
        '<th class="n">Blocks</th><th>Bytes held</th></tr></thead>'
        '<tbody>%s</tbody></table></div></section>'
    ) % body


def _static_panel(r: BenchmarkReport) -> str:
    s = r.static
    nests = "".join(
        '<tr><td class="n">%d</td><td class="name">line %d &middot; %s</td>'
        '<td class="name">%s</td></tr>'
        % (n.depth, n.lineno, e(n.scope), e(" &rsaquo; ".join(n.kinds)))
        for n in s.nests[:6]
    )
    nest_block = (
        '<h3 style="margin-top:18px">Deepest loop nests</h3>'
        '<table class="tbl"><thead><tr><th class="n">Depth</th><th>Location</th>'
        '<th>Nesting</th></tr></thead><tbody>%s</tbody></table>' % nests
    ) if nests else ""

    return (
        '<section class="panel"><div class="panel-head"><h2>Source shape</h2>'
        '<span class="note">AST &middot; no execution</span></div>'
        '<dl class="kv">'
        '<dt>Lines / SLOC</dt><dd>%d / %d</dd>'
        '<dt>Functions</dt><dd>%d</dd>'
        '<dt>Classes</dt><dd>%d</dd>'
        '<dt>Imports</dt><dd>%d</dd>'
        '<dt>Comprehensions</dt><dd>%d</dd>'
        '<dt>Max nest depth</dt><dd>%d</dd>'
        '<dt>Recursive fns</dt><dd>%s</dd>'
        '</dl>%s</section>'
    ) % (
        s.lines, s.sloc, s.functions, s.classes, s.imports, s.comprehensions,
        s.max_loop_depth,
        e(", ".join(s.recursive_functions) or "none"),
        nest_block,
    )


def _findings_panel(r: BenchmarkReport) -> str:
    s = r.static
    counts = s.counts_by_severity()
    filters = "".join(
        '<button class="fbtn" data-sev="%s" aria-pressed="false">%s %d</button>'
        % (sev, sev.upper(), counts[sev])
        for sev in reversed(SEVERITIES) if counts[sev]
    )
    if not s.findings:
        return (
            '<section class="panel"><div class="panel-head"><h2>Findings</h2></div>'
            '<p class="empty">No anti-patterns detected. Ten rules ran: nested loops, '
            'unused imports, quadratic membership, string concat in loop, nested '
            'comprehensions, range(len), mutable defaults, bare except, global mutation '
            'and unmemoised branching recursion.</p></section>'
        )

    cards = []
    for f in s.findings:
        snippet = ('<pre>%s</pre>' % e(f.snippet)) if f.snippet else ""
        hint = ('<p class="hint"><b>Fix</b>%s</p>' % e(f.hint)) if f.hint else ""
        cards.append(
            '<article class="find" data-sev="%s"><div class="stripe"></div>'
            '<div class="find-body"><div class="find-head">'
            '<span class="sev sev-%s">%s</span><code>%s</code>'
            '<span class="loc">line %d &middot; col %d &middot; %s</span></div>'
            '<p class="find-msg">%s</p>%s%s</div></article>'
            % (e(f.severity), e(f.severity), e(f.severity.upper()), e(f.code),
               f.lineno, f.col, e(f.scope), e(f.message), snippet, hint)
        )

    return (
        '<section class="panel"><div class="panel-head"><h2>Findings</h2>'
        '<div class="filters">%s</div></div>'
        '<div class="finds">%s</div>'
        '<p class="empty" id="no-match" hidden>No findings at that severity.</p>'
        '</section>'
    ) % (filters, "".join(cards))


def _io_panel(r: BenchmarkReport) -> str:
    blocks = []
    if r.profile.stdout.strip():
        blocks.append(
            '<details><summary>Captured stdout</summary><pre>%s</pre></details>'
            % e(r.profile.stdout.strip()[:8000])
        )
    if r.profile.stderr.strip():
        blocks.append(
            '<details open><summary>Captured stderr</summary><pre>%s</pre></details>'
            % e(r.profile.stderr.strip()[:8000])
        )
    if r.profile.traceback.strip():
        blocks.append(
            '<details open><summary>Traceback</summary><pre>%s</pre></details>'
            % e(r.profile.traceback.strip())
        )
    if not blocks:
        return ""
    return ('<section class="panel"><div class="panel-head"><h2>Captured output</h2>'
            '<span class="note">from the profiled subprocess</span></div>%s</section>'
            % "".join(blocks))


# ------------------------------------------------------------------- assembly
def _payload(r: BenchmarkReport) -> str:
    best = r.complexity.fits[0] if r.complexity.fits else None
    chosen = next(
        (f for f in r.complexity.fits if f.label == r.complexity.empirical_estimate),
        best,
    )
    data = {
        "scaling": [
            {"n": p.n, "t": p.wall_time, "mem": p.peak_memory}
            for p in r.scaling if p.status == "ok"
        ],
        "fit": (
            {"label": chosen.label, "a": chosen.coefficient,
             "b": chosen.intercept, "r2": chosen.r_squared}
            if chosen and chosen.label in BASIS else None
        ),
    }
    return json.dumps(data).replace("</", "<\\/")


def render_html(report: BenchmarkReport, standalone: bool = True) -> str:
    """Render the dashboard.

    ``standalone=True`` emits a complete document for ``report.html``.
    ``standalone=False`` emits a head-less fragment (title + style + content)
    for embedding in a host that supplies its own document skeleton.
    """
    banner = ""
    if not report.profile.ok:
        banner = (
            '<div class="banner">Execution %s &mdash; %s. Runtime metrics below are '
            'partial; static analysis is unaffected.</div>'
            % (e(report.profile.status), e(report.profile.error or "no detail"))
        )

    body = (
        '<div class="wrap">'
        + _rail(report)
        + banner
        + _gauges(report)
        + '<div class="grid split">'
        + _chart_panel(report)
        + _complexity_panel(report)
        + '</div>'
        + '<div class="grid" style="margin-top:14px">'
        + _hotpath_panel(report)
        + '</div>'
        + '<div class="grid split" style="margin-top:14px">'
        + _static_panel(report)
        + _alloc_panel(report)
        + '</div>'
        + '<div class="grid" style="margin-top:14px">'
        + _findings_panel(report)
        + _io_panel(report)
        + '</div>'
        + '<footer class="foot"><span>%s</span><span>%s</span>'
          '<span>no external assets &middot; open offline</span></footer>' % (
              e("py-benchmark-harness %s  ::  %s" % (report.tool_version, report.command)),
              e(report.generated_at),
          )
        + '</div>'
        + '<script>window.__PBH__=%s;</script>' % _payload(report)
        + '<script>%s</script>' % JS
    )

    title = "Profile Report %s" % report.target_name
    head = '<title>%s</title><style>%s</style>' % (e(title), CSS)

    if not standalone:
        return head + body
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="generator" content="py-benchmark-harness %s">'
        '%s</head><body>%s</body></html>'
    ) % (e(report.tool_version), head, body)
