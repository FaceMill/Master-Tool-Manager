"""Reconcile a job against a machine's loaded tools and plan pocket swaps."""

from . import identity
from .tool_model import summary


def reconcile(job_tools, loaded_tools, opts=None, pocket_count=None, status_by_number=None,
              usage_by_assembly=None):
    """Classify job tools against the machine and build a load plan.

    status_by_number  -- {T number: "permanent"|"job"} (missing -> "job")
    usage_by_assembly -- {assembly_key: number of indexed files using it}
    """
    o = identity.opts_with_defaults(opts)
    status_by_number = status_by_number or {}
    usage_by_assembly = usage_by_assembly or {}
    pairs, _ = identity.match_tools(job_tools, loaded_tools, o, one_to_one=False)

    rows = []
    needed_numbers = set()
    missing, missing_seen = [], set()
    for p in sorted(pairs, key=lambda p: (p["a"].get("first_use") is None, p["a"].get("first_use") or 0)):
        a, b = p["a"], p["b"]
        if b is not None and p["physical"]:
            needed_numbers.add(b["number"])
            other = [d for d in p["diffs"] if d["field"] not in ("description",)]
            state = "loaded" if not other else "loaded_differs"
        elif b is not None:
            state = "near"     # same cutter (or id/product) but holder/stick-out/geometry differ
        else:
            state = "missing"
        if state in ("near", "missing"):
            ak = identity.assembly_key(a)
            if ak not in missing_seen:
                missing_seen.add(ak)
                missing.append(a)
        rows.append({"state": state, "tool": summary(a),
                     "loaded": summary(b) if b is not None else None,
                     "via": p["via"], "diffs": p["diffs"]})

    plan = None
    if pocket_count:
        occupied = len({t["number"] for t in loaded_tools})
        free = max(0, pocket_count - occupied)
        short = len(missing) - free
        candidates = [t for t in loaded_tools
                      if t["number"] not in needed_numbers
                      and status_by_number.get(str(t["number"]), status_by_number.get(t["number"], "job")) != "permanent"]
        candidates.sort(key=lambda t: (usage_by_assembly.get(identity.assembly_key(t), 0), -t["number"]))
        unload = candidates[:max(0, short)]
        free_numbers = sorted(set(range(1, pocket_count + 1)) - {t["number"] for t in loaded_tools}
                              | {t["number"] for t in unload})
        load = []
        for t, n in zip(missing, free_numbers):
            load.append({"tool": summary(t), "pocket": n})
        plan = {
            "pockets": pocket_count,
            "occupied": occupied,
            "free": free,
            "needed": len(missing),
            "unload": [summary(t) for t in unload],
            "load": load,
            "shortfall": max(0, short - len(unload)),
        }
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"rows": rows, "counts": counts, "plan": plan}
