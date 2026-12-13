"""Document tools: read with usage/program order, and the write operations.

Write functions run from the hidden MTM_Apply command's execute handler
(commands/toolManager/entry.py). Fusion's Undo does not reliably undo them, so
each apply is snapshotted first and can be reverted with restore().
"""

import json
import uuid

import adsk.cam
import adsk.core

from ..core import tool_model
from . import common


def program_order(cam, setup_names=None):
    """{operationId: (index, setup name, op name)} in program order."""
    order = {}
    i = 0
    for setup in cam.setups:
        if setup_names and setup.name not in setup_names:
            continue
        for op in setup.allOperations:
            op = adsk.cam.Operation.cast(op)
            if op is None:
                continue
            order[op.operationId] = (i, setup.name, op.name)
            i += 1
    return order


def doc_tools(cam, setup_names=None, include_unused=True):
    """(normalized tools, {key: Tool}) for the document tool library.

    Each tool gets extra fields: first_use (program order index), ops (count),
    setups (names), operations (names). Keys are "doc:<index>".
    """
    lib = cam.documentToolLibrary
    order = program_order(cam, setup_names)
    tools, objs = [], {}
    for i in range(lib.count):
        t = lib.item(i)
        raw = common.tool_raw(t)
        if not raw:
            continue
        try:
            ops = [adsk.cam.Operation.cast(o) for o in lib.operationsByTool(t)]
        except Exception:
            ops = []
        used = [order[o.operationId] for o in ops if o is not None and o.operationId in order]
        if setup_names and not used:
            continue
        if not used and not include_unused:
            continue
        key = "doc:%d" % i
        extra = {
            "first_use": min(u[0] for u in used) if used else None,
            "ops": len(used),
            "setups": sorted({u[1] for u in used}),
            "operations": [u[2] for u in sorted(used)],
        }
        tools.append(tool_model.normalize(raw, key=key, mtm_id=common.mtm_id(t), extra=extra))
        objs[key] = t
    return tools, objs


def setups(cam):
    return [s.name for s in cam.setups]


# ---------------------------------------------------------------- writes
def renumber(cam, changes):
    """changes: [{key, new: {number, length_offset, diameter_offset}}]"""
    lib = cam.documentToolLibrary
    tools = {"doc:%d" % i: lib.item(i) for i in range(lib.count)}
    done, failed = [], []
    for c in changes:
        t = tools.get(c["key"])
        if t is None:
            failed.append({"key": c["key"], "error": "tool no longer in document"})
            continue
        try:
            n = c["new"]
            common.set_numbers(t, n.get("number"), n.get("length_offset"), n.get("diameter_offset"))
            if not lib.update(t, False):
                raise RuntimeError("DocumentToolLibrary.update returned False")
            done.append(c["key"])
        except Exception as e:
            failed.append({"key": c["key"], "error": str(e)})
    return {"done": done, "failed": failed}


def _preset_name(op):
    try:
        return op.toolPreset.name if op.toolPreset else None
    except Exception:
        return None


def _reassign(op, new_tool, preset_name=None):
    """Give an operation a document tool, keeping its preset by name. Returns warning or None.

    new_tool must be a document tool-library entry (DocumentToolLibrary.item). Seen in
    Fusion (Dec 2026): assigning any other Tool gives the operation its own new copy,
    and so does setting a preset taken from op.tool -- whose presets also often fail
    with "Invalid transient tool". So the preset is taken from new_tool itself.
    """
    preset_name = preset_name or _preset_name(op)
    presets = []
    if preset_name:
        try:
            # itemsByName treats * and ? as wildcards, so confirm the exact name.
            presets = [p for p in new_tool.presets.itemsByName(preset_name)
                       if p.name.lower() == preset_name.lower()]
        except Exception:
            presets = []
    op.tool = new_tool
    if not preset_name:
        return None
    current = _preset_name(op)
    if current and current.lower() == preset_name.lower():
        return None  # e.g. the built-in "Default Preset" of a tool without presets
    if presets:
        try:
            op.toolPreset = presets[0]
            return None
        except Exception:
            pass
    return "%s: preset '%s' not found on the new tool; default preset used" % (op.name, preset_name)


def _add_to_document(lib, tool):
    """Add a tool to the document; return its document entry (or None if not added).

    The entry is found by guid: Fusion doesn't always append. Seen in Fusion (Dec 2026), a
    new entry went in next to copies of the same tool, so the last entry was another tool.
    """
    before = {_guid(lib.item(i)) for i in range(lib.count)}
    lib.add(tool)
    new = [lib.item(i) for i in range(lib.count) if _guid(lib.item(i)) not in before]
    if len(new) == 1:
        return new[0]
    same = [t for t in new if _guid(t) == _guid(tool)]
    return same[0] if same else None


def _with_new_guid(tool):
    """A copy of `tool` with a new guid (and the same MTM id)."""
    d = json.loads(tool.toJson())
    d["guid"] = "{%s}" % uuid.uuid4()
    t = adsk.cam.Tool.createFromJson(json.dumps(d))
    mid = common.mtm_id(tool)
    if mid:
        common.set_mtm_id(t, mid)
    return t


def _guid(tool):
    return common.tool_raw(tool).get("guid")


def _remove_unused(lib, guids):
    removed = 0
    for i in range(lib.count - 1, -1, -1):
        t = lib.item(i)
        if _guid(t) in guids:
            try:
                if not lib.operationsByTool(t):
                    lib.remove(i)
                    removed += 1
            except Exception:
                pass
    return removed


def guids_of(cam, keys):
    """{guid} of the document tools with these "doc:<index>" keys."""
    lib = cam.documentToolLibrary
    out = set()
    for k in keys:
        i = int(k.split(":", 1)[1])
        if 0 <= i < lib.count:
            out.add(_guid(lib.item(i)))
    return out


def keys_by_guid(cam):
    """{guid: "doc:<index>"} for the document's tools now."""
    lib = cam.documentToolLibrary
    return {_guid(lib.item(i)): "doc:%d" % i for i in range(lib.count)}


def remove_unused(cam, guids):
    """Remove document tools with these guids that no operation uses. Returns the count."""
    return _remove_unused(cam.documentToolLibrary, set(guids))


def replace_tools(cam, mapping, setup_names=None, remove_old=True, tag=True, new_in_doc=False):
    """Move operations from old document tools to new tools.

    mapping: [(old doc key, new Tool)] -- new Tool may come from a library or the document.
    new_in_doc: the new tools are already document tools (merging duplicates, or
    replacing with another document tool), so they are never added again.
    Presets are kept by name. Old tools are removed when no operation uses them.
    """
    lib = cam.documentToolLibrary
    tools = {"doc:%d" % i: lib.item(i) for i in range(lib.count)}
    warnings, moved, old_guids = [], 0, set()
    doc_guids, added = {_guid(t) for t in tools.values()}, {}
    for old_key, new_tool in mapping:
        old = tools.get(old_key)
        if old is None:
            warnings.append(old_key + ": tool no longer in document")
            continue
        if tag:
            mid = common.mtm_id(new_tool) or common.mtm_id(old) or uuid.uuid4().hex
            common.set_mtm_id(new_tool, mid)
        all_ops = [adsk.cam.Operation.cast(o) for o in lib.operationsByTool(old)]
        ops = [op for op in all_ops if op is not None
               and not (setup_names and op.parentSetup.name not in setup_names)]
        if new_in_doc:
            target = new_tool
        elif not ops and all_ops:
            # the old tool is only used outside the chosen setups: nothing moves, so don't
            # add an unused copy of the new tool
            target = None
        else:
            target = _document_entry(lib, new_tool, doc_guids, added)
        for op in ops:
            w = _reassign(op, target)
            moved += 1
            if w:
                warnings.append(w)
        old_guids.add(_guid(old))
    removed = _remove_unused(lib, old_guids) if remove_old else 0
    # Fusion moves an operation onto its own copy when given some presets, which can
    # leave an entry added here unused
    _remove_unused(lib, {_guid(e) for e in added.values()})
    return {"moved": moved, "removed": removed, "warnings": warnings}


def split_tool(cam, key, setup_names):
    """Give the operations of these setups their own copy of a document tool.

    Used before renumbering a tool for one machine when setups on another machine use it
    too: the copy keeps the current numbers and presets, the original is then free to
    change. Adding the copy can shift "doc:<index>" keys (Fusion doesn't always append), so
    callers should hold tools by guid across it (see keys_by_guid). Returns the number of
    operations moved.
    """
    lib = cam.documentToolLibrary
    i = int(key.split(":", 1)[1])
    if not 0 <= i < lib.count:
        return 0
    old = lib.item(i)
    ops = [adsk.cam.Operation.cast(o) for o in lib.operationsByTool(old)]
    ops = [op for op in ops if op is not None and op.parentSetup.name in setup_names]
    if not ops:
        return 0
    added = {}
    copy = _document_entry(lib, _with_new_guid(old), {_guid(lib.item(j)) for j in range(lib.count)}, added)
    for op in ops:
        _reassign(op, copy)
    # Fusion moves an operation onto its own copy for some presets, which can leave the
    # entry added here unused
    _remove_unused(lib, {_guid(e) for e in added.values()})
    return len(ops)


def _document_entry(lib, new_tool, doc_guids, added):
    """The document entry to give operations for a tool from outside the document.

    The tool is added once and every operation gets that entry: assigned directly, each
    operation would get its own copy. Several old tools can map to the same library tool;
    the entry added for the first is reused (Fusion refuses to add it twice: "Document
    already contains tool"). A library tool can share its guid with a document tool (the
    document's copy came from that library); added as is, Revert could not tell the two
    apart and would keep the library's version, losing the document's presets (seen in
    Fusion, Dec 2026). So it gets a guid of its own.
    """
    key = new_tool.toJson()
    if key in added:
        return added[key]
    if _guid(new_tool) in doc_guids:
        new_tool = _with_new_guid(new_tool)
    entry = _add_to_document(lib, new_tool) or new_tool
    doc_guids.add(_guid(entry))
    added[key] = entry
    return entry


def outdated_operations(cam):
    out = []
    for op in cam.allOperations:
        op = adsk.cam.Operation.cast(op)
        if op is not None and not op.isToolpathValid:
            out.append(op)
    return out


def regenerate(cam, ops=None):
    coll = adsk.core.ObjectCollection.create()
    for op in ops or outdated_operations(cam):
        coll.add(op)
    if coll.count:
        cam.generateToolpath(coll)
    return coll.count


# ---------------------------------------------------------------- revert
# Ctrl-Z is not reliable for these edits: every DocumentToolLibrary.update is a
# separate undo step, and undo reverts the operations' copy of a tool but not the
# document tool library entry, leaving the two out of step (verified in Fusion
# build 2707). So each apply records this snapshot first and Revert restores it.

def _op_id(op, i):
    return {"index": i, "name": op.name, "setup": op.parentSetup.name if op.parentSetup else ""}


def _param_value(p):
    """Evaluated value of a CAM parameter (falls back to its expression)."""
    try:
        v = p.value.value
        if isinstance(v, float):
            v = round(v, 9)
        if isinstance(v, (int, float, str, bool)) or v is None:
            return v
    except Exception:
        pass
    return p.expression


def snapshot(cam):
    lib = cam.documentToolLibrary
    tools = []
    for i in range(lib.count):
        t = lib.item(i)
        params = list(t.parameters)
        tools.append({"guid": _guid(t), "json": t.toJson(), "mtm_id": common.mtm_id(t),
                      "params": {p.name: p.expression for p in params},
                      "values": {p.name: _param_value(p) for p in params}})
    ops = []
    for i, op in enumerate(cam.allOperations):
        op = adsk.cam.Operation.cast(op)
        if op is None:
            continue
        try:
            ops.append(dict(_op_id(op, i), tool=_guid(op.tool), preset=_preset_name(op)))
        except Exception:
            pass
    return {"tools": tools, "ops": ops}


def fingerprint(snap):
    """What a snapshot says about the document, for 'has it changed since?' checks."""
    # Compare evaluated values, not expressions: after a command finishes Fusion
    # may rewrite an expression (e.g. an offset of '4' becomes 'tool_number')
    # without changing its value.
    tools = sorted((t["guid"] or "", json.dumps(t.get("values", t["params"]), sort_keys=True, default=str))
                   for t in snap["tools"])
    ops = [(o["index"], o["name"], o["tool"], o["preset"]) for o in snap["ops"]]
    return json.dumps([tools, ops])


def _live_ops(cam):
    out = {}
    for i, op in enumerate(cam.allOperations):
        op = adsk.cam.Operation.cast(op)
        if op is not None:
            out[(i, op.name)] = op
    return out


def _live_groups(lib):
    """{guid: [Tool, ...]} -- several document tools can share a guid."""
    out = {}
    for i in range(lib.count):
        t = lib.item(i)
        out.setdefault(_guid(t), []).append(t)
    return out


def restore(cam, snap, after=None):
    """Put the document tool library and operation tools back to a snapshot.

    after: the snapshot taken right after the apply. Only tools the apply added
    (present in `after`, absent from `snap`) are removed, and only if unused.
    """
    lib = cam.documentToolLibrary
    warnings, restored, readded = [], 0, 0
    readded_guids = set()

    want = {}
    for st in snap["tools"]:
        want.setdefault(st["guid"], []).append(st)
    live = _live_groups(lib)
    for guid, entries in want.items():
        tools = live.get(guid, [])
        # pair snapshot entries with live tools of the same guid, in order
        for st, t in zip(entries, tools):
            changed = False
            for p in t.parameters:
                old = st["params"].get(p.name)
                if old is not None and p.expression != old:
                    try:
                        p.expression = old
                        changed = True
                    except Exception:
                        pass
            if changed:
                if lib.update(t, False):
                    restored += 1
                else:
                    warnings.append("Could not restore " + st["params"].get("tool_description", guid or "?"))
        for st in entries[len(tools):]:
            t = adsk.cam.Tool.createFromJson(st["json"])
            if st.get("mtm_id"):
                common.set_mtm_id(t, st["mtm_id"])
            lib.add(t)
            readded += 1
            readded_guids.add(guid)

    live = _live_groups(lib)
    ops = _live_ops(cam)
    moved = 0
    for so in snap["ops"]:
        op = ops.get((so["index"], so["name"]))
        if op is None:
            warnings.append("%s / %s: operation not found" % (so["setup"], so["name"]))
            continue
        targets = live.get(so["tool"])
        if not targets:
            warnings.append("%s: original tool not found" % so["name"])
            continue
        if _guid(op.tool) != so["tool"] or _preset_name(op) != so["preset"]:
            w = _reassign(op, targets[0], so["preset"])
            moved += 1
            if w:
                warnings.append(w)

    # Fusion moves an operation onto its own copy when given some presets; a tool re-added
    # only for such operations is then unused, and is removed
    used_before = {so["tool"] for so in snap["ops"]}
    _remove_unused(lib, readded_guids & used_before)

    removed = 0
    if after is not None:
        before = {st["guid"] for st in snap["tools"]}
        added = {st["guid"] for st in after["tools"]} - before
        if added:
            removed = _remove_unused(lib, added)
    return {"restored": restored, "readded": readded, "moved": moved, "removed": removed,
            "warnings": warnings}
