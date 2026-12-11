"""Helpers shared by the Fusion wrappers."""

import adsk.cam
import adsk.core

from ..core import tool_model

ATTR_GROUP = "MTM"
ATTR_ID = "id"

app = adsk.core.Application.get()


def get_cam(doc=None):
    doc = doc or app.activeDocument
    if doc is None:
        return None
    try:
        prod = doc.products.itemByProductType("CAMProductType")
    except Exception:
        return None
    return adsk.cam.CAM.cast(prod) if prod else None


def tool_raw(tool):
    """First tool dict from Tool.toJson()."""
    items = tool_model.parse_tools_json(tool.toJson())
    return items[0] if items else {}


def mtm_id(obj):
    try:
        a = obj.attributes.itemByName(ATTR_GROUP, ATTR_ID)
        return a.value if a else None
    except Exception:
        return None


def set_mtm_id(obj, value):
    try:
        obj.attributes.add(ATTR_GROUP, ATTR_ID, value)
        return True
    except Exception:
        return False


def set_numbers(tool, number=None, length_offset=None, diameter_offset=None):
    """Set T / H / D numbers on a Tool's parameters (does not persist by itself)."""
    for name, val in (("tool_number", number), ("tool_lengthOffset", length_offset),
                      ("tool_diameterOffset", diameter_offset)):
        if val is None:
            continue
        p = tool.parameters.itemByName(name)
        if p is None:
            raise RuntimeError("Tool has no parameter " + name)
        p.expression = str(int(val))
