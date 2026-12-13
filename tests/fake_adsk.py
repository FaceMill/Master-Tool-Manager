"""A tiny in-memory stand-in for the parts of ``adsk`` the add-in uses.

It mimics Fusion's documented semantics that matter to us:
* library items are *copies*; changes persist only via update()/updateToolLibrary();
* assigning Operation.tool copies the tool into the document library, reusing an
  identical existing tool, and resets the preset to the tool's default.
"""

import copy
import json
import sys
import types
import uuid


# ------------------------------------------------------------------ cam objects
class Attr:
    def __init__(self, value):
        self.value = value


class Attributes:
    def __init__(self, store):
        self.store = store

    def itemByName(self, group, name):
        v = self.store.get(group + "/" + name)
        return Attr(v) if v is not None else None

    def add(self, group, name, value):
        self.store[group + "/" + name] = value
        return Attr(value)


PARAM_MAP = {"tool_number": "number", "tool_lengthOffset": "length-offset", "tool_diameterOffset": "diameter-offset"}


class Param:
    def __init__(self, tool, name):
        self.tool, self.name = tool, name

    @property
    def expression(self):
        return str(self.tool.raw["post-process"][PARAM_MAP[self.name]])

    @expression.setter
    def expression(self, v):
        self.tool.raw["post-process"][PARAM_MAP[self.name]] = int(v)


class Params:
    def __init__(self, tool):
        self.tool = tool

    def itemByName(self, name):
        return Param(self.tool, name) if name in PARAM_MAP else None

    def __iter__(self):
        return iter([Param(self.tool, n) for n in PARAM_MAP])


# Preset names that always move the operation onto its own copy of the tool, even when
# taken from a document entry (seen in Fusion, Dec 2026, with a drilling preset).
COPY_ON_PRESET = set()


class Preset:
    def __init__(self, name, from_doc_entry=False):
        self.name = name
        self.from_doc_entry = from_doc_entry


class Presets:
    def __init__(self, tool):
        self.tool = tool

    def itemsByName(self, name):
        return [Preset(p["name"], self.tool.doc_entry) for p in self.tool.raw.get("start-values", {}).get("presets", [])
                if p["name"].lower() == name.lower()]


class Tool:
    def __init__(self, raw, attrs=None):
        self.raw = copy.deepcopy(raw)
        self.attrs = dict(attrs or {})
        self.doc_entry = False      # True only for DocumentToolLibrary.item() results

    def copy(self):
        return Tool(self.raw, self.attrs)

    def toJson(self):
        return json.dumps(self.raw)

    @property
    def parameters(self):
        return Params(self)

    @property
    def presets(self):
        return Presets(self)

    @property
    def attributes(self):
        return Attributes(self.attrs)

    @staticmethod
    def createFromJson(s):
        d = json.loads(s)
        if isinstance(d, dict) and "data" in d:
            d = d["data"][0]
        return Tool(d)


class ToolLibrary:
    def __init__(self, tools=None):
        self.tools = [t.copy() for t in (tools or [])]

    @property
    def count(self):
        return len(self.tools)

    def item(self, i):
        return self.tools[i].copy()

    def add(self, t):
        self.tools.append(t.copy())
        return True

    def remove(self, i):
        del self.tools[i]
        return True

    def toJson(self):
        return json.dumps({"data": [t.raw for t in self.tools]})

    @staticmethod
    def createEmpty():
        return ToolLibrary()

    @staticmethod
    def cast(x):
        return x


def _same(a, b):
    ra, rb = dict(a.raw), dict(b.raw)
    ra.pop("guid", None)
    rb.pop("guid", None)
    return ra == rb


class DocumentToolLibrary(ToolLibrary):
    def __init__(self, cam, tools=None):
        super().__init__(tools)
        self.cam = cam

    def add(self, t):
        if any(x.raw == t.raw and x.attrs == t.attrs for x in self.tools):
            raise RuntimeError("3 : Document already contains tool")    # as Fusion does
        # Fusion doesn't always append: seen in Fusion (Dec 2026), a new entry went in next to
        # copies of the same tool, ahead of others. Inserting at the front catches code that
        # takes the last entry, or relies on "doc:<index>" keys staying put across an add.
        self.tools.insert(0, t.copy())
        return True

    def item(self, i):
        t = self.tools[i].copy()
        t.doc_entry = True
        return t

    def operationsByTool(self, t):
        if not any(x.raw["guid"] == t.raw["guid"] for x in self.tools):
            raise RuntimeError("tool not in document")
        return [op for op in self.cam.all_ops() if op.guid == t.raw["guid"]]

    def update(self, t, feeds):
        for i, x in enumerate(self.tools):
            if x.raw["guid"] == t.raw["guid"]:
                self.tools[i] = t.copy()
                return True
        raise RuntimeError("tool not in document")

    def adopt(self, t):
        """What Fusion does when a tool is assigned to an operation (seen in Fusion,
        Dec 2026): a document entry is reused; any other Tool becomes a new copy."""
        if t.doc_entry:
            for x in self.tools:
                if x.raw["guid"] == t.raw["guid"]:
                    return x
        n = t.copy()
        n.raw["guid"] = "{%s}" % uuid.uuid4()
        self.tools.append(n)
        return n


class Setup:
    def __init__(self, name, ops):
        self.name = name
        self.allOperations = ops
        self.machine = None
        for o in ops:
            o.parentSetup = self


class Operation:
    _ids = 0

    def __init__(self, cam, name, guid, preset):
        Operation._ids += 1
        self.operationId = Operation._ids
        self.cam, self.name, self.guid, self._preset = cam, name, guid, preset
        self.isToolpathValid = True

    @staticmethod
    def cast(x):
        return x if isinstance(x, Operation) else None

    @property
    def tool(self):
        for t in self.cam.documentToolLibrary.tools:
            if t.raw["guid"] == self.guid:
                return t.copy()
        return None

    @tool.setter
    def tool(self, t):
        self.guid = self.cam.documentToolLibrary.adopt(t).raw["guid"]
        presets = t.raw.get("start-values", {}).get("presets", [])
        self._preset = presets[0]["name"] if presets else None
        self.isToolpathValid = False

    @property
    def toolPreset(self):
        return Preset(self._preset) if self._preset else None

    @toolPreset.setter
    def toolPreset(self, p):
        if not p.from_doc_entry or p.name in COPY_ON_PRESET:
            # a preset taken from a transient tool (e.g. op.tool) moves the operation
            # onto a new copy of the tool, as Fusion does
            cur = next(t for t in self.cam.documentToolLibrary.tools if t.raw["guid"] == self.guid)
            n = cur.copy()
            n.raw["guid"] = "{%s}" % uuid.uuid4()
            self.cam.documentToolLibrary.tools.append(n)
            self.guid = n.raw["guid"]
        self._preset = p.name


class CAM:
    def __init__(self):
        self.documentToolLibrary = DocumentToolLibrary(self)
        self.setups = []

    def all_ops(self):
        return [o for s in self.setups for o in s.allOperations]

    @property
    def allOperations(self):
        return self.all_ops()

    @staticmethod
    def cast(x):
        return x


class URL:
    def __init__(self, s):
        self.s = s

    def toString(self):
        return self.s

    @staticmethod
    def create(s):
        return URL(s)


class ToolLibraries:
    def __init__(self):
        self.store = {}

    def toolLibraryAtURL(self, url):
        lib = self.store.get(url.toString())
        return ToolLibrary(lib.tools) if lib else None

    def updateToolLibrary(self, url, lib):
        self.store[url.toString()] = ToolLibrary(lib.tools)
        return True

    def urlByLocation(self, loc):
        return URL("toollibraryroot://Local") if loc == 0 else None

    def childAssetURLs(self, url):
        return [URL(u) for u in self.store if u.startswith(url.toString() + "/")]

    def childFolderURLs(self, url):
        return []

    def displayName(self, url):
        return url.toString().rsplit("/", 1)[-1]


# ------------------------------------------------------------------ module wiring
class _Any:
    """Permissive placeholder for enums/classes we never really use in tests."""
    def __getattr__(self, k):
        return 0


def install(tool_libraries, active_doc_getter):
    adsk = types.ModuleType("adsk")
    core = types.ModuleType("adsk.core")
    cam = types.ModuleType("adsk.cam")

    class App:
        userInterface = None
        data = None
        documents = []

        @property
        def activeDocument(self):
            return active_doc_getter()

    app = App()
    core.Application = types.SimpleNamespace(get=lambda: app)
    core.URL = URL
    core.ObjectCollection = types.SimpleNamespace(create=lambda: types.SimpleNamespace(
        items=[], add=lambda self=None: None, count=0))
    core.LogLevels = _Any()
    core.LogTypes = _Any()
    core.DialogResults = _Any()
    cam.CAM = CAM
    cam.Tool = Tool
    cam.ToolLibrary = ToolLibrary
    cam.Operation = Operation
    cam.LibraryLocations = types.SimpleNamespace(
        LocalLibraryLocation=0, CloudLibraryLocation=1, NetworkLibraryLocation=2, OnlineSamplesLibraryLocation=3,
        ExternalLibraryLocation=4, Fusion360LibraryLocation=5, HubLibraryLocation=6)
    cam.ToolingCapabilitiesMachineElement = types.SimpleNamespace(cast=lambda x: None)
    cam.CAMManager = types.SimpleNamespace(get=lambda: types.SimpleNamespace(
        libraryManager=types.SimpleNamespace(toolLibraries=tool_libraries)))
    adsk.core, adsk.cam = core, cam
    adsk.doEvents = lambda: None
    sys.modules.update({"adsk": adsk, "adsk.core": core, "adsk.cam": cam})
    return app


class Doc:
    def __init__(self, name, cam):
        self.name, self.cam, self.dataFile = name, cam, None
        self.isModified = False
        self.attributes = Attributes({})
        self.products = types.SimpleNamespace(itemByProductType=lambda t: self.cam)
