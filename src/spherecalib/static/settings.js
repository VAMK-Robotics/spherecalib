"use strict";

const savedEl = document.getElementById("saved");
const pending = new Map(); // path -> value

function readField(el) {
  if (el.type === "checkbox") return el.checked;
  if (el.dataset.type === "bool") return el.value === "true";
  if (el.type === "number") {
    if (el.value === "") return el.hasAttribute("data-nullable") ? null : undefined;
    return Number(el.value);
  }
  return el.value;
}

function writeField(el, v) {
  if (el.type === "checkbox") el.checked = !!v;
  else if (el.dataset.type === "bool") el.value = String(!!v);
  else el.value = v == null ? "" : v;
}

const flush = debounce(async () => {
  const items = [...pending.entries()];
  pending.clear();
  let partial = {};
  for (const [path, value] of items) partial = deepMerge(partial, partialFromPath(path, value));
  document.querySelectorAll("input.invalid").forEach(e => e.classList.remove("invalid"));
  try {
    await api("PUT", "/api/config", partial);
    savedEl.className = "saved";
    savedEl.textContent = "Saved ✓";
    setTimeout(() => (savedEl.textContent = ""), 2000);
  } catch (e) {
    savedEl.className = "saved err";
    savedEl.textContent = "Not saved: " + e.message;
    for (const [path] of items) {
      const el = document.querySelector(`[data-path="${path}"]`);
      if (el) el.classList.add("invalid");
    }
  }
}, 500);

function deepMerge(a, b) {
  for (const [k, v] of Object.entries(b)) {
    a[k] = v && typeof v === "object" && !Array.isArray(v) ? deepMerge(a[k] || {}, v) : v;
  }
  return a;
}

async function init() {
  const cfg = await api("GET", "/api/config");
  document.querySelectorAll("[data-path]").forEach(el => {
    writeField(el, getPath(cfg, el.dataset.path));
    const ev = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input";
    el.addEventListener(ev, () => {
      const v = readField(el);
      if (v === undefined) return;
      pending.set(el.dataset.path, v);
      flush();
    });
  });
  const pw = document.getElementById("pw");
  pw.placeholder = cfg.controller.password_set ? "(saved – type to change)" : "";
}

document.getElementById("btnTest").addEventListener("click", e => withBusy(e.target, async () => {
  const out = document.getElementById("testResult");
  out.innerHTML = '<p class="muted">Connecting…</p>';
  const r = await api("POST", "/api/connection/test");
  out.innerHTML = `<table class="checks"><tbody>${r.checks.map(c => `
    <tr><td class="${c.ok ? "ok" : "nok"}">${c.ok ? "OK" : "FAILED"}</td>
    <td>${esc(c.item)}</td><td class="muted">${esc(c.detail || "")}</td></tr>`).join("")}</tbody></table>`;
  toast(r.ok ? "Connection OK" : "Connection test found problems", r.ok ? "ok" : "error");
}));

init().catch(e => toast(e.message, "error"));
