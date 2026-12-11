"""Per-machine rules for length (H) and diameter (D) offset numbers.

Modes:
* match        H = D = T.
* fixed        H = T + h_add, D = T + d_add (e.g. D = T + 50 on a control with a
               shared offset table).
* independent  H and D are not tied to T: renumbering leaves them alone and they
               are not reported as differences.
* library      H and D come from the matched tool in the machine's loaded
               library; tools not in that library fall back to H = D = T.
"""

MODES = ("match", "fixed", "independent", "library")
DEFAULT = {"mode": "match", "h_add": 0, "d_add": 0}

LABELS = {
    "match": "H and D = T",
    "fixed": "Fixed offset from T",
    "independent": "Independent (not tied to T)",
    "library": "Copy from loaded library",
}


def normalize(rule):
    """Accept a rule dict, or the old global bool (True = match, False = independent)."""
    if rule is None:
        return dict(DEFAULT)
    if isinstance(rule, bool):
        return dict(DEFAULT, mode="match" if rule else "independent")
    out = dict(DEFAULT)
    out.update({k: v for k, v in rule.items() if k in DEFAULT})
    if out["mode"] not in MODES:
        out["mode"] = DEFAULT["mode"]
    for k in ("h_add", "d_add"):
        try:
            out[k] = int(out[k] or 0)
        except (TypeError, ValueError):
            out[k] = 0
    return out


def rule_for_machine(machine, legacy_follow=True):
    """The machine's rule; machines saved before per-machine rules use the old global setting."""
    if machine and machine.get("offsets"):
        return normalize(machine["offsets"])
    return normalize(bool(legacy_follow))


def describe(rule):
    r = normalize(rule)
    if r["mode"] == "fixed":
        return "H = T%s, D = T%s" % (_signed(r["h_add"]), _signed(r["d_add"]))
    return LABELS[r["mode"]]


def _signed(n):
    return "" if not n else ("+%d" % n if n > 0 else "%d" % n)


def compares_offsets(rule):
    """Whether H/D differences between two copies of a tool matter on this machine."""
    return normalize(rule)["mode"] != "independent"


def expected(rule, number, loaded=None):
    """(H, D) a tool numbered `number` should have, or None if H/D are free.

    loaded: the matching tool from the machine's loaded library (used by 'library').
    """
    r = normalize(rule)
    mode = r["mode"]
    if number is None or mode == "independent":
        return None
    if mode == "fixed":
        return number + r["h_add"], number + r["d_add"]
    if mode == "library" and loaded is not None:
        return loaded.get("length_offset"), loaded.get("diameter_offset")
    return number, number


def new_numbers(rule, tool, number, loaded=None):
    """{number, length_offset, diameter_offset} for `tool` renumbered to `number`."""
    exp = expected(rule, number, loaded)
    if exp is None:
        return {"number": number, "length_offset": tool.get("length_offset"),
                "diameter_offset": tool.get("diameter_offset")}
    return {"number": number, "length_offset": exp[0], "diameter_offset": exp[1]}


def mismatch(rule, tool, loaded=None):
    """Message if the tool's H/D break the rule for its current T number, else None."""
    exp = expected(rule, tool.get("number"), loaded)
    if exp is None:
        return None
    have = (tool.get("length_offset"), tool.get("diameter_offset"))
    if have == tuple(exp):
        return None
    why = "the loaded library has" if (normalize(rule)["mode"] == "library" and loaded is not None) \
        else "this machine needs"
    return "%s is T%s with H%s/D%s; %s H%s/D%s" % (
        tool.get("description") or "Tool", tool.get("number"), have[0], have[1], why, exp[0], exp[1])
