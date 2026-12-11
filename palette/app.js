/* Master Tool Manager palette. Talks to Python via adsk.fusionSendData (returns a
 * Promise in Fusion's Qt browser) and receives pushes via fusionJavaScriptHandler. */
"use strict";

const S = { settings: null, libraries: [], doc: null, index: null, tab: "machines" };

// ------------------------------------------------------------------ plumbing
function waitForAdsk() {
  return new Promise((resolve) => {
    const t = setInterval(() => { if (window.adsk && adsk.fusionSendData) { clearInterval(t); resolve(); } }, 50);
  });
}

async function call(action, data) {
  const raw = await Promise.resolve(adsk.fusionSendData(action, JSON.stringify(data || {})));
  const res = JSON.parse(raw || "{}");
  if (res.error) throw new Error(res.error);
  return res.result;
}

window.fusionJavaScriptHandler = {
  handle(action, data) {
    try {
      const d = JSON.parse(data || "{}");
      if (action === "applied") onApplied(d);
      if (action === "docChanged") { S.doc = d; renderHeader(); render(); renderRevert(); }
    } catch (e) { toast(String(e), true); }
    return "OK";
  },
};

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "checked" || k === "value" || k === "selected" || k === "disabled") el[k] = v;
    else el.setAttribute(k, v);
  }
  for (const c of kids.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const $ = (sel) => document.querySelector(sel);
const fmt = (v) => (v === null || v === undefined || v === "" ? "–" : typeof v === "number" ? +v.toFixed(3) : v);
const T = (n) => (n === null || n === undefined ? "–" : "T" + n);

let toastTimer = null;
function toast(msg, error) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = error ? "error" : "";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), error ? 9000 : 4500);
}

async function busy(btn, fn) {
  const label = btn && btn.textContent;
  if (btn) { btn.disabled = true; btn.textContent = "Working…"; }
  try { return await fn(); }
  catch (e) { toast(e.message || String(e), true); }
  finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
}

function view(...kids) { const v = $("#view"); v.replaceChildren(...kids.flat()); }

// ------------------------------------------------------------------ shared widgets
const OFFSET_MODES = [["match", "H and D = T"], ["fixed", "Fixed offset from T"],
  ["independent", "Independent (not tied to T)"], ["library", "Copy from loaded library"]];

// The machine's H/D rule; machines saved before per-machine rules use the old global setting.
function offsetsRule(mm) {
  if (mm && mm.offsets) return mm.offsets;
  const follow = !S.settings || !S.settings.renumber || S.settings.renumber.offsets_follow !== false;
  return { mode: follow ? "match" : "independent", h_add: 0, d_add: 0 };
}

function describeOffsets(r) {
  const sgn = (n) => (!n ? "" : n > 0 ? `+${n}` : `${n}`);
  if (r.mode === "fixed") return `H = T${sgn(r.h_add)}, D = T${sgn(r.d_add)}`;
  return (OFFSET_MODES.find((x) => x[0] === r.mode) || OFFSET_MODES[0])[1];
}

function machine() {
  const s = S.settings;
  if (!s) return null;
  return (s.machines || []).find((m) => m.id === s.active_machine) || (s.machines || [])[0] || null;
}

function libSelect(id, value, { writableOnly = false, allowEmpty = true } = {}) {
  const libs = S.libraries.filter((l) => !writableOnly || !l.readonly);
  return h("select", { id },
    allowEmpty ? h("option", { value: "" }, "— choose library —") : null,
    libs.map((l) => h("option", { value: l.url, selected: l.url === value },
      `${l.location}${l.folder ? "/" + l.folder : ""} / ${l.name}${l.readonly ? " (read-only)" : ""}`)));
}

function setupChecks(id) {
  const setups = (S.doc && S.doc.setups) || [];
  return h("div", { class: "row", id },
    h("span", { class: "muted" }, "Setups:"),
    setups.map((s) => h("label", {}, h("input", { type: "checkbox", value: s, checked: true }), s)));
}
function checkedValues(id) {
  return [...document.querySelectorAll(`#${id} input[type=checkbox]:checked`)].map((c) => c.value);
}

function diffList(diffs, aLabel, bLabel) {
  if (!diffs || !diffs.length) return null;
  return h("div", { class: "diff" }, diffs.map((d) =>
    h("div", {}, h("b", {}, d.label + ": "), `${fmt(d.a)} (${aLabel}) → ${fmt(d.b)} (${bLabel})`)));
}

function toolCell(t) {
  if (!t) return h("span", { class: "muted" }, "—");
  return h("span", {}, h("b", {}, T(t.number)), " ", t.description || t.type,
    h("div", { class: "muted" }, `Ø${fmt(t.diameter)} · stick-out ${fmt(t.stickout)} · ${t.holder || "no holder"}`));
}

function whereUsedBtn(t) {
  return h("button", { class: "btn small", onclick: () => { S.tab = "locator"; S.locate = t; render(); } }, "Where used");
}

function needDoc() {
  if (S.doc && S.doc.hasCam) return null;
  return h("div", { class: "box warn" }, "Open a document with Manufacture setups to use this tab.");
}

// ------------------------------------------------------------------ header / tabs
function renderHeader() {
  const d = S.doc || {};
  $("#doc-line").textContent = d.name ? `${d.name}${d.hasCam ? ` · ${d.setups.length} setup(s)` : " · no Manufacture data"}` : "No document open";
  const m = machine();
  $("#machine-line").textContent = m ? `Machine: ${m.name} · ${m.pockets || "?"} pockets · Offsets: ${describeOffsets(offsetsRule(m))}` : "No machine set up yet";
  const o = $("#outdated");
  if (d.outdated) {
    o.replaceChildren(`${d.outdated} toolpath(s) out of date `,
      h("button", { class: "btn small", onclick: (e) => busy(e.target, async () => {
        const r = await call("regenerate"); toast(`Regenerating ${r.started} toolpath(s)…`);
      }) }, "Regenerate"));
    o.classList.remove("hidden");
  } else o.classList.add("hidden");
}

document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => { S.tab = b.dataset.tab; render(); }));

function render() {
  if (!S.settings) {
    view(h("div", { class: "box warn" }, S.bootError ? "Could not start: " + S.bootError + " (close and reopen the palette to retry)" : "Loading…"));
    return;
  }
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === S.tab));
  ({ machines: renderMachines, reconcile: renderReconcile, numbering: renderNumbering, sync: renderSync,
     duplicates: renderDuplicates, replace: renderReplace, compare: renderCompare, locator: renderLocator,
     settings: renderSettings })[S.tab]();
}

async function onApplied(d) {
  if (d.error) { toast("Apply failed: " + d.error, true); return; }
  const r = d.result || {};
  const parts = [];
  if (r.done) parts.push(`${r.done.length} tool(s) renumbered`);
  if (r.failed && r.failed.length) parts.push(`${r.failed.length} failed: ` + r.failed.map((f) => f.error).join("; "));
  if (r.moved !== undefined && r.restored === undefined) parts.push(`${r.moved} operation(s) updated, ${r.removed} old tool(s) removed`);
  if (r.warnings && r.warnings.length) parts.push("Warnings:\n" + r.warnings.join("\n"));
  if (r.restored !== undefined) parts.unshift(`Reverted: ${r.restored} tool(s) restored, ${r.readded} re-added, ${r.moved} operation(s) reassigned`);
  const tail = d.canRevert ? "\nUse Revert (top right) to undo this change. Fusion's Undo does not reliably undo tool changes." : "";
  toast((parts.join("\n") || "Done") + tail, !!(r.failed && r.failed.length));
  S.doc = await call("docInfo");
  renderHeader();
  render();
  renderRevert();
}

async function renderRevert() {
  const el = $("#revert");
  let info = { canRevert: false };
  try { info = await call("revertInfo"); } catch (e) { /* no document */ }
  if (!info.canRevert) { el.classList.add("hidden"); return; }
  const KIND = { renumber: "renumber", syncToDoc: "library → document sync", merge: "duplicate merge", replace: "tool replace" };
  el.replaceChildren(`Last change: ${KIND[info.kind] || info.kind} `,
    h("button", { class: "btn small", onclick: (e) => busy(e.target, async () => {
      if (!confirm("Put the document's tools and operations back to how they were before the last change?")) return;
      await call("revert");
    }) }, "Revert"));
  el.classList.remove("hidden");
}

// ------------------------------------------------------------------ Machines
const OFFSET_HELP = {
  match: "Renumbering sets H and D to the T number. Tools where H or D differ from T are flagged.",
  fixed: "Renumbering sets H = T + H offset and D = T + D offset (e.g. D = T + 50 for a shared offset table). Tools breaking the pattern are flagged.",
  independent: "H and D are left alone when renumbering and are not reported as differences.",
  library: "H and D are copied from the matching tool in the loaded library. Tools not in it get H = D = T.",
};

function offsetsForm(r) {
  const fixed = h("span", { id: "m-fixed", class: r.mode === "fixed" ? "" : "hidden" },
    h("label", {}, " H = T + ", h("input", { type: "number", id: "m-hadd", style: "width:4em", value: r.h_add || 0 })),
    h("label", {}, " D = T + ", h("input", { type: "number", id: "m-dadd", style: "width:4em", value: r.d_add || 0 })));
  const help = h("div", { class: "muted", id: "m-offhelp" }, OFFSET_HELP[r.mode]);
  const sel = h("select", { id: "m-offmode", onchange: (e) => {
    $("#m-fixed").classList.toggle("hidden", e.target.value !== "fixed");
    $("#m-offhelp").textContent = OFFSET_HELP[e.target.value];
  } }, OFFSET_MODES.map(([v, label]) => h("option", { value: v, selected: v === r.mode }, label)));
  return [h("div", { class: "row" }, h("label", {}, "Offsets (H/D) ", sel), fixed), help];
}

async function renderMachines() {
  const m = machine();
  const docMachines = (S.doc && S.doc.machines) || [];
  const form = (mm) => {
    mm = mm || { name: "", library_url: "", pockets: (docMachines[0] && docMachines[0].pockets) || 20 };
    return h("div", { class: "box" },
      h("h3", {}, mm.id ? "Edit machine" : "Add machine"),
      h("div", { class: "row" }, h("label", {}, "Name ", h("input", { type: "text", id: "m-name", value: mm.name }))),
      h("div", { class: "row" }, "Loaded-tools library ", libSelect("m-lib", mm.library_url, { writableOnly: true })),
      h("div", { class: "row" }, h("label", {}, "Pockets ", h("input", { type: "number", id: "m-pockets", min: 1, value: mm.pockets || "" })),
        docMachines.filter((x) => x.pockets).map((x) => h("button", { class: "btn small", onclick: () => { $("#m-pockets").value = x.pockets; } },
          `Use ${x.name} (${x.pockets})`))),
      offsetsForm(offsetsRule(mm.id ? mm : null)),
      h("div", { class: "row" },
        h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
          const data = { name: $("#m-name").value.trim(), library_url: $("#m-lib").value, pockets: parseInt($("#m-pockets").value, 10) || null,
            offsets: { mode: $("#m-offmode").value, h_add: parseInt($("#m-hadd").value, 10) || 0, d_add: parseInt($("#m-dadd").value, 10) || 0 } };
          if (mm.id) data.id = mm.id;
          if (!data.name || !data.library_url) throw new Error("Give the machine a name and choose its loaded-tools library.");
          S.settings = await call("saveMachine", { machine: data });
          S.editing = false; renderHeader(); render();
        }) }, "Save"),
        mm.id ? h("button", { class: "btn", onclick: (e) => busy(e.target, async () => {
          if (!confirm(`Remove machine ${mm.name}? (The tool library itself is not deleted.)`)) return;
          S.settings = await call("deleteMachine", { id: mm.id }); S.editing = false; renderHeader(); render();
        }) }, "Remove machine") : null,
        S.editing ? h("button", { class: "btn", onclick: () => { S.editing = false; render(); } }, "Cancel") : null),
      h("div", { class: "muted" }, "Tip: create an empty Local or Cloud library in Fusion's Tool Library (e.g. “VF2 – Loaded”) and number its tools by pocket."));
  };

  const top = h("div", { class: "row" },
    h("select", { onchange: (e) => busy(null, async () => { S.settings = await call("setActiveMachine", { id: e.target.value }); renderHeader(); render(); }) },
      (S.settings.machines || []).map((x) => h("option", { value: x.id, selected: m && x.id === m.id }, x.name))),
    h("button", { class: "btn small", onclick: () => { S.editing = "new"; render(); } }, "Add machine"),
    m ? h("button", { class: "btn small", onclick: () => { S.editing = "edit"; render(); } }, "Edit") : null,
    h("button", { class: "btn small", onclick: (e) => busy(e.target, async () => { S.libraries = await call("libraries"); toast("Library list refreshed"); render(); }) }, "Refresh libraries"));

  if (!m || S.editing === "new") return view(m ? top : null, form(null));
  if (S.editing === "edit") return view(top, form(m));
  view(top, h("div", { class: "muted" }, "Loading loaded tools…"));
  await busy(null, async () => {
    const r = await call("machineView", { machine_id: m.id });
    const notes = [];
    if (r.empty.length) notes.push(h("div", {}, `Empty pockets: ${r.empty.map(T).join(", ")}`));
    if (r.over.length) notes.push(h("div", { class: "warn" }, `Above pocket count: ${r.over.map(T).join(", ")}`));
    if (r.dupNumbers.length) notes.push(h("div", { class: "warn" }, `Numbers used twice: ${r.dupNumbers.map(T).join(", ")}`));
    view(top,
      h("div", { class: "box" }, h("b", {}, `${r.rows.length} tool(s) loaded`), ` of ${m.pockets || "?"} pockets`, notes),
      h("div", { class: "scroll" }, h("table", {},
        h("tr", {}, ["T", "Tool", "Ø", "Stick-out", "Holder", "Status", "Files", ""].map((x) => h("th", {}, x))),
        r.rows.map((t) => h("tr", {},
          h("td", { class: "num" }, T(t.number)), h("td", {}, t.description || t.type),
          h("td", { class: "num" }, fmt(t.diameter)), h("td", { class: "num" }, fmt(t.stickout)), h("td", {}, t.holder || "–"),
          h("td", {}, h("select", { onchange: (e) => busy(null, () => call("setStatus", { machine_id: m.id, number: t.number, status: e.target.value })) },
            h("option", { value: "permanent", selected: t.status === "permanent" }, "Permanent"),
            h("option", { value: "job", selected: t.status !== "permanent" }, "Job"))),
          h("td", { class: "num" }, t.files), h("td", {}, whereUsedBtn(t)))))));
  });
}

// ------------------------------------------------------------------ Reconcile
function renderReconcile() {
  const nd = needDoc(); if (nd) return view(nd);
  const m = machine();
  if (!m) return view(h("div", { class: "box warn" }, "Add a machine on the Machines tab first."));
  const out = h("div", {});
  view(h("div", { class: "muted" }, `Checks this job against what is loaded in ${m.name}. Tools match on cutter + holder + length below holder.`),
    setupChecks("rc-setups"),
    h("div", { class: "row" }, h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const r = await call("reconcile", { machine_id: m.id, setups: checkedValues("rc-setups") });
      out.replaceChildren(...reconcileView(r));
    }) }, "Reconcile")), out);
}

function reconcileView(r) {
  const labels = { loaded: "Loaded", loaded_differs: "Loaded, details differ", near: "Same cutter, holder/stick-out differ", missing: "Not loaded" };
  const kids = [h("div", {}, Object.entries(r.counts).map(([k, n]) => h("span", { class: "chip " + k }, `${labels[k]}: ${n}`)))];
  kids.push(h("table", {},
    h("tr", {}, ["Job tool", "In machine", "Notes"].map((x) => h("th", {}, x))),
    r.rows.map((row) => h("tr", { class: row.state },
      h("td", {}, toolCell(row.tool)), h("td", {}, toolCell(row.loaded)),
      h("td", {}, h("div", {}, labels[row.state]), diffList(row.diffs, "job", "machine"))))));
  if (r.conflicts.length) kids.push(h("h3", {}, "Number problems"), h("ul", { class: "plain warn" }, r.conflicts.map((c) => h("li", {}, c.message))));
  const p = r.plan;
  if (p) {
    kids.push(h("h3", {}, "Load plan"), h("div", { class: "box" },
      h("div", {}, `${p.occupied} of ${p.pockets} pockets used · ${p.free} free · ${p.needed} tool(s) to load`),
      p.unload.length ? h("div", {}, h("b", {}, "Unload first (Job tools, least used): "), p.unload.map((t) => `${T(t.number)} ${t.description}`).join(", ")) : null,
      p.load.length ? h("div", {}, h("b", {}, "Load: "), p.load.map((x) => `${x.tool.description} → T${x.pocket}`).join(", ")) : null,
      p.shortfall ? h("div", { class: "warn" }, `Still ${p.shortfall} pocket(s) short — only Permanent tools remain.`) : null));
  }
  kids.push(h("div", { class: "row" },
    h("button", { class: "btn", onclick: () => { S.tab = "numbering"; S.numTarget = "doc"; S.autoPreview = true; render(); } }, "Renumber document to machine…"),
    h("button", { class: "btn", onclick: () => { S.tab = "sync"; render(); } }, "Sync with loaded library…")));
  return kids;
}

// ------------------------------------------------------------------ Numbering
function renderNumbering() {
  const target = S.numTarget || "doc";
  const m = machine();
  const out = h("div", {});
  const preview = async (btn) => busy(btn, async () => {
    const args = target === "doc" ? { target, machine_id: m && m.id, useMachine: $("#nb-usem") ? $("#nb-usem").checked : false }
      : { target, url: $("#nb-lib").value };
    if (target === "library" && !args.url) throw new Error("Choose a library.");
    const r = await call("numberingPreview", args);
    out.replaceChildren(...numberingView(r, args));
  });
  view(h("div", { class: "row" }, "Renumber ",
      h("label", {}, h("input", { type: "radio", name: "nbt", checked: target === "doc", onchange: () => { S.numTarget = "doc"; render(); } }), "this document"),
      h("label", {}, h("input", { type: "radio", name: "nbt", checked: target === "library", onchange: () => { S.numTarget = "library"; render(); } }), "a library")),
    target === "doc" ? [needDoc(),
      h("div", { class: "row" }, h("label", {}, h("input", { type: "checkbox", id: "nb-usem", checked: !!m, disabled: !m }), m ? `Use ${m.name}'s loaded tool numbers` : "No machine set up")),
      h("div", { class: "muted" }, "Loaded tools keep their pocket number; other tools get the next free number in the order the program uses them.")]
      : [h("div", { class: "row" }, libSelect("nb-lib", S.numLib, { writableOnly: true })), h("div", { class: "muted" }, "Closes gaps: numbers tools 1…n in their current order.")],
    h("div", { class: "row" }, h("button", { class: "btn primary", id: "nb-prev", onclick: (e) => preview(e.target) }, "Preview")), out);
  if (S.autoPreview) { S.autoPreview = false; preview($("#nb-prev")); }
}

function numberingView(r, args) {
  const kids = [];
  if (r.offsets) kids.push(h("div", { class: "muted" }, `Offset rule: ${r.offsets}`));
  if (r.conflicts.length) kids.push(h("h3", {}, "Problems found"), h("ul", { class: "plain warn" }, r.conflicts.map((c) => h("li", {}, c.message))));
  if (!r.changes.length) { kids.push(h("div", { class: "box" }, "Numbers are already correct — nothing to change.")); return kids; }
  kids.push(h("h3", {}, `${r.changes.length} change(s)`), h("table", { id: "nb-table" },
    h("tr", {}, ["", "Tool", "Now (T/H/D)", "New (T/H/D)", "Why"].map((x) => h("th", {}, x))),
    r.changes.map((c, i) => h("tr", { class: c.warning ? "missing" : "" },
      h("td", {}, h("input", { type: "checkbox", checked: true, "data-i": i })), h("td", {}, c.description),
      h("td", { class: "num" }, `${c.old.number}/${c.old.length_offset}/${c.old.diameter_offset}`),
      h("td", { class: "num" }, h("b", {}, `${c.new.number}`), `/${c.new.length_offset}/${c.new.diameter_offset}`),
      h("td", {}, { loaded: "in machine", new: "next free", compact: "close gap", offsets: "H/D only" }[c.reason] || c.reason, c.warning ? h("div", { class: "warn" }, c.warning) : null)))));
  kids.push(h("div", { class: "row" }, h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
    const chosen = [...document.querySelectorAll("#nb-table input:checked")].map((c) => r.changes[+c.dataset.i]);
    if (!chosen.length) throw new Error("Tick at least one tool.");
    const res = await call("applyNumbering", { target: args.target, url: args.url, changes: chosen });
    if (!res.queued) toast(`${res.done} tool(s) renumbered in the library.\nBackup: ${res.backup}`);
  }) }, args.target === "doc" ? "Apply to document" : "Apply to library (backup first)")));
  return kids;
}

// ------------------------------------------------------------------ Sync
function renderSync() {
  const nd = needDoc(); if (nd) return view(nd);
  const m = machine();
  const out = h("div", {});
  view(h("div", { class: "row" }, "Library ", libSelect("sy-lib", S.syncLib || (m && m.library_url))),
    h("div", { class: "row" }, h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      S.syncLib = $("#sy-lib").value;
      if (!S.syncLib) throw new Error("Choose a library.");
      const r = await call("syncPreview", { url: S.syncLib });
      out.replaceChildren(...syncView(r));
    }) }, "Compare document ↔ library")), out);
}

function syncView(r) {
  const toDoc = r.rows.filter((x) => x.lib && x.status === "differs");
  const toLib = r.rows.filter((x) => x.status !== "identical");
  const kids = [];
  kids.push(h("h3", {}, `Library → Document (${toDoc.length})`),
    h("div", { class: "muted" }, "Replaces the document tool with the library tool on every operation that uses it. Presets are kept by name."),
    toDoc.length ? h("table", { id: "sy-todoc" },
      h("tr", {}, ["", "Document tool", "Library tool", "Differences"].map((x) => h("th", {}, x))),
      toDoc.map((x, i) => h("tr", { class: "differs" }, h("td", {}, h("input", { type: "checkbox", "data-i": i })),
        h("td", {}, toolCell(x.doc)), h("td", {}, toolCell(x.lib)), h("td", {}, diffList(x.diffs, "doc", "lib"))))) : h("div", { class: "muted" }, "Nothing to pull."),
    toDoc.length ? h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const items = [...document.querySelectorAll("#sy-todoc input:checked")].map((c) => ({ doc: toDoc[+c.dataset.i].doc.key, lib: toDoc[+c.dataset.i].lib.key }));
      if (!items.length) throw new Error("Tick at least one tool.");
      await call("applySync", { direction: "toDoc", url: r.url, items });
    }) }, "Update document") : null);

  kids.push(h("h3", {}, `Document → Library (${toLib.length})`),
    r.readonly ? h("div", { class: "warn" }, "This library is read-only.") :
      h("div", { class: "muted" }, "Adds new tools, or overwrites the matched library tool with the document version. The library is backed up first."),
    toLib.length && !r.readonly ? h("table", { id: "sy-tolib" },
      h("tr", {}, ["", "Document tool", "Library", "Keep library T#"].map((x) => h("th", {}, x))),
      toLib.map((x, i) => h("tr", { class: x.lib ? "differs" : "missing" },
        h("td", {}, h("input", { type: "checkbox", "data-i": i })), h("td", {}, toolCell(x.doc), diffList(x.diffs, "doc", "lib")),
        h("td", {}, x.lib ? h("span", {}, "update ", toolCell(x.lib)) : "add as new"),
        h("td", {}, x.lib ? h("input", { type: "checkbox", class: "keep", checked: true }) : null)))) : null,
    toLib.length && !r.readonly ? h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const items = [...document.querySelectorAll("#sy-tolib tr")].filter((tr) => tr.querySelector("input[data-i]:checked")).map((tr) => {
        const x = toLib[+tr.querySelector("input[data-i]").dataset.i];
        const keep = tr.querySelector("input.keep");
        return { doc: x.doc.key, lib: x.lib ? x.lib.key : null, keepNumber: keep ? keep.checked : true };
      });
      if (!items.length) throw new Error("Tick at least one tool.");
      const res = await call("applySync", { direction: "toLib", url: r.url, items });
      toast(`${res.updated} updated, ${res.added} added.\nBackup: ${res.backup}` + (res.warnings.length ? "\n" + res.warnings.join("\n") : ""), res.warnings.length > 0);
    }) }, "Update library") : null);
  return kids;
}

// ------------------------------------------------------------------ Duplicates
function renderDuplicates() {
  const target = S.dupTarget || "doc";
  const out = h("div", {});
  view(h("div", { class: "row" }, "Find duplicates in ",
      h("label", {}, h("input", { type: "radio", name: "dpt", checked: target === "doc", onchange: () => { S.dupTarget = "doc"; render(); } }), "this document"),
      h("label", {}, h("input", { type: "radio", name: "dpt", checked: target === "library", onchange: () => { S.dupTarget = "library"; render(); } }), "a library")),
    target === "doc" ? needDoc() : h("div", { class: "row" }, libSelect("dp-lib", S.dupLib, { writableOnly: true })),
    h("div", { class: "muted" }, "Duplicates = same cutter, holder and length below holder (see Settings)."),
    h("div", { class: "row" }, h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const args = { target, url: target === "library" ? (S.dupLib = $("#dp-lib").value) : null };
      if (target === "library" && !args.url) throw new Error("Choose a library.");
      const r = await call("duplicatesPreview", args);
      out.replaceChildren(...dupView(r, args));
    }) }, "Find duplicates")), out);
}

function dupView(r, args) {
  if (!r.groups.length) return [h("div", { class: "box" }, "No duplicates found.")];
  const kids = r.groups.map((g, gi) => h("div", { class: "box", "data-g": gi },
    h("label", {}, h("input", { type: "checkbox", class: "merge", checked: true }), h("b", {}, ` Merge ${g.tools.length} copies`)),
    h("table", {}, h("tr", {}, ["Keep", "Tool", "Ops", ""].map((x) => h("th", {}, x))),
      g.tools.map((t) => h("tr", {}, h("td", {}, h("input", { type: "radio", name: "keep" + gi, value: t.key, checked: t.key === g.survivor })),
        h("td", {}, toolCell(t)), h("td", { class: "num" }, fmt(t.ops)), h("td", {}, whereUsedBtn(t)))))));
  kids.push(h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
    const groups = [...document.querySelectorAll("[data-g]")].filter((b) => b.querySelector(".merge").checked).map((b) => {
      const g = r.groups[+b.dataset.g];
      const keep = b.querySelector("input[type=radio]:checked").value;
      return { survivor: keep, others: g.tools.map((t) => t.key).filter((k) => k !== keep) };
    });
    if (!groups.length) throw new Error("Tick at least one group to merge.");
    const res = await call("applyDuplicates", { target: args.target, url: args.url, groups });
    if (!res.queued) toast(`${res.removed} duplicate(s) removed.\nBackup: ${res.backup}`);
  }) }, args.target === "doc" ? "Merge in document" : "Remove from library (backup first)"));
  return kids;
}

// ------------------------------------------------------------------ Replace
function renderReplace() {
  const nd = needDoc(); if (nd) return view(nd);
  const out = h("div", {});
  const load = (btn) => busy(btn, async () => {
    S.repLib = $("#rp-lib").value;
    const r = await call("replaceSources", { url: S.repLib || null });
    out.replaceChildren(...replaceView(r));
  });
  view(h("div", { class: "row" }, "Replacement tools from library (optional) ", libSelect("rp-lib", S.repLib || (machine() && machine().library_url))),
    h("div", { class: "row" }, h("button", { class: "btn", onclick: (e) => load(e.target) }, "Load tools")), out);
  load(null);
}

function replaceView(r) {
  const opt = (t, src) => h("option", { value: JSON.stringify({ source: src, key: t.key, url: src === "lib" ? S.repLib : null }) },
    `${src === "lib" ? "[library] " : ""}${T(t.number)} ${t.description} · Ø${fmt(t.diameter)} · ${fmt(t.stickout)} · ${t.holder || "no holder"}`);
  return [
    h("div", { class: "row" }, "Replace ", h("select", { id: "rp-from" }, r.doc.filter((t) => t.ops).map((t) =>
      h("option", { value: t.key }, `${T(t.number)} ${t.description} (${t.ops} ops)`)))),
    h("div", { class: "row" }, "with ", h("select", { id: "rp-to" }, r.doc.map((t) => opt(t, "doc")), r.lib.map((t) => opt(t, "lib")))),
    setupChecks("rp-setups"),
    h("div", { class: "muted" }, "Presets are kept by name. If the new tool lacks a preset you'll get a warning and its default preset is used."),
    h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const from = $("#rp-from").value, to = JSON.parse($("#rp-to").value);
      if (to.source === "doc" && to.key === from) throw new Error("Choose a different tool.");
      const all = (S.doc.setups || []), chosen = checkedValues("rp-setups");
      await call("applyReplace", { fromKey: from, to, setups: chosen.length === all.length ? null : chosen });
    }) }, "Replace"),
  ];
}

// ------------------------------------------------------------------ Compare
async function renderCompare() {
  view(h("div", { class: "muted" }, "Loading…"));
  const src = await busy(null, () => call("compareSources"));
  if (!src) return;
  const last = src.last || {};
  const side = (id, def) => {
    const kind = h("select", { id: id + "-kind", onchange: () => refSel() },
      [["active", "Active document"], ["document", "Open document"], ["library", "Library"], ["version", "Earlier version of this document"], ["file", "Tool JSON file"]]
        .map(([v, l]) => h("option", { value: v, selected: v === def.kind }, l)));
    const ref = h("span", { id: id + "-refbox" });
    const refSel = () => {
      const k = kind.value;
      let el = null;
      if (k === "document") el = h("select", { id: id + "-ref" }, src.documents.map((d) => h("option", { value: d, selected: d === def.ref }, d)));
      if (k === "library") el = libSelect(id + "-ref", def.ref, { allowEmpty: false });
      if (k === "version") el = h("select", { id: id + "-ref" }, src.versions.length
        ? src.versions.map((v) => h("option", { value: v.number, disabled: !v.available, selected: String(v.number) === String(def.ref) }, v.label))
        : [h("option", { value: "", disabled: true }, "No earlier versions with a snapshot")]);
      if (k === "file") el = h("span", {}, h("input", { type: "text", id: id + "-ref", value: def.kind === "file" ? def.ref || "" : "", size: 30 }),
        h("button", { class: "btn small", onclick: async () => { const p = await call("pickFile"); if (p) $("#" + id + "-ref").value = p; } }, "Browse"));
      ref.replaceChildren(el || "");
    };
    refSel();
    return h("div", { class: "row" }, h("b", {}, id === "ca" ? "A " : "B "), kind, ref);
  };
  const get = (id) => ({ kind: $("#" + id + "-kind").value, ref: $("#" + id + "-ref") ? $("#" + id + "-ref").value : null });
  const out = h("div", {});
  view(side("ca", last.a || { kind: "active" }), side("cb", last.b || { kind: "library", ref: machine() && machine().library_url }),
    h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      const r = await call("compare", { a: get("ca"), b: get("cb") });
      out.replaceChildren(...compareView(r));
    }) }, "Compare"), out);
}

function compareView(r) {
  const simple = (title, cls, list) => [h("h3", {}, `${title} (${list.length})`), list.length ? h("table", {},
    list.map((t) => h("tr", { class: cls }, h("td", {}, toolCell(t)), h("td", {}, whereUsedBtn(t))))) : null];
  return [
    ...simple("Only in A", "only", r.only_a),
    ...simple("Only in B", "only", r.only_b),
    h("h3", {}, `In both, with differences (${r.differs.length})`),
    r.differs.length ? h("table", {}, r.differs.map((x) => h("tr", { class: "differs" },
      h("td", {}, toolCell(x.a)), h("td", {}, toolCell(x.b)), h("td", {}, diffList(x.diffs, "A", "B"))))) : null,
    h("h3", {}, `Identical (${r.identical.length})`),
    r.identical.length ? h("table", {}, r.identical.map((x) => h("tr", { class: "identical" }, h("td", {}, toolCell(x.a))))) : null,
  ];
}

// ------------------------------------------------------------------ Where used
async function renderLocator() {
  view(h("div", { class: "muted" }, "Loading…"));
  const p = await busy(null, () => call("projects"));
  if (!p) return;
  const chosen = new Set(p.chosen.map((x) => x.id));
  const st = p.stats;
  const results = h("div", {});
  const locate = async (t) => {
    const rows = await call("whereUsed", { asm: t.asm, mtm_id: t.mtm_id });
    let looseRows = [];
    if (!rows.length) looseRows = await call("whereUsed", { cutter: t.cutter });
    const show = rows.length ? rows : looseRows;
    results.replaceChildren(h("h3", {}, `${t.description || t.type}: used in ${show.length} file(s)`),
      !rows.length && looseRows.length ? h("div", { class: "muted" }, "No exact assembly match; showing files using the same cutter in any holder.") : null,
      h("table", {}, h("tr", {}, ["File", "Version", "Setups", "Ops", "T#", ""].map((x) => h("th", {}, x))),
        show.map((f) => h("tr", {}, h("td", {}, h("b", {}, f.name), h("div", { class: "muted" }, `${f.project}/${f.path}`)),
          h("td", { class: "num" }, "v" + f.version), h("td", {}, f.setups), h("td", { class: "num" }, f.ops), h("td", {}, f.numbers),
          h("td", {}, h("button", { class: "btn small", onclick: (e) => busy(e.target, () => call("openFile", { file_id: f.file_id })) }, "Open"))))));
  };
  view(
    h("div", { class: "box" },
      h("div", {}, `Index: ${st.files} file(s), ${st.tools} distinct tool(s)` + (st.last_indexed ? `, last run ${new Date(st.last_indexed * 1000).toLocaleString()}` : "")),
      h("div", { class: "muted" }, "Documents are also indexed automatically whenever you save them."),
      h("h3", {}, "Projects to scan"),
      h("div", { class: "scroll", id: "lc-projects" }, p.all.map((x) => h("div", {}, h("label", {}, h("input", { type: "checkbox", value: x.id, "data-name": x.name, checked: chosen.has(x.id) }), x.name)))),
      h("div", { class: "row" },
        h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
          const projects = [...document.querySelectorAll("#lc-projects input:checked")].map((c) => ({ id: c.value, name: c.dataset.name }));
          await call("setProjects", { projects });
          const r = await call("runIndex", { force: false });
          toast(`Indexed ${r.indexed}, unchanged ${r.skipped}, failed ${r.failed}${r.cancelled ? " (cancelled)" : ""}` + (r.errors.length ? "\n" + r.errors.join("\n") : ""), r.failed > 0);
          renderLocator();
        }) }, "Save & index changed files"),
        h("button", { class: "btn", onclick: (e) => busy(e.target, async () => { const r = await call("runIndex", { force: true }); toast(`Re-indexed ${r.indexed} file(s)`); renderLocator(); }) }, "Re-index all"),
        h("button", { class: "btn", onclick: (e) => busy(e.target, async () => { await call("indexActive"); toast("Active document indexed"); renderLocator(); }) }, "Index this document"))),
    S.locate ? null : h("div", { class: "muted" }, "Click “Where used” on any tool (Machines, Duplicates, Compare) to see the files that use it."),
    results);
  if (S.locate) { const t = S.locate; S.locate = null; busy(null, () => locate(t)); }
}

// ------------------------------------------------------------------ Settings
function renderSettings() {
  const m = S.settings.match, rn = S.settings.renumber;
  view(h("div", { class: "box" },
      h("h3", {}, "Tool matching"),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-asm", checked: m.match_assembly }), "Holder and length below holder must match (assembly match)")),
      h("div", { class: "row" }, h("label", {}, "Stick-out tolerance (mm) ", h("input", { type: "number", id: "st-tol", step: "0.01", min: "0", value: m.stickout_tol }))),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-desc", checked: m.use_description }), "Fall back to matching by description")),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-num", checked: m.compare_numbers }), "Report T/H/D number differences")),
      h("div", { class: "muted" }, "Match order: Master Tool Manager id → cutter geometry → product id + vendor → description.")),
    h("div", { class: "box" }, h("h3", {}, "Renumbering"),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-off", checked: rn.offsets_follow }), "Without a machine: length and diameter offsets follow the T number")),
      h("div", { class: "muted" }, "Each machine has its own offset rule (Machines tab → Edit machine). This setting is used when no machine is involved, and for machines saved before they had one.")),
    h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      S.settings = await call("saveOptions", {
        match: { match_assembly: $("#st-asm").checked, stickout_tol: parseFloat($("#st-tol").value) || 0, use_description: $("#st-desc").checked, compare_numbers: $("#st-num").checked },
        renumber: { offsets_follow: $("#st-off").checked },
      });
      toast("Settings saved");
    }) }, "Save settings"));
}

// ------------------------------------------------------------------ boot
(async function boot() {
  await waitForAdsk();
  try {
    const r = await call("init");
    Object.assign(S, { settings: r.settings, libraries: r.libraries, doc: r.doc, index: r.index });
    renderHeader();
    render();
  } catch (e) {
    S.bootError = e.message || String(e);
    render();
  }
})();
