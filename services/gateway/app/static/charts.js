// Small chart set for the operations console: stat tile, line, bar, table. No library, so the content policy stays strict.
const SVG = "http://www.w3.org/2000/svg";
const MAX_SERIES = 8;
const colours = new Map(); // colour follows the entity across all panels, never its rank

export function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k in e && k !== "list" && typeof v !== "string") e[k] = v;
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k === "className" ? "class" : k, v);
  }
  e.append(...kids.flat(3).filter((x) => x !== null && x !== undefined && x !== false));
  return e;
}
const s = (tag, attrs, text) => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};
export const fmt = (v) => typeof v !== "number" ? String(v ?? "–") : Math.abs(v) >= 10000
  ? Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v)
  : Intl.NumberFormat("en", { maximumFractionDigits: v !== 0 && Math.abs(v) < 0.1 ? 5 : 2 }).format(v);
const isTime = (v) => typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v);
const clock = (t, long) => new Date(t).toLocaleString("en-GB", long ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
const cell = (v) => isTime(v) ? clock(v, true) : fmt(v);

function colour(name) {
  if (!colours.has(name)) colours.set(name, `var(--s${(colours.size % MAX_SERIES) + 1})`);
  return colours.get(name);
}

const tip = document.getElementById("tip");
function showTip(ev, ...content) {
  tip.replaceChildren(...content.flat());
  tip.style.display = "block";
  const w = tip.offsetWidth, hh = tip.offsetHeight;
  tip.style.left = Math.min(ev.clientX + 14, innerWidth - w - 8) + "px";
  tip.style.top = Math.max(8, Math.min(ev.clientY + 14, innerHeight - hh - 8)) + "px";
}
const hideTip = () => { tip.style.display = "none"; };

export function table(cols, rows) {
  const num = cols.map((_, i) => rows.length > 0 && rows.every((r) => typeof r[i] === "number"));
  return h("div", { className: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, cols.map((c, i) => h("th", { className: num[i] ? "num" : "" }, c.replaceAll("_", " "))))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((v, i) => h("td", { className: num[i] ? "num" : "" }, cell(v))))))));
}

function nice(max) {
  if (!(max > 0)) return 1;
  const p = 10 ** Math.floor(Math.log10(max));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= max);
}

function line(p) {
  const named = p.columns.length > 2, v = p.columns.length - 1;
  const groups = new Map();
  for (const r of p.rows) {
    if (!isTime(r[0])) continue;
    const k = named ? String(r[1] || "(none)") : p.title;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push([Date.parse(r[0]), Number(r[v]) || 0]);
  }
  let series = [...groups].map(([name, pts]) => ({ name, pts: pts.sort((a, b) => a[0] - b[0]), total: pts.reduce((a, b) => a + b[1], 0) }))
    .sort((a, b) => b.total - a.total);
  const hidden = series.length - MAX_SERIES;
  series = series.slice(0, MAX_SERIES);
  const used = new Set();
  for (const x of series) { // within one panel two series never share a colour
    let c = named ? colour(x.name) : "var(--s1)";
    for (let i = 1; used.has(c) && i <= MAX_SERIES; i++) c = `var(--s${i})`;
    used.add(c); x.c = c;
  }
  const W = p.wide ? 1100 : 520, H = 190, L = 44, R = 12, T = 10, B = 22;
  const all = series.flatMap((x) => x.pts), xs = [...new Set(all.map((a) => a[0]))].sort((a, b) => a - b);
  const x0 = xs[0], x1 = xs.at(-1), top = nice(Math.max(...all.map((a) => a[1])));
  const X = (t) => x1 === x0 ? (L + W - R) / 2 : L + (t - x0) / (x1 - x0) * (W - L - R), Y = (y) => H - B - y / top * (H - T - B);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": p.title });
  for (const f of [0, 0.5, 1]) {
    svg.append(s("line", { x1: L, x2: W - R, y1: Y(top * f), y2: Y(top * f), class: "gridline" }), s("text", { x: L - 6, y: Y(top * f) + 4, "text-anchor": "end" }, fmt(top * f)));
  }
  const long = x1 - x0 > 864e5, ticks = x1 === x0 ? [x0] : [x0, (x0 + x1) / 2, x1];
  ticks.forEach((t, i) => svg.append(s("text", { x: X(t), y: H - 5, "text-anchor": ticks.length === 1 ? "middle" : ["start", "middle", "end"][i] }, clock(t, long))));
  for (const q of series) {
    if (q.pts.length > 1) svg.append(s("path", { d: "M" + q.pts.map(([t, y]) => `${X(t).toFixed(1)},${Y(y).toFixed(1)}`).join("L"), fill: "none", style: `stroke:${q.c}`, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const [t, y] = q.pts.at(-1);
    svg.append(s("circle", { cx: X(t), cy: Y(y), r: 4, style: `fill:${q.c};stroke:var(--surface)`, "stroke-width": 2 }));
  }
  const cross = s("line", { y1: T, y2: H - B, style: "stroke:var(--ink-2)", visibility: "hidden" });
  const hit = s("rect", { x: L, y: 0, width: W - L - R, height: H, fill: "transparent" });
  hit.addEventListener("pointermove", (ev) => {
    const px = (ev.clientX - svg.getBoundingClientRect().left) * W / svg.getBoundingClientRect().width;
    const t = xs.reduce((a, b) => Math.abs(X(b) - px) < Math.abs(X(a) - px) ? b : a);
    cross.setAttribute("x1", X(t)); cross.setAttribute("x2", X(t)); cross.setAttribute("visibility", "visible");
    showTip(ev, h("b", {}, clock(t, true)), series.map((q) => [q, q.pts.find((a) => a[0] === t)]).filter((a) => a[1])
      .map(([q, a]) => h("div", {}, h("span", { className: "key", style: `background:${q.c}` }), `${q.name}: ${fmt(a[1])} ${p.unit || ""}`)));
  });
  hit.addEventListener("pointerleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); });
  svg.append(cross, hit);
  const legend = series.length > 1 || named ? h("div", { className: "legend" }, series.map((q) => h("span", {}, h("span", { className: "key", style: `background:${q.c}` }), q.name)),
    hidden > 0 && h("span", {}, `+ ${hidden} more in the table`)) : null;
  return [svg, legend];
}

function bars(p) {
  const v = p.columns.length - 1, rows = p.rows.slice(0, 12), max = Math.max(...rows.map((r) => Number(r[v]) || 0), p.unit === "%" ? 100 : 0) || 1;
  return h("div", { className: "bars" }, rows.map((r) => [h("div", { className: "name" }, String(r[0] || "(none)").replaceAll("_", " ")),
    h("div", { className: "track", onpointermove: (e) => showTip(e, `${r[0]}: ${fmt(r[v])} ${p.unit || ""}`), onpointerleave: hideTip },
      h("div", { className: "bar", style: `width:${(Number(r[v]) || 0) / max * 78}%` }), `${fmt(r[v])}${p.unit === "%" ? "%" : ""}`)]));
}

function tile(p) {
  const v = p.rows[0]?.[p.columns.length - 1], none = v === null || v === undefined || v === "NaN";
  const ok = p.target && !none && (p.target.op === ">=" ? v >= p.target.value : v <= p.target.value);
  return [h("div", { className: "value" }, none ? "–" : fmt(v), !none && p.unit && h("span", {}, p.unit)),
    p.target && !none && h("span", { className: `tag ${ok ? "good" : "crit"}` }, ok ? "✓ met" : "✕ not met", ` · target ${p.target.op === ">=" ? "at least" : "at most"} ${p.target.value}${p.unit || ""}`)];
}

export function panel(p) {
  const head = [h("h3", {}, p.title + (p.unit && p.viz !== "tile" ? ` (${p.unit})` : "")), p.help && h("p", { className: "help" }, p.help)];
  let body;
  if (p.error) body = h("p", { className: "muted" }, "Could not load: " + p.error);
  else if (p.viz === "tile") body = tile(p);
  else if (!p.rows.length) body = h("p", { className: "muted" }, "No data in this period");
  else if (p.viz === "table") body = table(p.columns, p.rows);
  else body = [p.viz === "line" ? line(p) : bars(p), h("details", {}, h("summary", {}, "Show as table"), table(p.columns, p.rows.slice(0, 200)))];
  return h("section", { className: `panel ${p.viz === "tile" ? "tile" : p.wide ? "wide" : ""}` }, head, body);
}
