"""Read machine info (name, pocket count) from the active document's setups."""

import adsk.cam


def _name(m):
    """A setup machine's name as shown and stored: "vendor model", e.g. "HAAS Mini Mill"."""
    return " ".join(x for x in (m.vendor, m.model) if x) or m.description or "Machine"


def _machine(setup):
    try:
        return setup.machine
    except Exception:
        return None


def setup_machines(cam):
    """{setup name: Fusion machine name, or None when the setup has no machine}."""
    out = {}
    if cam is None:
        return out
    for setup in cam.setups:
        m = _machine(setup)
        out[setup.name] = _name(m) if m is not None else None
    return out


def machines_in_document(cam):
    """[{name, pockets}] for distinct machines assigned to setups."""
    out, seen = [], set()
    if cam is None:
        return out
    for setup in cam.setups:
        m = _machine(setup)
        if m is None:
            continue
        name = _name(m)
        if name in seen:
            continue
        seen.add(name)
        pockets = None
        try:
            for el in m.elements:
                tc = adsk.cam.ToolingCapabilitiesMachineElement.cast(el)
                if tc:
                    pockets = tc.maxToolCount
                    break
        except Exception:
            pass
        out.append({"name": name, "pockets": pockets})
    return out
