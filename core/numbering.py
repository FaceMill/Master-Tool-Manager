"""Tool-number conflicts and renumbering against a machine's loaded library.

Rules (no reserved ranges):
* A document tool that is physically the same as a loaded tool (cutter + holder +
  stick-out) takes the loaded tool's T number.
* Any other tool gets the next free number not used by the loaded library,
  assigned in the order the program first uses the tools. Tools that are the same
  assembly share one number.
* Length/diameter offset numbers follow the machine's offset rule (see offsets.py).
"""

from . import identity, offsets


def _first_use_sort(t):
    fu = t.get("first_use")
    return (fu is None, fu if fu is not None else 0, t.get("number") or 0)


def _name(t):
    return t.get("description") or t.get("type") or None


def find_conflicts(doc_tools, loaded_tools=None, opts=None, pocket_count=None, offsets_rule=None):
    o = identity.opts_with_defaults(opts)
    out = []
    phys = {}

    by_number = {}
    for t in doc_tools:
        by_number.setdefault(t["number"], []).append(t)
    for n, ts in sorted(by_number.items()):
        if len({identity.assembly_key(t) for t in ts}) > 1:
            out.append({"kind": "number_shared", "number": n,
                        "message": "T%d is used by %d different tools" % (n, len(ts)),
                        "keys": [t["key"] for t in ts]})

    by_asm = {}
    for t in doc_tools:
        by_asm.setdefault(identity.assembly_key(t), []).append(t)
    for ts in by_asm.values():
        nums = sorted({t["number"] for t in ts})
        if len(nums) > 1:
            out.append({"kind": "multiple_numbers", "number": nums[0],
                        "message": "%s has several numbers: %s" % (
                            ts[0]["description"] or "Tool", ", ".join("T%d" % n for n in nums)),
                        "keys": [t["key"] for t in ts]})

    if loaded_tools is not None:
        pairs, _ = identity.match_tools(doc_tools, loaded_tools, o, one_to_one=False)
        loaded_numbers = {t["number"]: t for t in loaded_tools}
        phys = {p["a"]["key"]: p["b"] for p in pairs if p["b"] is not None and p["physical"]}
        for p in pairs:
            a, b = p["a"], p["b"]
            if b is not None and p["physical"] and a["number"] != b["number"]:
                out.append({"kind": "disagrees_with_machine", "number": a["number"],
                            "message": "%s is T%d here but T%d in the machine" % (
                                a["description"] or "Tool", a["number"], b["number"]),
                            "keys": [a["key"]]})
            elif not (b is not None and p["physical"]) and a["number"] in loaded_numbers:
                lt = loaded_numbers[a["number"]]
                mine, theirs = _name(a), _name(lt)
                if theirs is None:
                    theirs = "a different tool"
                elif mine == theirs:    # same name: the holder, stick-out or cutter differs
                    theirs = "a different " + theirs
                mine = mine or "a tool"
                out.append({"kind": "collides_with_loaded", "number": a["number"],
                            "message": "T%d here is %s, but the machine has %s in T%d" % (
                                a["number"], mine, theirs, a["number"]),
                            "occupant": _name(lt) or "a tool",
                            "keys": [a["key"]]})

    if offsets_rule is not None:
        for t in doc_tools:
            msg = offsets.mismatch(offsets_rule, t, phys.get(t["key"]))
            if msg:
                out.append({"kind": "offsets", "number": t["number"], "message": msg, "keys": [t["key"]]})

    if pocket_count:
        for t in doc_tools:
            if t["number"] > pocket_count:
                out.append({"kind": "over_capacity", "number": t["number"],
                            "message": "T%d is above the machine's %d pockets" % (t["number"], pocket_count),
                            "keys": [t["key"]]})
    return out


def plan_renumber(doc_tools, loaded_tools, opts=None, offsets_rule=True, pocket_count=None):
    """Return a list of changes [{key, description, old{}, new{}, reason, warning}].

    offsets_rule: an offsets rule dict (or the old bool) deciding the new H/D.
    """
    o = identity.opts_with_defaults(opts)
    loaded_tools = loaded_tools or []
    pairs, _ = identity.match_tools(doc_tools, loaded_tools, o, one_to_one=False)
    phys = {p["a"]["key"]: p["b"] for p in pairs if p["b"] is not None and p["physical"]}

    used = {t["number"] for t in loaded_tools}
    assigned_by_asm = {}
    changes = []

    def next_free():
        n = 1
        while n in used:
            n += 1
        used.add(n)
        return n

    for t in sorted(doc_tools, key=_first_use_sort):
        if t["key"] in phys:
            n, reason = phys[t["key"]]["number"], "loaded"
        else:
            ak = identity.assembly_key(t)
            if ak not in assigned_by_asm:
                assigned_by_asm[ak] = next_free()
            n, reason = assigned_by_asm[ak], "new"
        new = offsets.new_numbers(offsets_rule, t, n, phys.get(t["key"]))
        old = {k: t[k] for k in ("number", "length_offset", "diameter_offset")}
        if new["number"] == old["number"] and new != old:
            reason = "offsets"  # only H/D change
        warning = None
        if pocket_count and n > pocket_count:
            warning = "T%d is above the machine's %d pockets" % (n, pocket_count)
        if new != old or warning:
            changes.append({"key": t["key"], "description": t["description"],
                            "old": old, "new": new, "reason": reason, "warning": warning})
    return changes


def compact_library(tools, offsets_rule=True):
    """Renumber library tools 1..n keeping their current order.

    With the 'library' rule the library is the source of its own H/D, so they are
    kept as they are.
    """
    rule = offsets.normalize(offsets_rule)
    if rule["mode"] == "library":
        rule = offsets.normalize(False)
    changes = []
    for i, t in enumerate(sorted(tools, key=lambda t: (t["number"], t.get("description", ""))), start=1):
        new = offsets.new_numbers(rule, t, i)
        old = {k: t[k] for k in ("number", "length_offset", "diameter_offset")}
        if new != old:
            changes.append({"key": t["key"], "description": t["description"], "old": old, "new": new,
                            "reason": "compact" if i != t["number"] else "offsets", "warning": None})
    return changes


def library_offset_conflicts(tools, offsets_rule):
    """H/D that break the rule inside a library (none for 'independent' or 'library')."""
    rule = offsets.normalize(offsets_rule)
    if rule["mode"] in ("independent", "library"):
        return []
    out = []
    for t in tools:
        msg = offsets.mismatch(rule, t)
        if msg:
            out.append({"kind": "offsets", "number": t["number"], "message": msg, "keys": [t["key"]]})
    return out


def duplicate_numbers(numbers_by_key):
    """{key: number} -> {number: [keys]} for numbers used more than once."""
    seen = {}
    for k, n in numbers_by_key.items():
        seen.setdefault(n, []).append(k)
    return {n: ks for n, ks in seen.items() if len(ks) > 1}
