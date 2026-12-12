"""Palette message router: every palette request lands here.

Read-only requests answer immediately. Document writes are queued and run by the
hidden "MTM_Apply" command so Fusion records them as one undoable step; the result
is pushed back to the palette with sendInfoToHTML("applied", ...).
Library writes run immediately, after a JSON backup of the library.
"""

import json

import adsk.cam
import adsk.core

from ...core import diff, duplicates, loadplan, numbering, tool_model, offsets
from ...core.index_db import IndexDB
from ...core.settings import Settings
from ...fusion import common, document, indexer, libraries, machines

app = adsk.core.Application.get()


class UserError(Exception):
    """An error message meant for the user (no traceback)."""


class Router:
    def __init__(self, run_apply_command):
        self.settings = Settings()
        self._db = None
        self.pending = None
        self.last_apply = None  # {"doc", "kind", "snap"} for Revert
        self.seen_versions = {}  # {file_id: last version number seen open}
        self.run_apply_command = run_apply_command   # callable that executes MTM_Apply

    # ------------------------------------------------------------ helpers
    @property
    def db(self):
        if self._db is None:
            self._db = IndexDB(self.settings.index_path)
        return self._db

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None

    def opts(self, machine=None):
        """Matching options; H/D differences only count if the machine ties them to T."""
        o = dict(self.settings.data["match"])
        o["compare_offsets"] = offsets.compares_offsets(self.offsets_rule(machine))
        return o

    def offsets_rule(self, machine=None):
        """The H/D rule of a machine (default: the active machine, then the old global setting)."""
        m = machine if machine is not None else self.settings.machine()
        return offsets.rule_for_machine(m, self.settings.data["renumber"].get("offsets_follow", True))

    def machine_for_library(self, url):
        """The machine whose loaded library is `url`, else the active machine."""
        for m in self.settings.data["machines"]:
            if m.get("library_url") == url:
                return m
        return self.settings.machine()

    def cam(self, required=True):
        cam = common.get_cam()
        if cam is None and required:
            raise UserError("Open a document that has Manufacture setups first.")
        return cam

    def machine(self, machine_id=None):
        m = self.settings.machine(machine_id)
        if m is None:
            raise UserError("Add a machine on the Machines tab first.")
        if not m.get("library_url"):
            raise UserError("Choose the loaded-tools library for %s." % m["name"])
        return m

    def loaded(self, m):
        return libraries.library_tools(m["library_url"], cached=True)

    def doc_info(self):
        doc = app.activeDocument
        cam = common.get_cam(doc) if doc else None
        self.note_version(doc)
        info = {"name": doc.name if doc else None, "hasCam": cam is not None,
                "saved": bool(doc and doc.dataFile), "setups": [], "machines": [], "outdated": 0}
        if cam:
            info["setups"] = document.setups(cam)
            info["machines"] = machines.machines_in_document(cam)
            try:
                info["outdated"] = len(document.outdated_operations(cam))
            except Exception:
                pass
        return info

    def note_version(self, doc):
        try:
            df = doc.dataFile if doc else None
            if df is not None:
                self.seen_versions[df.id] = max(self.seen_versions.get(df.id, 0), df.versionNumber)
        except Exception:
            pass

    def known_version(self, file_id):
        """Highest version of a file we have seen open or indexed (None if never)."""
        vals = [v for v in (self.seen_versions.get(file_id), self.db.file_version(file_id)) if v]
        return max(vals) if vals else None

    # ------------------------------------------------------------ dispatch
    def handle(self, action, data_str):
        data = json.loads(data_str) if data_str else {}
        fn = getattr(self, "a_" + action, None)
        if fn is None:
            return {"error": "Unknown action " + action}
        try:
            return {"ok": True, "result": fn(**data) if isinstance(data, dict) else fn(data)}
        except UserError as e:
            return {"error": str(e)}

    # ------------------------------------------------------------ general
    def a_init(self):
        return {"settings": self.settings.data, "libraries": libraries.list_libraries(),
                "doc": self.doc_info(), "index": self.db.stats()}

    def a_docInfo(self):
        return self.doc_info()

    def a_libraries(self, refresh=True):
        if refresh:
            libraries.forget()
        return libraries.list_libraries(refresh=refresh)

    def a_recheck(self):
        """Forget cached library reads, e.g. after editing a library in Fusion's Tool Library."""
        libraries.forget()
        return True

    def a_saveOptions(self, match=None, renumber=None):
        if match:
            self.settings.data["match"].update(match)
        if renumber:
            self.settings.data["renumber"].update(renumber)
        self.settings.save()
        return self.settings.data

    # ------------------------------------------------------------ machines
    def a_saveMachine(self, machine):
        if "offsets" in machine:
            machine = dict(machine, offsets=offsets.normalize(machine["offsets"]))
        self.settings.upsert_machine(machine)
        return self.settings.data

    def a_deleteMachine(self, id):
        self.settings.delete_machine(id)
        return self.settings.data

    def a_setActiveMachine(self, id):
        self.settings.data["active_machine"] = id
        self.settings.save()
        return self.settings.data

    def a_setStatus(self, machine_id, number, status):
        m = self.settings.machine(machine_id)
        m.setdefault("status", {})[str(number)] = status
        self.settings.save()
        return m

    def a_machineView(self, machine_id=None):
        m = self.machine(machine_id)
        tools = self.loaded(m)
        usage = self.db.usage_counts()
        rows = []
        for t in sorted(tools, key=lambda t: t["number"]):
            s = tool_model.summary(t)
            s["status"] = m.get("status", {}).get(str(t["number"]), "job")
            s["files"] = usage.get(s["asm"], 0)
            rows.append(s)
        pockets = m.get("pockets") or 0
        used = {t["number"] for t in tools}
        return {
            "machine": m, "rows": rows,
            "empty": [n for n in range(1, pockets + 1) if n not in used],
            "over": [r["number"] for r in rows if pockets and r["number"] > pockets],
            "dupNumbers": sorted(numbering.duplicate_numbers({t["key"]: t["number"] for t in tools})),
        }

    # ------------------------------------------------------------ reconcile
    def a_reconcile(self, machine_id=None, setups=None):
        if setups is not None and not setups:
            raise UserError("Tick at least one setup.")
        m = self.machine(machine_id)
        job, _ = document.doc_tools(self.cam(), setups or None, include_unused=False)
        loaded = self.loaded(m)
        r = loadplan.reconcile(job, loaded, self.opts(m), m.get("pockets"), m.get("status"),
                               self.db.usage_counts())
        r["conflicts"] = numbering.find_conflicts(job, loaded, self.opts(m), m.get("pockets"),
                                                  offsets_rule=self.offsets_rule(m))
        r["machine"] = m
        return r

    # ------------------------------------------------------------ numbering
    def a_numberingPreview(self, target="doc", url=None, machine_id=None, useMachine=True):
        if target == "doc":
            tools, _ = document.doc_tools(self.cam())
            m = self.settings.machine(machine_id) if useMachine else None
            rule = self.offsets_rule(m) if m else offsets.normalize(
                self.settings.data["renumber"].get("offsets_follow", True))
            loaded = self.loaded(m) if (m and m.get("library_url")) else []
            pockets = m.get("pockets") if m else None
            o = self.opts(m) if m else dict(self.settings.data["match"])
            return {
                "conflicts": numbering.find_conflicts(tools, loaded if m else None, o, pockets, offsets_rule=rule),
                "changes": numbering.plan_renumber(tools, loaded, o, rule, pockets),
                "machine": m["name"] if m else None,
                "offsets": offsets.describe(rule),
            }
        tools = libraries.library_tools(url, cached=True)
        rule = self.offsets_rule(self.machine_for_library(url))
        conflicts = [{"kind": "number_shared", "number": n,
                      "message": "T%d is used %d times in this library" % (n, len(ks)), "keys": ks}
                     for n, ks in numbering.duplicate_numbers({t["key"]: t["number"] for t in tools}).items()]
        return {
            "conflicts": conflicts + numbering.library_offset_conflicts(tools, rule),
            "changes": numbering.compact_library(tools, rule),
            "offsets": offsets.describe(rule),
        }

    def a_applyNumbering(self, target, changes, url=None):
        if target == "doc":
            if not changes:
                raise UserError("Tick at least one tool.")
            return self._queue("renumber", {"changes": changes})
        if not changes:
            raise UserError("Tick at least one tool.")
        nums = {libraries.index_of(c["key"]): c["new"] for c in changes}
        # refuse if the result would contain duplicate numbers
        tools = libraries.library_tools(url)
        final = {t["key"]: nums.get(libraries.index_of(t["key"]), t)["number"] for t in tools}
        dup = numbering.duplicate_numbers(final)
        if dup:
            raise UserError("These numbers would be used twice: " + ", ".join("T%d" % n for n in sorted(dup)))

        def transform(i, t):
            if i in nums:
                n = nums[i]
                common.set_numbers(t, n["number"], n["length_offset"], n["diameter_offset"])
            return t
        backup = libraries.rebuild(url, self.settings.backups_dir, transform)
        return {"done": len(nums), "backup": backup}

    # ------------------------------------------------------------ sync
    def _lib_url(self, url, machine_id):
        return url or self.machine(machine_id)["library_url"]

    def a_syncPreview(self, url=None, machine_id=None):
        url = self._lib_url(url, machine_id)
        from ...core import identity
        doc_tools, _ = document.doc_tools(self.cam())
        lib_tools = libraries.library_tools(url, cached=True)
        pairs, _ = identity.match_tools(doc_tools, lib_tools, self.opts(self.machine_for_library(url)),
                                        one_to_one=False)
        rows = [{
            "doc": tool_model.summary(p["a"]),
            "lib": tool_model.summary(p["b"]) if p["b"] is not None else None,
            "status": p["status"], "physical": p["physical"], "via": p["via"], "diffs": p["diffs"],
        } for p in pairs]
        return {"url": url, "rows": rows, "readonly": libraries.is_readonly(url)}

    def a_applySync(self, direction, items, url=None, machine_id=None):
        url = self._lib_url(url, machine_id)
        if not items:
            raise UserError("Tick at least one tool.")
        if direction == "toDoc":
            return self._queue("syncToDoc", {"url": url, "items": items})
        # document -> library
        if libraries.is_readonly(url):
            raise UserError("That library is read-only.")
        _, objs = document.doc_tools(self.cam())
        lib_raw = {t["key"]: t for t in libraries.library_tools(url)}
        targets = {}
        for it in items:
            if it.get("lib"):
                targets.setdefault(it["lib"], []).append(it["doc"])
        clash = {k: v for k, v in targets.items() if len(v) > 1}
        if clash:
            names = []
            for lib_key, doc_keys in clash.items():
                old = lib_raw.get(lib_key) or {}
                names.append("library T%s (%s) from %d document tools" % (
                    old.get("number", "?"), old.get("description", lib_key), len(doc_keys)))
            raise UserError("Only one document tool can update each library tool: " + "; ".join(names)
                            + ". Untick all but one, or merge the duplicates first.")
        replace, adds = {}, []
        for it in items:
            src = objs.get(it["doc"])
            if src is None:
                continue
            new = adsk.cam.Tool.createFromJson(src.toJson())
            mid = common.mtm_id(src)
            if mid:
                common.set_mtm_id(new, mid)
            if it.get("lib"):
                old = lib_raw.get(it["lib"])
                if old and it.get("keepNumber", True):
                    common.set_numbers(new, old["number"], old["length_offset"], old["diameter_offset"])
                if old and old.get("mtm_id") and not mid:
                    common.set_mtm_id(new, old["mtm_id"])
                replace[libraries.index_of(it["lib"])] = new
            else:
                adds.append(new)
        backup = libraries.rebuild(url, self.settings.backups_dir,
                                   lambda i, t: replace.get(i, t), adds)
        after = libraries.library_tools(url)
        dup = numbering.duplicate_numbers({t["key"]: t["number"] for t in after})
        return {"updated": len(replace), "added": len(adds), "backup": backup,
                "warnings": ["T%d is now used %d times in the library" % (n, len(k)) for n, k in dup.items()]}

    # ------------------------------------------------------------ duplicates
    def a_duplicatesPreview(self, target="doc", url=None):
        tools = document.doc_tools(self.cam())[0] if target == "doc" else libraries.library_tools(url, cached=True)
        return {"groups": duplicates.find_duplicates(tools, self.opts())}

    def a_applyDuplicates(self, target, groups, url=None):
        """groups: [{survivor: key, others: [keys]}]"""
        groups = [g for g in (groups or []) if g.get("others")]
        if not groups:
            raise UserError("Tick at least one group to merge.")
        if target == "doc":
            return self._queue("merge", {"groups": groups})
        drop = {libraries.index_of(k) for g in groups for k in g["others"]}
        backup = libraries.rebuild(url, self.settings.backups_dir, lambda i, t: None if i in drop else t)
        return {"removed": len(drop), "backup": backup}

    # ------------------------------------------------------------ replace
    def a_replaceSources(self, url=None):
        doc_tools, _ = document.doc_tools(self.cam())
        out = {"doc": [tool_model.summary(t) for t in doc_tools], "lib": []}
        if url:
            out["lib"] = [tool_model.summary(t) for t in libraries.library_tools(url, cached=True)]
        return out

    def a_applyReplace(self, fromKey, to, setups=None):
        if not fromKey:
            raise UserError("Choose the tool to replace.")
        if setups is not None and not setups:
            raise UserError("Tick at least one setup.")
        return self._queue("replace", {"from": fromKey, "to": to, "setups": setups or None})

    # ------------------------------------------------------------ compare
    def a_compareSources(self):
        docs = []
        for d in app.documents:
            if common.get_cam(d) is not None:
                docs.append(d.name)
        versions = []
        doc = app.activeDocument
        if doc and doc.dataFile:
            df = doc.dataFile
            snaps = set(self.db.snapshot_versions(df.id))
            current = df.versionNumber
            for v in df.versions:
                n = v.versionNumber
                if n == current:
                    continue  # that is the open document itself; use "Active document"
                ok = n in snaps
                versions.append({"number": n, "available": ok,
                                 "label": "v%d %s%s" % (n, v.description or "",
                                                        "" if ok else " (no snapshot)")})
            versions.sort(key=lambda x: -x["number"])
        last = self.settings.data.get("compare_last", {}).get(self._doc_id() or "")
        return {"documents": docs, "versions": versions, "libraries": libraries.list_libraries(), "last": last}

    def _side_tools(self, side):
        kind, ref = side.get("kind"), side.get("ref")
        if kind == "active":
            return document.doc_tools(self.cam())[0]
        if kind == "document":
            for d in app.documents:
                if d.name == ref:
                    cam = common.get_cam(d)
                    if cam:
                        return document.doc_tools(cam)[0]
            raise UserError("Document %s is not open or has no Manufacture data." % ref)
        if kind == "library":
            return libraries.library_tools(ref, cached=True)
        if kind == "file":
            return libraries.tools_from_json_file(ref)
        if kind == "version":
            df = app.activeDocument.dataFile if app.activeDocument else None
            if df is None:
                raise UserError("Save the document to compare versions.")
            try:
                ref = int(ref)
            except (TypeError, ValueError):
                raise UserError("Choose an earlier version.")
            snap = self.db.snapshot(df.id, ref)
            if snap is not None:
                return snap
            # Fusion returns the already-open document when asked for any
            # version of an open file, so an earlier version can only be read
            # from a snapshot recorded when it was saved.
            raise UserError(
                "No tool snapshot was recorded for v%s. Snapshots are recorded each time the "
                "file is saved (or indexed) while Master Tool Manager is running; Fusion cannot "
                "open an earlier version of a file that is open." % ref)
        raise UserError("Choose what to compare.")

    def a_compare(self, a, b):
        res = diff.compare(self._side_tools(a), self._side_tools(b), self.opts())
        # Remember the choice per document in settings. (Writing a document
        # attribute here would mark the document modified on every compare.)
        doc_id = self._doc_id()
        if doc_id:
            last = self.settings.data.setdefault("compare_last", {})
            last[doc_id] = {"a": a, "b": b}
            if len(last) > 200:
                for k in list(last)[:len(last) - 200]:
                    del last[k]
            self.settings.save()
        return res

    def a_pickFile(self):
        dlg = app.userInterface.createFileDialog()
        dlg.title = "Choose a tool library JSON file"
        dlg.filter = "Tool library (*.json);;All files (*.*)"
        if dlg.showOpen() != adsk.core.DialogResults.DialogOK:
            return None
        return dlg.filename

    # ------------------------------------------------------------ index / locator
    def a_projects(self):
        return {"all": indexer.list_projects(), "chosen": self.settings.data["index"]["projects"],
                "stats": self.db.stats()}

    def a_setProjects(self, projects):
        self.settings.data["index"]["projects"] = projects
        self.settings.save()
        return projects

    def a_runIndex(self, force=False):
        ids = [p["id"] for p in self.settings.data["index"]["projects"]]
        if not ids:
            raise UserError("Choose at least one project to index.")
        r = indexer.run_batch(self.db, ids, force)
        r["stats"] = self.db.stats()
        return r

    def a_indexActive(self):
        doc = app.activeDocument
        df = doc.dataFile if doc else None
        if df is not None and not df.id.startswith("urn:"):
            raise UserError("The document is still uploading. Try again in a moment.")
        n = indexer.index_document(self.db, doc)
        if n is None:
            raise UserError("Save the document first.")
        return {"rows": n, "stats": self.db.stats()}

    def a_whereUsed(self, asm=None, cutter=None, mtm_id=None):
        return self.db.where_used(assembly_key=asm, cutter_key=cutter, mtm_id=mtm_id)

    def a_openFile(self, file_id):
        indexer.open_file(file_id)
        return True

    def a_regenerate(self):
        return {"started": document.regenerate(self.cam())}

    # ------------------------------------------------------------ queued document writes
    def _queue(self, kind, payload):
        self.cam()
        self.pending = (kind, payload)
        self.run_apply_command()
        return {"queued": True}

    def run_pending(self):
        """Called from the MTM_Apply command's execute handler."""
        if not self.pending:
            return None
        kind, p = self.pending
        self.pending = None
        cam = self.cam()
        lib = cam.documentToolLibrary
        doc_id = self._doc_id()
        if kind == "revert":
            last = self._revertable()
            res = document.restore(cam, last["snap"], last.get("after"))
            self.last_apply = None
            try:
                res["outdated"] = len(document.outdated_operations(cam))
            except Exception:
                pass
            return {"kind": kind, "result": res, "canRevert": False}
        self.last_apply = {"doc": doc_id, "kind": kind, "snap": document.snapshot(cam)}
        if kind == "renumber":
            res = document.renumber(cam, p["changes"])
        elif kind == "syncToDoc":
            src = libraries.load(p["url"])
            mapping = [(it["doc"], src.item(libraries.index_of(it["lib"]))) for it in p["items"]]
            res = document.replace_tools(cam, mapping)
        elif kind == "merge":
            objs = {"doc:%d" % i: lib.item(i) for i in range(lib.count)}
            mapping = [(o, objs[g["survivor"]]) for g in p["groups"] for o in g["others"]]
            res = document.replace_tools(cam, mapping, tag=False, new_in_doc=True)
        elif kind == "replace":
            to = p["to"]
            if to["source"] == "doc":
                new = lib.item(int(to["key"].split(":")[1]))
            else:
                new = libraries.load(to["url"]).item(libraries.index_of(to["key"]))
            res = document.replace_tools(cam, [(p["from"], new)], setup_names=p["setups"],
                                         new_in_doc=to["source"] == "doc")
        else:
            raise RuntimeError("Unknown apply kind " + kind)
        try:
            self.last_apply["after"] = document.snapshot(cam)
        except Exception:
            self.last_apply = None  # can't tell later whether it is safe to revert
        try:
            res["outdated"] = len(document.outdated_operations(cam))
        except Exception:
            pass
        return {"kind": kind, "result": res, "canRevert": self.last_apply is not None}

    def _doc_id(self):
        doc = app.activeDocument
        if doc is None:
            return None
        try:
            if doc.dataFile:
                return doc.dataFile.id
        except Exception:
            pass
        return "unsaved:%s" % doc.name

    def _revertable(self):
        """The last apply, if it is for this document and nothing changed since."""
        last = self.last_apply
        if not last or last["doc"] != self._doc_id() or "after" not in last:
            raise UserError("Nothing to revert in this document.")
        now = document.fingerprint(document.snapshot(self.cam()))
        if now != document.fingerprint(last["after"]):
            raise UserError("The document's tools or operations changed after the last Master Tool "
                            "Manager change, so it can no longer be reverted safely.")
        return last

    def a_revert(self):
        self._revertable()
        return self._queue("revert", {})

    def a_revertInfo(self):
        try:
            last = self._revertable()
        except Exception:  # no document, nothing to revert, or changed since
            return {"canRevert": False, "kind": None}
        return {"canRevert": True, "kind": last["kind"]}
