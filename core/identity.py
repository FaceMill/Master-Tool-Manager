"""Tool identity and matching.

Fusion gives every copy of a tool a new guid and descriptions drift, so identity
is built from, in priority order:

1. ``mtm_id``          -- our own id stored in Tool.attributes (group "MTM").
2. cutter fingerprint  -- tool type + cutting geometry (tip-* fields excluded:
                          they read back as 0 after reopening a document).
3. product id + vendor
4. description         -- optional, last resort.

A match is then checked at *assembly* level: the cutter plus the holder plus the
length below holder (stick-out). Only an assembly match counts as the physical
tool loaded in a machine pocket.
"""

import hashlib
import json

CUTTER_FIELDS = (
    "DC", "NOF", "OAL", "LCF", "RE", "SFDM", "TA", "SIG", "TP", "NT",
    "shoulder-length", "shoulder-diameter", "CSP", "HAND", "profile",
)

DEFAULT_OPTS = {
    "match_assembly": True,     # holder + stick-out are part of identity
    "stickout_tol": 0.05,       # mm
    "use_description": True,    # allow description as last-resort match
    "compare_numbers": True,    # report T/H/D number differences
    "compare_offsets": True,    # include H/D in those (off for machines whose H/D are independent)
}


def opts_with_defaults(opts=None):
    o = dict(DEFAULT_OPTS)
    if opts:
        o.update({k: v for k, v in opts.items() if v is not None})
    return o


def _hash(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def cutter_key(t):
    g = t["geometry"]
    return _hash([t.get("type", ""), [[k, g[k]] for k in CUTTER_FIELDS if k in g]])


def holder_key(t):
    h = t.get("holder")
    if not h:
        return "none"
    if h.get("product_id"):
        return "pid:" + h.get("vendor", "").strip().lower() + "|" + h["product_id"].strip().lower()
    return "geo:" + _hash(h.get("segments", []))


def assembly_key(t):
    so = t.get("stickout")
    so = None if so is None else round(so, 2)
    return cutter_key(t) + "/" + holder_key(t) + "/" + str(so)


def product_key(t):
    pid = (t.get("product_id") or "").strip().lower()
    return (t.get("vendor", "").strip().lower() + "|" + pid) if pid else None


def stickout_equal(a, b, tol):
    sa, sb = a.get("stickout"), b.get("stickout")
    if sa is None or sb is None:
        return sa == sb
    return abs(sa - sb) <= tol + 1e-9


def assembly_equal(a, b, opts):
    if cutter_key(a) != cutter_key(b):
        return False
    if not opts["match_assembly"]:
        return True
    return holder_key(a) == holder_key(b) and stickout_equal(a, b, opts["stickout_tol"])


def _index(tools, fn):
    idx = {}
    for t in tools:
        k = fn(t)
        if k:
            idx.setdefault(k, []).append(t)
    return idx


def match_tools(a_tools, b_tools, opts=None, one_to_one=True):
    """Pair every tool in ``a_tools`` with its best counterpart in ``b_tools``.

    Returns (pairs, unmatched_b) where each pair is a dict::

        {"a": tool, "b": tool|None, "via": "id"|"geometry"|"product"|"description"|None,
         "physical": bool,   # cutter+holder+stick-out match -> same physical tool
         "diffs": [...], "status": "identical"|"differs"|"missing"}
    """
    from . import diff as _diff  # local import to avoid a cycle

    o = opts_with_defaults(opts)
    lookups = [
        ("id", lambda t: t.get("mtm_id")),
        ("geometry", cutter_key),
        ("product", product_key),
    ]
    if o["use_description"]:
        lookups.append(("description", lambda t: (t.get("description") or "").strip().lower() or None))
    indexes = [(via, fn, _index(b_tools, fn)) for via, fn in lookups]

    used = set()
    pairs = []
    for a in a_tools:
        best, best_via = None, None
        for via, fn, idx in indexes:
            k = fn(a)
            if not k:
                continue
            cands = [b for b in idx.get(k, []) if not (one_to_one and id(b) in used)]
            if not cands:
                continue

            def score(b):
                s = 0
                if assembly_equal(a, b, o):
                    s += 4
                if a.get("number") == b.get("number"):
                    s += 2
                if (a.get("description") or "").lower() == (b.get("description") or "").lower():
                    s += 1
                return s

            best = max(cands, key=score)
            best_via = via
            break
        if best is None:
            pairs.append({"a": a, "b": None, "via": None, "physical": False,
                          "diffs": [], "status": "missing"})
            continue
        if one_to_one:
            used.add(id(best))
        diffs = _diff.field_diff(a, best, o)
        pairs.append({
            "a": a, "b": best, "via": best_via,
            "physical": assembly_equal(a, best, o),
            "diffs": diffs,
            "status": "identical" if not diffs else "differs",
        })
    unmatched_b = [b for b in b_tools if id(b) not in used] if one_to_one else \
        [b for b in b_tools if not any(p["b"] is b for p in pairs)]
    return pairs, unmatched_b
