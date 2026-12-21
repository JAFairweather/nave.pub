"use strict";
const TZ = "America/Costa_Rica";
let HOURS = 24;
let CFG = null;
let charts = [];
let lastTagVals = {};

const $ = (id) => document.getElementById(id);
const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
const api = (p) => fetch(p, { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error(p + " " + r.status); return r.json(); });
const fmtTime = (ts, withDate) => new Date(ts * 1000).toLocaleString("en-GB", {
  timeZone: TZ, hour: "2-digit", minute: "2-digit", ...(withDate ? { day: "numeric", month: "short" } : {}) });
const fmtAgo = (s) => s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${(s / 3600).toFixed(1)} h ago` : `${Math.round(s / 86400)} days ago`;
const fmtDur = (h) => h < 1 ? `${Math.round(h * 60)} min` : `${h.toFixed(1)} h`;
const width = (el) => Math.max(280, el.clientWidth || el.parentElement.clientWidth - 28);

function baseOpts(el, height, yRange, yLabel) {
  const grid = { stroke: css("--grid"), width: 1 };
  const axis = { stroke: css("--ink-2"), grid, ticks: { stroke: css("--axis"), width: 1 }, font: "11px 'Bricolage Grotesque', system-ui" };
  return {
    width: width(el), height,
    tzDate: (ts) => uPlot.tzDate(new Date(ts * 1000), TZ),
    cursor: { points: { size: 8 } },
    scales: { x: { time: true }, y: yRange ? { range: yRange } : { auto: true } },
    axes: [{ ...axis }, { ...axis, label: yLabel || "", labelFont: "11px system-ui", size: 48 }],
    legend: { live: true },
    series: [{ value: (u, v) => v == null ? "–" : fmtTime(v, HOURS > 24) }],
  };
}

function mount(el, opts, data) {
  const u = new uPlot(opts, data, el);
  charts.push(u);
  return u;
}

function empty(el, msg) { el.innerHTML = `<div class="empty">${msg}</div>`; }

const stepped = () => uPlot.paths.stepped({ align: 1 });
const bars = () => uPlot.paths.bars({ size: [0.7, 40], radius: 0.15 });

// ---------------------------------------------------------------- raw trends
async function drawTrends() {
  const pumpTag = CFG.pump?.tag || "Q1";
  const dig = (CFG.charts?.digital || []).filter((t) => t !== pumpTag);
  const ana = CFG.charts?.analog || [];
  const pts = Math.min(1500, Math.round(width($("c-pump")) * 1.5));
  const s = await api(`/api/series?tags=${[pumpTag, ...dig, ...ana].join(",")}&hours=${HOURS}&points=${pts}`);
  const label = (t) => CFG.tags?.[t]?.label || t;

  $("pump-title").textContent = `Pump state (${pumpTag}: ${label(pumpTag)})`;
  const p = s.series[pumpTag] || [];
  const el = $("c-pump"); el.innerHTML = "";
  if (!p.length) empty(el, "No data in this range yet.");
  else {
    const o = baseOpts(el, 160, [0, 1.05], "on fraction");
    o.series.push({ label: "Pump on", stroke: css("--s1"), fill: css("--s1") + "33", width: 2, paths: stepped(),
      value: (u, v) => v == null ? "–" : v >= 0.999 ? "on" : v <= 0.001 ? "off" : `${Math.round(v * 100)} % on` });
    o.axes[1].values = (u, sp) => sp.map((v) => (v === 0 ? "off" : v === 1 ? "on" : ""));
    o.axes[1].splits = () => [0, 1];
    mount(el, o, [p.map((r) => r[0]), p.map((r) => r[1])]);
  }

  const del = $("c-digital"); del.innerHTML = "";
  if (!dig.length) empty(del, "No digital tags configured in tags.yaml (charts.digital).");
  for (const t of dig) {
    const d = s.series[t] || [];
    const box = document.createElement("div");
    box.innerHTML = `<p class="lane-label">${t} · ${label(t)}</p>`;
    del.appendChild(box);
    if (!d.length) { box.insertAdjacentHTML("beforeend", `<div class="empty">no data</div>`); continue; }
    const o = baseOpts(del, 80, [0, 1.1]);
    o.legend = { show: false };
    o.axes[1].values = (u, sp) => sp.map((v) => (v === 0 ? "0" : v === 1 ? "1" : ""));
    o.axes[1].splits = () => [0, 1];
    o.series.push({ label: t, stroke: css("--s3"), fill: css("--s3") + "33", width: 2, paths: stepped() });
    mount(box, o, [d.map((r) => r[0]), d.map((r) => r[1])]);
  }

  const ael = $("c-analog"); ael.innerHTML = "";
  if (!ana.length) empty(ael, "No analog tags configured in tags.yaml (charts.analog).");
  for (const t of ana) {
    const d = s.series[t] || [];
    const unit = CFG.tags?.[t]?.unit || "";
    const box = document.createElement("div");
    box.innerHTML = `<p class="lane-label">${t} · ${label(t)}${unit ? ` (${unit})` : ""}</p>`;
    ael.appendChild(box);
    if (!d.length) { box.insertAdjacentHTML("beforeend", `<div class="empty">no data</div>`); continue; }
    const o = baseOpts(ael, 150, null, unit);
    o.series.push({ label: t, stroke: css("--s2"), width: 2, value: (u, v) => v == null ? "–" : `${(+v).toFixed(2)} ${unit}` });
    mount(box, o, [d.map((r) => r[0]), d.map((r) => r[1])]);
  }
}

// ---------------------------------------------------------------- daily
function barChart(el, x, y, label, unit, color, extra) {
  el.innerHTML = "";
  const o = baseOpts(el, 200, [0, null], unit);
  o.scales.x = { time: true };
  o.series[0].value = (u, v) => v == null ? "–" : new Date(v * 1000).toLocaleDateString("en-GB", { timeZone: TZ, day: "numeric", month: "short" });
  o.axes[0].values = (u, sp) => sp.map((v) => new Date(v * 1000).toLocaleDateString("en-GB", { timeZone: TZ, day: "numeric", month: "short" }));
  o.series.push({ label, stroke: color, fill: color, width: 0, paths: bars(), points: { show: false },
    value: (u, v) => v == null ? "–" : `${(+v).toFixed(unit === "starts" ? 0 : 1)} ${unit}` });
  const data = [x, y];
  if (extra) { o.series.push(extra.series); data.push(extra.data); }
  mount(el, o, data);
}

async function drawDaily() {
  const days = Math.max(7, Math.ceil(HOURS / 24));
  const d = await api(`/api/daily?days=${days}`);
  const x = d.map((r) => Date.parse(r.date + "T12:00:00-06:00") / 1000);
  const known = (r, v) => (r.coverage > 0 ? v : null);
  const p = CFG.pump || {};
  $("daily-note").textContent = `Volume and energy are estimates: pump hours × ${p.flow_m3h ?? "?"} m³/h and × ${p.power_kw ?? "?"} kW (set in tags.yaml). Days with incomplete data show their coverage in the table.`;
  barChart($("c-hours"), x, d.map((r) => known(r, r.run_h)), "Pump hours", "h", css("--s1"));
  const base = CFG.baseline_kwh_day;
  barChart($("c-kwh"), x, d.map((r) => known(r, r.est_kwh)), "Est. kWh", "kWh", css("--s2"),
    base ? { series: { label: `ICE meter avg May–Sep (${base})`, stroke: css("--ink-2"), width: 2, dash: [6, 4], points: { show: false } },
             data: x.map(() => base) } : null);
  barChart($("c-starts"), x, d.map((r) => known(r, r.starts)), "Starts", "starts", css("--s3"));
  barChart($("c-m3"), x, d.map((r) => known(r, r.est_m3)), "Est. m³", "m³", css("--s6"));

  $("tbl-daily").innerHTML = `<tr><th>Date</th><th class="num">Data coverage</th><th class="num">Pump h</th><th class="num">Starts</th><th class="num">Longest run h</th><th class="num">Est. m³</th><th class="num">Est. kWh</th></tr>` +
    d.slice().reverse().map((r) => `<tr><td>${r.date}</td><td class="num">${Math.round(r.coverage * 100)} %</td><td class="num">${r.run_h.toFixed(1)}</td><td class="num">${r.starts}</td><td class="num">${r.longest_run_h.toFixed(1)}</td><td class="num">${r.est_m3}</td><td class="num">${r.est_kwh}</td></tr>`).join("");
  const today = d[d.length - 1];
  $("t-hours").textContent = today ? today.run_h.toFixed(1) : "–";
  $("t-hours-s").textContent = today ? `${Math.round(today.coverage * 100)} % of today so far covered` : "";
  $("t-starts").textContent = today ? today.starts : "–";
  $("t-kwh").textContent = today ? Math.round(today.est_kwh) : "–";
  $("t-kwh-s").textContent = base ? `meter baseline ${base}/day` : "";
}

// ---------------------------------------------------------------- status + tables
async function drawStatus() {
  const s = await api("/api/status");
  const now = s.now;
  const age = s.last_received ? now - s.last_received : null;
  $("sub").textContent = s.last_sample_ts ? `Last sample ${fmtTime(s.last_sample_ts, true)} (${fmtAgo(now - s.last_sample_ts)})` : "No data received yet.";

  let link;
  if (age == null) link = ["off", "No data yet", "waiting for the pump house"];
  else if (age > 15 * 60) link = ["critical", "Offline", `nothing for ${fmtAgo(age).replace(" ago", "")}`];
  else if (!s.logo_ok) link = ["warning", "LOGO silent", "Pi online, controller not answering"];
  else link = ["good", "Live", `updated ${fmtAgo(age)}`];
  $("t-link").innerHTML = `<span class="badge"><span class="dot ${link[0]}"></span>${link[1]}</span>`;
  $("t-link-s").textContent = link[2];

  const stale = age == null || age > 15 * 60 || !s.logo_ok;
  const on = s.pump_on;
  $("t-pump").innerHTML = stale ? `<span class="badge"><span class="dot off"></span>Unknown</span>`
    : `<span class="badge"><span class="dot ${on ? "good" : "off"}"></span>${on ? "Running" : "Stopped"}</span>`;
  document.body.dataset.pump = stale ? "unknown" : on ? "on" : "off";  // drives the header pipe animation
  $("t-pump-s").textContent = s.pump_since ? `since ${fmtTime(s.pump_since, true)} (${fmtDur((now - s.pump_since) / 3600)})` : "";

  $("tbl-tags").innerHTML = `<tr><th>Tag</th><th>Meaning (tags.yaml)</th><th class="num">Raw</th><th class="num">Value</th><th>Unit</th></tr>` +
    s.values.map((v) => {
      const changed = lastTagVals[v.tag] !== undefined && lastTagVals[v.tag] !== v.raw;
      lastTagVals[v.tag] = v.raw;
      return `<tr class="${changed ? "flash" : ""}"><td>${v.tag}</td><td>${v.label || ""}</td><td class="num">${v.raw}</td><td class="num">${v.value == null ? "" : +(+v.value).toFixed(3)}</td><td>${v.unit || ""}</td></tr>`;
    }).join("");
}

async function drawRuns() {
  const r = await api(`/api/runs?days=${Math.max(1, HOURS / 24)}`);
  $("tbl-runs").innerHTML = r.length
    ? `<tr><th>Start</th><th>End</th><th class="num">Duration</th></tr>` + r.slice(0, 200).map((x) =>
      `<tr><td>${fmtTime(x.start, true)}</td><td>${x.end ? fmtTime(x.end, true) + (x.end_known ? "" : " (data gap)") : "running"}</td><td class="num">${fmtDur(x.hours)}</td></tr>`).join("")
    : `<tr><td class="empty">No pump runs in this range.</td></tr>`;
}

async function refresh(full) {
  try {
    if (!CFG) CFG = await api("/api/config");
    await drawStatus();
    if (full) {
      charts.forEach((c) => c.destroy()); charts = [];
      await Promise.all([drawTrends(), drawDaily(), drawRuns()]);
    }
  } catch (e) {
    $("sub").textContent = "Could not reach the server: " + e.message;
  }
}

document.querySelectorAll(".range button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".range button").forEach((x) => x.classList.toggle("on", x === b));
  HOURS = +b.dataset.h;
  $("csv").href = `/api/export.csv?hours=${HOURS}`;
  refresh(true);
}));
let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => refresh(true), 300); });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => refresh(true));
refresh(true);
let tick = 0;
setInterval(() => refresh(++tick % 4 === 0), 30000); // status every 30 s, charts every 2 min
