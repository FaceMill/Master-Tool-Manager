"""Build the where-used index from Fusion documents.

All API calls run on the main thread (the Fusion API is not thread-safe). The
batch scan yields to Fusion with adsk.doEvents() and honours the progress
dialog's Cancel button.
"""

import adsk.cam
import adsk.core

from ..core import identity, tool_model
from . import common, document

app = adsk.core.Application.get()


def usage_rows(cam):
    rows = []
    lib = cam.documentToolLibrary
    for i in range(lib.count):
        t = lib.item(i)
        raw = common.tool_raw(t)
        if not raw:
            continue
        n = tool_model.normalize(raw, mtm_id=common.mtm_id(t))
        try:
            ops = [adsk.cam.Operation.cast(o) for o in lib.operationsByTool(t)]
        except Exception:
            ops = []
        for op in ops:
            if op is None:
                continue
            rows.append({
                "setup": op.parentSetup.name if op.parentSetup else "",
                "operation": op.name,
                "number": n["number"],
                "description": n["description"],
                "cutter_key": identity.cutter_key(n),
                "assembly_key": identity.assembly_key(n),
                "mtm_id": n["mtm_id"],
            })
    return rows


def _folder_path(df):
    parts = []
    try:
        f = df.parentFolder
        while f is not None and not f.isRoot:
            parts.append(f.name)
            f = f.parentFolder
    except Exception:
        return ""
    return "/".join(reversed(parts))


def _project_name(df):
    # Raises InternalValidationError for a few seconds after a file's first
    # save (seen in Fusion 2707). It is display-only, so don't fail on it.
    try:
        return df.parentProject.name if df.parentProject else ""
    except Exception:
        return ""


def _is_modified(doc):
    try:
        return bool(doc.isModified)
    except Exception:
        return True  # unknown: treat as modified so no snapshot is recorded


def index_document(db, doc):
    """Index one open document. Returns number of usage rows or None if skipped.

    The tool snapshot for version N is only recorded when the document has no
    unsaved changes, so it really is what version N contains.
    """
    df = doc.dataFile if doc else None
    if df is None:
        return None
    cam = common.get_cam(doc)
    rows = usage_rows(cam) if cam else []
    db.upsert_file(df.id, df.name, _folder_path(df), _project_name(df),
                   df.versionNumber, rows, has_cam=cam is not None)
    if cam is not None and not _is_modified(doc):
        try:
            db.save_snapshot(df.id, df.versionNumber, document.doc_tools(cam)[0])
        except Exception:
            pass
    return len(rows)


def list_projects():
    out = []
    for p in app.data.dataProjects:
        out.append({"id": p.id, "name": p.name})
    return out


def _walk_files(folder, depth=0):
    if depth > 20:
        return
    for df in folder.dataFiles:
        if (df.fileExtension or "").lower() == "f3d":
            yield df
    for sub in folder.dataFolders:
        yield from _walk_files(sub, depth + 1)


def _open_doc_for(df):
    for d in app.documents:
        try:
            if d.dataFile and d.dataFile.id == df.id:
                return d, False
        except Exception:
            pass
    return app.documents.open(df, False), True


def run_batch(db, project_ids, force=False):
    """Index every changed .f3d in the chosen projects. Returns a summary dict."""
    ui = app.userInterface
    projects = [p for p in app.data.dataProjects if p.id in set(project_ids)]
    files = []
    for p in projects:
        files.extend(_walk_files(p.rootFolder))

    progress = ui.createProgressDialog()
    progress.isCancelButtonShown = True
    progress.show("Master Tool Manager", "Indexing %v of %m files", 0, max(1, len(files)), 0)
    done = skipped = failed = 0
    errors = []
    try:
        for i, df in enumerate(files):
            if progress.wasCancelled:
                break
            progress.progressValue = i
            # %v/%m/%p in the message are placeholders; keep file names from triggering them
            progress.message = "Indexing %v of %m: " + df.name.replace("%", "\uff05")
            adsk.doEvents()
            try:
                if not force and db.is_current(df.id, df.versionNumber):
                    skipped += 1
                    continue
                doc, opened = _open_doc_for(df)
                try:
                    index_document(db, doc)
                    done += 1
                finally:
                    if opened and doc is not None:
                        doc.close(False)
            except Exception as e:
                failed += 1
                errors.append("%s: %s" % (df.name, e))
    finally:
        cancelled = progress.wasCancelled
        progress.hide()
    return {"files": len(files), "indexed": done, "skipped": skipped, "failed": failed,
            "errors": errors[:20], "cancelled": cancelled}


def open_file(file_id):
    df = app.data.findFileById(file_id)
    if df is None:
        raise RuntimeError("File not found (it may have been moved or deleted)")
    app.documents.open(df, True)
