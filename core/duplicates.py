"""Find duplicate tools (same physical assembly) in a document or library."""

from . import identity
from .tool_model import summary


def find_duplicates(tools, opts=None):
    """Groups of 2+ tools that are the same tool.

    With match_assembly on, the key is cutter + holder + stick-out; otherwise the
    cutter only. The suggested survivor is the most-used tool, then one carrying an
    MTM id, then the lowest T number.
    """
    o = identity.opts_with_defaults(opts)
    keyfn = identity.assembly_key if o["match_assembly"] else identity.cutter_key
    groups = {}
    for t in tools:
        groups.setdefault(keyfn(t), []).append(t)
    out = []
    for k, ts in groups.items():
        if len(ts) < 2:
            continue
        ranked = sorted(ts, key=lambda t: (-(t.get("ops") or 0), t.get("mtm_id") is None, t.get("number") or 0))
        out.append({
            "group": k,
            "survivor": ranked[0]["key"],
            "tools": [summary(t) for t in ranked],
        })
    out.sort(key=lambda g: g["tools"][0]["number"] or 0)
    return out
