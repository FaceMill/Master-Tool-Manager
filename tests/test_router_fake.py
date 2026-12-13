"""End-to-end router flows against an in-memory fake of the Fusion API."""

import importlib.util
import json
import types
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import fake_adsk as F  # noqa: E402
from test_core import HOLDER_A, HOLDER_B, raw_tool  # noqa: E402

LIB_URL = "toollibraryroot://Local/VF2 Loaded"
UNL_URL = "toollibraryroot://Local/VF2 Standard"


def load_addin():
    """Import the add-in folder as package 'mtm' (its folder name has spaces)."""
    for k in [k for k in sys.modules if k == "mtm" or k.startswith("mtm.")]:
        del sys.modules[k]
    spec = importlib.util.spec_from_file_location("mtm", os.path.join(ROOT, "__init__.py"),
                                                  submodule_search_locations=[ROOT])
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["mtm"] = pkg
    return importlib.import_module("mtm.commands.toolManager.router")


class RouterFlows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.libs = F.ToolLibraries()
        self.libs.store[LIB_URL] = F.ToolLibrary([
            F.Tool(raw_tool(dc=6, number=1, presets=("Alu", "Steel"))),
            F.Tool(raw_tool(dc=10, number=2)),
            F.Tool(raw_tool(dc=3, number=4)),
        ])
        # document: 6mm (same assembly as T1 but numbered 7), 6mm duplicate (T9), 5mm new tool, 10mm other holder
        self.cam = F.CAM()
        dl = self.cam.documentToolLibrary
        tools = [raw_tool(dc=6, number=7, presets=("Alu",)), raw_tool(dc=6, number=9, presets=("Alu",)),
                 raw_tool(dc=5, number=1), raw_tool(dc=10, number=2, holder=HOLDER_B)]
        for i, r in enumerate(tools):
            r["guid"] = "{doc-%d}" % i
            r["description"] += " #%d" % i     # make copies distinguishable
            dl.tools.append(F.Tool(r))
        ops = [F.Operation(self.cam, "Face", "{doc-2}", None),
               F.Operation(self.cam, "Adaptive", "{doc-0}", "Alu"),
               F.Operation(self.cam, "Contour", "{doc-1}", "Alu"),
               F.Operation(self.cam, "Drill", "{doc-3}", None)]
        self.cam.setups = [F.Setup("Op1", ops[:3]), F.Setup("Op2", ops[3:])]
        self.ops = ops
        self.doc = F.Doc("Part", self.cam)
        F.install(self.libs, lambda: self.doc)
        router_mod = load_addin()
        settings_mod = sys.modules["mtm.core.settings"]
        self.applied = []
        self.r = router_mod.Router(lambda: self.applied.append(self.r.run_pending()))
        self.r.settings = settings_mod.Settings(self.tmp.name)
        self.r.settings.upsert_machine({"name": "VF2", "library_url": LIB_URL, "pockets": 6})

    def tearDown(self):
        self.r.close()
        self.tmp.cleanup()

    def call(self, action, **kw):
        res = self.r.handle(action, json.dumps(kw))
        self.assertNotIn("error", res, res.get("error"))
        return res["result"]

    def test_init_lists_library(self):
        r = self.call("init")
        self.assertIn(LIB_URL, [l["url"] for l in r["libraries"]])
        self.assertTrue(r["doc"]["hasCam"])
        self.assertEqual(r["doc"]["setups"], ["Op1", "Op2"])

    def test_reconcile(self):
        r = self.call("reconcile")
        states = {row["tool"]["description"].split("#")[-1]: row["state"] for row in r["rows"]}
        self.assertEqual(states, {"0": "loaded_differs", "1": "loaded_differs", "2": "missing", "3": "near"})
        self.assertEqual(r["plan"]["needed"], 2)
        self.assertEqual(r["plan"]["free"], 3)

    def test_renumber_document(self):
        prev = self.call("numberingPreview", target="doc")
        new = {c["description"].split("#")[-1]: c["new"]["number"] for c in prev["changes"]}
        # program order: 5mm (#2) first -> T3, 6mm copies -> T1, 10mm w/ other holder -> next free T5
        self.assertEqual(new, {"0": 1, "1": 1, "2": 3, "3": 5})
        self.call("applyNumbering", target="doc", changes=prev["changes"])
        nums = sorted(t.raw["post-process"]["number"] for t in self.cam.documentToolLibrary.tools)
        self.assertEqual(nums, [1, 1, 3, 5])
        self.assertTrue(self.applied[-1]["result"]["done"])

    def test_merge_duplicates_keeps_presets(self):
        g = self.call("duplicatesPreview", target="doc")["groups"]
        self.assertEqual(len(g), 1)
        grp = g[0]
        others = [t["key"] for t in grp["tools"] if t["key"] != grp["survivor"]]
        self.call("applyDuplicates", target="doc", groups=[{"survivor": grp["survivor"], "others": others}])
        self.assertEqual(self.cam.documentToolLibrary.count, 3)
        self.assertEqual({o._preset for o in self.ops[1:3]}, {"Alu"})
        self.assertEqual(self.ops[1].guid, self.ops[2].guid)

    def test_merge_duplicate_with_unused_copy(self):
        # the copy being merged away has no operations; the survivor is already in the document
        self.ops[2].guid = "{doc-0}"
        self.call("applyDuplicates", target="doc", groups=[{"survivor": "doc:0", "others": ["doc:1"]}])
        self.assertNotIn("error", self.applied[-1])
        guids = [t.raw["guid"] for t in self.cam.documentToolLibrary.tools]
        self.assertEqual(guids.count("{doc-0}"), 1)
        self.assertNotIn("{doc-1}", guids)

    def test_sync_library_to_document(self):
        prev = self.call("syncPreview")
        row = next(x for x in prev["rows"] if x["doc"]["description"].endswith("#0"))
        self.call("applySync", direction="toDoc", items=[{"doc": row["doc"]["key"], "lib": row["lib"]["key"]}])
        op = self.ops[1]
        self.assertEqual(op.tool.raw["post-process"]["number"], 1)
        self.assertEqual(op._preset, "Alu")                      # preset kept by name
        self.assertFalse(any(t.raw["guid"] == "{doc-0}" for t in self.cam.documentToolLibrary.tools))

    def test_sync_document_to_library_add_and_update(self):
        prev = self.call("syncPreview")
        new_row = next(x for x in prev["rows"] if x["lib"] is None)
        upd_row = next(x for x in prev["rows"] if x["doc"]["description"].endswith("#0"))
        res = self.call("applySync", direction="toLib", items=[
            {"doc": new_row["doc"]["key"], "lib": None},
            {"doc": upd_row["doc"]["key"], "lib": upd_row["lib"]["key"], "keepNumber": True}])
        self.assertEqual((res["updated"], res["added"]), (1, 1))
        self.assertTrue(os.path.exists(res["backup"]))
        lib = self.libs.store[LIB_URL]
        self.assertEqual(lib.count, 4)
        t1 = next(t for t in lib.tools if t.raw["description"].endswith("#0"))
        self.assertEqual(t1.raw["post-process"]["number"], 1)    # library number kept
        self.assertIn("T1 is now used", " ".join(res["warnings"]))  # added 5mm tool was T1 in the doc
        self.assertTrue(all(t.attrs.get("MTM/id") for t in lib.tools))

    def test_library_compact_refuses_duplicates(self):
        prev = self.call("numberingPreview", target="library", url=LIB_URL)
        self.assertEqual([c["new"]["number"] for c in prev["changes"]], [3])
        bad = [dict(prev["changes"][0], new={"number": 1, "length_offset": 1, "diameter_offset": 1})]
        res = self.r.handle("applyNumbering", json.dumps({"target": "library", "url": LIB_URL, "changes": bad}))
        self.assertIn("used twice", res["error"])
        self.call("applyNumbering", target="library", url=LIB_URL, changes=prev["changes"])
        self.assertEqual(sorted(t.raw["post-process"]["number"] for t in self.libs.store[LIB_URL].tools), [1, 2, 3])

    def test_replace_limited_to_setup(self):
        src = self.call("replaceSources", url=LIB_URL)
        frm = next(t["key"] for t in src["doc"] if t["description"].endswith("#3"))
        to = next(t["key"] for t in src["lib"] if t["number"] == 2)
        self.call("applyReplace", fromKey=frm, to={"source": "lib", "key": to, "url": LIB_URL}, setups=["Op1"])
        self.assertEqual(self.ops[3].guid, "{doc-3}")           # Op2 untouched
        self.assertEqual(len(self.cam.documentToolLibrary.tools), 4)   # no unused copy of the new tool
        self.call("applyReplace", fromKey=frm, to={"source": "lib", "key": to, "url": LIB_URL}, setups=None)
        self.assertEqual(self.ops[3].tool.raw["post-process"]["number"], 2)

    def _state(self):
        dl = self.cam.documentToolLibrary
        return (sorted((t.raw["guid"], t.raw["post-process"]["number"]) for t in dl.tools),
                [(o.guid, o._preset) for o in self.ops])

    def test_revert_renumber(self):
        before = self._state()
        prev = self.call("numberingPreview", target="doc")
        self.call("applyNumbering", target="doc", changes=prev["changes"])
        self.assertTrue(self.applied[-1]["canRevert"])
        self.assertNotEqual(self._state(), before)
        self.assertEqual(self.call("revertInfo")["kind"], "renumber")
        self.call("revert")
        self.assertEqual(self._state(), before)
        self.assertFalse(self.call("revertInfo")["canRevert"])
        self.assertIn("error", self.r.handle("revert", "{}"))

    def test_revert_merge_readds_removed_tool(self):
        before = self._state()
        g = self.call("duplicatesPreview", target="doc")["groups"][0]
        others = [t["key"] for t in g["tools"] if t["key"] != g["survivor"]]
        self.call("applyDuplicates", target="doc", groups=[{"survivor": g["survivor"], "others": others}])
        self.assertEqual(self.cam.documentToolLibrary.count, 3)
        self.call("revert")
        res = self.applied[-1]["result"]
        self.assertEqual(res["readded"], 1)
        self.assertEqual(self.cam.documentToolLibrary.count, 4)
        self.assertEqual(self._state(), before)

    def test_version_compare_uses_snapshot(self):
        idx = sys.modules["mtm.fusion.indexer"]
        doc_mod = sys.modules["mtm.fusion.document"]
        self.r.db.save_snapshot("file-1", 1, doc_mod.doc_tools(self.cam)[0][:2])

        class DF:
            id, versionNumber, versions = "file-1", 2, []
        self.doc.dataFile = DF()
        r = self.call("compare", a={"kind": "active"}, b={"kind": "version", "ref": "1"})
        self.assertEqual(len(r["only_a"]), 2)
        res = self.r.handle("compare", json.dumps({"a": {"kind": "active"}, "b": {"kind": "version", "ref": "3"}}))
        self.assertIn("No tool snapshot", res["error"])

    def test_empty_selections_are_refused(self):
        err = lambda action, **kw: self.r.handle(action, json.dumps(kw)).get("error", "")
        self.assertIn("at least one setup", err("reconcile", setups=[]))
        self.assertIn("Choose the tool", err("applyReplace", fromKey="", to={"source": "doc", "key": "doc:0"}))
        self.assertIn("at least one setup", err("applyReplace", fromKey="doc:0", to={"source": "doc", "key": "doc:1"}, setups=[]))

        class DF:
            id, versionNumber, versions = "file-1", 2, []
        self.doc.dataFile = DF()
        self.assertIn("Choose an earlier version", err("compare", a={"kind": "active"}, b={"kind": "version", "ref": ""}))
        self.assertEqual(self.applied, [])

    # ---- code review fixes -------------------------------------------------
    def test_revert_refused_after_manual_change(self):
        prev = self.call("numberingPreview", target="doc")
        self.call("applyNumbering", target="doc", changes=prev["changes"])
        self.assertTrue(self.call("revertInfo")["canRevert"])
        self.cam.documentToolLibrary.tools[0].raw["post-process"]["number"] = 42   # user edit
        self.assertFalse(self.call("revertInfo")["canRevert"])
        self.assertIn("can no longer be reverted", self.r.handle("revert", "{}")["error"])
        self.assertEqual(self.cam.documentToolLibrary.tools[0].raw["post-process"]["number"], 42)

    def test_revert_keeps_tools_added_by_user_before_apply(self):
        dl = self.cam.documentToolLibrary
        extra = F.Tool(raw_tool(dc=8, number=30))
        extra.raw["guid"] = "{user-added}"
        dl.tools.append(extra)                                    # unused, added before the apply
        prev = self.call("numberingPreview", target="doc")
        self.call("applyNumbering", target="doc", changes=prev["changes"])
        self.call("revert")
        self.assertIn("{user-added}", [t.raw["guid"] for t in dl.tools])

    def test_restore_readds_copy_sharing_a_guid_with_mtm_id(self):
        doc_mod = sys.modules["mtm.fusion.document"]
        common = sys.modules["mtm.fusion.common"]
        dl = self.cam.documentToolLibrary
        dl.tools[1].raw["guid"] = dl.tools[0].raw["guid"]         # two copies, one guid
        dl.tools[1].attrs["MTM/id"] = "tagged-copy"
        snap = doc_mod.snapshot(self.cam)
        del dl.tools[1]                                           # the copy disappears
        res = doc_mod.restore(self.cam, snap)
        self.assertEqual(res["readded"], 1)
        self.assertEqual(dl.count, 4)
        self.assertIn("tagged-copy", [common.mtm_id(t) for t in dl.tools])

    # ---- Job tab: one action per tool
    def job_rows(self):
        rows = self.call("jobPlan")["rows"]
        return {r["tool"]["description"].split("#")[-1]: r for r in rows}

    def test_job_plan_offers_sync_actions_first(self):
        rows = self.job_rows()
        ids = {k: [o["id"] for o in r["options"]] for k, r in rows.items()}
        self.assertEqual(rows["0"]["state"], "loaded_differs")
        self.assertEqual(ids["0"], ["leave", "from_library", "to_library", "to_library_job_number", "renumber"])
        self.assertEqual(rows["0"]["suggested"], "from_library")
        self.assertEqual(rows["2"]["state"], "missing")                       # the 5 mm tool
        self.assertEqual(ids["2"], ["leave", "add_to_library", "add_to_library_pick", "to_library_job_number",
                                    "renumber"])
        self.assertEqual(rows["2"]["suggested"], "add_to_library")
        self.assertEqual(rows["2"]["numbers"]["number"], 3)                   # next free pocket
        self.assertEqual(rows["3"]["state"], "near")                          # 10 mm, other holder
        self.assertEqual(ids["3"][:3], ["leave", "from_library", "add_to_library"])
        self.assertIsNone(rows["3"]["suggested"])

    def test_job_does_not_suggest_numbers_above_the_pocket_count(self):
        m = self.r.settings.data["machines"][0]
        self.r.settings.upsert_machine(dict(m, pockets=2))
        row = self.job_rows()["2"]                                            # the 5 mm, planned as T3
        self.assertEqual(row["numbers"]["number"], 3)
        self.assertIsNone(row["suggested"])
        shorts = {o["id"]: o["short"] for o in row["options"]}
        self.assertEqual(shorts["add_to_library"], "Add to machine library as T3 (above pocket count)")
        self.assertEqual(shorts["renumber"], "Renumber only, to T3 (above pocket count)")

    def test_job_collision_names_the_tool_in_the_pocket(self):
        c = [c for c in self.call("jobPlan")["conflicts"] if c["kind"] == "collides_with_loaded"][0]
        self.assertEqual(c["keys"], ["doc:2"])
        self.assertTrue(c["occupant"] and c["occupant"] in c["message"])

    def test_replace_sources_say_which_setups_use_each_tool(self):
        src = {t["key"]: t for t in self.call("replaceSources")["doc"]}
        self.assertEqual(src["doc:2"]["setups"], ["Op1"])
        self.assertEqual(src["doc:3"]["setups"], ["Op2"])

    def test_job_number_problems_leave_out_what_the_rows_show(self):
        # the 6 mm copies are T7/T9 here but T1 in the machine, and the 10 mm (other holder) is T2
        # in both: each row already shows the machine's tool, so only problems within the job stay
        conflicts = self.call("jobPlan")["conflicts"]
        kinds = {c["kind"] for c in conflicts}
        self.assertNotIn("disagrees_with_machine", kinds)
        # only the 5 mm tool, not in the machine, is still said to collide with what's in T1
        self.assertEqual([c["keys"] for c in conflicts if c["kind"] == "collides_with_loaded"], [["doc:2"]])
        self.assertIn("multiple_numbers", kinds)                           # the 6 mm has two numbers
        rec = {c["kind"] for c in self.call("reconcile")["conflicts"]}     # elsewhere they're still listed
        self.assertIn("collides_with_loaded", rec)

    def test_job_collision_kept_when_the_row_points_at_another_pocket(self):
        # the machine's 10 mm is now in T5 and an unrelated 8 mm sits in T2: the job's 10 mm
        # (other holder) row points at T5, so the T2 collision is not shown by the row
        self.libs.store[LIB_URL] = F.ToolLibrary([
            F.Tool(raw_tool(dc=6, number=1, presets=("Alu", "Steel"))),
            F.Tool(raw_tool(dc=8, number=2)),
            F.Tool(raw_tool(dc=10, number=5)),
        ])
        plan = self.call("jobPlan")
        row = {r["key"]: r for r in plan["rows"]}["doc:3"]
        self.assertEqual(row["loaded"]["number"], 5)
        self.assertIn(["doc:3"], [c["keys"] for c in plan["conflicts"] if c["kind"] == "collides_with_loaded"])

    def test_job_add_to_library_renumbers_job_tool_to_the_same_pocket(self):
        key = self.job_rows()["2"]["key"]
        res = self.call("applyJob", choices={key: "add_to_library"})
        self.assertTrue(res["queued"])
        self.assertEqual(res["library"]["loaded"]["added"], 1)
        self.assertTrue(os.path.exists(res["library"]["loaded"]["backup"]))
        self.assertIsNone(res["library"]["unloaded"])
        lib = self.libs.store[LIB_URL]
        added = [t for t in lib.tools if t.raw["description"].endswith("#2")]
        self.assertEqual([t.raw["post-process"]["number"] for t in added], [3])
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#2"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 3)
        # one Revert undoes the document side
        self.call("revert")
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#2"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 1)

    def test_job_update_library_keeps_pocket_and_renumbers_job_tool(self):
        key = self.job_rows()["0"]["key"]
        res = self.call("applyJob", choices={key: "to_library"})
        self.assertEqual(res["library"]["loaded"]["updated"], 1)
        t1 = [t for t in self.libs.store[LIB_URL].tools if t.raw["post-process"]["number"] == 1]
        self.assertEqual(len(t1), 1)
        self.assertTrue(t1[0].raw["description"].endswith("#0"))            # library now has the job's version
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#0"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 1)            # job tool matches the pocket

    def test_job_use_machine_version_moves_operations(self):
        key = self.job_rows()["3"]["key"]
        res = self.call("applyJob", choices={key: "from_library"})
        self.assertTrue(res["queued"])
        self.assertIsNone(res["library"])
        self.assertEqual(self.ops[3].tool.raw["post-process"]["number"], 2)
        self.assertNotIn("error", self.applied[-1])

    def add_op(self, setup_i, name, guid, preset):
        op = F.Operation(self.cam, name, guid, preset)
        op.parentSetup = self.cam.setups[setup_i]
        self.cam.setups[setup_i].allOperations.append(op)
        return op

    def test_use_machine_version_makes_one_copy_for_all_operations(self):
        # Fusion gives each operation its own copy when a library tool is assigned
        # directly (7 copies for 7 operations, seen in Fusion); the add-in must add it once.
        extra = self.add_op(1, "Pocket", "{doc-0}", "Steel")      # 6 mm #0 now has 2 ops
        key = self.job_rows()["0"]["key"]
        self.call("applyJob", choices={key: "from_library"})
        self.assertNotIn("error", self.applied[-1])
        guids = {self.ops[1].guid, extra.guid}
        self.assertEqual(len(guids), 1)                              # both ops share one tool
        dl = self.cam.documentToolLibrary.tools
        self.assertEqual(sum(1 for t in dl if t.raw["guid"] in guids), 1)
        self.assertEqual((self.ops[1]._preset, extra._preset), ("Alu", "Steel"))   # presets kept

    def test_revert_restores_presets_without_copies(self):
        dl0 = self.cam.documentToolLibrary.tools[0]
        dl0.raw["start-values"]["presets"].append(dict(dl0.raw["start-values"]["presets"][0], name="Finishing"))
        extra = self.add_op(1, "Pocket", "{doc-0}", "Finishing")   # not the default preset
        before = sorted(t.raw["guid"] for t in self.cam.documentToolLibrary.tools)
        key = self.job_rows()["0"]["key"]
        self.call("applyJob", choices={key: "from_library"})
        self.call("revert")
        self.assertEqual(sorted(t.raw["guid"] for t in self.cam.documentToolLibrary.tools), before)
        self.assertEqual((self.ops[1].guid, extra.guid), ("{doc-0}", "{doc-0}"))
        self.assertEqual((self.ops[1]._preset, extra._preset), ("Alu", "Finishing"))

    def test_revert_after_machine_version_with_the_same_guid(self):
        # The job's tool was once copied from the library, so both have the same guid, but the
        # machine's version lacks the job's preset. Revert must bring the job's own tool back.
        lib_t1 = self.libs.store[LIB_URL].tools[0]
        lib_t1.raw["guid"] = "{doc-0}"
        lib_t1.raw["start-values"]["presets"] = [{"name": "Steel"}]
        row = self.job_rows()["0"]
        self.assertIn("lacks preset(s) 'Alu'", self.opt(row, "from_library")["label"])
        self.call("applyJob", choices={row["key"]: "from_library"})
        self.assertNotEqual(self.ops[1].guid, "{doc-0}")               # the machine's copy, own guid
        self.call("revert")
        self.assertEqual((self.ops[1].guid, self.ops[1]._preset), ("{doc-0}", "Alu"))
        doc0 = [t for t in self.cam.documentToolLibrary.tools if t.raw["guid"] == "{doc-0}"]
        self.assertEqual([[p["name"] for p in t.raw["start-values"]["presets"]] for t in doc0], [["Alu"]])
        self.assertEqual(len(self.cam.documentToolLibrary.tools), 4)

    def add_unused_tool(self, guid="{unused}"):
        r = raw_tool(dc=12, number=30)
        r["guid"] = guid
        r["description"] += " #unused"
        self.cam.documentToolLibrary.tools.append(F.Tool(r))

    def test_job_lists_unused_tools_with_remove(self):
        self.add_unused_tool()
        plan = self.call("jobPlan")
        row = next(r for r in plan["rows"] if r["state"] == "unused")
        self.assertEqual([o["id"] for o in row["options"]], ["leave", "remove"])
        self.assertIsNone(row["suggested"])                         # never removed by "Use suggestions"
        self.assertEqual(plan["counts"]["unused"], 1)

    def test_job_remove_unused_alongside_a_replacement_then_revert(self):
        self.add_unused_tool()
        rows = self.job_rows()
        # replacing #0 removes a tool earlier in the list, shifting indexes: removal must still hit #unused
        self.call("applyJob", choices={rows["unused"]["key"]: "remove", rows["0"]["key"]: "from_library"})
        res = self.applied[-1]["result"]
        self.assertEqual(res["deleted"], 1)
        descs = [t.raw["description"] for t in self.cam.documentToolLibrary.tools]
        self.assertFalse(any(d.endswith("#unused") for d in descs))
        self.assertTrue(any(d.endswith("#1") for d in descs))      # the other tools are untouched
        self.call("revert")
        self.assertIn("{unused}", [t.raw["guid"] for t in self.cam.documentToolLibrary.tools])

    def test_job_remove_refuses_a_used_tool(self):
        key = self.job_rows()["0"]["key"]
        res = self.r.handle("applyJob", json.dumps({"choices": {key: "remove"}}))
        self.assertIn("changed since", res["error"])

    def test_job_mixed_choices_apply_together(self):
        rows = self.job_rows()
        self.call("applyJob", choices={rows["2"]["key"]: "add_to_library", rows["0"]["key"]: "from_library",
                                       rows["3"]["key"]: "leave"})
        self.assertEqual(self.applied[-1]["kind"], "job")
        self.assertEqual(self.ops[1].tool.raw["post-process"]["number"], 1)  # Adaptive now on machine's T1
        self.assertEqual(self.ops[1]._preset, "Alu")                         # preset kept by name
        self.assertIn(3, [t.raw["post-process"]["number"] for t in self.libs.store[LIB_URL].tools])

    def test_job_rejects_unoffered_or_empty_choices(self):
        rows = self.job_rows()
        res = self.r.handle("applyJob", json.dumps({"choices": {rows["2"]["key"]: "to_library"}}))
        self.assertIn("changed since", res["error"])
        res = self.r.handle("applyJob", json.dumps({"choices": {rows["2"]["key"]: "leave"}}))
        self.assertIn("Choose an action", res["error"])
        self.assertEqual(self.applied, [])

    # ---------------------------------------------- job number, unloaded library, permanent pockets
    def with_unloaded(self, *tools):
        self.libs.store[UNL_URL] = F.ToolLibrary([F.Tool(t) for t in tools])
        m = self.r.settings.machine()
        self.call("saveMachine", machine={"id": m["id"], "unloaded_library_url": UNL_URL})

    def lib_numbers(self, url=LIB_URL):
        return {t.raw["post-process"]["number"]: t.raw["description"] for t in self.libs.store[url].tools}

    def opt(self, row, oid):
        return next(o for o in row["options"] if o["id"] == oid)

    def test_job_number_moves_the_tool_to_the_jobs_pocket(self):
        row = self.job_rows()["0"]                                    # 6 mm, T7 in the job, T1 in the machine
        self.assertIn("moves from T1", self.opt(row, "to_library_job_number")["label"])
        res = self.call("applyJob", choices={row["key"]: "to_library_job_number"})
        self.assertFalse(res["queued"])                               # the job already has T7
        self.assertEqual(res["library"]["loaded"]["removed"], 1)
        nums = self.lib_numbers()
        self.assertEqual(sorted(nums), [2, 4, 7])                    # T1 entry gone: one tool, one pocket
        self.assertTrue(nums[7].endswith("#0"))
        t7 = next(t for t in self.libs.store[LIB_URL].tools if t.raw["post-process"]["number"] == 7)
        self.assertEqual((t7.raw["post-process"]["length-offset"], t7.raw["post-process"]["diameter-offset"]), (7, 7))

    def test_job_number_overwrite_sends_old_tool_to_unloaded_library(self):
        self.with_unloaded()
        row = self.job_rows()["2"]                                    # 5 mm, T1 in the job; T1 holds the 6 mm
        label = self.opt(row, "to_library_job_number")["label"]
        self.assertIn("overwrites T1", label)
        self.assertIn("unloaded library", label)
        res = self.call("applyJob", choices={row["key"]: "to_library_job_number"})
        self.assertTrue(self.lib_numbers()[1].endswith("#2"))
        self.assertEqual(len(self.libs.store[LIB_URL].tools), 3)
        unl = self.libs.store[UNL_URL].tools
        self.assertEqual([(t.raw["geometry"]["DC"], t.raw["post-process"]["number"]) for t in unl], [(6, 1)])
        self.assertTrue(os.path.exists(res["library"]["unloaded"]["backup"]))

    def test_permanent_pockets_are_flagged_and_never_suggested(self):
        m = self.r.settings.machine()
        self.call("setStatus", machine_id=m["id"], number=1, status="permanent")
        self.call("setStatus", machine_id=m["id"], number=3, status="permanent")   # empty, but kept free
        row = self.job_rows()["2"]
        self.assertIn("overwrites PERMANENT T1", self.opt(row, "to_library_job_number")["label"])
        self.assertIn("PERMANENT T3", self.opt(row, "add_to_library")["label"])
        self.assertIsNone(row["suggested"])
        self.assertIn("moves from PERMANENT T1", self.opt(self.job_rows()["0"], "to_library_job_number")["label"])

    def test_standard_tool_loads_into_its_home_pocket(self):
        self.with_unloaded(raw_tool(dc=5, number=6, desc="5mm standard"))
        row = self.job_rows()["2"]
        self.assertEqual(row["state"], "standard")
        self.assertEqual(row["suggested"], "load_standard")
        self.assertEqual(self.opt(row, "load_standard")["label"], "Load standard tool as T6")
        self.assertNotIn("add_to_library", [o["id"] for o in row["options"]])
        res = self.call("applyJob", choices={row["key"]: "load_standard"})
        self.assertTrue(res["queued"])
        self.assertEqual(self.lib_numbers()[6], "5mm standard")
        self.assertEqual(self.libs.store[UNL_URL].tools, [])         # moved, not copied
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#2"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 6)

    def test_standard_tool_goes_to_a_free_pocket_when_home_is_taken(self):
        self.with_unloaded(raw_tool(dc=5, number=2, desc="5mm standard"))
        row = self.job_rows()["2"]
        st = row["standard"]
        self.assertEqual(st["home"], 2)
        self.assertNotIn(st["pocket"], (1, 2, 4, 5))                   # 5 is set aside for the 10 mm tool
        self.assertIn("home T2 is taken by", self.opt(row, "load_standard")["label"])

    def test_add_to_unloaded_library_keeps_job_number(self):
        self.with_unloaded()
        row = self.job_rows()["2"]
        res = self.call("applyJob", choices={row["key"]: "add_to_unloaded"})
        self.assertFalse(res["queued"])
        self.assertIsNone(res["library"]["loaded"])
        self.assertEqual([t.raw["post-process"]["number"] for t in self.libs.store[UNL_URL].tools], [1])
        self.assertEqual(sorted(self.lib_numbers()), [1, 2, 4])

    def test_colliding_choices_write_nothing(self):
        rows = self.job_rows()
        before = json.dumps(self.libs.store[LIB_URL].toJson())
        # both 6 mm copies want to move the machine's T1
        res = self.r.handle("applyJob", json.dumps({"choices": {rows["0"]["key"]: "to_library_job_number",
                                                                rows["1"]["key"]: "to_library_job_number"}}))
        self.assertIn("target of two", res["error"])
        # one moves T1 while the other wants the machine's T1
        res = self.r.handle("applyJob", json.dumps({"choices": {rows["0"]["key"]: "to_library_job_number",
                                                                rows["1"]["key"]: "from_library"}}))
        self.assertIn("one at a time", res["error"])
        self.assertEqual(json.dumps(self.libs.store[LIB_URL].toJson()), before)
        self.assertEqual(self.applied, [])

    def test_use_machine_version_after_a_library_entry_is_dropped(self):
        rows = self.job_rows()
        # moving T1 (index 0) shifts the 10 mm T2 up one place; the Drill must still get the 10 mm
        self.call("applyJob", choices={rows["0"]["key"]: "to_library_job_number", rows["3"]["key"]: "from_library"})
        self.assertNotIn("error", self.applied[-1])
        t = self.ops[3].tool.raw
        self.assertEqual((t["geometry"]["DC"], t["post-process"]["number"]), (10, 2))

    def test_unload_and_load_standard_from_machine_tab(self):
        self.with_unloaded()
        row = next(t for t in self.call("machineView")["rows"] if t["number"] == 4)
        res = self.call("unloadTool", key=row["key"], number=4)
        self.assertTrue(os.path.exists(res["loaded"]["backup"]) and os.path.exists(res["unloaded"]["backup"]))
        self.assertEqual(sorted(self.lib_numbers()), [1, 2])
        view = self.call("machineView")
        self.assertEqual([(u["number"], u["loadTo"]) for u in view["unloaded"]], [(4, 4)])
        res = self.call("loadStandard", key=view["unloaded"][0]["key"], number=4)
        self.assertEqual(res["pocket"], 4)
        self.assertEqual(sorted(self.lib_numbers()), [1, 2, 4])
        self.assertEqual(self.libs.store[UNL_URL].tools, [])

    def test_unload_needs_an_unloaded_library_and_a_current_list(self):
        res = self.r.handle("unloadTool", json.dumps({"key": "lib:2", "number": 4}))
        self.assertIn("unloaded", res["error"])
        self.with_unloaded()
        res = self.r.handle("unloadTool", json.dumps({"key": "lib:2", "number": 9}))
        self.assertIn("changed", res["error"])

    def test_backup_holds_the_library_before_the_change(self):
        row = self.job_rows()["0"]
        res = self.call("applyJob", choices={row["key"]: "to_library_job_number"})
        with open(res["library"]["loaded"]["backup"]) as f:
            text = f.read()
        self.assertIn('"number": 1', text.replace("'", '"'))           # T1 was still there before
        self.assertNotIn("#0", text)                                      # the job's tool wasn't yet

    # ---------------------------------------------- review fixes
    def test_two_job_tools_take_the_same_machine_tool(self):
        rows = self.job_rows()                      # the 6 mm copies #0 and #1 both match T1
        self.call("applyJob", choices={rows["0"]["key"]: "from_library", rows["1"]["key"]: "from_library"})
        self.assertNotIn("error", self.applied[-1])
        self.assertEqual(self.ops[1].guid, self.ops[2].guid)          # both on one document entry
        self.assertEqual(len(self.cam.documentToolLibrary.tools), 3)

    def test_previews_that_drive_library_writes_read_fresh(self):
        self.assertEqual(self.call("duplicatesPreview", target="lib", url=LIB_URL)["groups"], [])
        self.libs.store[LIB_URL].tools.append(F.Tool(raw_tool(dc=6, number=8, presets=("Alu", "Steel"))))
        self.assertEqual(len(self.call("duplicatesPreview", target="lib", url=LIB_URL)["groups"]), 1)

    def test_apply_refused_when_the_label_shown_is_out_of_date(self):
        row = self.job_rows()["2"]                  # 5 mm, T1 in the job
        shown = self.opt(row, "to_library_job_number")["label"]
        self.libs.store[LIB_URL].tools[0].raw["description"] = "Face mill"   # T1 changes in Fusion
        res = self.r.handle("applyJob", json.dumps({"choices": {row["key"]: "to_library_job_number"},
                                                    "labels": {row["key"]: shown}}))
        self.assertIn("changed since", res["error"])
        self.assertEqual(self.libs.store[LIB_URL].tools[0].raw["description"], "Face mill")
        fresh = self.opt(self.job_rows()["2"], "to_library_job_number")["label"]
        self.assertIn("Face mill", fresh)
        self.call("applyJob", choices={row["key"]: "to_library_job_number"}, labels={row["key"]: fresh})

    def test_overwrite_without_unloaded_library_says_it_is_removed(self):
        label = self.opt(self.job_rows()["2"], "to_library_job_number")["label"]
        self.assertIn("removed from the machine library", label)

    def test_standard_tools_with_the_same_home_get_different_pockets(self):
        self.with_unloaded(raw_tool(dc=5, number=6, desc="5mm standard"),
                           raw_tool(dc=10, number=6, holder=HOLDER_B, desc="10mm standard"))
        rows = self.job_rows()
        a, b = rows["2"], rows["3"]
        self.assertEqual((a["state"], b["state"]), ("standard", "standard"))
        self.assertNotEqual(a["standard"]["pocket"], b["standard"]["pocket"])
        self.assertEqual((a["suggested"], b["suggested"]), ("load_standard", "load_standard"))
        self.call("applyJob", choices={a["key"]: "load_standard", b["key"]: "load_standard"})
        self.assertEqual(self.libs.store[UNL_URL].tools, [])

    def test_no_load_when_every_pocket_is_full(self):
        m = self.r.settings.machine()
        self.call("saveMachine", machine={"id": m["id"], "pockets": 2})     # T1, T2 full (T4 beyond)
        self.with_unloaded(raw_tool(dc=5, number=2, desc="5mm standard"))
        row = self.job_rows()["2"]
        self.assertEqual(row["state"], "standard")
        self.assertNotIn("load_standard", [o["id"] for o in row["options"]])
        self.assertIsNone(row["standard"]["pocket"])
        view = self.call("machineView")
        self.assertIsNone(view["unloaded"][0]["loadTo"])
        res = self.r.handle("loadStandard", json.dumps({"key": view["unloaded"][0]["key"], "number": 2}))
        self.assertIn("full", res["error"])
        self.assertEqual(len(self.libs.store[UNL_URL].tools), 1)

    def test_no_unused_entries_left_when_a_preset_forces_a_copy(self):
        # Fusion gives an operation its own copy of the tool for some presets (seen with a
        # drilling preset). The entry the add-in added, or Revert re-added, is then unused.
        F.COPY_ON_PRESET.add("Steel")
        self.addCleanup(F.COPY_ON_PRESET.discard, "Steel")
        self.cam.documentToolLibrary.tools[0].raw["start-values"]["presets"].append({"name": "Steel"})
        ops = self.ops + [self.add_op(1, "Spot", "{doc-0}", "Steel")]
        self.ops[1].guid = "{doc-1}"                           # only the Spot op uses #0 now
        before = sorted(t.raw["description"] for t in self.cam.documentToolLibrary.tools)
        unused = lambda: [t.raw["description"] for t in self.cam.documentToolLibrary.tools
                          if not any(o.guid == t.raw["guid"] for o in ops)]
        row = self.job_rows()["0"]
        self.call("applyJob", choices={row["key"]: "from_library"})
        self.assertNotIn("error", self.applied[-1])
        self.assertEqual(unused(), [])
        self.assertEqual(ops[-1]._preset, "Steel")
        self.call("revert")
        self.assertEqual(unused(), [])
        self.assertEqual(sorted(t.raw["description"] for t in self.cam.documentToolLibrary.tools), before)
        self.assertEqual(ops[-1]._preset, "Steel")

    # ---------------------------------------------- choosing the pocket
    def test_plan_lists_empty_pockets_to_choose_from(self):
        m = self.r.settings.machine()
        self.call("setStatus", machine_id=m["id"], number=5, status="permanent")
        plan = self.call("jobPlan")
        self.assertEqual([(p["number"], p["permanent"]) for p in plan["freePockets"]],
                         [(3, False), (5, True), (6, False)])                # 6 pockets; 1, 2, 4 loaded
        row = next(r for r in plan["rows"] if r["tool"]["description"].endswith("#2"))
        self.assertTrue(self.opt(row, "add_to_library_pick")["pick"])
        self.assertNotEqual(row["suggested"], "add_to_library_pick")

    def test_add_to_library_in_a_chosen_pocket(self):
        row = self.job_rows()["2"]                                        # 5 mm, next free would be T3
        res = self.call("applyJob", choices={row["key"]: "add_to_library_pick:6"},
                        labels={row["key"]: self.opt(row, "add_to_library_pick")["label"]})
        self.assertTrue(res["queued"])
        self.assertTrue(self.lib_numbers()[6].endswith("#2"))
        t6 = next(t for t in self.libs.store[LIB_URL].tools if t.raw["post-process"]["number"] == 6)
        self.assertEqual((t6.raw["post-process"]["length-offset"], t6.raw["post-process"]["diameter-offset"]), (6, 6))
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#2"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 6)

    def test_chosen_pocket_must_be_empty_and_chosen_once(self):
        rows = self.job_rows()
        for v in ("add_to_library_pick:2", "add_to_library_pick:x", "add_to_library_pick"):
            res = self.r.handle("applyJob", json.dumps({"choices": {rows["2"]["key"]: v}}))
            self.assertIn("error", res, v)
        res = self.r.handle("applyJob", json.dumps({"choices": {rows["2"]["key"]: "add_to_library_pick:5",
                                                                rows["3"]["key"]: "add_to_library_pick:5"}}))
        self.assertIn("target of two", res["error"])
        self.assertEqual(sorted(self.lib_numbers()), [1, 2, 4])
        self.assertEqual(self.applied, [])

    def test_load_standard_tool_into_a_chosen_pocket(self):
        self.with_unloaded(raw_tool(dc=5, number=6, desc="5mm standard"))
        row = self.job_rows()["2"]
        self.assertIn("load_standard_pick", [o["id"] for o in row["options"]])
        self.call("applyJob", choices={row["key"]: "load_standard_pick:3"})
        self.assertEqual(self.lib_numbers()[3], "5mm standard")
        self.assertEqual(self.libs.store[UNL_URL].tools, [])
        doc_t = next(t for t in self.cam.documentToolLibrary.tools if t.raw["description"].endswith("#2"))
        self.assertEqual(doc_t.raw["post-process"]["number"], 3)

    def test_options_have_short_labels_and_risky_ones_are_marked(self):
        m = self.r.settings.machine()
        self.call("setStatus", machine_id=m["id"], number=1, status="permanent")
        row = self.job_rows()["2"]                  # 5 mm, T1 in the job; T1 is a Permanent pocket
        jn = self.opt(row, "to_library_job_number")
        self.assertEqual(jn["short"], "⚠ Put in machine library as T1")
        self.assertTrue(jn["risky"])
        self.assertIn("overwrites PERMANENT T1", jn["label"])            # the full effect
        add = self.opt(row, "add_to_library")
        self.assertEqual((add["short"], add["risky"]), ("Add to machine library as T3", False))
        near = self.opt(self.job_rows()["3"], "from_library")
        self.assertEqual(near["short"], "Use the machine's T2 instead")

    def test_unloaded_library_must_differ_from_loaded(self):
        m = self.r.settings.machine()
        res = self.r.handle("saveMachine", json.dumps({"machine": {"id": m["id"], "library_url": LIB_URL,
                                                                   "unloaded_library_url": LIB_URL}}))
        self.assertIn("different library", res["error"])

    def test_library_reads_are_cached_for_previews(self):
        numbers = lambda: sorted(t["number"] for t in self.call("machineView")["rows"])
        self.assertEqual(numbers(), [1, 2, 4])
        # the library is edited outside the add-in: previews keep the recent read until Re-check
        self.libs.store[LIB_URL].tools.append(F.Tool(raw_tool(dc=20, number=5)))
        self.assertEqual(numbers(), [1, 2, 4])
        self.call("recheck")
        self.assertEqual(numbers(), [1, 2, 4, 5])

    def test_library_write_drops_cached_read(self):
        before = len(self.call("machineView")["rows"])
        new_row = next(x for x in self.call("syncPreview")["rows"] if x["lib"] is None)
        self.call("applySync", direction="toLib", items=[{"doc": new_row["doc"]["key"], "lib": None}])
        self.assertEqual(len(self.call("machineView")["rows"]), before + 1)

    def test_sync_to_library_refuses_two_tools_for_one_target(self):
        prev = self.call("syncPreview")
        flats = [x for x in prev["rows"] if x["lib"] and x["doc"]["description"].split("#")[-1] in ("0", "1")]
        self.assertEqual(len({x["lib"]["key"] for x in flats}), 1)
        res = self.r.handle("applySync", json.dumps({"direction": "toLib", "items": [
            {"doc": x["doc"]["key"], "lib": x["lib"]["key"]} for x in flats]}))
        self.assertIn("Only one document tool", res["error"])

    def test_empty_applies_do_not_replace_revert(self):
        prev = self.call("numberingPreview", target="doc")
        self.call("applyNumbering", target="doc", changes=prev["changes"])
        n = len(self.applied)
        for action, kw in (("applySync", {"direction": "toDoc", "items": []}),
                           ("applyDuplicates", {"target": "doc", "groups": [{"survivor": "doc:0", "others": []}]}),
                           ("applyNumbering", {"target": "doc", "changes": []})):
            self.assertIn("Tick at least one", self.r.handle(action, json.dumps(kw))["error"])
        self.assertEqual(len(self.applied), n)
        self.assertEqual(self.call("revertInfo")["kind"], "renumber")

    def test_snapshot_skipped_for_unsaved_changes(self):
        idx = sys.modules["mtm.fusion.indexer"]
        F_df = types.SimpleNamespace(id="file-9", name="Part", versionNumber=5, parentFolder=None,
                                     parentProject=types.SimpleNamespace(name="P"))
        self.doc.dataFile = F_df
        self.doc.isModified = True
        idx.index_document(self.r.db, self.doc)
        self.assertFalse(self.r.db.has_snapshot("file-9", 5))
        self.assertFalse(self.r.db.is_current("file-9", 5))      # batch index will retry it
        self.doc.isModified = False
        idx.index_document(self.r.db, self.doc)
        self.assertTrue(self.r.db.is_current("file-9", 5))

    def test_index_refused_while_first_upload_runs(self):
        self.doc.dataFile = types.SimpleNamespace(id="/Users/x/Library/Fusion/_Part.f3d", name="Part",
                                                  versionNumber=1, parentFolder=None, parentProject=None)
        self.assertIn("still uploading", self.r.handle("indexActive", "{}")["error"])

    def test_fingerprint_ignores_rewritten_expressions(self):
        doc_mod = sys.modules["mtm.fusion.document"]
        a = doc_mod.snapshot(self.cam)
        b = json.loads(json.dumps(a))
        b["tools"][0]["params"]["tool_lengthOffset"] = "tool_number"   # same value, new expression
        self.assertEqual(doc_mod.fingerprint(a), doc_mod.fingerprint(b))
        b["tools"][0]["values"]["tool_number"] = 99
        self.assertNotEqual(doc_mod.fingerprint(a), doc_mod.fingerprint(b))

    def _set_offsets(self, rule):
        m = self.r.settings.data["machines"][0]
        self.call("saveMachine", machine={"id": m["id"], "offsets": rule})

    def test_machine_offset_rule_drives_numbering_and_reconcile(self):
        dl = self.cam.documentToolLibrary
        dl.tools[2].raw["post-process"]["length-offset"] = 40      # 5 mm tool: T1 H40
        self._set_offsets({"mode": "fixed", "h_add": 0, "d_add": 50})
        prev = self.call("numberingPreview", target="doc")
        self.assertEqual(prev["offsets"], "H = T, D = T+50")
        new = {c["description"].split("#")[-1]: c["new"] for c in prev["changes"]}
        self.assertEqual(new["2"], {"number": 3, "length_offset": 3, "diameter_offset": 53})
        self.assertTrue(any(c["kind"] == "offsets" for c in prev["conflicts"]))

        self._set_offsets({"mode": "independent"})
        new = {c["description"].split("#")[-1]: c["new"] for c in self.call("numberingPreview", target="doc")["changes"]}
        self.assertEqual(new["2"]["length_offset"], 40)
        rec = self.call("reconcile")
        self.assertFalse(any(d["field"] in ("length_offset", "diameter_offset")
                             for row in rec["rows"] for d in row.get("diffs", [])))
        self.assertFalse(any(c["kind"] == "offsets" for c in rec["conflicts"]))

    def test_saved_rule_is_normalized(self):
        self._set_offsets({"mode": "fixed", "d_add": "20", "junk": 1})
        m = self.r.settings.data["machines"][0]
        self.assertEqual(m["offsets"], {"mode": "fixed", "h_add": 0, "d_add": 20})

    def test_compare_choice_kept_in_settings_not_document(self):
        self.call("compare", a={"kind": "active"}, b={"kind": "library", "ref": LIB_URL})
        self.assertEqual(self.doc.attributes.store, {})
        self.assertEqual(self.call("compareSources")["last"]["b"]["ref"], LIB_URL)

    def test_compare_active_vs_library(self):
        r = self.call("compare", a={"kind": "active"}, b={"kind": "library", "ref": LIB_URL})
        self.assertEqual(len(r["only_a"]) + len(r["differs"]) + len(r["identical"]), 4)
        self.assertTrue(any(d["field"] == "holder" for x in r["differs"] for d in x["diffs"]))

    def test_index_usage_rows(self):
        idx = sys.modules["mtm.fusion.indexer"]
        rows = idx.usage_rows(self.cam)
        self.assertEqual(len(rows), 4)
        self.r.db.upsert_file("f1", "Part", "", "P", 1, rows)
        t = self.call("machineView")["rows"][0]
        self.assertEqual(t["files"], 1)
        self.assertEqual(len(self.call("whereUsed", asm=t["asm"])), 1)

    def test_a_library_listed_under_two_locations_appears_once(self):
        # Fusion lists Cloud libraries under Cloud and again under Network/Cloud, same URL
        self.libs.urlByLocation = lambda loc: F.URL("toollibraryroot://Local")
        libs = sys.modules["mtm.fusion.libraries"].list_libraries(refresh=True)
        urls = [l["url"] for l in libs]
        self.assertIn(LIB_URL, urls)
        self.assertEqual(len(urls), len(set(urls)))

    def test_machine_counts_fall_back_to_the_cutter_like_where_used(self):
        idx = sys.modules["mtm.fusion.indexer"]
        self.r.db.upsert_file("f1", "Part", "", "P", 1, idx.usage_rows(self.cam))
        rows = {t["number"]: t for t in self.call("machineView")["rows"]}
        self.assertEqual((rows[1]["files"], rows[1]["filesLoose"]), (1, False))   # same assembly
        self.assertEqual((rows[2]["files"], rows[2]["filesLoose"]), (1, True))    # 10 mm, other holder
        self.assertEqual((rows[4]["files"], rows[4]["filesLoose"]), (0, False))   # not used anywhere
        hits = self.call("whereUsed", cutter=rows[2]["cutter"])
        self.assertEqual((len(hits), hits[0]["setups"]), (1, "Op2"))

    # ---------------------------------------------------------------- setups on two machines
    def two_machines(self, shared_guid=None, preset=None):
        """Op1 on the Matsuura, Op2 on the HAAS; optionally an Op2 operation using a tool Op1 uses."""
        def mach(vendor, model):
            return types.SimpleNamespace(vendor=vendor, model=model, description=model, elements=[])
        self.cam.setups[0].machine = mach("Matsuura", "H.Plus-300")
        self.cam.setups[1].machine = mach("HAAS", "Mini Mill")
        if shared_guid:
            op = F.Operation(self.cam, "Chamfer", shared_guid, preset)
            op.parentSetup = self.cam.setups[1]
            self.cam.setups[1].allOperations.append(op)
            return op

    def test_doc_info_reports_each_setups_machine_and_links_a_machine(self):
        self.two_machines()
        doc = self.call("init")["doc"]
        self.assertEqual(doc["setupMachines"], {"Op1": "Matsuura H.Plus-300", "Op2": "HAAS Mini Mill"})
        m = self.r.settings.machine()
        before = dict(m)
        data = self.call("linkFusionMachine", machine_id=m["id"], name="Matsuura H.Plus-300")
        saved = data["machines"][0]
        self.assertEqual(saved["fusion_machine"], "Matsuura H.Plus-300")
        self.assertEqual({k: v for k, v in saved.items() if k != "fusion_machine"}, before)

    def test_renumbering_a_tool_other_setups_use_gives_them_a_copy(self):
        op2 = self.two_machines("{doc-2}")                               # the 5 mm T1 is also used on the HAAS
        rows = {r["key"]: r for r in self.call("jobPlan", setups=["Op1"])["rows"]}
        row = rows["doc:2"]
        self.assertEqual(row["elsewhere"], [{"setup": "Op2", "machine": "HAAS Mini Mill"}])
        ren = next(o for o in row["options"] if o["id"] == "renumber")
        self.assertIn("Op2 (HAAS Mini Mill) keeps its own copy at T1", ren["label"])
        self.assertEqual(ren["short"], "Renumber only, to T3")
        snap = [(t.raw["guid"], t.raw["post-process"]["number"]) for t in self.cam.documentToolLibrary.tools]
        self.call("applyJob", choices={"doc:2": "renumber"}, setups=["Op1"], labels={"doc:2": ren["label"]})
        self.assertEqual(self.applied[-1]["result"]["split"], 1)
        face = self.ops[0]
        self.assertEqual(face.guid, "{doc-2}")
        self.assertEqual(face.tool.raw["post-process"]["number"], 3)      # the Matsuura's setup: renumbered
        self.assertNotEqual(op2.guid, "{doc-2}")
        self.assertEqual(op2.tool.raw["post-process"]["number"], 1)       # the HAAS's setup: its own copy, as was
        self.assertEqual(op2.tool.raw["description"], face.tool.raw["description"])
        self.call("revert")
        self.assertEqual(op2.guid, "{doc-2}")
        self.assertEqual([(t.raw["guid"], t.raw["post-process"]["number"]) for t in self.cam.documentToolLibrary.tools],
                         snap)

    def test_split_copy_keeps_the_presets(self):
        op2 = self.two_machines("{doc-0}", "Alu")                         # the 6 mm T7, with preset Alu
        ren = next(o for o in self.call("jobPlan", setups=["Op1"])["rows"] if o["key"] == "doc:0")
        self.call("applyJob", choices={"doc:0": "renumber"}, setups=["Op1"])
        self.assertNotEqual(op2.guid, "{doc-0}")
        self.assertEqual(op2._preset, "Alu")
        self.assertEqual(op2.tool.raw["post-process"]["number"], 7)
        self.assertEqual(self.ops[1].tool.raw["post-process"]["number"], ren["numbers"]["number"])

    def test_machines_version_moves_only_the_job_setups(self):
        op2 = self.two_machines("{doc-0}", "Alu")
        row = next(r for r in self.call("jobPlan", setups=["Op1"])["rows"] if r["key"] == "doc:0")
        use = next(o for o in row["options"] if o["id"] == "from_library")
        self.assertIn("Op2 (HAAS Mini Mill) keeps the job's tool at T7", use["label"])
        self.call("applyJob", choices={"doc:0": "from_library"}, setups=["Op1"])
        self.assertEqual(self.ops[1].tool.raw["post-process"]["number"], 1)  # Adaptive (Op1): the machine's T1
        self.assertEqual(op2.guid, "{doc-0}")                                # Op2 keeps its tool
        self.assertIn("{doc-0}", [t.raw["guid"] for t in self.cam.documentToolLibrary.tools])

    def test_no_split_when_only_the_job_setups_use_the_tool(self):
        self.two_machines()
        row = next(r for r in self.call("jobPlan", setups=["Op1"])["rows"] if r["key"] == "doc:2")
        self.assertEqual(row["elsewhere"], [])
        self.assertNotIn("copy", next(o for o in row["options"] if o["id"] == "renumber")["label"])
        n = self.cam.documentToolLibrary.count
        self.call("applyJob", choices={"doc:2": "renumber"}, setups=["Op1"])
        self.assertNotIn("split", self.applied[-1]["result"])
        self.assertEqual(self.cam.documentToolLibrary.count, n)

    def test_duplicates_on_different_machines_are_left_unticked(self):
        g = self.call("duplicatesPreview", target="doc")["groups"][0]
        self.assertNotIn("apart", g)
        self.two_machines("{doc-1}", "Alu")                               # the T9 copy is also used on the HAAS
        g = self.call("duplicatesPreview", target="doc")["groups"][0]
        self.assertEqual(g["apart"], ["HAAS Mini Mill", "Matsuura H.Plus-300"])


if __name__ == "__main__":
    unittest.main()
