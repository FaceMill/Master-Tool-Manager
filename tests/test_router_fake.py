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


if __name__ == "__main__":
    unittest.main()
