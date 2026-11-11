// Shared helpers for SphereCalib pages.
"use strict";

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  let data = null;
  const text = await r.text();
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) {
    let msg = data && data.detail !== undefined ? data.detail : text || r.statusText;
    if (Array.isArray(msg)) msg = msg.map(e => `${(e.loc || []).join(".")}: ${e.msg}`).join("; ");
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

function getPath(obj, path) {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}

function partialFromPath(path, value) {
  const keys = path.split(".");
  const out = {};
  let o = out;
  keys.slice(0, -1).forEach(k => { o = o[k] = {}; });
  o[keys[keys.length - 1]] = value;
  return out;
}

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function fmt(v, d = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return Number(v).toFixed(d);
}

function fmtVec(v, d = 3) {
  return v ? `[${v.map(x => fmt(x, d)).join(", ")}]` : "–";
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg, kind = "info") {
  let box = document.getElementById("toast");
  if (!box) {
    box = document.createElement("div");
    box.id = "toast";
    document.body.appendChild(box);
  }
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), kind === "error" ? 8000 : 3500);
}

async function withBusy(button, fn) {
  const label = button.textContent;
  button.disabled = true;
  button.classList.add("busy");
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); }
  finally { button.disabled = false; button.classList.remove("busy"); button.textContent = label; }
}
