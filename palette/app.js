/* Master Tool Manager palette. Talks to Python via adsk.fusionSendData (returns a
 * Promise in Fusion's Qt browser) and receives pushes via fusionJavaScriptHandler. */
"use strict";

const S = { settings: null, libraries: [], doc: null, index: null, tab: null };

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
  const t0 = Date.now();
  let timer = null;
  if (btn) {
    btn.disabled = true; btn.textContent = "Working…";
    // library reads and writes can take 10 s or more: show that something is happening
    timer = setInterval(() => { btn.textContent = `Working… ${Math.round((Date.now() - t0) / 1000)} s`; }, 1000);
  }
  try { return await fn(); }
  catch (e) { toast(e.message || String(e), true); }
  finally { clearInterval(timer); if (btn) { btn.disabled = false; btn.textContent = label; } }
}

// Load what a tab needs; a failure replaces the tab's "Loading…" with the error and a Retry
// button (unless the user has moved on to another tab).
async function loadView(gen, fn, ...keep) {
  try { return await fn(); }
  catch (e) {
    if (!stale(gen)) view(...keep, h("div", { class: "box warn" }, e.message || String(e), " ",
      h("button", { class: "btn small", onclick: () => render() }, "Retry")));
    return null;
  }
}

// A result that stays until closed (toasts disappear after a few seconds).
function showResult(text, error) {
  const el = $("#result");
  el.className = error ? "error" : "";
  el.replaceChildren(text, h("button", { class: "close", title: "Close", onclick: () => el.classList.add("hidden") }, "✕"));
}

// Renderers draw into the Tools tab's sub-panel when it exists, otherwise into the main view.
function view(...kids) { const v = $("#sub") || $("#view"); v.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); }
// Each render bumps S.gen; a renderer that awaited the add-in checks this before drawing,
// so a slow reply can't draw over a tab the user has since left.
const stale = (gen) => gen !== S.gen;
function go(tab) { S.tab = tab; render(); }

// Fill a section with the result of an async call; errors show in place instead of as a toast.
async function fill(el, fn, msg) {
  const note = h("div", { class: "muted" }, msg || "Working…");
  el.replaceChildren(note);
  const t0 = Date.now();
  const timer = setInterval(() => { note.textContent = `${msg || "Working…"} ${Math.round((Date.now() - t0) / 1000)} s`; }, 1000);
  try { el.replaceChildren(...[await fn()].flat().filter((x) => x)); }
  catch (e) { el.replaceChildren(h("div", { class: "box warn" }, e.message || String(e))); }
  finally { clearInterval(timer); }
}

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

// the Fusion machines this document's setups use, plus the saved one
function fusionMachineSelect(id, value, empty, onchange) {
  const names = docMachineNames();
  if (value && !names.includes(value)) names.push(value);
  return h("select", { id, onchange }, h("option", { value: "" }, empty), names.map((n) => h("option", { value: n, selected: n === value }, n)));
}

function libSelect(id, value, { writableOnly = false, allowEmpty = true } = {}) {
  const libs = S.libraries.filter((l) => !writableOnly || !l.readonly);
  return h("select", { id },
    allowEmpty ? h("option", { value: "" }, "— choose library —") : null,
    libs.map((l) => h("option", { value: l.url, selected: l.url === value },
      `${l.location}${l.folder ? "/" + l.folder : ""} / ${l.name}${l.readonly ? " (read-only)" : ""}`)));
}

// {setup name: Fusion machine name or null}
const setupMachine = (s) => ((S.doc && S.doc.setupMachines) || {})[s] || null;
// Fusion machines that setups in this document use
const docMachineNames = () => [...new Set(((S.doc && S.doc.setups) || []).map(setupMachine).filter(Boolean))];

function setupChecks(id, ticked) {
  const setups = (S.doc && S.doc.setups) || [];
  const many = docMachineNames().length > 1;
  return h("div", { class: "row", id },
    h("span", { class: "muted" }, "Setups:"),
    setups.map((s) => h("label", {}, h("input", { type: "checkbox", value: s, checked: !ticked || ticked.includes(s) }), s,
      many ? h("span", { class: "setup-machine" }, " · " + (setupMachine(s) || "no machine")) : null)));
}
function checkedValues(id) {
  return [...document.querySelectorAll(`#${id} input[type=checkbox]:checked`)].map((c) => c.value);
}

function diffList(diffs, aLabel, bLabel) {
  if (!diffs || !diffs.length) return null;
  return h("div", { class: "diff" }, diffs.map((d) =>
    h("div", {}, h("b", {}, d.label + ": "), `${fmt(d.a)} (${aLabel}) → ${fmt(d.b)} (${bLabel})`)));
}

const toolName = (t) => (t && (t.description || t.type)) || "";

function toolCell(t) {
  if (!t) return h("span", { class: "muted" }, "—");
  return h("span", {}, h("b", {}, T(t.number)), " ", t.description || t.type,
    h("div", { class: "muted" }, `Ø${fmt(t.diameter)} · stick-out ${fmt(t.stickout)} · ${t.holder || "no holder"}`));
}

// files: how many indexed files use the tool, when known
function whereUsedBtn(t, files, loose) {
  return h("button", { class: "btn small", title: files == null ? "Find the files that use this tool"
      : loose ? `No indexed file uses this holder and stick-out; ${files} use the same cutter` : `Used in ${files} indexed file(s)`,
    onclick: () => { S.locate = t; go("locator"); } }, files != null ? `Where used (${files})` : "Where used");
}

// pocket numbers as short ranges: "T2, T7, T11–T15"
function pocketRanges(nums) {
  const out = [];
  [...new Set(nums)].sort((a, b) => a - b).forEach((n) => {
    const last = out[out.length - 1];
    if (last && n === last[1] + 1) last[1] = n; else out.push([n, n]);
  });
  return out.map(([a, b]) => a === b ? T(a) : b === a + 1 ? `${T(a)}, ${T(b)}` : `${T(a)}–${T(b)}`).join(", ");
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

document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.tab === "settings" && S.tab !== "settings") S.prevTab = S.tab;
  go(b.dataset.tab);
}));

function render() {
  if (!S.settings) {
    view(h("div", { class: "box warn" }, S.bootError ? "Could not start: " + S.bootError + " (close and reopen the palette to retry)" : "Loading…"));
    return;
  }
  if (!S.tab) S.tab = S.doc && S.doc.hasCam && machine() ? "job" : "machine";
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === S.tab));
  $("#view").replaceChildren();
  S.gen = (S.gen || 0) + 1;
  ({ job: renderJob, machine: renderMachines, tools: renderTools, locator: renderLocator, settings: renderSettings })[S.tab]();
}

async function onApplied(d) {
  // library edits made before a queued document apply belong to this apply only
  const lib = S.pendingLibrary;
  S.pendingLibrary = null;
  if (d.error) {
    showResult("Apply failed: " + d.error + (lib ? "\nThe library changes were already made:\n" + libraryMessage(lib) : ""), true);
    return;
  }
  const r = d.result || {};
  const parts = [];
  if (r.done && r.done.length) parts.push(`${r.done.length} tool(s) renumbered`);
  if (r.split) parts.push(`${r.split} operation(s) in setups left out kept the old number on their own copy of the tool`);
  if (r.deleted) parts.push(`${r.deleted} unused tool(s) removed`);
  if (r.failed && r.failed.length) parts.push(`${r.failed.length} failed: ` + r.failed.map((f) => f.error).join("; "));
  if (r.moved !== undefined && r.restored === undefined) parts.push(`${r.moved} operation(s) updated, ${r.removed} old tool(s) removed`);
  if (r.warnings && r.warnings.length) parts.push("Warnings:\n" + r.warnings.join("\n"));
  if (r.restored !== undefined) parts.unshift(`Reverted: ${r.restored} tool(s) restored, ${r.readded} re-added, ${r.moved} operation(s) reassigned`);
  if (lib) parts.push(libraryMessage(lib));
  const tail = d.canRevert ? "\nUse Revert (under the tabs) to undo the document change" +
    (lib ? "; library changes are not reverted (restore them from the backup)" : "") +
    ". Fusion's Undo does not reliably undo tool changes." : "";
  const failed = !!(r.failed && r.failed.length);
  showResult((parts.join("\n") || "Done") + tail, failed || !!(r.warnings && r.warnings.length));
  toast(failed ? "Some changes failed: see the message under the tabs" : "Done: details under the tabs", failed);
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
  const KIND = { job: "job changes", renumber: "renumber", syncToDoc: "library → document sync", merge: "duplicate merge", replace: "tool replace" };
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
    mm = mm || { name: "", library_url: "", pockets: null };
    // the chosen Fusion machine's pocket count: filled in when Pockets is empty, offered otherwise
    const fmPockets = h("span", {});
    const offerPockets = () => {
      const box = $("#m-pockets"), fm = $("#m-fm");
      if (!box || !fm) return;
      const x = docMachines.find((d) => d.name === fm.value && d.pockets);
      if (x && !box.value) box.value = x.pockets;
      fmPockets.replaceChildren(x && String(x.pockets) !== box.value
        ? h("button", { class: "btn small", onclick: () => { box.value = x.pockets; offerPockets(); } }, `Use ${x.pockets} (from ${x.name})`) : "");
    };
    setTimeout(offerPockets, 0);
    return h("div", { class: "box" },
      h("h3", {}, mm.id ? "Edit machine" : "Add machine"),
      h("div", { class: "row" }, h("label", {}, "Name ", h("input", { type: "text", id: "m-name", value: mm.name }))),
      h("div", { class: "row" }, "Loaded-tools library ", libSelect("m-lib", mm.library_url, { writableOnly: true }),
        h("button", { class: "btn small", title: "Re-read the library list after creating a library in Fusion",
          onclick: (e) => busy(e.target, async () => {
            const v = $("#m-lib").value;
            S.libraries = await call("libraries");
            $("#m-lib").replaceWith(libSelect("m-lib", v, { writableOnly: true }));
            const u = $("#m-unlib").value;
            $("#m-unlib").replaceWith(libSelect("m-unlib", u, { writableOnly: true }));
          }) }, "↻ Refresh list")),
      h("div", { class: "row" }, "Unloaded (standard) tools library ", libSelect("m-unlib", mm.unloaded_library_url, { writableOnly: true }),
        h("span", { class: "muted" }, " optional: tools you keep for this machine that are not in it now; their T-number is their home pocket")),
      h("div", { class: "row" }, "Fusion machine ", fusionMachineSelect("m-fm", mm.fusion_machine, "— any —", offerPockets),
        h("span", { class: "muted" }, " optional: the Job tab ticks the setups that use it")),
      h("div", { class: "row" }, h("label", {}, "Pockets ", h("input", { type: "number", id: "m-pockets", min: 1, value: mm.pockets || "", oninput: () => offerPockets() })),
        " ", fmPockets),
      offsetsForm(offsetsRule(mm.id ? mm : null)),
      h("div", { class: "row" },
        h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
          const data = { name: $("#m-name").value.trim(), library_url: $("#m-lib").value, unloaded_library_url: $("#m-unlib").value,
            fusion_machine: $("#m-fm").value || null, pockets: parseInt($("#m-pockets").value, 10) || null,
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
    m ? h("button", { class: "btn small", onclick: () => { S.editing = "edit"; render(); } }, "Edit machine") : null);

  if (!m) return view(h("div", { class: "box" }, h("h3", {}, "Welcome"),
      "Start by adding a machine. Each machine has a ", h("b", {}, "loaded-tools library"),
      ": an ordinary Fusion tool library listing what is in its tool changer, with each tool's T-number set to its pocket. ",
      "Once a machine is set up, the Job tab checks any CAM document against it."), form(null));
  if (S.editing === "new") return view(top, form(null));
  if (S.editing === "edit") return view(top, form(m));
  view(top, h("div", { class: "muted" }, "Loading loaded tools…"));
  const gen = S.gen;
  const slow = setTimeout(() => { if (!stale(gen)) view(top, h("div", { class: "muted" }, "Reading the machine's libraries (Cloud libraries can take a while)…")); }, 1500);
  const r = await loadView(gen, () => call("machineView", { machine_id: m.id }), top);
  clearTimeout(slow);
  if (!r || stale(gen)) return;
  await loadView(gen, async () => {   // a failure building the tables shows Retry too
    const notes = [];
    if (r.empty.length) notes.push(h("div", {}, `Empty pockets (${r.empty.length}): ${pocketRanges(r.empty)}`));
    if (r.over.length) notes.push(h("div", { class: "warn" }, `Above pocket count: ${pocketRanges(r.over)}`,
      !r.unloaded ? h("span", { class: "muted" }, ". To unload tools, choose an unloaded (standard) tools library: Edit machine.") : null));
    if (r.dupNumbers.length) notes.push(h("div", { class: "warn" }, `Numbers used twice: ${pocketRanges(r.dupNumbers)}`));
    const moved = (res, what) => {
      showResult(`${what}\n` + libraryMessage({ loaded: res.loaded, unloaded: res.unloaded }), res.loaded.warnings.length > 0);
      render();
    };
    const unloadBtn = (t) => r.unloaded ? h("button", { class: "btn small danger", title: "Move this tool to the unloaded library; T" + t.number + " becomes its home pocket",
      onclick: (e) => busy(e.target, async () => {
        const msg = t.status === "permanent"
          ? `${T(t.number)} ${t.description} is marked PERMANENT. Unload it anyway?\n\nIt moves to the unloaded library with ${T(t.number)} as its home pocket. Both libraries are backed up first.`
          : `Unload ${T(t.number)} ${t.description}?\n\nIt moves to the unloaded library with ${T(t.number)} as its home pocket. Both libraries are backed up first.`;
        if (!confirm(msg)) return;
        moved(await call("unloadTool", { machine_id: m.id, key: t.key, number: t.number }), `Unloaded ${T(t.number)} ${t.description}.`);
      }) }, "Unload") : null;
    const standard = !r.unloaded ? (r.over.length ? null : h("div", { class: "muted" }, "Tip: choose an unloaded (standard) tools library (Edit machine) to unload tools without losing them, and to load standard tools from the Job tab."))
      : [h("h3", {}, `Standard tools, not loaded (${r.unloaded.length})`),
        !r.unloaded.length ? h("div", { class: "muted" }, "None. Unload a tool above, or add a job's tool from the Job tab.")
          : h("table", { class: "pockets" },
            h("tr", {}, h("th", {}, "Tool (T = its home pocket)"), h("th", {}, "")),
            r.unloaded.map((t) => h("tr", {},
              h("td", {}, toolCell(t)),
              h("td", { class: "acts" }, t.loadTo == null ? h("span", { class: "muted" }, "No free pocket") : h("button", { class: "btn small", title: t.loadTo === t.number ? "Load into its home pocket" : `Home ${T(t.number)} is taken; loads into the first empty pocket`,
                onclick: (e) => busy(e.target, async () => {
                  const res = await call("loadStandard", { machine_id: m.id, key: t.key, number: t.number });
                  moved(res, `Loaded ${t.description} into ${T(res.pocket)}.`);
                }) }, `Load → ${T(t.loadTo)}`), whereUsedBtn(t, t.files, t.filesLoose)))))];
    view(top,
      h("div", { class: "box" }, h("b", {}, `${r.rows.length} tool(s) loaded`), ` of ${m.pockets || "?"} pockets`, notes),
      h("table", { class: "pockets" },
        h("tr", {}, ["Tool", "Pocket", ""].map((x) => h("th", {}, x))),
        r.rows.map((t) => h("tr", {},
          h("td", {}, toolCell(t)),
          h("td", {}, h("select", { title: "Permanent pockets are never suggested for unloading or overwriting", onchange: (e) => busy(null, async () => {
            await call("setStatus", { machine_id: m.id, number: t.number, status: e.target.value });
            toast(`${T(t.number)} marked ${e.target.value === "permanent" ? "Permanent" : "Job"}`);
          }) },
            h("option", { value: "permanent", selected: t.status === "permanent" }, "Permanent"),
            h("option", { value: "job", selected: t.status !== "permanent" }, "Job"))),
          h("td", { class: "acts" }, whereUsedBtn(t, t.files, t.filesLoose), unloadBtn(t))))),
      standard);
  }, top);
}

// ------------------------------------------------------------------ Job
// One table of the job's tools, an action dropdown on each, and one Apply button.
const JOB_STATE = { loaded: "In machine", loaded_differs: "In machine, details differ",
  near: "Same cutter, different holder/stick-out", missing: "Not in machine", standard: "Standard tool, not loaded",
  unused: "Not used by any operation" };
const LIB_ACTIONS = ["to_library", "add_to_library", "add_to_library_pick", "to_library_job_number", "load_standard",
  "load_standard_pick", "add_to_unloaded"];
// a choice is an option id, or "<id>:<pocket>" for the "...a pocket you choose" options
const baseId = (v) => String(v || "leave").split(":")[0];

function renderJob() {
  if (!S.doc || !S.doc.hasCam) {
    return view(h("div", { class: "box warn" }, "Open a document with Manufacture setups to check it against a machine."));
  }
  const m = machine();
  if (!m) {
    return view(h("div", { class: "box warn" }, "Add a machine first, so the job can be checked against what is loaded in it. ",
      h("button", { class: "btn small primary", onclick: () => go("machine") }, "Set up a machine")));
  }
  const all = S.doc.setups || [];
  // the machine's own setups (and setups with no machine) when it is linked to a Fusion machine;
  // the user's unticked setups are kept across refreshes of the same document and machine
  const own = m.fusion_machine ? all.filter((s) => !setupMachine(s) || setupMachine(s) === m.fusion_machine) : all;
  const kept = S.jobOff && S.jobOff.doc === S.doc.name && S.jobOff.machine === m.id ? S.jobOff.names : null;
  const ticked = kept ? all.filter((s) => !kept.includes(s)) : own;
  const setups = setupChecks("jb-setups", ticked);
  const pickMachine = h("select", { title: "The machine to check the job against",
    onchange: (e) => busy(null, async () => { S.settings = await call("setActiveMachine", { id: e.target.value }); renderHeader(); render(); }) },
    (S.settings.machines || []).map((x) => h("option", { value: x.id, selected: x.id === m.id }, x.name)));
  // which Fusion machine is this one? asked once, when the document's setups use several
  const link = !m.fusion_machine && docMachineNames().length > 1 ? h("div", { class: "box" },
    "Setups here use different machines. Which Fusion machine is ", h("b", {}, m.name), "? ",
    fusionMachineSelect("jb-fm", null, "— choose —"), " ",
    h("button", { class: "btn small", onclick: (e) => busy(e.target, async () => {
      if (!$("#jb-fm").value) throw new Error("Choose the Fusion machine.");
      S.settings = await call("linkFusionMachine", { machine_id: m.id, name: $("#jb-fm").value });
      S.jobOff = null; render();
    }) }, "Save")) : null;
  const leftOut = h("div", { class: "muted" });
  if (!S.jobChoices || S.jobChoices.doc !== S.doc.name) S.jobChoices = { doc: S.doc.name, map: {} };
  const choices = S.jobChoices.map;
  const setupSum = h("summary", { class: "muted" }, `Setups: all ${all.length}`);
  const body = h("div", {});
  const applyBtn = h("button", { class: "btn primary", disabled: true }, "Apply");
  let plan = null;

  const chosen = () => !plan ? [] : plan.rows.filter((r) => {
    const v = baseId(choices[r.key]);
    const o = r.options.find((x) => x.id === v);
    return v !== "leave" && o && (!o.pick || choices[r.key].includes(":"));
  }).map((r) => [r.key, choices[r.key]]);
  const updateFooter = () => {
    const c = chosen();
    applyBtn.disabled = !c.length;
    applyBtn.textContent = !c.length ? "Choose actions above, then Apply"
      : `Apply ${c.length} change(s)` + (c.some(([, v]) => LIB_ACTIONS.includes(baseId(v))) ? " (libraries are backed up first)" : "");
  };
  const load = () => fill(body, async () => {
    const sel = checkedValues("jb-setups");
    S.jobOff = { doc: S.doc.name, machine: m.id, names: all.filter((x) => !sel.includes(x)) };
    const on = [...new Set(sel.map(setupMachine).filter(Boolean))];
    // a linked machine's picker already says which setups these are; otherwise name their machines
    setupSum.textContent = (sel.length === all.length ? `Setups: all ${all.length}` : `Setups: ${sel.length} of ${all.length}`) +
      (!m.fusion_machine && on.length && docMachineNames().length > 1 ? ` (${on.join(", ")})` : "");
    // setups left out because they're on another machine, grouped by machine
    const other = {};
    all.filter((s) => !sel.includes(s) && setupMachine(s) && setupMachine(s) !== m.fusion_machine)
      .forEach((s) => (other[setupMachine(s)] = other[setupMachine(s)] || []).push(s));
    const groups = Object.entries(other);
    const and = (xs) => xs.length > 1 ? xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1] : xs[0];
    leftOut.textContent = groups.length && m.fusion_machine ? groups.map(([mc, ss]) => `${and(ss)} ${ss.length > 1 ? "are" : "is"} on ${mc}`).join("; ") +
      ": switch machine to check " + (groups.length > 1 || groups[0][1].length > 1 ? "them." : "it.") : "";
    if (!sel.length) {
      plan = null; updateFooter();
      return h("div", { class: "box" }, m.fusion_machine && !own.length
        ? `No setup in this document uses ${m.fusion_machine}. Choose another machine, or tick setups above.`
        : "Tick at least one setup.");
    }
    plan = await call("jobPlan", { machine_id: m.id, setups: sel });
    allUnused.hidden = !plan.rows.some((r) => r.state === "unused");
    updateFooter();
    return jobView(plan, choices, updateFooter, [suggest, allUnused]);
  }, "Reading the job and the machine library (Cloud libraries can take a while)…");
  setups.addEventListener("change", load);

  const suggest = h("button", { class: "btn small", title: "Pick the usual sync action for each tool that needs one",
    onclick: () => {
      if (!plan) return;
      // every row to its suggestion, or Leave as is
      plan.rows.forEach((r) => { if (r.options.length) choices[r.key] = r.suggested || "leave"; });
      body.querySelectorAll("select[data-key]").forEach((x) => { x.value = baseId(choices[x.dataset.key]); x.dispatchEvent(new Event("change")); });
    } }, "Use suggestions");
  const allUnused = h("button", { class: "btn small", title: "Mark every tool that no operation uses for removal from the job",
    onclick: () => {
      if (!plan) return;
      plan.rows.forEach((r) => { if (r.state === "unused") choices[r.key] = "remove"; });
      body.querySelectorAll("select[data-key]").forEach((x) => { x.value = baseId(choices[x.dataset.key]); x.dispatchEvent(new Event("change")); });
    } }, "Select all unused");
  const recheck = h("button", { class: "btn small", title: "Read the loaded library again, e.g. after editing it in Fusion's Tool Library",
    onclick: (e) => busy(e.target, async () => { await call("recheck"); render(); }) }, "↻ Re-check");
  applyBtn.addEventListener("click", () => busy(applyBtn, async () => {
    // library writes can't be reverted from here, and removals delete tools: say what will happen
    const picked = chosen().map(([k, v]) => {
      const row = plan.rows.find((r) => r.key === k);
      return { row, v, o: row.options.find((o) => o.id === baseId(v)) };
    });
    const careful = picked.filter(({ v, o }) => o.risky || LIB_ACTIONS.includes(baseId(v)));
    if (careful.length) {
      const lines = careful.map(({ row, v, o }) => `• ${row.tool.description || row.tool.type}: ` +
        (v.includes(":") ? `${(o.short || o.label).replace(/, choose pocket…$/, "")} into T${v.split(":")[1]}` : o.label));
      const more = picked.length - careful.length;
      if (!confirm("Apply these changes?\n\n" + lines.join("\n") + (more ? `\n…and ${more} document change(s).` : "") +
        "\n\nLibraries are backed up first. Revert undoes document changes only.")) return;
    }
    const send = Object.fromEntries(chosen());
    // the labels shown: Apply is refused if a fresh read would do something else
    const labels = Object.fromEntries(chosen().map(([k, v]) => [k, plan.rows.find((r) => r.key === k).options.find((o) => o.id === baseId(v)).label]));
    const res = await call("applyJob", { machine_id: m.id, setups: checkedValues("jb-setups"), choices: send, labels });
    S.jobChoices.map = {};
    if (res.queued) { S.pendingLibrary = res.library; return; }   // onApplied reports both parts
    showResult(libraryMessage(res.library), libraryWarnings(res.library));
    render();
  }));

  view(h("div", { class: "row" }, h("label", {}, "Machine ", pickMachine), h("details", { open: !ticked.length }, setupSum, setups),
      h("span", { style: "margin-left:auto" }, recheck)),
    link, leftOut, body, h("div", { class: "job-actions" }, applyBtn));
  load();
}

// lib: {loaded, unloaded}, each null or {updated, added, removed, backup, warnings}
function libraryMessage(lib) {
  if (!lib) return "";
  const part = (name, x) => !x ? null : `${name}: ${x.updated} updated, ${x.added} added, ${x.removed} removed.\nBackup: ${x.backup}` +
    (x.warnings.length ? "\n" + x.warnings.join("\n") : "");
  return [part("Machine library", lib.loaded), part("Unloaded library", lib.unloaded)].filter(Boolean).join("\n");
}
function libraryWarnings(lib) {
  return !!lib && [lib.loaded, lib.unloaded].some((x) => x && x.warnings.length > 0);
}

// tools: buttons for the Action column's header (Use suggestions, Select all unused)
function jobView(r, choices, onChange, tools) {
  const p = r.plan;
  // status counts, then the pocket situation on a line of its own
  const kids = [h("div", {}, Object.entries(r.counts).map(([k, n]) => h("span", { class: "chip " + k }, `${JOB_STATE[k]}: ${n}`))),
    p ? h("div", { class: "muted" }, `${p.free} of ${p.pockets} pockets free · ${p.needed} to load`,
      p.unload.length ? [" · unload first: ", h("span", { title: p.unload.map((t) => `${T(t.number)} ${t.description || t.type || ""}`).join("\n") },
        p.unload.map((t) => T(t.number)).join(", "))] : "",
      p.shortfall ? h("span", { class: "warn" }, ` · still ${p.shortfall} pocket(s) short`) : "") : null];
  // a job tool numbered into a pocket that holds another tool is said on its row instead
  const rowKeys = new Set(r.rows.map((x) => x.key));
  const listed = r.conflicts.filter((c) => !(c.kind === "collides_with_loaded" && c.occupant && (c.keys || []).every((k) => rowKeys.has(k))));
  if (listed.length) {
    kids.push(h("details", {}, h("summary", { class: "warn" }, `${listed.length} number problem(s)`),
      h("ul", { class: "plain warn" }, listed.map((c) => h("li", {}, c.message)))));
  }
  if (r.readonly) kids.push(h("div", { class: "muted" }, "The machine's library is read-only, so tools can't be added to it."));
  // pockets picked in other rows, so each pocket list can say which are spoken for
  const picks = () => Object.fromEntries(r.rows.filter((x) => String(choices[x.key] || "").includes(":"))
    .map((x) => [choices[x.key].split(":")[1], x]));
  const defaultPocket = (row) => {
    const taken = picks();
    const ok = (p) => !taken[p.number] || taken[p.number] === row;
    // a standard tool's home pocket first, then the job's own number
    const home = row.standard ? row.standard.home : row.numbers && row.numbers.number;
    const want = r.freePockets.find((p) => p.number === home && ok(p));
    return (want || r.freePockets.find((p) => ok(p) && !p.permanent) || r.freePockets.find(ok) || r.freePockets[0]).number;
  };
  // pockets with a different tool in them, for rows whose number they use
  const occupied = (row) => r.conflicts.filter((c) => c.kind === "collides_with_loaded" && c.occupant && (c.keys || []).includes(row.key));
  const effects = [];
  const refreshPockets = () => {
    effects.forEach((f) => f());
    const taken = picks();
    document.querySelectorAll("select[data-pocket]").forEach((sel) => [...sel.options].forEach((opt) => {
      const p = r.freePockets.find((x) => String(x.number) === opt.value);
      const by = taken[opt.value];
      opt.textContent = T(p.number) + (p.permanent ? " (PERMANENT pocket)" : "") +
        (by && by.key !== sel.dataset.pocket ? ` (chosen for ${by.tool.description || by.tool.type})` : "");
    }));
  };
  setTimeout(refreshPockets, 0);
  const rowView = (row) => {
      const tr = h("tr", { class: row.state });
      let action;
      if (row.options.length) {
        const cur = row.options.some((o) => o.id === baseId(choices[row.key])) ? baseId(choices[row.key]) : "leave";
        const pocketSel = !row.options.some((o) => o.pick) ? null : h("select", { "data-pocket": row.key, title: "Empty pockets in the machine library",
          onchange: (e) => { choices[row.key] = `${baseId(choices[row.key])}:${e.target.value}`; refreshPockets(); onChange(); } },
          r.freePockets.map((p) => h("option", { value: p.number }, T(p.number))));
        const showPocket = (id) => {
          const pick = !!(row.options.find((o) => o.id === id) || {}).pick;
          if (!pocketSel) return;
          pocketSel.classList.toggle("hidden", !pick);
          if (pick && !String(choices[row.key]).includes(":")) choices[row.key] = `${id}:${defaultPocket(row)}`;
          if (pick) pocketSel.value = String(choices[row.key]).split(":")[1];
        };
        // what the chosen option does, in full (the dropdown shows a short label)
        const effect = h("div", { class: "effect" });
        const showEffect = () => {
          const v = choices[row.key] || "leave";
          const o = row.options.find((x) => x.id === baseId(v));
          const p = String(v).includes(":") ? r.freePockets.find((x) => String(x.number) === v.split(":")[1]) : null;
          const text = !o || o.id === "leave" ? "" : p ? `Into empty pocket ${T(p.number)}${p.permanent ? " (a PERMANENT pocket)" : ""}; the job's tool is renumbered to match.`
            : o.label !== (o.short || "").replace(/^⚠ /, "") ? o.label
            : o.id === "remove" ? "Deletes this unused tool from the document (Revert undoes it)." : "";
          effect.textContent = text;
          effect.classList.toggle("risky", !!(o && o.risky) || !!(p && p.permanent));
        };
        action = h("span", {}, h("select", { "data-key": row.key, onchange: (e) => {
          const id = e.target.value;
          const keep = baseId(choices[row.key]) === id ? choices[row.key] : id;
          choices[row.key] = keep;
          showPocket(id);
          tr.classList.toggle("chosen", id !== "leave");
          refreshPockets();
          onChange();
        } }, row.options.map((o) => h("option", { value: o.id, selected: o.id === cur }, o.short || o.label))), " ", pocketSel, effect);
        effects.push(showEffect);
        showPocket(cur);
        tr.classList.toggle("chosen", cur !== "leave");
      } else {
        action = h("span", { class: "muted" }, row.loaded ? `✓ In machine as ${T(row.loaded.number)}` : "—");
      }
      tr.append(h("td", {}, toolCell(row.tool)),
        h("td", {}, h("div", {}, JOB_STATE[row.state]),
          row.loaded && row.state !== "loaded" ? h("div", { class: "muted" }, `Machine: ${T(row.loaded.number)}` + (toolName(row.loaded) === toolName(row.tool) ? "" : ` ${toolName(row.loaded)}`)) : null,
          occupied(row).map((c) => h("div", { class: "warn" }, `${T(c.number)} in the machine holds ${c.occupant}`)),
          row.standard ? h("div", { class: "muted" }, `Standard tool, home ${T(row.standard.home)}` + (row.standard.pocket == null ? " · no free pocket to load it into" : "")) : null,
          diffList(row.diffs, "job", "machine")),
        h("td", {}, action));
      return tr;
  };
  const head = (acts) => h("tr", {}, h("th", {}, "Job tool"), h("th", {}, "Status"),
    h("th", {}, "Action", acts ? h("span", { class: "th-tools" }, acts) : null));
  const todo = r.rows.filter((x) => x.options.length), done = r.rows.filter((x) => !x.options.length);
  kids.push(todo.length ? h("table", { class: "job" }, head(tools), todo.map(rowView))
    : h("div", { class: "box" }, "✓ Nothing to do: every tool in the job matches the machine."));
  if (done.length) {
    kids.push(h("details", { class: "done" }, h("summary", { class: "muted" }, `${done.length} tool(s) already in the machine, nothing to do`),
      h("table", { class: "job" }, head(), done.map(rowView))));
  }
  return kids;
}

// ------------------------------------------------------------------ Renumber library (Tools tab)
function renderLibNumbering() {
  const out = h("div", {});
  view(h("div", { class: "muted" }, "Closes gaps in a library: numbers its tools 1…n in their current order and fixes H/D that break the machine's offset rule. To renumber a document, use the Job tab."),
    h("div", { class: "row" }, libSelect("nb-lib", S.numLib || (machine() && machine().library_url), { writableOnly: true }),
      h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
        const args = { target: "library", url: (S.numLib = $("#nb-lib").value) };
        if (!args.url) throw new Error("Choose a library.");
        const r = await call("numberingPreview", args);
        out.replaceChildren(...numberingView(r, args));
      }) }, "Preview")), out);
}

function numberingView(r, args, { conflicts = true } = {}) {
  const kids = [];
  if (r.offsets) kids.push(h("div", { class: "muted" }, `Offset rule: ${r.offsets}`));
  if (conflicts && r.conflicts.length) kids.push(h("h3", {}, "Problems found"), h("ul", { class: "plain warn" }, r.conflicts.map((c) => h("li", {}, c.message))));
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

// ------------------------------------------------------------------ Tools tab
const TOOLS_SUBS = [["duplicates", "Duplicates", () => renderDuplicates()], ["replace", "Replace a tool", () => renderReplace()],
  ["compare", "Compare", () => renderCompare()], ["libnum", "Renumber library", () => renderLibNumbering()]];

function renderTools() {
  const cur = TOOLS_SUBS.find((x) => x[0] === S.toolsSub) || TOOLS_SUBS[0];
  $("#view").replaceChildren(
    h("div", { class: "seg" }, TOOLS_SUBS.map(([k, label]) =>
      h("button", { class: k === cur[0] ? "active" : "", onclick: () => { S.toolsSub = k; render(); } }, label))),
    h("div", { id: "sub" }));
  cur[2]();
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
    h("label", {}, h("input", { type: "checkbox", class: "merge", checked: !g.apart }), h("b", {}, ` Merge ${g.tools.length} copies`)),
    g.apart ? h("div", { class: "muted" }, `Used on different machines (${g.apart.join(", ")}) with different T-numbers, ` +
      "so each machine's setups keep their own. Merging gives them one number. Left unticked.") : null,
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
  const used = r.doc.filter((t) => t.ops);
  if (!used.length) return [h("div", { class: "box" }, "No tool in this document is used by an operation.")];
  const opt = (t, src) => h("option", { value: JSON.stringify({ source: src, key: t.key, url: src === "lib" ? S.repLib : null }) },
    `${src === "lib" ? "[library] " : ""}${T(t.number)} ${toolName(t)} · Ø${fmt(t.diameter)} · stick-out ${fmt(t.stickout)} · ${t.holder || "no holder"}`);
  const from = h("select", { id: "rp-from", onchange: () => fill() }, used.map((t) =>
    h("option", { value: t.key }, `${T(t.number)} ${toolName(t)} (${t.ops} ops)`)));
  const to = h("select", { id: "rp-to" });
  const setups = h("div", {});
  // the new tool can't be the one replaced; the setups ticked are the ones that use it
  const fill = () => {
    const f = used.find((t) => t.key === from.value);
    to.replaceChildren(h("option", { value: "" }, "— choose the new tool —"),
      ...r.doc.filter((t) => t.key !== f.key).map((t) => opt(t, "doc")), ...r.lib.map((t) => opt(t, "lib")));
    setups.replaceChildren(setupChecks("rp-setups", f.setups && f.setups.length ? f.setups : null));
  };
  fill();
  return [
    h("div", { class: "row" }, "Replace ", from),
    h("div", { class: "row" }, "with ", to),
    setups,
    h("div", { class: "muted" }, "Presets are kept by name. If the new tool lacks a preset you'll get a warning and its default preset is used."),
    h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      if (!$("#rp-to").value) throw new Error("Choose the new tool.");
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
  const gen = S.gen;
  const src = await loadView(gen, () => call("compareSources"));
  if (!src || stale(gen)) return;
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
      out.replaceChildren(...compareView(r).filter((k) => k != null));
    }) }, "Compare"), out);
}

function compareView(r) {
  const simple = (title, cls, list) => [h("h3", {}, `${title} (${list.length})`), list.length ? h("table", {},
    list.map((t) => h("tr", { class: cls }, h("td", {}, toolCell(t)), h("td", { class: "acts" }, whereUsedBtn(t))))) : null];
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
  const gen = S.gen;
  const p = await loadView(gen, () => call("projects"));
  if (!p || stale(gen)) return;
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
    h("details", { class: "box", open: st.files ? null : true },
      h("summary", {}, `Index: ${st.files} file(s), ${st.tools} distinct tool(s)` + (st.last_indexed ? `, last run ${new Date(st.last_indexed * 1000).toLocaleString()}` : "")),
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
    S.locate ? null : h("div", { class: "muted" }, "Click “Where used” next to any tool (Machine tab, Duplicates, Compare) to see the files that use it."),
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
      h("div", { class: "muted" }, "H/D offset rules are set per machine: Machine tab → Edit machine.")),
    h("details", { class: "box" }, h("summary", {}, "Advanced"),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-desc", checked: m.use_description }), "Fall back to matching by description")),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-num", checked: m.compare_numbers }), "Report T/H/D number differences")),
      h("div", { class: "muted" }, "Match order: Master Tool Manager id → cutter geometry → product id + vendor → description."),
      h("div", {}, h("label", {}, h("input", { type: "checkbox", id: "st-off", checked: rn.offsets_follow }), "Without a machine: length and diameter offsets follow the T number")),
      h("div", { class: "muted" }, "Used when no machine is involved, and by machines saved before they had their own offset rule.")),
    h("div", { class: "row" }, h("button", { class: "btn primary", onclick: (e) => busy(e.target, async () => {
      S.settings = await call("saveOptions", {
        match: { match_assembly: $("#st-asm").checked, stickout_tol: parseFloat($("#st-tol").value) || 0, use_description: $("#st-desc").checked, compare_numbers: $("#st-num").checked },
        renumber: { offsets_follow: $("#st-off").checked },
      });
      toast("Settings saved");
    }) }, "Save settings"),
    h("button", { class: "btn", onclick: () => go(S.prevTab || null) }, "Back")));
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
