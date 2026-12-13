"""Tool libraries: list, load, back up and save (Local / Cloud / Hub / External / Fusion)."""

import copy
import datetime
import os
import re
import time

import adsk.cam
import adsk.core

from ..core import tool_model
from . import common

L = adsk.cam.LibraryLocations
LOCATIONS = [
    (L.LocalLibraryLocation, "Local", False),
    (L.CloudLibraryLocation, "Cloud", False),
    (L.HubLibraryLocation, "Hub", False),
    (L.NetworkLibraryLocation, "Network", False),
    (L.ExternalLibraryLocation, "External", False),
    (L.Fusion360LibraryLocation, "Fusion", True),
]

_cache = None

# Reading a Cloud library can take several seconds (1-9 s measured in Fusion,
# Dec 2026), so previews reuse a recent read. Anything that writes reads fresh.
CACHE_SECONDS = 60
_tools_cache = {}


def forget(url_str=None):
    """Drop cached library reads (one library, or all)."""
    if url_str is None:
        _tools_cache.clear()
    else:
        _tools_cache.pop(url_str, None)


def tool_libraries():
    return adsk.cam.CAMManager.get().libraryManager.toolLibraries


def _url(url_str):
    return adsk.core.URL.create(url_str)


def is_readonly(url_str):
    return url_str.startswith("systemlibraryroot") or url_str.startswith("fusion360") or \
        url_str.startswith("onlinesamples")


def list_libraries(refresh=False):
    """[{url, name, location, readonly, folder}] for every tool library found."""
    global _cache
    if _cache is not None and not refresh:
        return _cache
    tl = tool_libraries()
    out = []

    def walk(url, loc_name, ro, folder, depth):
        if depth > 5:
            return
        try:
            for a in tl.childAssetURLs(url):
                s = a.toString()
                try:
                    name = tl.displayName(a)
                except Exception:
                    name = s.rsplit("/", 1)[-1]
                out.append({"url": s, "name": name, "location": loc_name,
                            "readonly": ro or is_readonly(s), "folder": folder})
            for f in tl.childFolderURLs(url):
                try:
                    fname = tl.displayName(f)
                except Exception:
                    fname = f.toString().rsplit("/", 1)[-1]
                walk(f, loc_name, ro, (folder + "/" + fname) if folder else fname, depth + 1)
        except Exception:
            pass

    for loc, name, ro in LOCATIONS:
        try:
            root = tl.urlByLocation(loc)
        except Exception:
            continue
        if root is not None:
            walk(root, name, ro, "", 0)
    # Fusion can list a Cloud library under two locations (Cloud and Network/Cloud) with the
    # same URL; keep the first
    seen = set()
    out = [x for x in out if not (x["url"] in seen or seen.add(x["url"]))]
    _cache = out
    return out


def load(url_str):
    lib = tool_libraries().toolLibraryAtURL(_url(url_str))
    if lib is None:
        raise RuntimeError("Tool library not found: " + url_str)
    return lib


def library_tools(url_str, lib=None, cached=False):
    """Normalized tools of a library; holders are skipped.

    cached=True may return a read up to CACHE_SECONDS old: use it only for
    previews, never to decide what to write.
    """
    if cached and lib is None:
        hit = _tools_cache.get(url_str)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return copy.deepcopy(hit[1])
    fresh = lib is None
    lib = lib or load(url_str)
    tools = []
    for i in range(lib.count):
        t = lib.item(i)
        raw = common.tool_raw(t)
        if not raw:
            continue
        tools.append(tool_model.normalize(raw, key="lib:%d" % i, mtm_id=common.mtm_id(t)))
    if fresh:
        _tools_cache[url_str] = (time.time(), copy.deepcopy(tools))
    return tools


def index_of(key):
    return int(key.split(":", 1)[1])


def backup(url_str, lib, backups_dir):
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", url_str.rsplit("/", 1)[-1] or "library")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(backups_dir, "%s-%s.json" % (name, stamp))
    with open(path, "w", encoding="utf-8") as f:
        f.write(lib.toJson())
    return path


def save(url_str, lib, backups_dir, backup_path=None):
    """Back up the stored library (unless ``backup_path`` says it already is), then
    overwrite it with ``lib``."""
    if is_readonly(url_str):
        raise RuntimeError("This library is read-only: " + url_str)
    path = backup_path or backup(url_str, load(url_str), backups_dir)
    forget(url_str)
    ok = tool_libraries().updateToolLibrary(_url(url_str), lib)
    if not ok:
        raise RuntimeError("Fusion refused to update the library (backup at %s)" % path)
    return path


def tools_from_json_file(path):
    with open(path, "r", encoding="utf-8") as f:
        raws = tool_model.parse_tools_json(f.read())
    return [tool_model.normalize(r, key="file:%d" % i) for i, r in enumerate(raws)]


def rebuild(url_str, backups_dir, transform=None, adds=(), tag_ids=True):
    """Rewrite a library: ``transform(index, Tool) -> Tool | None`` (None drops it),
    then append ``adds``. Every tool without an MTM id gets one. Backs up first.

    Rebuilding (instead of editing in place) avoids depending on whether
    ToolLibrary.item() returns a live object or a copy.
    """
    import uuid
    if is_readonly(url_str):
        raise RuntimeError("This library is read-only: " + url_str)
    src = load(url_str)
    # back up now: transform may change src's tools if item() returns live objects
    path = backup(url_str, src, backups_dir)
    new = adsk.cam.ToolLibrary.createEmpty()
    for i in range(src.count):
        t = src.item(i)
        t = transform(i, t) if transform else t
        if t is None:
            continue
        if tag_ids and not common.mtm_id(t):
            common.set_mtm_id(t, uuid.uuid4().hex)
        new.add(t)
    for t in adds:
        if tag_ids and not common.mtm_id(t):
            common.set_mtm_id(t, uuid.uuid4().hex)
        new.add(t)
    return save(url_str, new, backups_dir, backup_path=path)
