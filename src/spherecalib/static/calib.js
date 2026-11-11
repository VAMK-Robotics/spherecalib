"use strict";

const S = { cfg: null, ds: null, result: null, excluded: new Set() };
const $ = id => document.getElementById(id);
const FLAG_TEXT = {
  outlier: "outlier", rod_contact: "rod contact?", far_from_approx: "far from approx.",
  tcp_mismatch: "TCP mismatch", invalid_quaternion: "bad quaternion",
};
const PLOT_CFG = { responsive: true, displaylogo: false };

// ------------------------------------------------------------------ config
async function saveConfig(partial) {
  try {
    S.cfg = await api("PUT", "/api/config", partial);
    updateRadiusNote();
  } catch (e) { toast("Could not save setting: " + e.message, "error"); throw e; }
}

function xyzValues(id) {
  const vals = [...$(id).querySelectorAll("input")].map(i => i.value === "" ? null : Number(i.value));
  return vals.some(v => v === null || Number.isNaN(v)) ? null : vals;
}

function setXyz(id, v) {
  $(id).querySelectorAll("input").forEach((inp, i) => { inp.value = v ? +Number(v[i]).toFixed(4) : ""; });
}

function currentMode() {
  return document.querySelector("input[name=mode]:checked").value;
}

function updateRadiusNote() {
  const sp = S.cfg.sphere;
  const nominal = sp.diameter_mm / 2 + sp.probe_tip_diameter_mm / 2;
  const eff = sp.effective_radius_mm || nominal;
  $("radiusNote").textContent = $("radiusMode").value === "fixed"
    ? `TCP-to-centre distance at contact: ${fmt(eff)} mm` +
      (sp.effective_radius_mm ? " (stored effective radius)" : ` (Ø${sp.diameter_mm}/2 + Ø${sp.probe_tip_diameter_mm}/2)`)
    : `Radius is fitted (nominal ${fmt(nominal)} mm).` + (currentMode() !== "locate"
      ? " Not recommended for TCP correction: the radius is coupled with the TCP along the stylus." : "");
}

function updateModeUi() {
  const m = currentMode();
  $("knownBox").style.display = m === "locate" ? "none" : "";
  $("knownHint").textContent = m === "both" ? "(optional, for comparison)" : "(required)";
}

async function initConfig() {
  S.cfg = await api("GET", "/api/config");
  setXyz("approx", S.cfg.sphere.approx_center);
  setXyz("known", S.cfg.sphere.known_center);
  $("tipD").value = S.cfg.sphere.probe_tip_diameter_mm;
  $("radiusMode").value = S.cfg.gui.radius_mode;
  $("robust").checked = S.cfg.gui.robust_loss;
  const modeInput = document.querySelector(`input[name=mode][value="${S.cfg.gui.mode}"]`)
    || document.querySelector("input[name=mode]");
  modeInput.checked = true;
  updateModeUi();
  updateRadiusNote();
}

const onApproxChange = debounce(async () => {
  const v = xyzValues("approx");
  if (!v) return;
  await saveConfig({ sphere: { approx_center: v } });
  if (S.ds) await reprocess();
}, 600);

const onKnownChange = debounce(async () => {
  const v = xyzValues("known");
  const empty = [...$("known").querySelectorAll("input")].every(i => i.value === "");
  if (!v && !empty) return;
  await saveConfig({ sphere: { known_center: v } });
  autoRecalc();
}, 600);

const onTipChange = debounce(async () => {
  const v = Number($("tipD").value);
  if ($("tipD").value === "" || v < 0) return;
  await saveConfig({ sphere: { probe_tip_diameter_mm: v } });
  if (S.ds) await reprocess();
}, 600);

$("approx").addEventListener("input", onApproxChange);
$("known").addEventListener("input", onKnownChange);
$("tipD").addEventListener("input", onTipChange);
document.querySelectorAll("input[name=mode]").forEach(r => r.addEventListener("change", async () => {
  updateModeUi();
  updateRadiusNote();
  await saveConfig({ gui: { mode: currentMode() } });
  autoRecalc();
}));
$("radiusMode").addEventListener("change", async () => {
  await saveConfig({ gui: { radius_mode: $("radiusMode").value } });
  autoRecalc();
});
$("robust").addEventListener("change", async () => {
  await saveConfig({ gui: { robust_loss: $("robust").checked } });
  autoRecalc();
});

// -------------------------------------------------------------------- data
function setDataset(ds, keepExclusions = false) {
  S.ds = ds;
  if (!keepExclusions) S.excluded = new Set(ds.default_excluded);
  ["btnCalc", "btnExclFlagged", "btnInclAll"].forEach(id => ($(id).disabled = false));
  renderData();
}

function renderData() {
  const ds = S.ds;
  const ci = ds.controller_info || {};
  $("connInfo").textContent = `${ci.name || "controller"}${ci.rwversion ? " · RW " + ci.rwversion : ""} · ` +
    `read ${ds.read_time.replace("T", " ")}`;
  const td = ds.tooldata;
  $("dataSummary").innerHTML = `
    <dt>Source</dt><dd>${esc(ds.source)}</dd>
    <dt>Touches</dt><dd>${ds.count} valid, ${ds.empty_count} empty</dd>
    <dt>Recorded TCP</dt><dd>${fmtVec(ds.current_tcp)}</dd>
    <dt>TCP spread</dt><dd>${ds.tcp_spread_mm == null ? "–" : fmt(ds.tcp_spread_mm, 4) + " mm"}</dd>
    <dt>tooldata</dt><dd>${td ? fmtVec(td.trans) : '<span class="muted">' + esc(ds.tooldata_error || "not read") + "</span>"}</dd>
    ${ds.demo_truth ? `<dt>Demo truth</dt><dd>centre ${fmtVec(ds.demo_truth.center)}<br>TCP ${fmtVec(ds.demo_truth.tcp)}</dd>` : ""}`;
  $("dataWarnings").innerHTML = ds.warnings.map(w => `<li>${esc(w)}</li>`).join("");
  if (!S.result) { renderResult(); }
  renderPlots();
}

async function reprocess() {
  try {
    const ds = await api("POST", "/api/data/reprocess");
    setDataset(ds);
    autoRecalc();
  } catch (e) { toast(e.message, "error"); }
}

$("btnRead").addEventListener("click", e => withBusy(e.target, async () => {
  const ds = await api("POST", "/api/data/read");
  S.result = null;
  setDataset(ds);
  toast(`Read ${ds.count} touches from the controller`, "ok");
}));

$("btnDemo").addEventListener("click", e => withBusy(e.target, async () => {
  const ds = await api("POST", "/api/data/demo", {});
  S.result = null;
  setDataset(ds);
  toast("Synthetic demo data generated (true TCP differs from recorded TCP by a known offset)");
}));

// -------------------------------------------------------------- calculate
async function calculate() {
  const body = {
    mode: currentMode(),
    radius_mode: $("radiusMode").value,
    robust: $("robust").checked,
    excluded: [...S.excluded].sort((a, b) => a - b),
  };
  S.result = await api("POST", "/api/calc", body);
  renderResult();
  renderPlots();
}

const autoRecalc = debounce(() => {
  if (S.ds && S.result) calculate().catch(e => { S.result = null; renderResult(); renderPlots(); toast(e.message, "error"); });
}, 250);

$("btnCalc").addEventListener("click", e => withBusy(e.target, calculate));
$("btnExclFlagged").addEventListener("click", () => {
  const touches = S.result ? S.result.touches : S.ds.touches;
  touches.filter(t => t.flags.length).forEach(t => S.excluded.add(t.index));
  S.result ? autoRecalc() : renderPlots();
});
$("btnInclAll").addEventListener("click", () => {
  S.excluded.clear();
  S.result ? autoRecalc() : renderPlots();
});

function toggleTouch(index) {
  S.excluded.has(index) ? S.excluded.delete(index) : S.excluded.add(index);
  if (S.result) autoRecalc(); else renderPlots();
}

// ----------------------------------------------------------------- result
function copyButton(text) {
  const id = "c" + Math.random().toString(36).slice(2);
  setTimeout(() => {
    const b = document.getElementById(id);
    if (b) b.onclick = () => copyText(text);
  });
  return `<button class="small" id="${id}">Copy</button>`;
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand("copy"); ta.remove();
  }
  toast("Copied to clipboard", "ok");
}

function pm(v, s, d = 3) {
  return v.map((x, i) => `${fmt(x, d)}${s ? ` <span class="muted">±${fmt(s[i], 3)}</span>` : ""}`).join(", ");
}

function renderResult() {
  const r = S.result;
  if (!r) {
    $("resultStatus").innerHTML = "";
    $("resultBody").className = "placeholder";
    $("resultBody").innerHTML = S.ds ? "Press Calculate" : "No result yet";
    return;
  }
  $("resultStatus").innerHTML = `<span class="status ${r.status}">${r.status}</span>`;
  const f = r.fit, cov = r.coverage;
  let html = "";
  html += `<ul class="warnings">${r.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul><dl class="kv">`;
  if (r.mode !== "tcp") {
    html += `<dt>Sphere centre</dt><dd>[${pm(r.center, r.center_sigma)}]</dd>`;
  } else {
    html += `<dt>Sphere centre</dt><dd>${fmtVec(r.center)} <span class="muted">(known)</span></dd>`;
  }
  if (r.center_vs_approx_mm != null) html += `<dt>vs. approx.</dt><dd>${fmt(r.center_vs_approx_mm)} mm</dd>`;
  if (r.center_vs_known_mm != null) html += `<dt>vs. known</dt><dd>${fmt(r.center_vs_known_mm)} mm ${fmtVec(r.center_vs_known)}</dd>`;
  if (r.tcp) {
    html += `<dt>Current TCP</dt><dd>${fmtVec(r.tcp_current)} <span class="muted">(${r.tcp_current_source})</span></dd>
      <dt>Corrected TCP</dt><dd><b>[${pm(r.tcp, r.tcp_sigma)}]</b></dd>
      <dt>Correction Δ</dt><dd>${fmtVec(r.tcp_delta)} |Δ| = <b>${fmt(r.tcp_delta_norm)}</b> mm</dd>`;
  }
  html += `<dt>Radius</dt><dd>${fmt(r.radius)} mm ${r.radius_sigma != null ? `<span class="muted">±${fmt(r.radius_sigma)}</span> (fitted, nominal ${fmt(r.nominal_radius)})` : "(fixed)"}</dd>
    <dt>Residual RMS</dt><dd>${fmt(f.rms, 4)} mm (max ${fmt(f.max_abs, 4)})</dd>
    <dt>Touches used</dt><dd>${cov.n_used} / ${cov.n_total}, ${cov.below_equator} below equator</dd>
    <dt>Elevation</dt><dd>${fmt(cov.elevation_min_deg, 1)}° … ${fmt(cov.elevation_max_deg, 1)}°</dd>
    <dt>Orientation spread</dt><dd>stylus axis ±${fmt(cov.tool_axis_spread_deg, 1)}°, max. ${fmt(cov.max_orientation_difference_deg, 1)}° between touches</dd>
    <dt>Stylus ∠ contact</dt><dd>${fmt(cov.stylus_angle_min_deg, 1)}° … ${fmt(cov.stylus_angle_max_deg, 1)}° (mean ${fmt(cov.stylus_angle_mean_deg, 1)}°)</dd>
    <dt>Condition</dt><dd>${fmt(f.condition_number, 1)} (weakest ${fmt(f.weakest_sensitivity, 2)} mm/mm)</dd></dl>`;

  if (r.tcp) {
    html += `<h2 style="margin-top:14px">RAPID – copy to the robot manually</h2>`;
    if (r.rapid_declaration) {
      html += `<div class="row">Declaration ${copyButton(r.rapid_declaration)}</div><pre class="rapid">${esc(r.rapid_declaration)}</pre>`;
    }
    html += `<div class="row">Assignment ${copyButton(r.rapid_assignment)}</div><pre class="rapid">${esc(r.rapid_assignment)}</pre>
      <p class="note">${esc(r.rapid_note)} This application does not change anything on the controller.</p>`;
  }
  html += `<div class="row" style="margin-top:10px">`;
  if (r.mode !== "tcp") html += `<button class="small" id="btnUseCenter">Use as known sphere centre</button>`;
  if (r.radius_sigma != null) html += `<button class="small" id="btnUseRadius">Store fitted radius</button>`;
  html += `<button class="small" id="btnSave">Save result</button></div>`;

  $("resultBody").className = "";
  $("resultBody").innerHTML = html;
  const uc = $("btnUseCenter");
  if (uc) uc.onclick = async () => {
    await saveConfig({ sphere: { known_center: r.center } });
    setXyz("known", r.center);
    toast("Stored as known sphere centre", "ok");
  };
  const ur = $("btnUseRadius");
  if (ur) ur.onclick = async () => {
    await saveConfig({ sphere: { effective_radius_mm: r.radius } });
    toast(`Effective radius ${fmt(r.radius)} mm stored (clear it in Settings to return to nominal)`, "ok");
  };
  $("btnSave").onclick = e => withBusy(e.target, async () => {
    const s = await api("POST", "/api/results");
    toast("Saved as " + s.id, "ok");
    loadHistory();
  });
}

// ------------------------------------------------------------------- plots
function sphereMesh(c, r, color, opacity, name) {
  const n = 30, xs = [], ys = [], zs = [];
  for (let i = 0; i <= n; i++) {
    const th = Math.PI * i / n;
    const rx = [], ry = [], rz = [];
    for (let j = 0; j <= 2 * n; j++) {
      const ph = Math.PI * j / n;
      rx.push(c[0] + r * Math.sin(th) * Math.cos(ph));
      ry.push(c[1] + r * Math.sin(th) * Math.sin(ph));
      rz.push(c[2] + r * Math.cos(th));
    }
    xs.push(rx); ys.push(ry); zs.push(rz);
  }
  return { type: "surface", x: xs, y: ys, z: zs, showscale: false, opacity, name, hoverinfo: "skip",
    colorscale: [[0, color], [1, color]], lighting: { ambient: 0.7, diffuse: 0.5 } };
}

function rodMesh(c, sphereR, rodR) {
  const zj = c[2] - Math.sqrt(Math.max(sphereR ** 2 - rodR ** 2, 0));
  const xs = [], ys = [], zs = [];
  for (const z of [zj, zj - 45]) {
    const rx = [], ry = [], rz = [];
    for (let j = 0; j <= 40; j++) {
      const ph = 2 * Math.PI * j / 40;
      rx.push(c[0] + rodR * Math.cos(ph)); ry.push(c[1] + rodR * Math.sin(ph)); rz.push(z);
    }
    xs.push(rx); ys.push(ry); zs.push(rz);
  }
  return { type: "surface", x: xs, y: ys, z: zs, showscale: false, opacity: 0.5, hoverinfo: "skip",
    colorscale: [[0, "#8a939c"], [1, "#8a939c"]], name: "rod" };
}

function renderPlots() {
  if (!S.ds) return;
  const r = S.result;
  const sp = S.cfg.sphere;
  const touches = r ? r.touches : S.ds.touches.map(t => ({
    index: t.index, tip: t.probe_trans, tool_z: t.tool_z, flags: t.flags, residual: null,
  }));
  const used = t => !S.excluded.has(t.index);
  const center = r ? r.center : (sp.known_center || sp.approx_center);

  const traces = [
    sphereMesh(center, sp.diameter_mm / 2, "#c7ccd2", 0.55, "sphere"),
    rodMesh(center, sp.diameter_mm / 2, sp.rod_diameter_mm / 2),
  ];
  // stylus lines (tip back towards flange along tool0 z)
  const lx = [], ly = [], lz = [];
  touches.forEach(t => {
    lx.push(t.tip[0], t.tip[0] - 25 * t.tool_z[0], null);
    ly.push(t.tip[1], t.tip[1] - 25 * t.tool_z[1], null);
    lz.push(t.tip[2], t.tip[2] - 25 * t.tool_z[2], null);
  });
  traces.push({ type: "scatter3d", mode: "lines", x: lx, y: ly, z: lz, name: "stylus axis",
    line: { color: "rgba(31,95,174,0.35)", width: 2 }, hoverinfo: "skip" });

  const inc = touches.filter(used), exc = touches.filter(t => !used(t));
  const maxAbs = Math.max(0.01, ...inc.map(t => Math.abs(t.residual || 0)));
  traces.push({
    type: "scatter3d", mode: "markers", name: "touches",
    x: inc.map(t => t.tip[0]), y: inc.map(t => t.tip[1]), z: inc.map(t => t.tip[2]),
    customdata: inc.map(t => t.index),
    text: inc.map(t => `#${t.index}${t.residual != null ? ` · ${(t.residual * 1000).toFixed(1)} µm` : ""}${t.flags.length ? " · " + t.flags.join(", ") : ""}`),
    hovertemplate: "%{text}<extra></extra>",
    marker: r ? { size: 5, color: inc.map(t => t.residual), colorscale: "RdBu", reversescale: true,
      cmin: -maxAbs, cmax: maxAbs, colorbar: { title: "mm", thickness: 12, len: 0.6 } }
      : { size: 5, color: "#1f5fae" },
  });
  if (exc.length) traces.push({
    type: "scatter3d", mode: "markers", name: "excluded",
    x: exc.map(t => t.tip[0]), y: exc.map(t => t.tip[1]), z: exc.map(t => t.tip[2]),
    customdata: exc.map(t => t.index),
    text: exc.map(t => `#${t.index} (excluded)${t.flags.length ? " · " + t.flags.join(", ") : ""}`),
    hovertemplate: "%{text}<extra></extra>", marker: { size: 4, color: "#9aa1a9", symbol: "x" },
  });
  const marks = [["approx. centre", sp.approx_center, "diamond-open", "#9a6200"]];
  if (sp.known_center) marks.push(["known centre", sp.known_center, "cross", "#1d7a46"]);
  if (r && r.mode !== "tcp") marks.push(["fitted centre", r.center, "circle", "#b42318"]);
  marks.forEach(([name, p, symbol, color]) => traces.push({
    type: "scatter3d", mode: "markers", name, x: [p[0]], y: [p[1]], z: [p[2]],
    marker: { size: 5, symbol, color }, hovertemplate: `${name}<br>%{x:.3f}, %{y:.3f}, %{z:.3f}<extra></extra>`,
  }));

  Plotly.react("plot3d", traces, {
    margin: { l: 0, r: 0, t: 0, b: 0 }, uirevision: "keep", showlegend: true,
    legend: { x: 0, y: 1, bgcolor: "rgba(255,255,255,0.7)" },
    scene: { aspectmode: "data", xaxis: { title: "X" }, yaxis: { title: "Y" }, zaxis: { title: "Z" } },
  }, PLOT_CFG);
  const p3 = $("plot3d");
  if (!p3._clickBound) {
    p3.on("plotly_click", ev => {
      const pt = ev.points && ev.points[0];
      if (pt && pt.customdata != null) toggleTouch(pt.customdata);
    });
    p3._clickBound = true;
  }

  renderResidualChart(touches, used);
  renderTable(touches, used);
}

function renderResidualChart(touches, used) {
  const el = $("plotRes");
  if (!S.result) {
    Plotly.react(el, [], { margin: { t: 10, b: 30, l: 50, r: 10 }, annotations: [{ text: "Calculate to see residuals",
      showarrow: false, xref: "paper", yref: "paper", x: 0.5, y: 0.5, font: { color: "#64707d" } }],
      xaxis: { visible: false }, yaxis: { visible: false } }, PLOT_CFG);
    return;
  }
  const colors = touches.map(t => !used(t) ? "#c3c8ce" : t.flags.includes("outlier") ? "#b42318" : t.residual >= 0 ? "#1f5fae" : "#e0882b");
  Plotly.react(el, [{
    type: "bar", x: touches.map(t => t.index), y: touches.map(t => t.residual * 1000),
    marker: { color: colors }, customdata: touches.map(t => t.index),
    hovertemplate: "#%{x}: %{y:.1f} µm<extra></extra>",
  }], {
    margin: { t: 10, b: 36, l: 50, r: 10 }, bargap: 0.25,
    xaxis: { title: "touch #", dtick: 1 }, yaxis: { title: "residual (µm)", zeroline: true },
  }, PLOT_CFG);
  if (!el._clickBound) {
    el.on("plotly_click", ev => toggleTouch(ev.points[0].customdata));
    el._clickBound = true;
  }
}

function renderTable(touches, used) {
  const r = S.result;
  const head = `<thead><tr><th>Use</th><th>#</th><th>X</th><th>Y</th><th>Z</th>
    ${r ? '<th>Elev °</th><th>Azim °</th><th title="Angle between stylus axis and contact direction">Stylus ∠ °</th><th>Residual µm</th><th>Rod clr. mm</th>' : ""}<th class="l">Flags</th></tr></thead>`;
  const rows = touches.map(t => `<tr class="${used(t) ? "" : "excluded"}">
    <td><input type="checkbox" data-idx="${t.index}" ${used(t) ? "checked" : ""}></td>
    <td>${t.index}</td>
    <td class="mono">${fmt(t.tip[0])}</td><td class="mono">${fmt(t.tip[1])}</td><td class="mono">${fmt(t.tip[2])}</td>
    ${r ? `<td>${fmt(t.elevation_deg, 1)}</td><td>${fmt(t.azimuth_deg, 1)}</td><td>${fmt(t.stylus_angle_deg, 1)}</td>
      <td class="mono">${fmt(t.residual * 1000, 1)}</td><td>${t.rod_clearance_mm == null ? "–" : fmt(t.rod_clearance_mm, 2)}</td>` : ""}
    <td class="l flags">${t.flags.map(f => `<span class="flag ${f}">${FLAG_TEXT[f] || f}</span>`).join("")}</td></tr>`).join("");
  $("touchTable").innerHTML = head + "<tbody>" + rows + "</tbody>";
  $("touchTable").querySelectorAll("input[type=checkbox]").forEach(cb =>
    cb.addEventListener("change", () => toggleTouch(Number(cb.dataset.idx))));
}

// ---------------------------------------------------------------- history
async function loadHistory() {
  let list;
  try { list = await api("GET", "/api/results"); } catch (e) { toast(e.message, "error"); return; }
  if (!list.length) {
    $("historyTable").innerHTML = '<tbody><tr><td class="l muted">No saved results</td></tr></tbody>';
    $("plotTrend").style.display = "none";
    return;
  }
  const modeName = { locate: "Locate", tcp: "TCP", both: "Centre+TCP" };
  $("historyTable").innerHTML = `<thead><tr><th class="l">Time</th><th class="l">Mode</th><th class="l">Status</th>
    <th class="l">Centre</th><th class="l">TCP</th><th>|Δ| mm</th><th>RMS mm</th><th>n</th><th></th></tr></thead><tbody>` +
    list.map(h => `<tr><td class="l">${esc((h.timestamp || "").replace("T", " "))}</td><td class="l">${modeName[h.mode] || h.mode}</td>
      <td class="l"><span class="status ${h.status}">${h.status}</span></td>
      <td class="l mono">${fmtVec(h.center)}</td><td class="l mono">${fmtVec(h.tcp)}</td>
      <td>${fmt(h.tcp_delta_norm)}</td><td>${fmt(h.rms, 4)}</td><td>${h.n_used ?? ""}</td>
      <td><button class="small" data-load="${esc(h.id)}">Load</button></td></tr>`).join("") + "</tbody>";
  $("historyTable").querySelectorAll("button[data-load]").forEach(b => b.addEventListener("click", () =>
    withBusy(b, async () => {
      const d = await api("POST", `/api/results/${encodeURIComponent(b.dataset.load)}/load`);
      S.result = d.result;
      setDataset(d.dataset);
      S.excluded = new Set(d.result.excluded);
      const m = document.querySelector(`input[name=mode][value="${d.result.mode}"]`);
      if (m) { m.checked = true; updateModeUi(); }
      $("radiusMode").value = d.result.radius_mode;
      renderResult();
      renderPlots();
      toast("Loaded saved result " + b.dataset.load);
    })));

  const tcpRuns = list.filter(h => h.tcp).reverse();
  if (tcpRuns.length >= 2) {
    $("plotTrend").style.display = "";
    const t = tcpRuns.map(h => h.timestamp);
    Plotly.react("plotTrend", ["X", "Y", "Z"].map((n, i) => ({
      type: "scatter", mode: "lines+markers", name: "TCP " + n, x: t, y: tcpRuns.map(h => h.tcp[i] - tcpRuns[0].tcp[i]),
    })), { margin: { t: 10, b: 40, l: 55, r: 10 }, yaxis: { title: "TCP change (mm)" },
      legend: { orientation: "h", y: 1.12 } }, PLOT_CFG);
  } else {
    $("plotTrend").style.display = "none";
  }
}
$("btnHistory").addEventListener("click", loadHistory);

// ------------------------------------------------------------------- init
(async () => {
  try {
    await initConfig();
    try { setDataset(await api("GET", "/api/data")); } catch { /* no data yet */ }
    renderResult();
    loadHistory();
  } catch (e) { toast(e.message, "error"); }
})();
