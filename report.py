"""Writes the results to a single self-contained interactive HTML file."""

import base64
import gzip
import json
import struct
from html import escape
from pathlib import Path
from typing import Any

from results import Column, ResultRow, get_columns, is_best

STYLE = """
:root {
  --bg: #f8fafc;
  --card: #ffffff;
  --surface: #f1f5f9;
  --border: #e2e8f0;
  --fg: #0f172a;
  --muted: #64748b;
  --primary: #2563eb;
  --primary-fg: #ffffff;
  --success: #15803d;
  --success-bg: #dcfce7;
  --hover-bg: #f1f5f9;
  --active-bg: #eff6ff;
  --grid: rgba(15, 23, 42, 0.08);
  --crosshair: rgba(15, 23, 42, 0.35);
  --selection: rgba(37, 99, 235, 0.16);
  --shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1115;
    --card: #171a21;
    --surface: #1f242e;
    --border: #2c3340;
    --fg: #e6eaf2;
    --muted: #94a3b8;
    --primary: #3b82f6;
    --primary-fg: #ffffff;
    --success: #4ade80;
    --success-bg: #143623;
    --hover-bg: #222834;
    --active-bg: #1a2538;
    --grid: rgba(255, 255, 255, 0.09);
    --crosshair: rgba(255, 255, 255, 0.42);
    --selection: rgba(96, 165, 250, 0.22);
    --shadow: 0 6px 18px rgba(0, 0, 0, 0.45);
  }
}
*, *::before, *::after { box-sizing: border-box; }
body {
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  margin: 0;
  padding: 0;
  color: var(--fg);
  background: var(--bg);
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}
.container {
  max-width: 1280px;
  margin: 0 auto;
  padding: 1.5rem 1.25rem 2.5rem;
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}
.page-header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 0.75rem;
  padding-bottom: 0.9rem;
  border-bottom: 1px solid var(--border);
}
h1 { font-size: 1.35rem; margin: 0; font-weight: 650; letter-spacing: -0.01em; }
h2 { font-size: 0.95rem; margin: 0; font-weight: 650; }
.subtitle { font-size: 0.8rem; color: var(--muted); margin: 0.2rem 0 0; }
.chips { display: flex; flex-wrap: wrap; gap: 0.4rem; }
.chip {
  font-size: 0.78rem;
  color: var(--muted);
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 0.22rem 0.55rem;
}
.chip strong { color: var(--fg); font-weight: 600; }
.card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  min-width: 0;
}
.card-padded { padding: 1rem 1.1rem; }
.card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.65rem;
  padding: 0.85rem 1.1rem;
  border-bottom: 1px solid var(--border);
}
.card-head-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.65rem;
  margin-bottom: 0.75rem;
}
.table-wrap { overflow-x: auto; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.82rem;
  font-variant-numeric: tabular-nums;
}
th, td {
  padding: 0.5rem 0.8rem;
  text-align: right;
  white-space: nowrap;
  border-bottom: 1px solid var(--border);
}
th:first-child, td:first-child { text-align: left; }
th {
  background: var(--surface);
  color: var(--fg);
  font-weight: 600;
  cursor: pointer;
  user-select: none;
}
th:hover { filter: brightness(0.97); }
th[data-order="ascending"]::after { content: " \\25B2"; font-size: 0.72em; }
th[data-order="descending"]::after { content: " \\25BC"; font-size: 0.72em; }
tbody.fixed td { color: var(--muted); background: var(--bg); }
tbody.transcodes tr { cursor: pointer; transition: background-color 110ms ease; }
tbody.transcodes tr:hover { background: var(--hover-bg); }
tbody.transcodes tr.is-active { background: var(--active-bg); }
tbody.transcodes tr:last-child td { border-bottom: none; }
td.best { font-weight: 650; color: var(--success); background: var(--success-bg); }
.label-cell { display: inline-flex; align-items: center; gap: 0.5rem; font-weight: 550; }
.dot {
  width: 9px;
  height: 9px;
  border-radius: 999px;
  display: inline-block;
  flex-shrink: 0;
}
.notes-block {
  margin: 0;
  padding: 0.8rem 1.1rem;
  border-top: 1px solid var(--border);
  background: var(--bg);
  color: var(--muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.78rem;
  line-height: 1.55;
  white-space: pre-wrap;
}
.charts-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1.25rem;
}
@media (max-width: 920px) {
  .charts-grid { grid-template-columns: minmax(0, 1fr); }
}
.segmented {
  display: inline-flex;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 2px;
  gap: 2px;
}
.seg-btn {
  border: none;
  background: transparent;
  color: var(--muted);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 550;
  padding: 0.28rem 0.65rem;
  border-radius: 6px;
  cursor: pointer;
}
.seg-btn:hover { color: var(--fg); }
.seg-btn.active { background: var(--primary); color: var(--primary-fg); }
.btn {
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--fg);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 550;
  padding: 0.32rem 0.65rem;
  border-radius: 7px;
  cursor: pointer;
}
.btn:hover:not(:disabled) { background: var(--surface); }
.btn:disabled { opacity: 0.42; cursor: not-allowed; }
.btn-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }
.pills-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.65rem;
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.25rem 0.65rem;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--fg);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 550;
  cursor: pointer;
  opacity: 0.7;
  transition: opacity 110ms ease, border-color 110ms ease;
}
.pill:hover { opacity: 1; }
.pill.active { opacity: 1; }
.pill-sep { color: var(--border); margin: 0 0.2rem; user-select: none; }
.readout-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.78rem;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  margin-bottom: 0.5rem;
}
.readout-strong { color: var(--fg); }
.canvas-box { position: relative; width: 100%; min-width: 0; }
.canvas-box.summary { height: 290px; }
.canvas-box.perframe { height: 340px; }
canvas { display: block; width: 100%; height: 100%; touch-action: none; }
canvas.crosshair { cursor: crosshair; }
.tooltip {
  position: absolute;
  z-index: 20;
  pointer-events: none;
  background: var(--card);
  color: var(--fg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0.5rem 0.7rem;
  font-size: 0.78rem;
  font-variant-numeric: tabular-nums;
  box-shadow: var(--shadow);
  min-width: 170px;
}
.tooltip.hidden { display: none; }
.tip-title {
  font-weight: 650;
  margin-bottom: 0.3rem;
  padding-bottom: 0.25rem;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
}
.tip-row { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; padding: 0.1rem 0; }
.tip-muted { color: var(--muted); }
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 0.6rem;
  margin-top: 0.8rem;
}
.stat-card {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0.55rem 0.75rem;
  font-size: 0.78rem;
  font-variant-numeric: tabular-nums;
}
.stat-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.35rem;
}
.stat-card-vals {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.35rem;
  color: var(--muted);
}
.stat-card-vals strong { display: block; color: var(--fg); font-weight: 600; }
.empty-note { font-size: 0.78rem; color: var(--muted); margin: 0.4rem 0 0; }
"""

SCRIPT = r"""
const PRESET_COLORS = [
  "#6366f1", "#8b5cf6", "#06b6d4", "#10b981", "#3b82f6",
  "#f59e0b", "#ef4444", "#ec4899", "#14b8a6", "#84cc16",
  "#f97316", "#a855f7"
];

function presetColor(idx) {
  if (idx < PRESET_COLORS.length) return PRESET_COLORS[idx];
  const hue = (idx * 137.508) % 360;
  return `hsl(${hue.toFixed(0)}, 68%, 52%)`;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[c]);
}

function formatSi(value, unit, dp) {
  if (value == null || !isFinite(value)) return "N/A";
  const units = ["", "K", "M", "G", "T"];
  let v = value;
  let u = 0;
  while (Math.abs(v) >= 1000 && u < units.length - 1) { v /= 1000; u++; }
  return u === 0 ? `${Math.round(v)} ${unit}` : `${v.toFixed(dp)} ${units[u]}${unit}`;
}

function fmtScore(value, metric, dp) {
  if (value == null || !isFinite(value)) return "-";
  const decimals = metric === "SSIM (Y)" ? Math.max(dp, 4) : dp;
  return value.toFixed(decimals);
}

function fmtTimecode(frame, fps) {
  if (!fps || fps <= 0) return "";
  const tenths = Math.round((frame / fps) * 10);
  const totalSec = Math.floor(tenths / 10);
  const frac = tenths % 10;
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = `${String(totalSec % 60).padStart(2, "0")}.${frac}`;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${s}`
    : `${String(m).padStart(2, "0")}:${s}`;
}

function getThemeColors() {
  const cs = getComputedStyle(document.documentElement);
  const get = (name, fallback) => cs.getPropertyValue(name).trim() || fallback;
  return {
    fg: get("--fg", "#0f172a"),
    muted: get("--muted", "#64748b"),
    border: get("--border", "#e2e8f0"),
    card: get("--card", "#ffffff"),
    primary: get("--primary", "#2563eb"),
    success: get("--success", "#15803d"),
    grid: get("--grid", "rgba(15, 23, 42, 0.08)"),
    crosshair: get("--crosshair", "rgba(15, 23, 42, 0.35)"),
    selection: get("--selection", "rgba(37, 99, 235, 0.16)")
  };
}

const DATA = JSON.parse(document.getElementById("vqm-data").textContent);
const DP = DATA.decimalPlaces;
const TRANSCODES = DATA.transcodes;
const METRICS = DATA.metrics;
const HAS_PER_FRAME = Boolean(DATA.perFrame && DATA.perFrame.blob);

const state = {
  // Nothing selected by default in Per-Frame Explorer.
  active: new Set(),
  barKey: "vmaf",
  scatterX: "size",
  pfMetric: METRICS[0] || "VMAF",
  showMeans: false,
  curves: {},       // metric -> Array<Float32Array | null> aligned with TRANSCODES
  frameRange: { min: 0, max: 0 },
  zoomStart: 0,
  zoomEnd: 0,
  hoverFrame: null,
  dragStartPx: null,
  dragCurrPx: null
};

// Table sorting (keeps fixed Original/Reference rows at the top).
document.querySelectorAll("th[data-col-idx]").forEach(heading => {
  heading.addEventListener("click", () => {
    const index = Number(heading.dataset.colIdx);
    const order = heading.dataset.order === "ascending" ? "descending" : "ascending";
    document.querySelectorAll("th[data-col-idx]").forEach(th => delete th.dataset.order);
    heading.dataset.order = order;
    const tbody = document.querySelector("tbody.transcodes");
    if (!tbody) return;
    const value = row => row.children[index].dataset.value;
    const rows = [...tbody.rows].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      if (x === "" && y === "") return 0;
      if (x === "") return 1;
      if (y === "") return -1;
      const cmp = isNaN(x) || isNaN(y)
        ? x.localeCompare(y, undefined, { numeric: true })
        : Number(x) - Number(y);
      return order === "ascending" ? cmp : -cmp;
    });
    tbody.append(...rows);
  });
});

// Wire transcode table rows to toggle in Per-Frame Explorer.
document.querySelectorAll("tbody.transcodes tr[data-tidx]").forEach(tr => {
  const idx = Number(tr.dataset.tidx);
  const dot = tr.querySelector(".dot");
  if (dot) dot.style.background = presetColor(idx);
  tr.addEventListener("click", () => togglePreset(idx));
});

function syncTableActiveState() {
  document.querySelectorAll("tbody.transcodes tr[data-tidx]").forEach(tr => {
    const idx = Number(tr.dataset.tidx);
    const active = state.active.has(idx);
    tr.classList.toggle("is-active", active);
    const dot = tr.querySelector(".dot");
    if (dot) dot.style.opacity = active ? "1" : "0.35";
  });
  const countEl = document.getElementById("active-count");
  if (countEl) countEl.textContent = String(state.active.size);
}

function togglePreset(idx) {
  if (state.active.has(idx)) state.active.delete(idx);
  else state.active.add(idx);
  syncTableActiveState();
  renderPresetControls();
  drawAll();
}

function getFrameForSample(spec, i) {
  if (!spec) return i;
  return spec.frames ? spec.frames[i] : spec.start + i * spec.step;
}

function getSampleIndexForFrame(spec, frame) {
  if (!spec) return 0;
  if (!spec.frames) {
    const idx = Math.round((frame - spec.start) / spec.step);
    return Math.max(0, Math.min(spec.count - 1, idx));
  }
  const arr = spec.frames;
  let lo = 0, hi = arr.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (arr[mid] < frame) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0 && Math.abs(arr[lo - 1] - frame) < Math.abs(arr[lo] - frame)) return lo - 1;
  return lo;
}

async function decodePerFrameData() {
  if (!HAS_PER_FRAME) return;
  const pf = DATA.perFrame;
  const binStr = atob(pf.blob);
  const bytes = new Uint8Array(binStr.length);
  for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);

  if (typeof DecompressionStream === "undefined") return;
  const ds = new DecompressionStream("gzip");
  const writer = ds.writable.getWriter();
  writer.write(bytes);
  writer.close();
  const buffer = await new Response(ds.readable).arrayBuffer();

  let minF = Infinity, maxF = -Infinity;
  for (const spec of pf.frameSpecs) {
    if (!spec) continue;
    const first = getFrameForSample(spec, 0);
    const last = getFrameForSample(spec, (spec.frames ? spec.frames.length : spec.count) - 1);
    if (first < minF) minF = first;
    if (last > maxF) maxF = last;
  }
  if (!isFinite(minF)) { minF = 0; maxF = 0; }
  state.frameRange = { min: minF, max: maxF };
  state.zoomStart = minF;
  state.zoomEnd = maxF;

  for (const metric of METRICS) {
    const entries = pf.series[metric] || [];
    state.curves[metric] = entries.map(entry =>
      entry ? new Float32Array(buffer, entry[0] * 4, entry[1]) : null
    );
  }
}

function setupCanvas(canvas) {
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(200, Math.floor(rect.width));
  const h = Math.max(160, Math.floor(rect.height));
  if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function positionTooltip(tooltip, containerW, containerH, x, y) {
  tooltip.classList.remove("hidden");
  const tw = tooltip.offsetWidth;
  const th = tooltip.offsetHeight;
  let left = x + 14;
  if (left + tw > containerW - 6) left = x - tw - 14;
  left = Math.max(6, left);
  const top = Math.min(containerH - th - 6, Math.max(6, y - th / 2));
  tooltip.style.left = left + "px";
  tooltip.style.top = top + "px";
}

// ---------- 1. BAR CHART ----------
let barHitboxes = [];
let barHoveredIdx = -1;

function barMetricInfo(key) {
  if (key === "vmaf") return { title: "Mean VMAF", metric: "VMAF", get: t => t.meanScores["VMAF"], cap: 100 };
  if (key === "p1") return { title: "VMAF (1st Percentile)", metric: "VMAF", get: t => t.vmafLow, cap: 100 };
  if (key === "min") return { title: "Min VMAF", metric: "VMAF", get: t => t.vmafMin, cap: 100 };
  if (key === "PSNR (Y)") return { title: "Mean PSNR (Y)", metric: "PSNR (Y)", get: t => t.meanScores["PSNR (Y)"], cap: null };
  if (key === "SSIM (Y)") return { title: "Mean SSIM (Y)", metric: "SSIM (Y)", get: t => t.meanScores["SSIM (Y)"], cap: 1 };
  return { title: "Mean VMAF", metric: "VMAF", get: t => t.meanScores["VMAF"], cap: 100 };
}

function drawBarChart() {
  const canvas = document.getElementById("bar-canvas");
  if (!canvas || !TRANSCODES.length) return;
  const { ctx, w, h } = setupCanvas(canvas);
  const theme = getThemeColors();
  const info = barMetricInfo(state.barKey);
  const vals = TRANSCODES.map(info.get);
  const finiteVals = vals.filter(v => v != null && isFinite(v));
  if (!finiteVals.length) return;

  const minVal = Math.min(...finiteVals);
  const maxVal = Math.max(...finiteVals);
  const span = maxVal - minVal;
  let yMin, yMax;
  if (info.metric === "SSIM (Y)") {
    const padLow = Math.max(0.005, span * 0.25);
    yMin = Math.max(0, minVal - padLow);
    yMax = Math.min(1, maxVal + Math.max(0.002, (maxVal - yMin) * 0.18));
    if (yMax <= yMin) yMin = Math.max(0, yMax - 0.01);
  } else {
    yMin = Math.max(0, minVal - Math.max(1.0, span * 0.2));
    const head = Math.max(0.8, (maxVal - yMin) * 0.18);
    yMax = info.cap != null ? Math.min(info.cap + 0.5, maxVal + head) : maxVal + head;
    if (yMax <= yMin) yMax = yMin + 1;
  }

  const labelDecimals = info.metric === "SSIM (Y)" ? Math.max(DP, 4) : DP;
  const pad = { top: 22, right: 14, bottom: 58, left: info.metric === "SSIM (Y)" ? 54 : 46 };
  const pw = w - pad.left - pad.right;
  const ph = h - pad.top - pad.bottom;

  ctx.font = "12px system-ui, -apple-system, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const steps = 5;
  for (let i = 0; i <= steps; i++) {
    const v = yMin + (yMax - yMin) * (i / steps);
    const y = pad.top + ph - (i / steps) * ph;
    ctx.strokeStyle = theme.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + pw, y);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.fillText(info.metric === "SSIM (Y)" ? v.toFixed(3) : v.toFixed(1), pad.left - 7, y);
  }

  const slot = pw / TRANSCODES.length;
  const barW = Math.min(44, Math.max(12, slot * 0.64));
  const bestRounded = finiteVals.length >= 2
    ? Math.max(...finiteVals.map(v => Number(v.toFixed(labelDecimals))))
    : null;
  const anySelected = state.active.size > 0;
  barHitboxes = [];

  TRANSCODES.forEach((t, i) => {
    const v = vals[i];
    if (v == null || !isFinite(v)) return;
    const x = pad.left + i * slot + (slot - barW) / 2;
    const norm = Math.max(0, Math.min(1, (v - yMin) / (yMax - yMin)));
    const bh = norm * ph;
    const y = pad.top + ph - bh;
    const isBest = bestRounded !== null && Number(v.toFixed(labelDecimals)) === bestRounded;
    const isActive = state.active.has(i);
    const isHover = i === barHoveredIdx;

    ctx.fillStyle = isBest ? theme.success : theme.primary;
    ctx.globalAlpha = isHover ? 1 : (!anySelected || isActive ? 0.9 : 0.42);
    ctx.beginPath();
    const r = Math.min(4, barW / 4);
    if (ctx.roundRect) ctx.roundRect(x, y, barW, bh, [r, r, 0, 0]);
    else ctx.rect(x, y, barW, bh);
    ctx.fill();
    ctx.globalAlpha = 1;

    if (isHover || isActive) {
      ctx.strokeStyle = isHover ? theme.fg : presetColor(i);
      ctx.lineWidth = isHover ? 2 : 1.75;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(x, y, barW, bh, [r, r, 0, 0]);
      else ctx.rect(x, y, barW, bh);
      ctx.stroke();
    }

    if (slot >= 42 || isHover || isBest) {
      ctx.fillStyle = isBest ? theme.success : theme.fg;
      ctx.font = (isBest ? "600 " : "") + "12px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      const shortVal = info.metric === "SSIM (Y)" ? v.toFixed(3) : v.toFixed(Math.min(DP, 2));
      ctx.fillText(shortVal, x + barW / 2, y - 4);
    }

    const maxChars = slot >= 150 ? 28 : 16;
    const shortLabel = t.label.length > maxChars ? t.label.slice(0, maxChars - 1) + "\u2026" : t.label;
    ctx.fillStyle = isActive || !anySelected ? theme.fg : theme.muted;
    ctx.font = (isActive ? "600 " : "") + "12px system-ui, -apple-system, sans-serif";
    if (slot >= ctx.measureText(shortLabel).width + 16) {
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillText(shortLabel, x + barW / 2, pad.top + ph + 10);
    } else {
      ctx.save();
      ctx.translate(x + barW / 2, pad.top + ph + 8);
      ctx.rotate(-Math.PI / 5);
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(shortLabel, 0, 0);
      ctx.restore();
    }

    barHitboxes.push({ x, y: pad.top, w: barW, h: ph, idx: i });
  });

  ctx.strokeStyle = theme.border;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(pad.left, pad.top + ph);
  ctx.lineTo(pad.left + pw, pad.top + ph);
  ctx.stroke();
}

// ---------- 2. QUALITY VS. TRADE-OFF SCATTER (SIZE & TIME ONLY) ----------
let scatterPoints = [];
let scatterHoveredIdx = -1;

function chooseSizeScale(maxBytes) {
  if (maxBytes >= 1e9) return { div: 1e9, unit: "GB" };
  if (maxBytes >= 1e6) return { div: 1e6, unit: "MB" };
  if (maxBytes >= 1e3) return { div: 1e3, unit: "KB" };
  return { div: 1, unit: "B" };
}

function drawScatterChart() {
  const canvas = document.getElementById("scatter-canvas");
  if (!canvas || !TRANSCODES.length) return;
  const { ctx, w, h } = setupCanvas(canvas);
  const theme = getThemeColors();
  const xMode = state.scatterX; // "size" | "time"
  scatterPoints = [];

  const pad = { top: 20, right: 20, bottom: 42, left: 48 };
  const pw = w - pad.left - pad.right;
  const ph = h - pad.top - pad.bottom;

  const valid = TRANSCODES
    .map((t, idx) => ({ t, idx, y: t.meanScores["VMAF"] }))
    .filter(p => p.y != null && isFinite(p.y) && (xMode === "size" ? p.t.size != null : p.t.time != null));

  if (!valid.length) {
    ctx.strokeStyle = theme.border;
    ctx.strokeRect(pad.left, pad.top, pw, ph);
    ctx.font = "12px system-ui, -apple-system, sans-serif";
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const msg = xMode === "time"
      ? "Encode time unavailable (transcoding was skipped)"
      : "No data available to plot";
    ctx.fillText(msg, pad.left + pw / 2, pad.top + ph / 2);
    return;
  }

  let scale = { div: 1, unit: "s" };
  let refSize = null;
  let refLabel = "";
  if (xMode === "size") {
    if (DATA.referenceSize != null) {
      refSize = DATA.referenceSize;
      refLabel = DATA.referenceLabel || "Original";
    }
    const maxBytes = Math.max(...valid.map(p => p.t.size), refSize || 0);
    scale = chooseSizeScale(maxBytes);
  }

  const getX = t => (xMode === "size" ? t.size / scale.div : t.time);
  const xLabel = xMode === "size" ? `File Size (${scale.unit})` : "Encode Time (s)";
  const refX = refSize != null ? refSize / scale.div : null;

  const xs = valid.map(p => getX(p.t));
  const ys = valid.map(p => p.y);
  const xMinRaw = Math.min(...xs, refX != null ? refX : Infinity);
  const xMaxRaw = Math.max(...xs, refX != null ? refX : -Infinity);
  const xSpan = xMaxRaw - xMinRaw;
  const xPad = xSpan > 0 ? xSpan * 0.12 : Math.max(0.5, xMaxRaw * 0.15);
  const xMin = Math.max(0, xMinRaw - xPad);
  const xMax = xMaxRaw + xPad;

  const yMinRaw = Math.min(...ys);
  const yMaxRaw = Math.max(...ys);
  const ySpan = yMaxRaw - yMinRaw;
  const yPad = Math.max(0.6, ySpan * 0.18);
  const yMin = Math.max(0, Math.floor((yMinRaw - yPad) * 2) / 2);
  const yMax = Math.min(100, Math.ceil((yMaxRaw + yPad) * 2) / 2);
  const safeYMax = yMax <= yMin ? Math.min(100, yMin + 1) : yMax;

  const toX = v => pad.left + ((v - xMin) / (xMax - xMin)) * pw;
  const toY = v => pad.top + ph - ((v - yMin) / (safeYMax - yMin)) * ph;

  ctx.font = "12px system-ui, -apple-system, sans-serif";

  for (let i = 0; i <= 4; i++) {
    const yv = yMin + (safeYMax - yMin) * (i / 4);
    const y = toY(yv);
    ctx.strokeStyle = theme.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + pw, y);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(yv.toFixed(1), pad.left - 7, y);
  }
  for (let i = 0; i <= 4; i++) {
    const xv = xMin + (xMax - xMin) * (i / 4);
    const x = toX(xv);
    ctx.strokeStyle = theme.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, pad.top);
    ctx.lineTo(x, pad.top + ph);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const tickTxt = xMode === "time"
      ? (xMax >= 20 ? xv.toFixed(0) : xv.toFixed(1))
      : (scale.unit === "B" ? Math.round(xv) : xv.toFixed(xMax >= 100 ? 0 : 2));
    ctx.fillText(String(tickTxt), x, pad.top + ph + 6);
  }

  ctx.fillStyle = theme.muted;
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  ctx.fillText(xLabel, pad.left + pw / 2, h - 2);

  if (refX != null) {
    const rx = toX(refX);
    ctx.save();
    ctx.strokeStyle = theme.muted;
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(rx, pad.top);
    ctx.lineTo(rx, pad.top + ph);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    const lblW = ctx.measureText(refLabel).width;
    const lblX = rx + 4 + lblW > pad.left + pw ? rx - lblW - 4 : rx + 4;
    ctx.fillText(refLabel, Math.max(pad.left + 4, lblX), pad.top + 4);
    ctx.restore();
  }

  // Pareto-optimal frontier: lower Size or Time AND higher Mean VMAF is better.
  const sorted = valid
    .map(p => ({ ...p, x: getX(p.t) }))
    .sort((a, b) => a.x - b.x || b.y - a.y);
  const frontier = [];
  let bestY = -Infinity;
  for (const pt of sorted) {
    if (pt.y > bestY) {
      frontier.push(pt);
      bestY = pt.y;
    }
  }
  if (frontier.length >= 2) {
    ctx.save();
    ctx.strokeStyle = theme.success;
    ctx.globalAlpha = 0.72;
    ctx.setLineDash([5, 4]);
    ctx.lineWidth = 2;
    ctx.beginPath();
    frontier.forEach((pt, i) => {
      const px = toX(pt.x), py = toY(pt.y);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.stroke();
    ctx.restore();
  }

  const anySelected = state.active.size > 0;
  const dotCoords = valid.map(p => ({ px: toX(getX(p.t)), py: toY(p.y), idx: p.idx }));
  const placedLabels = [];
  valid.forEach((p, vi) => {
    const px = dotCoords[vi].px;
    const py = dotCoords[vi].py;
    const isActive = state.active.has(p.idx);
    const isHover = p.idx === scatterHoveredIdx;
    const color = presetColor(p.idx);
    const r = isHover ? 7 : (!anySelected || isActive ? 5.5 : 4.5);

    ctx.beginPath();
    ctx.arc(px, py, r, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.globalAlpha = !anySelected || isActive || isHover ? 1 : 0.48;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.lineWidth = isHover ? 2 : 1.5;
    ctx.strokeStyle = isHover ? theme.fg : theme.card;
    ctx.stroke();

    scatterPoints.push({ px, py, idx: p.idx });
  });

  valid.forEach((p, vi) => {
    const px = dotCoords[vi].px;
    const py = dotCoords[vi].py;
    const isActive = state.active.has(p.idx);
    const isHover = p.idx === scatterHoveredIdx;
    const lbl = p.t.label.length > 18 ? p.t.label.slice(0, 17) + "\u2026" : p.t.label;
    ctx.font = (isHover || isActive ? "600 " : "") + "12px system-ui, -apple-system, sans-serif";
    const textW = ctx.measureText(lbl).width;
    const candidates = [
      { dx: 8, dy: -4, align: "left" },
      { dx: -8, dy: -4, align: "right" },
      { dx: 8, dy: 12, align: "left" },
      { dx: -8, dy: 12, align: "right" },
      { dx: 0, dy: -14, align: "center" },
      { dx: 0, dy: 16, align: "center" }
    ];
    let chosen = null;
    for (const c of candidates) {
      const lx = c.align === "left" ? px + c.dx : c.align === "right" ? px + c.dx - textW : px - textW / 2;
      const ly = py + c.dy - 8;
      const box = { x1: lx - 2, y1: ly, x2: lx + textW + 2, y2: ly + 15 };
      if (box.x1 < pad.left || box.x2 > pad.left + pw || box.y1 < pad.top || box.y2 > pad.top + ph) continue;
      const hitsLabel = placedLabels.some(b => !(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2));
      const hitsDot = dotCoords.some(d => d.idx !== p.idx && d.px + 6 > box.x1 && d.px - 6 < box.x2 && d.py + 6 > box.y1 && d.py - 6 < box.y2);
      if (!hitsLabel && !hitsDot) {
        chosen = { c, box };
        break;
      }
    }
    if (chosen || isHover) {
      const c = chosen ? chosen.c : candidates[0];
      if (chosen) placedLabels.push(chosen.box);
      ctx.fillStyle = isHover || isActive || !anySelected ? theme.fg : theme.muted;
      ctx.textAlign = c.align;
      ctx.textBaseline = "middle";
      ctx.fillText(lbl, px + c.dx, py + c.dy);
    }
  });

  ctx.strokeStyle = theme.border;
  ctx.lineWidth = 1;
  ctx.strokeRect(pad.left, pad.top, pw, ph);
}

// ---------- 3. PER-FRAME OVERLAY EXPLORER ----------
let pfPlotBox = { left: 54, top: 16, width: 400, height: 260 };

function renderPresetControls() {
  const pillsEl = document.getElementById("preset-pills");
  if (!pillsEl) return;
  pillsEl.innerHTML = TRANSCODES.map((t, idx) => {
    const active = state.active.has(idx);
    const color = presetColor(idx);
    const bg = active ? `background:${color}22; border-color:${color};` : "";
    return `<button type="button" data-tidx="${idx}" class="pill${active ? " active" : ""}" style="${bg}">
      <span class="dot" style="background:${color}"></span>${escapeHtml(t.label)}
    </button>`;
  }).join("");

  pillsEl.querySelectorAll("button[data-tidx]").forEach(btn => {
    btn.addEventListener("click", () => togglePreset(Number(btn.dataset.tidx)));
  });

  const dipBtn = document.getElementById("btn-jump-dip");
  if (dipBtn) dipBtn.disabled = state.active.size === 0;

  const statsEl = document.getElementById("selected-stats");
  if (!statsEl) return;
  const activeIndices = TRANSCODES.map((_, i) => i).filter(i => state.active.has(i));
  if (!activeIndices.length) {
    statsEl.innerHTML = `<p class="empty-note">No presets selected yet. Click any preset pill above, or click a row in the table, to compare per-frame curves.</p>`;
    return;
  }

  const metric = state.pfMetric;
  statsEl.innerHTML = activeIndices.map(idx => {
    const t = TRANSCODES[idx];
    const color = presetColor(idx);
    const meta = [formatSi(t.size, "B", DP)];
    if (t.time != null) meta.push(`${t.time.toFixed(1)}s`);
    let cells = "";
    if (metric === "VMAF") {
      cells = `
        <div>Mean<strong>${fmtScore(t.meanScores["VMAF"], "VMAF", DP)}</strong></div>
        <div>1st %ile<strong>${fmtScore(t.vmafLow, "VMAF", DP)}</strong></div>
        <div>Min<strong>${fmtScore(t.vmafMin, "VMAF", DP)}</strong></div>
        <div>Harmonic<strong>${fmtScore(t.vmafHarmonic, "VMAF", DP)}</strong></div>`;
    } else {
      const arr = (state.curves[metric] || [])[idx];
      let lo = Infinity, hi = -Infinity;
      if (arr) {
        for (let i = 0; i < arr.length; i++) {
          if (arr[i] < lo) lo = arr[i];
          if (arr[i] > hi) hi = arr[i];
        }
      }
      cells = `
        <div>Mean<strong>${fmtScore(t.meanScores[metric], metric, DP)}</strong></div>
        <div>Min<strong>${isFinite(lo) ? fmtScore(lo, metric, DP) : "-"}</strong></div>
        <div>Max<strong>${isFinite(hi) ? fmtScore(hi, metric, DP) : "-"}</strong></div>
        <div>Frames<strong>${arr ? arr.length.toLocaleString() : "-"}</strong></div>`;
    }
    return `<div class="stat-card">
      <div class="stat-card-head">
        <span class="label-cell"><span class="dot" style="background:${color}"></span>${escapeHtml(t.label)}</span>
        <span class="tip-muted">${escapeHtml(meta.join(" · "))}</span>
      </div>
      <div class="stat-card-vals">${cells}</div>
    </div>`;
  }).join("");
}

function drawPerFrameChart() {
  const canvas = document.getElementById("perframe-canvas");
  if (!canvas || !HAS_PER_FRAME) return;
  const { ctx, w, h } = setupCanvas(canvas);
  const theme = getThemeColors();

  const metric = state.pfMetric;
  const isSsim = metric === "SSIM (Y)";
  const pad = { top: 16, right: 28, bottom: DATA.fps ? 40 : 28, left: isSsim ? 58 : 50 };
  const pw = w - pad.left - pad.right;
  const ph = h - pad.top - pad.bottom;
  pfPlotBox = { left: pad.left, top: pad.top, width: pw, height: ph };

  const fStart = state.zoomStart;
  const fEnd = state.zoomEnd;
  const totalSpan = Math.max(1, state.frameRange.max - state.frameRange.min);
  const visibleSpan = Math.max(1, fEnd - fStart);

  const zoomReadout = document.getElementById("zoom-readout");
  if (zoomReadout) {
    const pct = Math.min(100, Math.round((visibleSpan / totalSpan) * 100));
    const tc = DATA.fps ? ` (${fmtTimecode(fStart, DATA.fps)} \u2013 ${fmtTimecode(fEnd, DATA.fps)})` : "";
    zoomReadout.textContent = `Frames ${Math.round(fStart).toLocaleString()} \u2013 ${Math.round(fEnd).toLocaleString()}${tc} \u00b7 ${pct}% view`;
  }
  const resetBtn = document.getElementById("btn-reset-zoom");
  if (resetBtn) {
    resetBtn.disabled = fStart === state.frameRange.min && fEnd === state.frameRange.max;
  }

  const activeIndices = TRANSCODES.map((_, i) => i).filter(i => state.active.has(i));
  const seriesList = state.curves[metric] || [];
  const specs = DATA.perFrame.frameSpecs;

  // Compute y bounds across selected curves in visible window.
  let minVal = Infinity, maxVal = -Infinity;
  for (const idx of activeIndices) {
    const arr = seriesList[idx];
    const spec = specs[idx];
    if (!arr || !arr.length) continue;
    const iStart = getSampleIndexForFrame(spec, fStart);
    const iEnd = getSampleIndexForFrame(spec, fEnd);
    for (let i = iStart; i <= iEnd; i++) {
      const v = arr[i];
      if (!isFinite(v)) continue;
      if (v < minVal) minVal = v;
      if (v > maxVal) maxVal = v;
    }
  }
  if (!isFinite(minVal)) {
    minVal = isSsim ? 0.9 : 80;
    maxVal = isSsim ? 1.0 : 100;
  }
  const minPad = isSsim ? 0.002 : 0.5;
  const yPad = Math.max((maxVal - minVal) * 0.06, minPad);
  let yMin = Math.max(0, minVal - yPad);
  let yMax = maxVal + yPad;
  if (metric === "VMAF") yMax = Math.min(100, yMax);
  if (isSsim) yMax = Math.min(1, yMax);
  if (yMax <= yMin) yMax = yMin + minPad;

  const toX = frame => pad.left + ((frame - fStart) / visibleSpan) * pw;
  const toY = val => pad.top + ph - ((val - yMin) / (yMax - yMin)) * ph;

  ctx.font = "12px system-ui, -apple-system, sans-serif";

  // Horizontal grid + Y ticks
  const yTicks = 6;
  for (let i = 0; i <= yTicks; i++) {
    const v = yMin + (yMax - yMin) * (i / yTicks);
    const y = toY(v);
    ctx.strokeStyle = theme.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + pw, y);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(isSsim ? v.toFixed(4) : v.toFixed(1), pad.left - 8, y);
  }

  // Vertical grid + X ticks
  const xTickCount = Math.max(3, Math.min(8, Math.floor(pw / 105)));
  for (let i = 0; i <= xTickCount; i++) {
    const f = Math.round(fStart + visibleSpan * (i / xTickCount));
    const x = toX(f);
    ctx.strokeStyle = theme.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, pad.top);
    ctx.lineTo(x, pad.top + ph);
    ctx.stroke();
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillText(String(f), x, pad.top + ph + 5);
    if (DATA.fps) ctx.fillText(fmtTimecode(f, DATA.fps), x, pad.top + ph + 20);
  }

  ctx.save();
  ctx.beginPath();
  ctx.rect(pad.left, pad.top, pw, ph);
  ctx.clip();

  if (state.showMeans) {
    for (const idx of activeIndices) {
      const meanVal = TRANSCODES[idx].meanScores[metric];
      if (meanVal == null || !isFinite(meanVal)) continue;
      const my = toY(meanVal);
      ctx.save();
      ctx.strokeStyle = presetColor(idx);
      ctx.globalAlpha = 0.55;
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.moveTo(pad.left, my);
      ctx.lineTo(pad.left + pw, my);
      ctx.stroke();
      ctx.restore();
    }
  }

  // Render curves with min-max pixel-column decimation for large frame counts.
  for (const idx of activeIndices) {
    const arr = seriesList[idx];
    const spec = specs[idx];
    if (!arr || !arr.length) continue;
    const iStart = getSampleIndexForFrame(spec, fStart);
    const iEnd = getSampleIndexForFrame(spec, fEnd);
    const sampleCount = iEnd - iStart + 1;

    ctx.strokeStyle = presetColor(idx);
    ctx.lineWidth = activeIndices.length <= 3 ? 1.8 : 1.3;
    ctx.lineJoin = "round";
    ctx.beginPath();

    if (sampleCount <= pw * 1.5) {
      let started = false;
      for (let i = iStart; i <= iEnd; i++) {
        const v = arr[i];
        if (!isFinite(v)) continue;
        const x = toX(getFrameForSample(spec, i));
        const y = toY(v);
        if (!started) { ctx.moveTo(x, y); started = true; }
        else ctx.lineTo(x, y);
      }
    } else {
      let started = false;
      for (let px = 0; px < pw; px++) {
        const fA = fStart + (px / pw) * visibleSpan;
        const fB = fStart + ((px + 1) / pw) * visibleSpan;
        const iA = getSampleIndexForFrame(spec, fA);
        const iB = getSampleIndexForFrame(spec, fB);
        let lo = Infinity, hi = -Infinity;
        for (let i = iA; i <= iB; i++) {
          const v = arr[i];
          if (!isFinite(v)) continue;
          if (v < lo) lo = v;
          if (v > hi) hi = v;
        }
        if (!isFinite(lo)) continue;
        const x = pad.left + px + 0.5;
        if (!started) {
          ctx.moveTo(x, toY(hi));
          ctx.lineTo(x, toY(lo));
          started = true;
        } else {
          ctx.lineTo(x, toY(hi));
          ctx.lineTo(x, toY(lo));
        }
      }
    }
    ctx.stroke();
  }

  if (state.dragStartPx != null && state.dragCurrPx != null) {
    const x1 = Math.min(state.dragStartPx, state.dragCurrPx);
    const x2 = Math.max(state.dragStartPx, state.dragCurrPx);
    ctx.fillStyle = theme.selection;
    ctx.fillRect(x1, pad.top, x2 - x1, ph);
    ctx.strokeStyle = theme.primary;
    ctx.lineWidth = 1;
    ctx.strokeRect(x1, pad.top, x2 - x1, ph);
  }

  if (state.hoverFrame != null && activeIndices.length && state.dragStartPx == null) {
    const hx = toX(state.hoverFrame);
    ctx.strokeStyle = theme.crosshair;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, pad.top);
    ctx.lineTo(hx, pad.top + ph);
    ctx.stroke();
    ctx.setLineDash([]);

    for (const idx of activeIndices) {
      const arr = seriesList[idx];
      const spec = specs[idx];
      if (!arr || !arr.length) continue;
      const si = getSampleIndexForFrame(spec, state.hoverFrame);
      const score = arr[si];
      if (!isFinite(score)) continue;
      const hy = toY(score);
      ctx.beginPath();
      ctx.arc(hx, hy, 4, 0, Math.PI * 2);
      ctx.fillStyle = presetColor(idx);
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = theme.card;
      ctx.stroke();
    }
  }

  ctx.restore();

  ctx.strokeStyle = theme.border;
  ctx.lineWidth = 1;
  ctx.strokeRect(pad.left, pad.top, pw, ph);

  if (!activeIndices.length) {
    ctx.fillStyle = theme.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(
      "Select one or more presets above (or click rows in the table) to compare per-frame scores",
      pad.left + pw / 2,
      pad.top + ph / 2
    );
  }
}

function drawAll() {
  drawBarChart();
  drawScatterChart();
  drawPerFrameChart();
}

// ---------- INTERACTIONS ----------
function setupBarInteractions() {
  const canvas = document.getElementById("bar-canvas");
  const tip = document.getElementById("bar-tooltip");
  if (!canvas || !tip) return;

  canvas.addEventListener("mousemove", e => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const hit = barHitboxes.find(b => mx >= b.x - 4 && mx <= b.x + b.w + 4 && my >= b.y && my <= b.y + b.h);
    const nextIdx = hit ? hit.idx : -1;
    if (nextIdx !== barHoveredIdx) {
      barHoveredIdx = nextIdx;
      canvas.style.cursor = hit ? "pointer" : "default";
      drawBarChart();
    }
    if (hit) {
      const t = TRANSCODES[hit.idx];
      const lines = [
        `<div class="tip-title"><span>${escapeHtml(t.label)}</span></div>`,
        `<div class="tip-row"><span class="tip-muted">Mean VMAF</span><strong>${fmtScore(t.meanScores["VMAF"], "VMAF", DP)}</strong></div>`,
        `<div class="tip-row"><span class="tip-muted">1st %ile / Min</span><span>${fmtScore(t.vmafLow, "VMAF", DP)} / ${fmtScore(t.vmafMin, "VMAF", DP)}</span></div>`
      ];
      if (t.meanScores["PSNR (Y)"] != null) {
        lines.push(`<div class="tip-row"><span class="tip-muted">PSNR (Y)</span><strong>${fmtScore(t.meanScores["PSNR (Y)"], "PSNR (Y)", DP)}</strong></div>`);
      }
      if (t.meanScores["SSIM (Y)"] != null) {
        lines.push(`<div class="tip-row"><span class="tip-muted">SSIM (Y)</span><strong>${fmtScore(t.meanScores["SSIM (Y)"], "SSIM (Y)", DP)}</strong></div>`);
      }
      const footer = [formatSi(t.size, "B", DP)];
      if (t.bitrate != null) footer.push(formatSi(t.bitrate, "bps", DP));
      if (t.time != null) footer.push(`${t.time.toFixed(DP)}s`);
      lines.push(`<div class="tip-muted" style="margin-top:4px">${escapeHtml(footer.join(" · "))}</div>`);
      tip.innerHTML = lines.join("");
      positionTooltip(tip, rect.width, rect.height, mx, my);
    } else {
      tip.classList.add("hidden");
    }
  });
  canvas.addEventListener("mouseleave", () => {
    barHoveredIdx = -1;
    tip.classList.add("hidden");
    drawBarChart();
  });
  canvas.addEventListener("click", () => {
    if (barHoveredIdx >= 0) togglePreset(barHoveredIdx);
  });
}

function setupScatterInteractions() {
  const canvas = document.getElementById("scatter-canvas");
  const tip = document.getElementById("scatter-tooltip");
  if (!canvas || !tip) return;

  canvas.addEventListener("mousemove", e => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = null, bestDist = 20;
    for (const pt of scatterPoints) {
      const dist = Math.hypot(mx - pt.px, my - pt.py);
      if (dist < bestDist) { bestDist = dist; best = pt; }
    }
    const nextIdx = best ? best.idx : -1;
    if (nextIdx !== scatterHoveredIdx) {
      scatterHoveredIdx = nextIdx;
      canvas.style.cursor = best ? "pointer" : "default";
      drawScatterChart();
    }
    if (best) {
      const t = TRANSCODES[best.idx];
      const timeTxt = t.time != null ? `${t.time.toFixed(DP)} s` : "-";
      tip.innerHTML = `
        <div class="tip-title"><span>${escapeHtml(t.label)}</span></div>
        <div class="tip-row"><span class="tip-muted">Mean VMAF</span><strong>${fmtScore(t.meanScores["VMAF"], "VMAF", DP)}</strong></div>
        <div class="tip-row"><span class="tip-muted">Size</span><strong>${escapeHtml(formatSi(t.size, "B", DP))}</strong></div>
        <div class="tip-row"><span class="tip-muted">Encode Time</span><strong>${escapeHtml(timeTxt)}</strong></div>
        <div class="tip-row"><span class="tip-muted">1st %ile</span><span>${fmtScore(t.vmafLow, "VMAF", DP)}</span></div>`;
      positionTooltip(tip, rect.width, rect.height, mx, my);
    } else {
      tip.classList.add("hidden");
    }
  });
  canvas.addEventListener("mouseleave", () => {
    scatterHoveredIdx = -1;
    tip.classList.add("hidden");
    drawScatterChart();
  });
  canvas.addEventListener("click", () => {
    if (scatterHoveredIdx >= 0) togglePreset(scatterHoveredIdx);
  });
}

function setupPerFrameInteractions() {
  const canvas = document.getElementById("perframe-canvas");
  const tip = document.getElementById("perframe-tooltip");
  const readout = document.getElementById("hover-readout");
  if (!canvas || !tip || !HAS_PER_FRAME) return;

  const pxToFrame = mx => {
    const frac = Math.max(0, Math.min(1, (mx - pfPlotBox.left) / pfPlotBox.width));
    return Math.round(state.zoomStart + frac * (state.zoomEnd - state.zoomStart));
  };

  canvas.addEventListener("pointerdown", e => {
    if (!state.active.size) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    if (mx < pfPlotBox.left || mx > pfPlotBox.left + pfPlotBox.width) return;
    canvas.setPointerCapture(e.pointerId);
    state.dragStartPx = mx;
    state.dragCurrPx = mx;
    tip.classList.add("hidden");
  });

  canvas.addEventListener("pointermove", e => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;

    if (state.dragStartPx != null) {
      state.dragCurrPx = Math.max(pfPlotBox.left, Math.min(pfPlotBox.left + pfPlotBox.width, mx));
      drawPerFrameChart();
      return;
    }

    if (
      !state.active.size ||
      mx < pfPlotBox.left || mx > pfPlotBox.left + pfPlotBox.width ||
      my < pfPlotBox.top || my > pfPlotBox.top + pfPlotBox.height
    ) {
      state.hoverFrame = null;
      tip.classList.add("hidden");
      drawPerFrameChart();
      return;
    }

    const frame = pxToFrame(mx);
    state.hoverFrame = frame;
    drawPerFrameChart();

    const metric = state.pfMetric;
    const seriesList = state.curves[metric] || [];
    const specs = DATA.perFrame.frameSpecs;
    const rows = TRANSCODES
      .map((t, idx) => ({ t, idx }))
      .filter(({ idx }) => state.active.has(idx) && seriesList[idx] && seriesList[idx].length)
      .map(({ t, idx }) => {
        const si = getSampleIndexForFrame(specs[idx], frame);
        return {
          label: t.label,
          color: presetColor(idx),
          score: seriesList[idx][si],
          actualFrame: getFrameForSample(specs[idx], si)
        };
      })
      .filter(r => isFinite(r.score))
      .sort((a, b) => b.score - a.score);

    if (!rows.length) return;
    const displayFrame = rows[0].actualFrame;
    const topScore = rows[0].score;
    const tc = DATA.fps ? ` (${fmtTimecode(displayFrame, DATA.fps)})` : "";
    if (readout) {
      readout.textContent = `Frame ${displayFrame}${tc} \u2014 highest: ${rows[0].label} (${fmtScore(topScore, metric, DP)})`;
    }

    const diffDecimals = metric === "SSIM (Y)" ? 4 : Math.min(DP, 2);
    const eps = metric === "SSIM (Y)" ? 0.00005 : 0.005;
    tip.innerHTML =
      `<div class="tip-title"><span>Frame ${displayFrame}</span><span class="tip-muted">${escapeHtml(fmtTimecode(displayFrame, DATA.fps))}</span></div>` +
      rows.map(r => {
        const diff = r.score - topScore;
        const diffTxt = rows.length > 1 && diff < -eps
          ? ` <span class="tip-muted">(${diff.toFixed(diffDecimals)})</span>`
          : "";
        return `<div class="tip-row">
          <span class="label-cell"><span class="dot" style="background:${r.color}"></span>${escapeHtml(r.label)}</span>
          <span><strong>${fmtScore(r.score, metric, DP)}</strong>${diffTxt}</span>
        </div>`;
      }).join("");
    positionTooltip(tip, rect.width, rect.height, mx, my);
  });

  canvas.addEventListener("pointerup", () => {
    if (state.dragStartPx == null) return;
    const x1 = Math.min(state.dragStartPx, state.dragCurrPx);
    const x2 = Math.max(state.dragStartPx, state.dragCurrPx);
    state.dragStartPx = null;
    state.dragCurrPx = null;
    if (x2 - x1 >= 10) {
      const f1 = pxToFrame(x1);
      const f2 = pxToFrame(x2);
      if (f2 - f1 >= 2) {
        state.zoomStart = f1;
        state.zoomEnd = f2;
      }
    }
    drawPerFrameChart();
  });

  canvas.addEventListener("mouseleave", () => {
    if (state.dragStartPx == null) {
      state.hoverFrame = null;
      tip.classList.add("hidden");
      drawPerFrameChart();
    }
  });

  canvas.addEventListener("dblclick", () => {
    state.zoomStart = state.frameRange.min;
    state.zoomEnd = state.frameRange.max;
    drawPerFrameChart();
  });

  canvas.addEventListener("wheel", e => {
    if (!state.active.size) return;
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const anchor = Math.max(0, Math.min(1, (mx - pfPlotBox.left) / pfPlotBox.width));
    const span = state.zoomEnd - state.zoomStart;
    const total = state.frameRange.max - state.frameRange.min;
    const factor = e.deltaY > 0 ? 1.25 : 0.78;
    const minSpan = Math.min(total, Math.max(4, DATA.nSubsample * 4));
    const nextSpan = Math.max(minSpan, Math.min(total, Math.round(span * factor)));
    const center = state.zoomStart + anchor * span;
    let ns = Math.round(center - anchor * nextSpan);
    let ne = ns + nextSpan;
    if (ns < state.frameRange.min) { ne += state.frameRange.min - ns; ns = state.frameRange.min; }
    if (ne > state.frameRange.max) { ns -= ne - state.frameRange.max; ne = state.frameRange.max; }
    state.zoomStart = Math.max(state.frameRange.min, ns);
    state.zoomEnd = Math.min(state.frameRange.max, ne);
    drawPerFrameChart();
  }, { passive: false });
}

// Wire segmented toggles & buttons
document.querySelectorAll("[data-bar-key]").forEach(btn => {
  btn.addEventListener("click", () => {
    state.barKey = btn.dataset.barKey;
    document.querySelectorAll("[data-bar-key]").forEach(b => b.classList.toggle("active", b === btn));
    const titleEl = document.getElementById("bar-title");
    if (titleEl) titleEl.textContent = barMetricInfo(state.barKey).title;
    drawBarChart();
  });
});

document.querySelectorAll("[data-scatter-x]").forEach(btn => {
  btn.addEventListener("click", () => {
    state.scatterX = btn.dataset.scatterX;
    document.querySelectorAll("[data-scatter-x]").forEach(b => b.classList.toggle("active", b === btn));
    drawScatterChart();
  });
});

document.querySelectorAll("[data-pf-metric]").forEach(btn => {
  btn.addEventListener("click", () => {
    state.pfMetric = btn.dataset.pfMetric;
    document.querySelectorAll("[data-pf-metric]").forEach(b => b.classList.toggle("active", b === btn));
    renderPresetControls();
    drawPerFrameChart();
  });
});

const btnReset = document.getElementById("btn-reset-zoom");
if (btnReset) {
  btnReset.addEventListener("click", () => {
    state.zoomStart = state.frameRange.min;
    state.zoomEnd = state.frameRange.max;
    drawPerFrameChart();
  });
}

const btnMeans = document.getElementById("btn-toggle-means");
if (btnMeans) {
  btnMeans.addEventListener("click", () => {
    state.showMeans = !state.showMeans;
    btnMeans.textContent = `Mean Lines: ${state.showMeans ? "On" : "Off"}`;
    drawPerFrameChart();
  });
}

const btnDip = document.getElementById("btn-jump-dip");
if (btnDip) {
  btnDip.addEventListener("click", () => {
    const activeIndices = TRANSCODES.map((_, i) => i).filter(i => state.active.has(i));
    if (!activeIndices.length || !HAS_PER_FRAME) return;
    const seriesList = state.curves[state.pfMetric] || [];
    const specs = DATA.perFrame.frameSpecs;
    let worstVal = Infinity, worstFrame = state.frameRange.min;
    for (const idx of activeIndices) {
      const arr = seriesList[idx];
      if (!arr) continue;
      for (let i = 0; i < arr.length; i++) {
        if (isFinite(arr[i]) && arr[i] < worstVal) {
          worstVal = arr[i];
          worstFrame = getFrameForSample(specs[idx], i);
        }
      }
    }
    const total = state.frameRange.max - state.frameRange.min;
    const halfWin = Math.max(10, Math.min(120, Math.round(total * 0.1)));
    state.zoomStart = Math.max(state.frameRange.min, worstFrame - halfWin);
    state.zoomEnd = Math.min(state.frameRange.max, worstFrame + halfWin);
    drawPerFrameChart();
  });
}

const btnAll = document.getElementById("btn-preset-all");
if (btnAll) {
  btnAll.addEventListener("click", () => {
    state.active = new Set(TRANSCODES.map((_, i) => i));
    syncTableActiveState();
    renderPresetControls();
    drawAll();
  });
}

const btnNone = document.getElementById("btn-preset-none");
if (btnNone) {
  btnNone.addEventListener("click", () => {
    state.active.clear();
    syncTableActiveState();
    renderPresetControls();
    drawAll();
  });
}

(async function init() {
  await decodePerFrameData();
  syncTableActiveState();
  renderPresetControls();
  setupBarInteractions();
  setupScatterInteractions();
  setupPerFrameInteractions();
  drawAll();

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => drawAll());
    ro.observe(document.body);
  } else {
    window.addEventListener("resize", drawAll);
  }
  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawAll);
  }
})();
"""


def _safe_json(data: Any) -> str:
    """Serialize data as JSON safe to embed inside an HTML <script> element."""
    return (
        json.dumps(data, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _encode_frame_spec(frame_numbers: list[int]) -> dict[str, Any] | None:
    """Represent frame numbers compactly as {start, step, count} when uniformly spaced."""
    if not frame_numbers:
        return None
    if len(frame_numbers) == 1:
        return {"start": frame_numbers[0], "step": 1, "count": 1}
    step = frame_numbers[1] - frame_numbers[0]
    if step > 0 and all(
        frame_numbers[i] - frame_numbers[i - 1] == step for i in range(2, len(frame_numbers))
    ):
        return {"start": frame_numbers[0], "step": step, "count": len(frame_numbers)}
    return {"frames": frame_numbers}


def encode_per_frame_data(
    transcodes: list[ResultRow], metrics: list[str]
) -> dict[str, Any] | None:
    """Pack per-frame metric scores for all transcodes into one gzipped Float32 base64 blob."""
    if not any(row.per_frame_scores for row in transcodes):
        return None

    raw = bytearray()
    float_offset = 0
    series: dict[str, list[list[int] | None]] = {}

    for metric in metrics:
        entries: list[list[int] | None] = []
        for row in transcodes:
            scores = row.per_frame_scores.get(metric)
            if scores:
                raw.extend(struct.pack(f"<{len(scores)}f", *scores))
                entries.append([float_offset, len(scores)])
                float_offset += len(scores)
            else:
                entries.append(None)
        series[metric] = entries

    if not raw:
        return None

    compressed = gzip.compress(bytes(raw), compresslevel=6, mtime=0)
    return {
        "blob": base64.b64encode(compressed).decode("ascii"),
        "frameSpecs": [_encode_frame_spec(row.frame_numbers) for row in transcodes],
        "series": series,
    }


def table_row(
    row: ResultRow,
    columns: list[Column],
    rows: list[ResultRow],
    decimal_places: int,
    transcode_index: int | None = None,
) -> str:
    cells = []
    for col_idx, column in enumerate(columns):
        value = column.value(row)
        best = ' class="best"' if is_best(column, row, rows, decimal_places) else ""
        data_value = "" if value is None else escape(str(value))
        cell_text = escape(column.text(row))
        if col_idx == 0 and transcode_index is not None:
            cell_html = f'<span class="label-cell"><span class="dot"></span><span>{cell_text}</span></span>'
        else:
            cell_html = cell_text
        cells.append(f'<td data-value="{data_value}"{best}>{cell_html}</td>')
    attr = f' data-tidx="{transcode_index}"' if transcode_index is not None else ""
    return f"<tr{attr}>{''.join(cells)}</tr>"


def _build_bar_tabs(metrics: list[str]) -> str:
    tabs = [
        ("vmaf", "Mean VMAF"),
        ("p1", "1st %ile"),
        ("min", "Min"),
    ]
    if "PSNR (Y)" in metrics:
        tabs.append(("PSNR (Y)", "PSNR (Y)"))
    if "SSIM (Y)" in metrics:
        tabs.append(("SSIM (Y)", "SSIM (Y)"))
    return "".join(
        f'<button type="button" data-bar-key="{escape(key)}" '
        f'class="seg-btn{" active" if idx == 0 else ""}">{escape(label)}</button>'
        for idx, (key, label) in enumerate(tabs)
    )


def _build_per_frame_metric_tabs(metrics: list[str]) -> str:
    if len(metrics) <= 1:
        return ""
    buttons = "".join(
        f'<button type="button" data-pf-metric="{escape(metric)}" '
        f'class="seg-btn{" active" if idx == 0 else ""}">{escape(metric)}</button>'
        for idx, metric in enumerate(metrics)
    )
    return f'<div class="segmented" aria-label="Metric">{buttons}</div>'


def _reference_size_info(rows: list[ResultRow]) -> tuple[int | None, str]:
    fixed = [row for row in rows if not row.is_transcode]
    for row in fixed:
        if row.label == "Reference Video":
            return row.size, "Reference"
    if fixed:
        return fixed[0].size, "Original"
    return None, ""


def write_report(
    report_path: Path,
    title: str,
    first_column: str,
    metrics: list[str],
    rows: list[ResultRow],
    notes: list[str],
    decimal_places: int,
    fps: float | None = None,
    n_subsample: int = 1,
) -> None:
    """Write a self-contained interactive HTML report with inline Canvas charts."""
    columns = get_columns(first_column, metrics, decimal_places)
    headings = "".join(
        f'<th data-col-idx="{idx}">{escape(column.name)}</th>'
        for idx, column in enumerate(columns)
    )
    fixed_rows = "".join(
        table_row(row, columns, rows, decimal_places) for row in rows if not row.is_transcode
    )
    transcodes = [row for row in rows if row.is_transcode]
    transcode_rows = "".join(
        table_row(row, columns, rows, decimal_places, transcode_index=idx)
        for idx, row in enumerate(transcodes)
    )

    per_frame_data = encode_per_frame_data(transcodes, metrics)
    ref_size, ref_label = _reference_size_info(rows)

    payload = {
        "firstColumn": first_column,
        "metrics": metrics,
        "decimalPlaces": decimal_places,
        "fps": fps,
        "nSubsample": n_subsample,
        "referenceSize": ref_size,
        "referenceLabel": ref_label,
        "transcodes": [
            {
                "label": row.label,
                "size": row.size,
                "bitrate": row.bitrate,
                "time": row.transcode_time,
                "meanScores": row.mean_scores,
                "vmafLow": row.vmaf_low,
                "vmafMin": row.vmaf_min,
                "vmafHarmonic": row.vmaf_harmonic,
            }
            for row in transcodes
        ],
        "perFrame": per_frame_data,
    }

    charts_section = ""
    if transcodes:
        charts_section = f"""
  <section class="charts-grid">
    <div class="card card-padded">
      <div class="card-head-inline">
        <div>
          <h2 id="bar-title">Mean VMAF</h2>
          <p class="subtitle">Hover for details &middot; click a bar to toggle in explorer</p>
        </div>
        <div class="segmented" aria-label="Bar chart metric">{_build_bar_tabs(metrics)}</div>
      </div>
      <div class="canvas-box summary">
        <canvas id="bar-canvas"></canvas>
        <div id="bar-tooltip" class="tooltip hidden"></div>
      </div>
    </div>

    <div class="card card-padded">
      <div class="card-head-inline">
        <div>
          <h2>Quality vs. Trade-off</h2>
          <p class="subtitle">Dashed curve = Pareto-optimal frontier (upper-left is better)</p>
        </div>
        <div class="segmented" aria-label="Trade-off axis">
          <button type="button" data-scatter-x="size" class="seg-btn active">Size</button>
          <button type="button" data-scatter-x="time" class="seg-btn">Time</button>
        </div>
      </div>
      <div class="canvas-box summary">
        <canvas id="scatter-canvas"></canvas>
        <div id="scatter-tooltip" class="tooltip hidden"></div>
      </div>
    </div>
  </section>"""

    per_frame_section = ""
    if per_frame_data is not None:
        pf_heading = (
            "Per-Frame VMAF Explorer" if len(metrics) == 1 else "Per-Frame Quality Explorer"
        )
        per_frame_section = f"""
  <section class="card card-padded">
    <div class="card-head-inline">
      <div>
        <h2>{pf_heading}</h2>
        <p class="subtitle">Select presets below to overlay curves &middot; drag or scroll to zoom &middot; double-click to reset</p>
      </div>
      <div class="btn-row">
        {_build_per_frame_metric_tabs(metrics)}
        <button type="button" id="btn-jump-dip" class="btn" disabled>Jump to Worst Dip</button>
        <button type="button" id="btn-toggle-means" class="btn">Mean Lines: Off</button>
        <button type="button" id="btn-reset-zoom" class="btn" disabled>Reset Zoom</button>
      </div>
    </div>
    <div class="pills-bar">
      <div id="preset-pills" class="btn-row"></div>
      <span class="pill-sep">|</span>
      <button type="button" id="btn-preset-all" class="btn">Select All</button>
      <button type="button" id="btn-preset-none" class="btn">Clear</button>
    </div>
    <div class="readout-row">
      <span id="zoom-readout"></span>
      <span id="hover-readout" class="readout-strong">Hover over the chart to inspect individual frames</span>
    </div>
    <div class="canvas-box perframe">
      <canvas id="perframe-canvas" class="crosshair"></canvas>
      <div id="perframe-tooltip" class="tooltip hidden"></div>
    </div>
    <div id="selected-stats" class="stats-grid"></div>
  </section>"""

    active_counter = (
        f'<span class="subtitle">Selected in explorer: <strong id="active-count">0</strong> / '
        f"{len(transcodes)}</span>"
        if per_frame_data is not None
        else ""
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{STYLE}</style>
</head>
<body>
<div class="container">
  <header class="page-header">
    <div>
      <h1>{escape(title)}</h1>
      <p class="subtitle">{escape("/".join(metrics))} values are the mean of the per-frame scores.
      VMAF (1st Percentile) is the score at or below which the worst 1% of frames fall (99% of
      frames scored at or above it). The best values are in green.</p>
    </div>
  </header>

  <section class="card">
    <div class="card-head">
      <div>
        <h2>Summary Results</h2>
        <p class="subtitle">Click a column heading to sort. Click a transcode row to toggle it in the per-frame explorer.</p>
      </div>
      {active_counter}
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr>{headings}</tr></thead>
        <tbody class="fixed">{fixed_rows}</tbody>
        <tbody class="transcodes">{transcode_rows}</tbody>
      </table>
    </div>
    <pre class="notes-block">{escape(chr(10).join(notes))}</pre>
  </section>
{charts_section}
{per_frame_section}
</div>
<script id="vqm-data" type="application/json">{_safe_json(payload)}</script>
<script>{SCRIPT}</script>
</body>
</html>
"""
    report_path.write_text(html, encoding="utf-8")
