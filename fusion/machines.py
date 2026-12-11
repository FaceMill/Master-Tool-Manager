"""Read machine info (pocket count) from the active document's setups."""

import adsk.cam


def machines_in_document(cam):
    """[{name, pockets}] for distinct machines assigned to setups."""
    out, seen = [], set()
    if cam is None:
        return out
    for setup in cam.setups:
        m = setup.machine
        if m is None:
            continue
        name = " ".join(x for x in (m.vendor, m.model) if x) or m.description or "Machine"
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
