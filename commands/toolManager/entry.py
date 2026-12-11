"""Tool Manager command: toolbar button, palette, hidden apply command, events."""

import json
import os
import threading

import adsk.core

from ... import config
from ...lib import fusionAddInUtils as futil
from .router import Router

app = adsk.core.Application.get()
ui = app.userInterface

CMD_ID = config.PREFIX + "ToolManager"
CMD_NAME = "Tool Manager"
CMD_DESC = "Manage machine-loaded tools: reconcile, numbering, sync, duplicates, replace, compare, where-used."
APPLY_ID = config.PREFIX + "Apply"
SNAPSHOT_EVENT = config.PREFIX + "IndexAfterSave"
SNAPSHOT_TRIES = 12       # re-check this many times, waiting 3 s, 4.5 s, ... up to 60 s (~6 min total)


def _retry_delay(attempt):
    return min(3.0 * 1.5 ** attempt, 60.0)
PALETTE_ID = config.PREFIX + "Palette"
WORKSPACE_ID = "CAMEnvironment"
PANEL_ID = "CAMManagePanel"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ICONS = os.path.join(ROOT, "resources", "toolManager")
HTML = os.path.join(ROOT, "palette", "index.html").replace("\\", "/")

local_handlers = []
router = None


def _send(action, payload):
    pal = ui.palettes.itemById(PALETTE_ID)
    if pal:
        pal.sendInfoToHTML(action, json.dumps(payload))


def _run_apply_command():
    ui.commandDefinitions.itemById(APPLY_ID).execute()


def start():
    global router
    router = Router(_run_apply_command)

    cmd = ui.commandDefinitions.itemById(CMD_ID) or ui.commandDefinitions.addButtonDefinition(
        CMD_ID, CMD_NAME, CMD_DESC, ICONS if os.path.isdir(ICONS) else "")
    futil.add_handler(cmd.commandCreated, on_show_created, local_handlers=local_handlers)

    apply_def = ui.commandDefinitions.itemById(APPLY_ID) or ui.commandDefinitions.addButtonDefinition(
        APPLY_ID, "Apply tool changes", "Applies Master Tool Manager changes (one undo step).")
    futil.add_handler(apply_def.commandCreated, on_apply_created, local_handlers=local_handlers)

    ws = ui.workspaces.itemById(WORKSPACE_ID)
    if ws:
        panel = ws.toolbarPanels.itemById(PANEL_ID)
        if panel and not panel.controls.itemById(CMD_ID):
            ctrl = panel.controls.addCommand(cmd)
            ctrl.isPromoted = True

    futil.add_handler(app.documentActivated, on_doc_changed, local_handlers=local_handlers)
    futil.add_handler(app.documentSaved, on_doc_saved, local_handlers=local_handlers)
    try:
        app.unregisterCustomEvent(SNAPSHOT_EVENT)
    except Exception:
        pass
    futil.add_handler(app.registerCustomEvent(SNAPSHOT_EVENT), on_index_retry, local_handlers=local_handlers)


def stop():
    global router
    for event, h in local_handlers:
        try:
            event.remove(h)
        except Exception:
            pass
    local_handlers.clear()
    try:
        app.unregisterCustomEvent(SNAPSHOT_EVENT)
    except Exception:
        pass
    ws = ui.workspaces.itemById(WORKSPACE_ID)
    if ws:
        panel = ws.toolbarPanels.itemById(PANEL_ID)
        ctrl = panel.controls.itemById(CMD_ID) if panel else None
        if ctrl:
            ctrl.deleteMe()
    for cid in (CMD_ID, APPLY_ID):
        d = ui.commandDefinitions.itemById(cid)
        if d:
            d.deleteMe()
    pal = ui.palettes.itemById(PALETTE_ID)
    if pal:
        pal.deleteMe()
    if router:
        router.close()
        router = None


# ------------------------------------------------------------------ palette
def on_show_created(args):
    futil.add_handler(args.command.execute, on_show_execute, local_handlers=local_handlers)
    args.command.isAutoExecute = True


def on_show_execute(args):
    pal = ui.palettes.itemById(PALETTE_ID)
    if pal is None or not pal.isValid:
        pal = ui.palettes.add(PALETTE_ID, "Master Tool Manager", HTML, True, True, True, 560, 720)
        pal.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateRight
        futil.add_handler(pal.incomingFromHTML, on_html_event, local_handlers=local_handlers)
    pal.isVisible = True


def on_html_event(args):
    if args.action == "response":    # acknowledgement of sendInfoToHTML
        return
    try:
        res = router.handle(args.action, args.data)
    except Exception as e:
        futil.handle_error("palette action " + args.action)
        res = {"error": "%s failed: %s" % (args.action, e)}
    args.returnData = json.dumps(res)


# ------------------------------------------------------------------ apply (one undo step)
def on_apply_created(args):
    futil.add_handler(args.command.execute, on_apply_execute, local_handlers=local_handlers)
    args.command.isAutoExecute = True


def on_apply_execute(args):
    try:
        res = router.run_pending()
        _send("applied", res or {})
    except Exception as e:
        futil.handle_error("apply")
        _send("applied", {"error": str(e)})


# ------------------------------------------------------------------ document events
def on_doc_changed(args):
    if router:
        try:
            _send("docChanged", router.doc_info())
        except Exception:
            pass


def on_doc_saved(args):
    """Index the document just saved, recording a tool snapshot of the new version.

    When documentSaved fires, Fusion may still report the previous version
    number, and a file saved for the first time still has a temporary id (both
    seen in Fusion 2707). So indexing waits, with retries, until the file has
    its permanent id and a version number newer than any seen before; a
    snapshot is never filed under an older version's number.
    """
    if router is None:
        return
    try:
        df = args.document.dataFile
    except Exception:
        df = None
    if df is None:
        return
    _index_saved(args.document, router.known_version(df.id), 0)


def _uploaded(df):
    """A file saved for the first time has a temporary local id until its upload
    finishes (seen in Fusion 2707); indexing under that id would orphan the entry."""
    try:
        return df.id.startswith("urn:")
    except Exception:
        return False


def _index_saved(doc, before, attempt):
    from ...fusion import indexer
    if router is None:
        return
    try:
        df = doc.dataFile if doc.isValid else None
    except Exception:
        df = None
    if df is None:
        return
    version = df.versionNumber
    if not _uploaded(df):
        if attempt >= SNAPSHOT_TRIES:
            futil.log("index on save skipped for %s: upload did not finish" % doc.name)
            return
    elif before is None or version > before:
        try:
            indexer.index_document(router.db, doc)
            router.note_version(doc)
            return
        except Exception:
            # A file saved for the first time is not fully available yet when
            # documentSaved fires (verified in Fusion 2707); try again shortly.
            if attempt >= SNAPSHOT_TRIES:
                futil.handle_error("index on save (%s)" % doc.name)
                return
    elif attempt >= SNAPSHOT_TRIES:
        futil.log("index on save skipped for %s: version number stayed at v%d" % (doc.name, version))
        return
    key = str(id(doc))
    _pending_docs[key] = doc
    payload = json.dumps({"doc": key, "before": before, "attempt": attempt + 1})
    t = threading.Timer(_retry_delay(attempt), lambda: app.fireCustomEvent(SNAPSHOT_EVENT, payload))
    t.daemon = True
    t.start()


_pending_docs = {}  # documents waiting for a retry (their data file id may still change)


def on_index_retry(args):
    d = json.loads(args.additionalInfo)
    doc = _pending_docs.pop(d["doc"], None)
    if doc is not None:
        _index_saved(doc, d["before"], d["attempt"])
