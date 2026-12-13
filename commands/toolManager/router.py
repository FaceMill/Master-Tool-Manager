"""Palette message router: every palette request lands here.

Read-only requests answer immediately. Document writes are queued and run by the
hidden "MTM_Apply" command so Fusion records them as one undoable step; the result
is pushed back to the palette with sendInfoToHTML("applied", ...).
Library writes run immediately, after a JSON backup of the library.
"""

import json

import adsk.cam
import adsk.core

from ...core import diff, duplicates, identity, loadplan, numbering, tool_model, offsets
from ...core.index_db import IndexDB
from ...core.settings import Settings
from ...fusion import common, document, indexer, libraries, machines

app = adsk.core.Application.get()


class UserError(Exception):
    """An error message meant for the user (no traceback)."""


# Job options that change the document tool's own numbers; setups left out of the job
# get a copy of the tool first, keeping the old numbers
RENUMBERS_DOC_TOOL = ("to_library", "add_to_library", "add_to_library_pick", "load_standard",
                      "load_standard_pick", "renumber")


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

    # Previews whose library keys ("lib:<index>") are later used to write (duplicates,
    # library renumbering, sync, replace) read the library fresh: a cached read could
    # point at the wrong tools if the library was edited since.

    def doc_info(self):
        doc = app.activeDocument
        cam = common.get_cam(doc) if doc else None
        self.note_version(doc)
        info = {"name": doc.name if doc else None, "hasCam": cam is not None,
                "saved": bool(doc and doc.dataFile), "setups": [], "machines": [], "setupMachines": {},
                "outdated": 0}
        if cam:
            info["setups"] = document.setups(cam)
            info["machines"] = machines.machines_in_document(cam)
            info["setupMachines"] = machines.setup_machines(cam)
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
        if machine.get("unloaded_library_url") and machine["unloaded_library_url"] == machine.get("library_url"):
            raise UserError("The unloaded (standard) tools library must be a different library from the "
                            "loaded-tools library.")
        if "offsets" in machine:
            machine = dict(machine, offsets=offsets.normalize(machine["offsets"]))
        self.settings.upsert_machine(machine)
        return self.settings.data

    def a_linkFusionMachine(self, machine_id, name):
        """Record which Fusion machine's setups this machine runs (only that field changes)."""
        m = self.settings.machine(machine_id)
        if m is None:
            raise UserError("Machine not found.")
        self.settings.upsert_machine({"id": m["id"], "fusion_machine": name or None})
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
        usage, by_cutter = self.db.usage_counts(), self.db.usage_counts("cutter_key")

        def files(s):
            # as Where used counts: the same holder and stick-out, or else the same cutter
            n = usage.get(s["asm"], 0)
            if n:
                return n, False
            return by_cutter.get(s["cutter"], 0), bool(by_cutter.get(s["cutter"]))
        rows = []
        for t in sorted(tools, key=lambda t: t["number"]):
            s = tool_model.summary(t)
            s["status"] = m.get("status", {}).get(str(t["number"]), "job")
            s["files"], s["filesLoose"] = files(s)
            rows.append(s)
        pockets = m.get("pockets") or 0
        used = {t["number"] for t in tools}
        unl = self._unloaded_url(m)
        unloaded = None
        if unl:
            unloaded = []
            for t in sorted(libraries.library_tools(unl, cached=True), key=lambda t: t["number"]):
                s = tool_model.summary(t)
                s["files"], s["filesLoose"] = files(s)
                s["loadTo"] = self._free_pocket(m, tools, t["number"])
                unloaded.append(s)
        return {
            "machine": m, "rows": rows, "unloaded": unloaded,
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
        tools = libraries.library_tools(url)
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
        doc_tools, _ = document.doc_tools(self.cam())
        lib_tools = libraries.library_tools(url)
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
        return self._write_doc_tools_to_library(url, items)

    def _write_doc_tools_to_library(self, url, items):
        """Copy document tools into a library (after a backup).

        items: [{doc: key, lib: key|None, keepNumber: bool, numbers: {number, length_offset,
        diameter_offset}|None}] -- lib None adds the tool; numbers sets the copy's T/H/D.
        """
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
            old = lib_raw.get(it["lib"]) if it.get("lib") else None
            numbers = it.get("numbers")
            if old and it.get("keepNumber", True):
                numbers = {k: old[k] for k in ("number", "length_offset", "diameter_offset")}
            new = self._doc_copy(src, numbers, (old or {}).get("mtm_id"))
            if it.get("lib"):
                replace[libraries.index_of(it["lib"])] = new
            else:
                adds.append(new)
        return self._edit_library(url, replace=replace, adds=adds)

    @staticmethod
    def _doc_copy(src, numbers=None, fallback_id=None):
        """A copy of a document tool for a library: keeps its MTM id, optionally renumbered."""
        new = adsk.cam.Tool.createFromJson(src.toJson())
        mid = common.mtm_id(src) or fallback_id
        if mid:
            common.set_mtm_id(new, mid)
        if numbers:
            common.set_numbers(new, numbers["number"], numbers["length_offset"], numbers["diameter_offset"])
        return new

    def _edit_library(self, url, replace=None, drop=(), adds=(), warn_numbers=True):
        """One rewrite of a library (after a backup): replace {index: Tool}, drop {index},
        then append `adds`. Tools after a dropped one move up: see _shifted."""
        if libraries.is_readonly(url):
            raise UserError("That library is read-only.")
        replace, drop, adds = dict(replace or {}), set(drop or ()), list(adds or ())
        backup = libraries.rebuild(url, self.settings.backups_dir,
                                   lambda i, t: None if i in drop else replace.get(i, t), adds)
        warnings = []
        if warn_numbers:
            after = libraries.library_tools(url)
            dup = numbering.duplicate_numbers({t["key"]: t["number"] for t in after})
            warnings = ["T%d is now used %d times in the library" % (n, len(k)) for n, k in dup.items()]
        return {"updated": len(replace), "added": len(adds), "removed": len(drop), "backup": backup,
                "warnings": warnings}

    @staticmethod
    def _detached(tool):
        """A standalone copy of a library tool (keeps its MTM id). Tool objects read from a
        library before it is rewritten must not be relied on afterwards."""
        new = adsk.cam.Tool.createFromJson(tool.toJson())
        mid = common.mtm_id(tool)
        if mid:
            common.set_mtm_id(new, mid)
        return new

    @staticmethod
    def _shifted(key, dropped):
        """The library key of a kept tool after the tools at `dropped` indexes are removed."""
        i = libraries.index_of(key)
        return "lib:%d" % (i - sum(1 for d in dropped if d < i))

    def _unloaded_url(self, m, required=False):
        """The machine's unloaded (standard tools) library, if it has a writable one."""
        url = m.get("unloaded_library_url") or None
        if url and libraries.is_readonly(url):
            url = None
        if url is None and required:
            raise UserError("Choose an unloaded (standard) tools library for %s first: Machine tab, "
                            "Edit machine." % m["name"])
        return url

    @staticmethod
    def _free_pocket(m, loaded, home=None, taken=()):
        """`home` if that pocket is empty (and within the pocket count), else the lowest empty
        pocket; None when every pocket is full."""
        used = {t["number"] for t in loaded} | set(taken)
        pockets = m.get("pockets")
        if home and home not in used and (not pockets or home <= pockets):
            return home
        n = 1
        while n in used:
            n += 1
        return n if not pockets or n <= pockets else None

    # ------------------------------------------------------------ job (one action per tool)
    def _job_plan(self, m, setups=None):
        """Job tools against the machine, each with the actions that make sense for it.

        Sync actions come first; renumbering alone is last. After a sync the job tool's
        number always matches its pocket in the loaded library. Options that overwrite or
        move a Permanent pocket say PERMANENT and are never suggested.
        """
        if setups is not None and not setups:
            raise UserError("Tick at least one setup.")
        cam = self.cam()
        all_tools, _ = document.doc_tools(cam)
        job, _ = document.doc_tools(cam, setups or None, include_unused=False)
        loaded = self.loaded(m)
        o, rule, pockets = self.opts(m), self.offsets_rule(m), m.get("pockets")
        status = m.get("status") or {}
        rec = loadplan.reconcile(job, loaded, o, pockets, status, self.db.usage_counts())
        changes = {c["key"]: c for c in numbering.plan_renumber(all_tools, loaded, o, rule, pockets)}
        doc_by_key = {t["key"]: t for t in all_tools}
        lib_by_key = {t["key"]: t for t in loaded}
        readonly = libraries.is_readonly(m["library_url"])
        unl_url = self._unloaded_url(m)
        unloaded = libraries.library_tools(unl_url, cached=True) if unl_url else []
        by_number = {}
        for t in loaded:
            by_number.setdefault(t["number"], []).append(t)
        # setups left out (e.g. on another machine) keep their own tool when the job's changes
        chosen = set(setups) if setups else None
        on_machine = machines.setup_machines(cam) if chosen else {}

        def elsewhere(key):
            if not chosen:
                return []
            return [{"setup": s, "machine": on_machine.get(s)}
                    for s in doc_by_key[key].get("setups") or [] if s not in chosen]

        # job tools not in the machine that are standard tools (same assembly in the unloaded library)
        standard = {}
        if unloaded:
            outside = [doc_by_key[r["tool"]["key"]] for r in rec["rows"] if r["state"] in ("near", "missing")]
            pairs, _ = identity.match_tools(outside, unloaded, o, one_to_one=False)
            standard = {p["a"]["key"]: p["b"] for p in pairs if p["b"] is not None and p["physical"]}
        # pockets that plan_renumber has set aside for tools not yet in the machine
        planned_free = {}
        for r in rec["rows"]:
            ch = changes.get(r["tool"]["key"])
            if r["state"] in ("near", "missing") and ch:
                planned_free[ch["new"]["number"]] = r["tool"]["key"]

        def nums(t):
            return {k: t[k] for k in ("number", "length_offset", "diameter_offset")}

        def label_t(n):
            s = "T%d" % n["number"]
            if n["length_offset"] != n["number"] or n["diameter_offset"] != n["number"]:
                s += " (H%s D%s)" % (n["length_offset"], n["diameter_offset"])
            return s

        def permanent(n):
            return status.get(str(n)) == "permanent"

        def pocket(n, t=None):
            s = ("PERMANENT T%d" if permanent(n) else "T%d") % n
            return s + (" " + (t.get("description") or t.get("type") or "tool") if t else "")

        # empty pockets, for options where the user picks the pocket
        limit = pockets or (max(by_number or [0]) + 10)
        free = [{"number": n, "permanent": permanent(n)} for n in range(1, limit + 1) if n not in by_number]
        pick_add = {"id": "add_to_library_pick", "label": "Add to machine library in a pocket you choose…",
                    "pick": True}
        if not free:
            pick_add = None

        rows, std_taken = [], set()
        for r in rec["rows"]:
            key = r["tool"]["key"]
            cur = nums(doc_by_key[key])
            ch = changes.get(key)
            planned = ch["new"] if ch else cur
            warn = (" - " + ch["warning"]) if ch and ch.get("warning") else ""
            over = bool(pockets and planned["number"] > pockets)   # never suggested
            lt = lib_by_key.get(r["loaded"]["key"]) if r["loaded"] else None
            physical = r["state"] in ("loaded", "loaded_differs")
            st = standard.get(key)
            state = "standard" if st is not None else r["state"]
            opts = [{"id": "leave", "label": "Leave as is"}]
            suggested = None
            extra = {"jobPocket": cur, "occupants": [], "movedFrom": None, "standard": None,
                     "elsewhere": elsewhere(key)}

            if st is not None and not readonly:
                home = st["number"]
                # keep clear of pockets set aside for the job's other new tools, and of
                # pockets already given to standard tools listed above
                n = self._free_pocket(m, loaded, home,
                                      {p for p, k in planned_free.items() if k != key} | std_taken)
            if st is not None and not readonly and n is not None:
                std_taken.add(n)
                job_numbers = offsets.new_numbers(rule, doc_by_key[key], n)
                why = ""
                if n != home:
                    who = by_number.get(home)
                    if who:
                        why = " (home T%d is taken by %s)" % (home, who[0].get("description") or "a tool")
                    elif pockets and home > pockets:
                        why = " (home T%d is beyond the %d pockets)" % (home, pockets)
                    else:
                        why = " (home T%d is kept for another of the job's tools)" % home
                opts.append({"id": "load_standard", "label": "Load standard tool as %s%s" % (pocket(n), why)})
                opts.append({"id": "load_standard_pick", "label": "Load standard tool into a pocket you choose…",
                             "pick": True})
                extra["standard"] = {"key": st["key"], "home": home, "pocket": n,
                                     "numbers": offsets.new_numbers(rule, st, n), "jobNumbers": job_numbers}
                if not permanent(n):
                    suggested = "load_standard"
            elif st is not None:
                # read-only machine library, or every pocket is full
                extra["standard"] = {"key": st["key"], "home": st["number"], "pocket": None}
            if r["state"] == "loaded_differs":
                lost = [p for p in doc_by_key[key].get("presets", []) if p and p not in lt.get("presets", [])]
                opts.append({"id": "from_library", "label": "Use the machine's version (%s)%s" % (
                    label_t(nums(lt)), " - it lacks preset(s) %s; their operations get the default" % ", ".join(
                        "'%s'" % p for p in lost) if lost else "")})
                if not readonly:
                    opts.append({"id": "to_library", "label": "Update machine library %s from the job" % label_t(nums(lt))})
                suggested = "from_library"
            elif r["state"] == "near":
                opts.append({"id": "from_library",
                             "label": "Use the machine's %s instead (different holder/stick-out)" % label_t(nums(lt))})
                if not readonly and st is None:
                    opts.append({"id": "add_to_library", "label": "Add to machine library as %s%s" % (
                        pocket(planned["number"]) + label_t(planned)[len("T%d" % planned["number"]):], warn)})
                    opts.append(pick_add)
            elif r["state"] == "missing" and not readonly and st is None:
                opts.append({"id": "add_to_library", "label": "Add to machine library as %s%s" % (
                    pocket(planned["number"]) + label_t(planned)[len("T%d" % planned["number"]):], warn)})
                opts.append(pick_add)
                if not permanent(planned["number"]) and not over:
                    suggested = "add_to_library"

            # always: put the job's tool in the machine library at the job's own T-number
            same_pocket = physical and lt["number"] == cur["number"]
            same_as_add = not physical and planned == cur and any(x["id"] == "add_to_library" for x in opts)
            if not readonly and not same_pocket and not same_as_add:
                occ = by_number.get(cur["number"], [])
                moved = lt if physical else None
                notes = []
                if occ:
                    notes.append("overwrites " + ", ".join(pocket(t["number"], t) for t in occ)
                                 + (" → unloaded library" if unl_url else
                                    ", which is removed from the machine library (kept in the backup)"))
                if moved is not None:
                    notes.append("moves from " + pocket(moved["number"]))
                if pockets and cur["number"] > pockets:
                    notes.append("above the %d pockets" % pockets)
                opts.append({"id": "to_library_job_number", "label": "Put in machine library as %s%s" % (
                    label_t(cur), " (" + "; ".join(notes) + ")" if notes else "")})
                extra["occupants"] = [t["key"] for t in occ]
                extra["movedFrom"] = moved["key"] if moved is not None else None
            if unl_url and r["state"] in ("near", "missing") and st is None:
                opts.append({"id": "add_to_unloaded",
                             "label": "Add to unloaded library as %s (a standard tool, not loaded)" % label_t(cur)})
            if ch:
                opts.append({"id": "renumber", "label": "Renumber only, to %s%s" % (label_t(planned), warn)})
                if (suggested is None and r["state"] == "missing" and st is None and not permanent(planned["number"])
                        and not over):
                    suggested = "renumber"
            opts = [dict(x) for x in opts if x is not None]     # pick_add is shared between rows
            if extra["elsewhere"]:
                who =", ".join(e["setup"] + (" (%s)" % e["machine"] if e["machine"] else "")
                                for e in extra["elsewhere"])
                same = {"to_library": lt is not None and nums(lt) == cur,
                        "add_to_library": planned == cur, "renumber": planned == cur}
                for x in opts:
                    if x["id"] in RENUMBERS_DOC_TOOL and not same.get(x["id"]):
                        x["label"] += "; %s keep%s its own copy at %s" % (
                            who, "s" if len(extra["elsewhere"]) == 1 else "", label_t(cur))
                    elif x["id"] == "from_library":
                        x["label"] += "; %s keep%s the job's tool at %s" % (
                            who, "s" if len(extra["elsewhere"]) == 1 else "", label_t(cur))
            opts = [dict(x, **self._short(x, lt, planned, cur, extra, over)) for x in opts if x is not None]
            rows.append(dict(r, state=state, key=key, options=opts if len(opts) > 1 else [], suggested=suggested,
                             current=cur, numbers=planned, libNumbers=nums(lt) if lt else None, **extra))
        counts = {}
        for r in rows:
            counts[r["state"]] = counts.get(r["state"], 0) + 1
        for t in all_tools:
            if not t.get("ops"):        # not used by any operation in the document
                counts["unused"] = counts.get("unused", 0) + 1
                rows.append({"key": t["key"], "state": "unused", "tool": tool_model.summary(t), "loaded": None,
                             "diffs": [], "via": None, "suggested": None, "current": nums(t), "numbers": nums(t),
                             "libNumbers": None,
                             "options": [{"id": "leave", "label": "Leave as is", "short": "Leave as is"},
                                         {"id": "remove", "label": "Remove from job",
                                          "short": "Remove from job", "risky": True}]})
        # number problems against the machine are left out for tools whose row already shows
        # the machine's tool and the difference; problems within the job are kept
        # (a collision only when the row's machine tool is the one in that pocket: a "near" row can
        # point at a matched tool in another pocket while a different tool sits in the job's number)
        shown = {r["key"]: r["loaded"].get("number") for r in rows if r.get("loaded")}

        def already_shown(c):
            keys = c.get("keys") or []
            if not keys or c["kind"] not in ("disagrees_with_machine", "collides_with_loaded"):
                return False
            if c["kind"] == "disagrees_with_machine":
                return all(k in shown for k in keys)
            return all(k in shown and shown[k] == c["number"] for k in keys)
        conflicts = [c for c in numbering.find_conflicts(job, loaded, o, pockets, offsets_rule=rule)
                     if not already_shown(c)]
        return {"rows": rows, "counts": counts, "plan": rec["plan"], "readonly": readonly,
                "conflicts": conflicts,
                "machine": m["name"], "unloaded": bool(unl_url), "freePockets": free}

    @staticmethod
    def _short(o, lt, planned, cur, extra, over=False):
        """A short dropdown label for a Job option; the full label says everything it does and
        is shown under the dropdown once chosen. risky: it overwrites, moves or removes a
        Permanent tool, or removes a tool from the machine library."""
        st = extra.get("standard") or {}
        short = {
            "leave": "Leave as is",
            "from_library": lt and (("Use the machine's T%d instead" if o["label"].startswith("Use the machine's T")
                                     else "Use the machine's version (T%d)") % lt["number"]),
            "to_library": lt and ("Update machine library T%d from the job" % lt["number"]),
            "add_to_library": "Add to machine library as T%d" % planned["number"],
            "add_to_library_pick": "Add to machine library, choose pocket…",
            "to_library_job_number": "Put in machine library as T%d" % cur["number"],
            "load_standard": st.get("pocket") and ("Load standard tool as T%d" % st["pocket"]),
            "load_standard_pick": "Load standard tool, choose pocket…",
            "add_to_unloaded": "Add to unloaded library as T%d" % cur["number"],
            "renumber": "Renumber only, to T%d" % planned["number"],
        }.get(o["id"]) or o["label"]
        if over and o["id"] in ("add_to_library", "renumber"):
            short += " (above pocket count)"
        risky = "PERMANENT" in o["label"] or "removed from the machine library" in o["label"]
        return {"short": ("⚠ " if risky else "") + short, "risky": risky}

    def a_jobPlan(self, machine_id=None, setups=None):
        return self._job_plan(self.machine(machine_id), setups)

    def a_applyJob(self, choices, machine_id=None, setups=None, labels=None):
        """choices: {job tool key: option id}; labels: {job tool key: the option's label as
        shown}. Labels name the pockets and tools an option writes over, so a label that
        no longer matches a fresh read means the user would get something they weren't
        shown. Library writes happen now (after a backup):
        the loaded library first, then the unloaded one. Document changes are queued as one
        apply, so one Revert undoes them. Nothing is written if two choices collide."""
        m = self.machine(machine_id)
        chosen = {k: v for k, v in (choices or {}).items() if v and v != "leave"}
        if not chosen:
            raise UserError("Choose an action for at least one tool.")
        url, unl_url = m["library_url"], self._unloaded_url(m)
        libraries.forget(url)                   # decide from a fresh read of the libraries
        if unl_url:
            libraries.forget(unl_url)
        plan = self._job_plan(m, setups)
        rows = {r["key"]: r for r in plan["rows"]}
        free = {p["number"] for p in plan["freePockets"]}
        picked = {}         # {job tool key: pocket} for the "...a pocket you choose" options
        for k, v in list(chosen.items()):
            if ":" in v:    # "add_to_library_pick:12"
                v, n = v.split(":", 1)
                try:
                    picked[k] = int(n)
                except ValueError:
                    raise UserError("Choose a pocket number.")
                chosen[k] = v
            r = rows.get(k)
            now = {o["id"]: o for o in r["options"]} if r else {}
            if v not in now or (labels and k in labels and labels[k] != now[v]["label"]) \
                    or (now[v].get("pick") and k not in picked):
                raise UserError("The job or the machine library changed since this list was shown. "
                                "Click Re-check and choose again.")
            if k in picked and picked[k] not in free:
                raise UserError("T%d is no longer an empty pocket in the machine library. Click Re-check "
                                "and choose again." % picked[k])
        rule = self.offsets_rule(m)
        std_tools = {t["key"]: t for t in libraries.library_tools(unl_url, cached=True)} if unl_url else {}
        lib_tools = {t["key"]: t for t in libraries.library_tools(url, cached=True)}
        _, objs = document.doc_tools(self.cam())
        libs = {}

        def lib(u):
            if u not in libs:
                libs[u] = libraries.load(u)
            return libs[u]

        def name(k):
            return rows[k]["tool"]["description"] or rows[k]["tool"]["type"]

        def claim(table, slot, k, what):
            if slot in table and table[slot] != k:
                raise UserError("%s is the target of two of your choices (%s and %s). Change one of them, "
                                "or apply them one at a time." % (what, name(table[slot]), name(k)))
            table[slot] = k

        def lib_name(key):
            t = lib_tools.get(key) or {}
            return "Machine library T%s %s" % (t.get("number", "?"), t.get("description") or "")

        L = {"replace": {}, "drop": set(), "adds": []}      # loaded library edits
        U = {"drop": set(), "adds": []}                     # unloaded library edits
        writes, reads, pocket_of, unl_writes = {}, {}, {}, {}
        renum, to_doc, remove, added_asm = [], [], [], set()
        for k, v in chosen.items():
            r = rows[k]
            if v == "remove":
                remove.append(k)
                continue
            if v == "from_library":
                reads[r["loaded"]["key"]] = k
                to_doc.append({"doc": k, "lib": r["loaded"]["key"]})
                continue
            target = r["numbers"]
            if v == "to_library":
                lk = r["loaded"]["key"]
                claim(writes, lk, k, lib_name(lk))
                L["replace"][libraries.index_of(lk)] = self._doc_copy(
                    objs[k], r["libNumbers"], lib_tools.get(lk, {}).get("mtm_id"))
                target = r["libNumbers"]
            elif v == "add_to_library_pick":
                target = offsets.new_numbers(rule, r["current"], picked[k])
                claim(pocket_of, target["number"], k, "T%d" % target["number"])
                L["adds"].append(self._doc_copy(objs[k], target))
            elif v == "add_to_library":
                if r["tool"]["asm"] not in added_asm:
                    added_asm.add(r["tool"]["asm"])
                    claim(pocket_of, target["number"], k, "T%d" % target["number"])
                    L["adds"].append(self._doc_copy(objs[k], target))
            elif v == "to_library_job_number":
                target = r["current"]
                claim(pocket_of, target["number"], k, "T%d" % target["number"])
                moved = r["movedFrom"]
                new = self._doc_copy(objs[k], target, lib_tools.get(moved, {}).get("mtm_id") if moved else None)
                occ = r["occupants"]
                for ok in occ:
                    claim(writes, ok, k, lib_name(ok))
                if moved:
                    claim(writes, moved, k, lib_name(moved))
                    L["drop"].add(libraries.index_of(moved))
                if occ:
                    L["replace"][libraries.index_of(occ[0])] = new
                    L["drop"].update(libraries.index_of(x) for x in occ[1:])
                    if unl_url:
                        U["adds"].extend(self._detached(lib(url).item(libraries.index_of(x))) for x in occ)
                else:
                    L["adds"].append(new)
            elif v in ("load_standard", "load_standard_pick"):
                st = r["standard"]
                if v == "load_standard":
                    at, n, target = st["pocket"], st["numbers"], st["jobNumbers"]
                else:
                    at = picked[k]
                    n = offsets.new_numbers(rule, std_tools[st["key"]], at)
                    target = offsets.new_numbers(rule, r["current"], at)
                claim(pocket_of, at, k, "T%d" % at)
                claim(unl_writes, st["key"], k, "Standard tool T%d" % st["home"])
                t = self._detached(lib(unl_url).item(libraries.index_of(st["key"])))
                common.set_numbers(t, n["number"], n["length_offset"], n["diameter_offset"])
                L["adds"].append(t)
                U["drop"].add(libraries.index_of(st["key"]))
            elif v == "add_to_unloaded":
                target = r["current"]
                U["adds"].append(self._doc_copy(objs[k], target))
            if target != r["current"]:
                renum.append({"key": k, "description": r["tool"]["description"], "old": r["current"], "new": target,
                              # setups left out keep a copy of the tool at its old numbers
                              "split": [e["setup"] for e in r.get("elsewhere") or []]})
        for lk, k in reads.items():
            if lk in writes:
                raise UserError("%s is changed by one of your choices (%s) and used by another (%s). "
                                "Apply them one at a time." % (lib_name(lk), name(writes[lk]), name(k)))
        library = {"loaded": None, "unloaded": None}
        if L["replace"] or L["drop"] or L["adds"]:
            library["loaded"] = self._edit_library(url, L["replace"], L["drop"], L["adds"])
        if U["drop"] or U["adds"]:
            try:
                library["unloaded"] = self._edit_library(unl_url, drop=U["drop"], adds=U["adds"], warn_numbers=False)
            except Exception as e:
                raise UserError("The machine library was updated (backup: %s), but the unloaded library "
                                "could not be: %s" % ((library["loaded"] or {}).get("backup"), e))
        for it in to_doc:          # dropped library entries move the tools after them up
            it["lib"] = self._shifted(it["lib"], L["drop"])
        queued = bool(renum or to_doc or remove)
        if queued:
            self._queue("job", {"renumber": renum, "toDoc": {"url": url, "items": to_doc}, "remove": remove,
                                "setups": setups or None})
        return {"queued": queued, "library": library if (library["loaded"] or library["unloaded"]) else None}

    # ------------------------------------------------------------ loaded <-> unloaded (Machine tab)
    def _fresh_tool(self, url, key, number):
        libraries.forget(url)
        t = next((t for t in libraries.library_tools(url) if t["key"] == key), None)
        if t is None or (number is not None and t["number"] != number):
            raise UserError("That library changed since the list was shown. Click ↻ Re-check and try again.")
        return t

    def a_unloadTool(self, key, number=None, machine_id=None):
        """Move a loaded tool to the machine's unloaded library; its T-number becomes its home."""
        m = self.machine(machine_id)
        unl = self._unloaded_url(m, required=True)
        t = self._fresh_tool(m["library_url"], key, number)
        obj = libraries.load(m["library_url"]).item(libraries.index_of(key))
        u = self._edit_library(unl, adds=[obj], warn_numbers=False)   # copy first: a failure can't lose it
        l = self._edit_library(m["library_url"], drop={libraries.index_of(key)})
        return {"tool": tool_model.summary(t), "loaded": l, "unloaded": u}

    def a_loadStandard(self, key, number=None, machine_id=None):
        """Move a standard tool into its home pocket if empty, else the lowest empty pocket."""
        m = self.machine(machine_id)
        unl = self._unloaded_url(m, required=True)
        t = self._fresh_tool(unl, key, number)
        libraries.forget(m["library_url"])
        n = self._free_pocket(m, libraries.library_tools(m["library_url"]), t["number"])
        if n is None:
            raise UserError("All %s pockets of %s are full. Unload a tool first." % (m.get("pockets"), m["name"]))
        nn = offsets.new_numbers(self.offsets_rule(m), t, n)
        obj = libraries.load(unl).item(libraries.index_of(key))
        common.set_numbers(obj, nn["number"], nn["length_offset"], nn["diameter_offset"])
        l = self._edit_library(m["library_url"], adds=[obj])
        u = self._edit_library(unl, drop={libraries.index_of(key)}, warn_numbers=False)
        return {"tool": tool_model.summary(t), "pocket": n, "loaded": l, "unloaded": u}

    # ------------------------------------------------------------ duplicates
    def a_duplicatesPreview(self, target="doc", url=None):
        if target != "doc":
            return {"groups": duplicates.find_duplicates(libraries.library_tools(url), self.opts())}
        cam = self.cam()
        tools = document.doc_tools(cam)[0]
        groups = duplicates.find_duplicates(tools, self.opts())
        # copies with different numbers used on different machines are usually kept apart on
        # purpose (each machine's setups have their own T-number): merging would give them one
        on_machine = machines.setup_machines(cam)
        by_key = {t["key"]: t for t in tools}
        for g in groups:
            used_on = sorted({on_machine.get(s) for t in g["tools"] for s in by_key[t["key"]].get("setups") or []}
                             - {None})
            numbers = {t["number"] for t in g["tools"]}
            if len(used_on) > 1 and len(numbers) > 1:
                g["apart"] = used_on
        return {"groups": groups}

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
        out = {"doc": [dict(tool_model.summary(t), setups=t.get("setups") or []) for t in doc_tools], "lib": []}
        if url:
            out["lib"] = [tool_model.summary(t) for t in libraries.library_tools(url)]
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
        elif kind == "job":
            # resolve removals to guids first: replacing tools shifts document indexes
            remove = document.guids_of(cam, p.get("remove") or [])
            # setups left out of the job keep their own copy of a tool being renumbered. Adding
            # the copies can shift document indexes, so hold every tool by guid across it.
            td = p.get("toDoc") or {}
            split = 0
            if any(c.get("split") for c in p["renumber"]):
                guid = {k: g for g, k in document.keys_by_guid(cam).items()}
                for c in p["renumber"]:
                    if c.get("split"):
                        split += document.split_tool(cam, document.keys_by_guid(cam)[guid[c["key"]]], c["split"])
                now = document.keys_by_guid(cam)
                for c in p["renumber"]:
                    c["key"] = now[guid[c["key"]]]
                for it in td.get("items") or []:
                    it["doc"] = now[guid[it["doc"]]]
            res = document.renumber(cam, p["renumber"])
            if split:
                res["split"] = split
            if td.get("items"):
                src = libraries.load(td["url"])
                mapping = [(it["doc"], src.item(libraries.index_of(it["lib"]))) for it in td["items"]]
                # only the job's setups move; the others keep the tool they have
                res.update(document.replace_tools(cam, mapping, setup_names=p.get("setups")))
            if remove:
                res["deleted"] = document.remove_unused(cam, remove)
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
