"""Field-by-field differences and grouped tool-list comparison."""

from . import identity
from .tool_model import summary

GEOMETRY_LABELS = {
    "DC": "Diameter", "NOF": "Flutes", "OAL": "Overall length", "LCF": "Flute length",
    "RE": "Corner radius", "SFDM": "Shaft diameter", "TA": "Taper angle", "SIG": "Point angle",
    "TP": "Thread pitch", "NT": "Teeth", "shoulder-length": "Shoulder length",
    "shoulder-diameter": "Shoulder diameter", "CSP": "Coolant support", "HAND": "Right hand",
    "profile": "Form profile",
}


def _holder_label(t):
    h = t.get("holder")
    if not h:
        return "(no holder)"
    return " ".join(x for x in (h.get("vendor"), h.get("product_id"), h.get("description")) if x) or "holder"


def field_diff(a, b, opts=None):
    """List of {"field", "label", "a", "b"} for every compared field that differs."""
    o = identity.opts_with_defaults(opts)
    out = []

    def add(field, label, va, vb):
        if va != vb:
            out.append({"field": field, "label": label, "a": va, "b": vb})

    add("type", "Type", a.get("type"), b.get("type"))
    for k, label in GEOMETRY_LABELS.items():
        ga, gb = a["geometry"].get(k), b["geometry"].get(k)
        if ga is None and gb is None:
            continue
        add(k, label, ga, gb)
    if o["match_assembly"]:
        if identity.holder_key(a) != identity.holder_key(b):
            la, lb = _holder_label(a), _holder_label(b)
            if la == lb:    # no product ID, so compared by shape: say what differs
                lb += " (same name, different holder shape)"
            out.append({"field": "holder", "label": "Holder", "a": la, "b": lb})
        if not identity.stickout_equal(a, b, o["stickout_tol"]):
            out.append({"field": "stickout", "label": "Length below holder",
                        "a": a.get("stickout"), "b": b.get("stickout")})
    if o["compare_numbers"]:
        add("number", "T number", a.get("number"), b.get("number"))
        if o.get("compare_offsets", True):
            add("length_offset", "Length offset", a.get("length_offset"), b.get("length_offset"))
            add("diameter_offset", "Diameter offset", a.get("diameter_offset"), b.get("diameter_offset"))
    add("description", "Description", a.get("description"), b.get("description"))
    add("vendor", "Vendor", a.get("vendor"), b.get("vendor"))
    add("product_id", "Product ID", a.get("product_id"), b.get("product_id"))
    pa, pb = sorted(a.get("presets") or []), sorted(b.get("presets") or [])
    if pa != pb:
        out.append({"field": "presets", "label": "Presets", "a": ", ".join(pa), "b": ", ".join(pb)})
    return out


def compare(a_tools, b_tools, opts=None):
    """Group two tool lists like Tool List Compare: only A / only B / differs / identical."""
    pairs, only_b = identity.match_tools(a_tools, b_tools, opts, one_to_one=True)
    res = {"only_a": [], "only_b": [summary(t) for t in only_b], "differs": [], "identical": []}
    for p in pairs:
        if p["b"] is None:
            res["only_a"].append(summary(p["a"]))
        elif p["diffs"]:
            res["differs"].append({"a": summary(p["a"]), "b": summary(p["b"]),
                                   "via": p["via"], "diffs": p["diffs"]})
        else:
            res["identical"].append({"a": summary(p["a"]), "b": summary(p["b"]), "via": p["via"]})
    return res
