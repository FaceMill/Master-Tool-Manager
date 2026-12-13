"""Unit tests for the pure-Python core. Run:  python3 -m unittest discover -s tests"""

import copy
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import diff, duplicates, identity, loadplan, numbering, offsets, tool_model  # noqa: E402
from core.index_db import IndexDB  # noqa: E402
from core.settings import Settings  # noqa: E402

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "sample_library.json")

HOLDER_A = {"description": "ER32 collet chuck", "vendor": "Lyndex", "product-id": "C40-ER32",
            "unit": "millimeters", "type": "holder",
            "segments": [{"height": 30, "lower-diameter": 50, "upper-diameter": 50}]}
HOLDER_B = {"description": "Shrink fit", "vendor": "Lyndex", "product-id": "C40-SF6",
            "unit": "millimeters", "type": "holder",
            "segments": [{"height": 60, "lower-diameter": 25, "upper-diameter": 40}]}


def raw_tool(dc=6.0, lb=20.0, number=1, holder=HOLDER_A, desc=None, unit="millimeters",
             tool_type="flat end mill", nof=3, pid="", vendor="Acme", presets=("Alu",)):
    scale = 25.4 if unit == "inches" else 1.0
    t = {
        "type": tool_type, "unit": unit,
        "description": desc if desc is not None else "%gmm %s" % (dc, tool_type),
        "vendor": vendor, "product-id": pid, "guid": "{%d}" % id(object()),
        "geometry": {"DC": dc / scale, "LB": lb / scale, "LCF": 12 / scale, "OAL": 60 / scale,
                     "RE": 0, "SFDM": dc / scale, "NOF": nof, "TA": 0,
                     "shoulder-length": 14 / scale, "tip-diameter": 0, "tip-length": 0, "tip-offset": 0},
        "post-process": {"number": number, "length-offset": number, "diameter-offset": number},
        "start-values": {"presets": [{"name": p} for p in presets]},
    }
    if holder:
        t["holder"] = copy.deepcopy(holder)
    return t


def norm(raw, key, **extra):
    return tool_model.normalize(raw, key=key, extra=extra or None)


class ToolModelTests(unittest.TestCase):
    def test_parse_fixture_drops_holders(self):
        with open(FIXTURE) as f:
            tools = tool_model.parse_tools_json(f.read())
        self.assertEqual(len(tools), 2)
        self.assertTrue(all(t["type"] != "holder" for t in tools))

    def test_fixture_holder_and_stickout(self):
        with open(FIXTURE) as f:
            t = norm(tool_model.parse_tools_json(f.read())[0], "lib:0")
        self.assertEqual(t["stickout"], 18)
        self.assertEqual(t["holder"]["product_id"], "C40S6-0250")
        self.assertEqual(t["number"], 1)

    def test_inch_converted_to_mm(self):
        t = norm(raw_tool(dc=6.35, lb=25.4, unit="inches"), "x")
        self.assertAlmostEqual(t["geometry"]["DC"], 6.35)
        self.assertAlmostEqual(t["stickout"], 25.4)

    def test_single_tool_and_list_forms(self):
        r = raw_tool()
        self.assertEqual(len(tool_model.parse_tools_json(json.dumps(r))), 1)
        self.assertEqual(len(tool_model.parse_tools_json(json.dumps([r, r]))), 2)


class IdentityTests(unittest.TestCase):
    def test_same_cutter_across_units(self):
        a = norm(raw_tool(dc=6.35, unit="millimeters"), "a")
        b = norm(raw_tool(dc=6.35, unit="inches"), "b")
        self.assertEqual(identity.cutter_key(a), identity.cutter_key(b))

    def test_tip_fields_ignored(self):
        r = raw_tool()
        r2 = copy.deepcopy(r)
        r2["geometry"]["tip-diameter"] = 3.2
        self.assertEqual(identity.cutter_key(norm(r, "a")), identity.cutter_key(norm(r2, "b")))

    def test_holder_and_stickout_in_assembly(self):
        base = norm(raw_tool(), "a")
        other_holder = norm(raw_tool(holder=HOLDER_B), "b")
        longer = norm(raw_tool(lb=30), "c")
        within_tol = norm(raw_tool(lb=20.03), "d")
        o = identity.opts_with_defaults()
        self.assertFalse(identity.assembly_equal(base, other_holder, o))
        self.assertFalse(identity.assembly_equal(base, longer, o))
        self.assertTrue(identity.assembly_equal(base, within_tol, o))
        o["match_assembly"] = False
        self.assertTrue(identity.assembly_equal(base, other_holder, o))

    def test_match_prefers_physical_and_reports_holder_diff(self):
        doc = [norm(raw_tool(number=5), "d0")]
        lib = [norm(raw_tool(holder=HOLDER_B, number=3), "l0"), norm(raw_tool(number=4), "l1")]
        pairs, _ = identity.match_tools(doc, lib)
        self.assertEqual(pairs[0]["b"]["key"], "l1")
        self.assertTrue(pairs[0]["physical"])
        pairs, _ = identity.match_tools(doc, lib[:1])
        self.assertFalse(pairs[0]["physical"])
        self.assertIn("holder", [d["field"] for d in pairs[0]["diffs"]])

    def test_mtm_id_beats_geometry(self):
        a = norm(raw_tool(dc=6), "a")
        a["mtm_id"] = "X1"
        b1 = norm(raw_tool(dc=6), "b1")
        b2 = norm(raw_tool(dc=8), "b2")
        b2["mtm_id"] = "X1"
        pairs, _ = identity.match_tools([a], [b1, b2])
        self.assertEqual(pairs[0]["via"], "id")
        self.assertEqual(pairs[0]["b"]["key"], "b2")

    def test_description_fallback_optional(self):
        a = norm(raw_tool(dc=6, desc="Roughing EM"), "a")
        b = norm(raw_tool(dc=8, desc="roughing em"), "b")
        pairs, _ = identity.match_tools([a], [b])
        self.assertEqual(pairs[0]["via"], "description")
        pairs, _ = identity.match_tools([a], [b], {"use_description": False})
        self.assertIsNone(pairs[0]["b"])


class CompareTests(unittest.TestCase):
    def test_groups(self):
        a = [norm(raw_tool(dc=6, number=1), "a0"), norm(raw_tool(dc=8, number=2), "a1"),
             norm(raw_tool(dc=10, number=3), "a2")]
        b = [norm(raw_tool(dc=6, number=1), "b0"), norm(raw_tool(dc=8, number=7), "b1"),
             norm(raw_tool(dc=12, number=4), "b2")]
        r = diff.compare(a, b)
        self.assertEqual([x["a"]["key"] for x in r["identical"]], ["a0"])
        self.assertEqual([x["a"]["key"] for x in r["differs"]], ["a1"])
        self.assertEqual(r["differs"][0]["diffs"][0]["field"], "number")
        self.assertEqual([x["key"] for x in r["only_a"]], ["a2"])
        self.assertEqual([x["key"] for x in r["only_b"]], ["b2"])

    def test_preset_diff(self):
        r = diff.field_diff(norm(raw_tool(presets=("Alu",)), "a"), norm(raw_tool(presets=("Alu", "Steel")), "b"))
        self.assertEqual([d["field"] for d in r], ["presets"])

    def test_same_named_holders_with_different_shapes_say_so(self):
        h1 = dict(HOLDER_A, **{"product-id": "", "vendor": "", "description": "BT40-GSK10-90"})
        h2 = dict(h1, segments=[{"height": 45, "lower-diameter": 50, "upper-diameter": 50}])
        r = diff.field_diff(norm(raw_tool(holder=h1), "a"), norm(raw_tool(holder=h2), "b"))
        hd = next(d for d in r if d["field"] == "holder")
        self.assertEqual((hd["a"], hd["b"]), ("BT40-GSK10-90", "BT40-GSK10-90 (same name, different holder shape)"))


class NumberingTests(unittest.TestCase):
    def setUp(self):
        self.loaded = [norm(raw_tool(dc=6, number=1), "L1"), norm(raw_tool(dc=10, number=2), "L2"),
                       norm(raw_tool(dc=3, number=4), "L4")]

    def test_renumber_to_machine_and_program_order(self):
        doc = [
            norm(raw_tool(dc=10, number=9), "d0", first_use=2),        # loaded as T2
            norm(raw_tool(dc=5, number=1), "d1", first_use=0),         # new -> first free = 3
            norm(raw_tool(dc=7, number=2), "d2", first_use=1),         # new -> next free = 5
            norm(raw_tool(dc=6, number=1), "d3", first_use=3),         # loaded as T1, unchanged
        ]
        ch = {c["key"]: c for c in numbering.plan_renumber(doc, self.loaded)}
        self.assertEqual(ch["d0"]["new"]["number"], 2)
        self.assertEqual(ch["d1"]["new"]["number"], 3)
        self.assertEqual(ch["d2"]["new"]["number"], 5)
        self.assertNotIn("d3", ch)
        self.assertEqual(ch["d1"]["new"]["length_offset"], 3)

    def test_offsets_can_stay(self):
        doc = [norm(raw_tool(dc=10, number=9), "d0", first_use=0)]
        c = numbering.plan_renumber(doc, self.loaded, offsets_rule=False)[0]
        self.assertEqual(c["new"], {"number": 2, "length_offset": 9, "diameter_offset": 9})

    def test_same_assembly_shares_number(self):
        doc = [norm(raw_tool(dc=5, number=7), "d0", first_use=0),
               norm(raw_tool(dc=5, number=8), "d1", first_use=1)]
        ch = numbering.plan_renumber(doc, self.loaded)
        self.assertEqual({c["new"]["number"] for c in ch}, {3})

    def test_different_holder_is_not_loaded(self):
        doc = [norm(raw_tool(dc=6, number=1, holder=HOLDER_B), "d0", first_use=0)]
        c = numbering.plan_renumber(doc, self.loaded)[0]
        self.assertEqual(c["reason"], "new")
        self.assertEqual(c["new"]["number"], 3)
        kinds = {x["kind"] for x in numbering.find_conflicts(doc, self.loaded)}
        self.assertIn("collides_with_loaded", kinds)

    def test_collision_wording_for_unnamed_tools(self):
        doc = [norm(raw_tool(dc=6, number=1, holder=HOLDER_B), "d0", first_use=0)]
        loaded = [dict(t) for t in self.loaded]
        for t in doc + loaded:
            t["description"] = ""
            t["type"] = ""
        msg = [x["message"] for x in numbering.find_conflicts(doc, loaded) if x["kind"] == "collides_with_loaded"][0]
        self.assertEqual(msg, "T1 here is a tool, but the machine has a different tool in T1")

    def test_pocket_warning(self):
        doc = [norm(raw_tool(dc=5), "d0", first_use=0)]
        c = numbering.plan_renumber(doc, self.loaded, pocket_count=2)[0]
        self.assertIsNotNone(c["warning"])

    def test_conflicts(self):
        doc = [norm(raw_tool(dc=5, number=1), "d0"), norm(raw_tool(dc=8, number=1), "d1"),
               norm(raw_tool(dc=9, number=3), "d2"), norm(raw_tool(dc=9, number=6), "d3"),
               norm(raw_tool(dc=10, number=30), "d4")]
        kinds = [c["kind"] for c in numbering.find_conflicts(doc, self.loaded, pocket_count=24)]
        for k in ("number_shared", "multiple_numbers", "disagrees_with_machine", "over_capacity"):
            self.assertIn(k, kinds)

    def test_compact(self):
        lib = [norm(raw_tool(dc=6, number=3), "a"), norm(raw_tool(dc=8, number=10), "b")]
        ch = numbering.compact_library(lib)
        self.assertEqual([c["new"]["number"] for c in ch], [1, 2])


class LoadPlanTests(unittest.TestCase):
    def test_plan(self):
        loaded = [norm(raw_tool(dc=6, number=1), "L1"), norm(raw_tool(dc=10, number=2), "L2"),
                  norm(raw_tool(dc=3, number=3), "L3")]
        job = [norm(raw_tool(dc=6, number=1), "j0", first_use=0),
               norm(raw_tool(dc=5, number=5), "j1", first_use=1),
               norm(raw_tool(dc=6, number=1, holder=HOLDER_B), "j2", first_use=2)]
        r = loadplan.reconcile(job, loaded, pocket_count=4, status_by_number={"2": "permanent"})
        self.assertEqual(r["counts"], {"loaded": 1, "missing": 1, "near": 1})
        p = r["plan"]
        self.assertEqual((p["free"], p["needed"]), (1, 2))
        self.assertEqual([t["key"] for t in p["unload"]], ["L3"])      # T2 is permanent
        self.assertEqual([x["pocket"] for x in p["load"]], [3, 4])
        self.assertEqual(p["shortfall"], 0)


class DuplicateTests(unittest.TestCase):
    def test_groups_and_survivor(self):
        tools = [norm(raw_tool(dc=6, number=4), "a", ops=1), norm(raw_tool(dc=6, number=2), "b", ops=5),
                 norm(raw_tool(dc=6, number=9, holder=HOLDER_B), "c", ops=0),
                 norm(raw_tool(dc=8), "d")]
        g = duplicates.find_duplicates(tools)
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["survivor"], "b")
        g = duplicates.find_duplicates(tools, {"match_assembly": False})
        self.assertEqual(len(g[0]["tools"]), 3)


class IndexTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            db = IndexDB(os.path.join(d, "i.sqlite"))
            t = norm(raw_tool(), "x")
            row = {"setup": "S1", "operation": "Adaptive", "number": 1, "description": "6mm",
                   "cutter_key": identity.cutter_key(t), "assembly_key": identity.assembly_key(t)}
            db.upsert_file("f1", "Part", "/Proj/Part", "Proj", 3, [row, dict(row, operation="Contour")])
            self.assertEqual(db.file_version("f1"), 3)
            hits = db.where_used(assembly_key=identity.assembly_key(t))
            self.assertEqual((len(hits), hits[0]["ops"]), (1, 2))
            self.assertEqual(db.usage_counts()[identity.assembly_key(t)], 1)
            db.upsert_file("f1", "Part", "/Proj/Part", "Proj", 4,
                           [row, dict(row, setup="S2", number=7), dict(row, setup="S2", operation="Drill")])
            hit = db.where_used(assembly_key=identity.assembly_key(t))[0]
            self.assertEqual((hit["setups"], hit["numbers"], hit["ops"]), ("S1, S2", "1, 7", 3))
            self.assertEqual(db.usage_counts("cutter_key")[identity.cutter_key(t)], 1)
            db.upsert_file("f1", "Part", "/Proj/Part", "Proj", 5, [])
            self.assertEqual(db.where_used(assembly_key=identity.assembly_key(t)), [])
            db.close()


class SettingsTests(unittest.TestCase):
    def test_machines(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(d)
            m = s.upsert_machine({"name": "VF2", "library_url": "x", "pockets": 20})
            s2 = Settings(d)
            self.assertEqual(s2.machine()["name"], "VF2")
            s2.delete_machine(m["id"])
            self.assertIsNone(Settings(d).machine())


if __name__ == "__main__":
    unittest.main()


def with_offsets(raw, h, d):
    raw["post-process"]["length-offset"] = h
    raw["post-process"]["diameter-offset"] = d
    return raw


class OffsetRuleTests(unittest.TestCase):
    def setUp(self):
        # loaded library: 6 mm is T1 with H21/D41 (hand-assigned offsets)
        self.loaded = [norm(with_offsets(raw_tool(dc=6, number=1), 21, 41), "L1"),
                       norm(raw_tool(dc=10, number=2), "L2")]

    def plan(self, rule, doc):
        return {c["key"]: c for c in numbering.plan_renumber(doc, self.loaded, offsets_rule=rule)}

    def test_normalize_and_legacy_bool(self):
        self.assertEqual(offsets.normalize(True)["mode"], "match")
        self.assertEqual(offsets.normalize(False)["mode"], "independent")
        self.assertEqual(offsets.normalize({"mode": "bogus"})["mode"], "match")
        self.assertEqual(offsets.normalize({"mode": "fixed", "d_add": "50"})["d_add"], 50)
        self.assertEqual(offsets.rule_for_machine({"name": "old"}, legacy_follow=False)["mode"], "independent")
        self.assertEqual(offsets.describe({"mode": "fixed", "h_add": 0, "d_add": 50}), "H = T, D = T+50")

    def test_match(self):
        doc = [norm(with_offsets(raw_tool(dc=5, number=3), 7, 8), "d0", first_use=0)]
        c = self.plan({"mode": "match"}, doc)["d0"]
        self.assertEqual(c["new"], {"number": 3, "length_offset": 3, "diameter_offset": 3})
        self.assertEqual(c["reason"], "offsets")     # number already right, only H/D change

    def test_fixed(self):
        doc = [norm(raw_tool(dc=5, number=9), "d0", first_use=0)]
        c = self.plan({"mode": "fixed", "h_add": 0, "d_add": 50}, doc)["d0"]
        self.assertEqual(c["new"], {"number": 3, "length_offset": 3, "diameter_offset": 53})

    def test_independent_keeps_offsets(self):
        doc = [norm(with_offsets(raw_tool(dc=5, number=9), 12, 13), "d0", first_use=0)]
        c = self.plan({"mode": "independent"}, doc)["d0"]
        self.assertEqual(c["new"], {"number": 3, "length_offset": 12, "diameter_offset": 13})
        # and an H/D-only difference produces no change at all
        doc = [norm(with_offsets(raw_tool(dc=5, number=3), 12, 13), "d0", first_use=0)]
        self.assertEqual(self.plan({"mode": "independent"}, doc), {})

    def test_library_copies_from_loaded_and_falls_back(self):
        doc = [norm(raw_tool(dc=6, number=7), "d0", first_use=0),        # loaded as T1 H21/D41
               norm(raw_tool(dc=5, number=9), "d1", first_use=1)]        # not loaded -> next free, H=D=T
        ch = self.plan({"mode": "library"}, doc)
        self.assertEqual(ch["d0"]["new"], {"number": 1, "length_offset": 21, "diameter_offset": 41})
        self.assertEqual(ch["d1"]["new"], {"number": 3, "length_offset": 3, "diameter_offset": 3})

    def test_conflicts_flag_broken_rule(self):
        doc = [norm(with_offsets(raw_tool(dc=5, number=3), 7, 3), "d0")]
        kinds = lambda rule: [c["kind"] for c in numbering.find_conflicts(doc, self.loaded, offsets_rule=rule)]
        self.assertIn("offsets", kinds({"mode": "match"}))
        self.assertNotIn("offsets", kinds({"mode": "independent"}))
        msg = [c["message"] for c in numbering.find_conflicts(doc, None, offsets_rule={"mode": "match"})
               if c["kind"] == "offsets"][0]
        self.assertIn("H7/D3", msg)
        self.assertIn("H3/D3", msg)
        # library mode compares with the loaded copy's hand-assigned offsets
        doc = [norm(raw_tool(dc=6, number=1), "d1")]                       # H1/D1, loaded has H21/D41
        lib_msgs = [c["message"] for c in numbering.find_conflicts(doc, self.loaded, offsets_rule={"mode": "library"})
                    if c["kind"] == "offsets"]
        self.assertTrue(lib_msgs and "loaded library has H21/D41" in lib_msgs[0])

    def test_compact_library_by_rule(self):
        lib = [norm(with_offsets(raw_tool(dc=6, number=4), 4, 9), "l0")]
        self.assertEqual(numbering.compact_library(lib, {"mode": "match"})[0]["new"],
                         {"number": 1, "length_offset": 1, "diameter_offset": 1})
        self.assertEqual(numbering.compact_library(lib, {"mode": "library"})[0]["new"],
                         {"number": 1, "length_offset": 4, "diameter_offset": 9})
        self.assertEqual(len(numbering.library_offset_conflicts(lib, {"mode": "match"})), 1)
        self.assertEqual(numbering.library_offset_conflicts(lib, {"mode": "library"}), [])

    def test_diff_ignores_offsets_when_independent(self):
        a = norm(with_offsets(raw_tool(dc=6, number=1), 1, 1), "a")
        b = norm(with_offsets(raw_tool(dc=6, number=1), 5, 6), "b")
        fields = lambda o: [d["field"] for d in diff.field_diff(a, b, o)]
        self.assertIn("length_offset", fields({}))
        self.assertEqual(fields({"compare_offsets": False}), [])
