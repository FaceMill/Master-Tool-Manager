"""Normalize Fusion tool JSON into a stable, unit-independent dict.

Fusion tool JSON (``Tool.toJson()`` / library files) looks like::

    {"type": "flat end mill", "unit": "millimeters" | "inches",
     "description": ..., "vendor": ..., "product-id": ..., "guid": ...,
     "geometry": {"DC": .., "LB": .., "OAL": .., ...},
     "holder": {"description", "vendor", "product-id", "unit",
                "segments": [{"height", "lower-diameter", "upper-diameter"}]},
     "post-process": {"number", "length-offset", "diameter-offset", ...},
     "start-values": {"presets": [{"name": ..., ...}]}}

``geometry.LB`` is Fusion's "Length below holder" (parameter ``tool_bodyLength``),
i.e. the stick-out. All lengths are converted to millimetres and rounded so that
values coming from documents (stored internally in cm) and from library files
compare equal.
"""

import json

MM_PER_UNIT = {"millimeters": 1.0, "mm": 1.0, "inches": 25.4, "in": 25.4}

# geometry keys that are lengths (converted to mm)
LENGTH_KEYS = {
    "DC", "LB", "LCF", "OAL", "RE", "SFDM", "TP",
    "shoulder-length", "shoulder-diameter",
    "tip-diameter", "tip-length", "tip-offset",
}

DECIMALS = 3


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _round(v, decimals=DECIMALS):
    return None if v is None else round(v, decimals)


def parse_tools_json(text):
    """Return the list of tool dicts in a Fusion tool/library JSON string.

    Accepts a library (``{"data": [...]}``), a single tool, or a list.
    Holder-only entries (``type == "holder"``) are dropped.
    """
    data = json.loads(text) if isinstance(text, str) else text
    if isinstance(data, dict) and "data" in data:
        items = data["data"]
    elif isinstance(data, list):
        items = data
    else:
        items = [data]
    return [t for t in items if isinstance(t, dict) and t.get("type") != "holder"]


def _holder(raw):
    h = raw.get("holder")
    if not isinstance(h, dict) or not h.get("segments"):
        return None
    scale = MM_PER_UNIT.get(str(h.get("unit", raw.get("unit", "millimeters"))).lower(), 1.0)
    segs = []
    for s in h.get("segments", []):
        segs.append([
            _round(_num(s.get("height", 0)) * scale, 2),
            _round(_num(s.get("lower-diameter", 0)) * scale, 2),
            _round(_num(s.get("upper-diameter", 0)) * scale, 2),
        ])
    return {
        "description": h.get("description", "") or "",
        "vendor": h.get("vendor", "") or "",
        "product_id": h.get("product-id", "") or "",
        "segments": segs,
    }


def normalize(raw, key=None, mtm_id=None, extra=None):
    """Convert one raw Fusion tool dict into the normalized form.

    key     -- caller reference (e.g. "doc:3", "lib:12") so results can be mapped back.
    mtm_id  -- Master Tool Manager id read from Tool.attributes, if any.
    extra   -- dict merged in (e.g. {"first_use": 4, "ops": 7, "setups": [...]}).
    """
    unit = str(raw.get("unit", "millimeters")).lower()
    scale = MM_PER_UNIT.get(unit, 1.0)
    geo = {}
    for k, v in (raw.get("geometry") or {}).items():
        if isinstance(v, bool) or k == "profile":
            geo[k] = v
            continue
        n = _num(v)
        if n is None:
            geo[k] = v
        elif k in LENGTH_KEYS:
            geo[k] = _round(n * scale)
        else:
            geo[k] = _round(n)
    if "profile" in (raw.get("geometry") or {}):
        geo["profile"] = json.dumps(raw["geometry"]["profile"], sort_keys=True)

    pp = raw.get("post-process") or {}
    presets = [p.get("name", "") for p in (raw.get("start-values") or {}).get("presets", [])]

    t = {
        "key": key,
        "guid": raw.get("guid", ""),
        "type": raw.get("type", ""),
        "unit": unit,
        "description": raw.get("description", "") or "",
        "vendor": raw.get("vendor", "") or "",
        "product_id": raw.get("product-id", "") or "",
        "number": int(_num(pp.get("number")) or 0),
        "length_offset": int(_num(pp.get("length-offset")) or 0),
        "diameter_offset": int(_num(pp.get("diameter-offset")) or 0),
        "geometry": geo,
        "stickout": geo.get("LB"),
        "holder": _holder(raw),
        "presets": presets,
        "mtm_id": mtm_id or None,
    }
    if extra:
        t.update(extra)
    return t


def summary(t):
    """Small JSON-friendly view of a tool for the palette tables."""
    from . import identity  # local import: identity does not import tool_model
    h = t.get("holder")
    return {
        "key": t.get("key"),
        "asm": identity.assembly_key(t),
        "cutter": identity.cutter_key(t),
        "mtm_id": t.get("mtm_id"),
        "number": t.get("number"),
        "description": t.get("description"),
        "type": t.get("type"),
        "diameter": t["geometry"].get("DC"),
        "stickout": t.get("stickout"),
        "holder": (h["description"] or h["product_id"] or "holder") if h else "",
        "vendor": t.get("vendor"),
        "product_id": t.get("product_id"),
        "ops": t.get("ops"),
        "first_use": t.get("first_use"),
    }
