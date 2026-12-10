import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from planting_batch import check_saved, check_write
from preflight_tree_groups import validate_writer_job


class ProductionChecks(unittest.TestCase):
    def setUp(self):
        self.job = json.loads((Path(__file__).resolve().parents[1] / "examples/planting-batch.json").read_bytes())
        self.g = self.job["guard_input"]
        self.view = self.g["planting_views"][0]
        self.region = self.g["groundcover_scope"]["regions"][0]
        self.label = self.view["labels"][0]

    def issues(self):
        return {v["kind"] for v in check_write(self.job)["groundcover_semantics"]["issues"]}

    def saved(self, temp):
        dwg = Path(temp) / "fixture.dwg"
        dwg.write_bytes(b"isolated geometry fixture")
        obs = copy.deepcopy(self.g)
        obs["basis"] = "saved_native_export"
        obs["drawing_sha256"] = obs["groundcover_scope"]["drawing_sha256"] = hashlib.sha256(dwg.read_bytes()).hexdigest()
        return dwg, obs

    def test_accept_write_and_saved(self):
        self.assertEqual(validate_writer_job(self.job)["status"], "READY")
        with tempfile.TemporaryDirectory() as temp:
            dwg, obs = self.saved(temp)
            self.assertEqual(check_saved(self.job,obs,dwg)["status"], "READY")
            dwg.write_bytes(b"different version")
            with self.assertRaises(ValueError):
                check_saved(self.job,obs,dwg)

    def test_anchor_on_boundary_or_in_island_fails(self):
        self.region["anchor_boundary"]["rings"].append([[3,1],[5,1],[5,3],[3,3]])
        self.assertIn("PA_ANCHOR_OUTSIDE_OR_ON_EDGE", self.issues())
        self.label["world_anchor"] = [5,2]
        self.assertIn("PA_ANCHOR_OUTSIDE_OR_ON_EDGE", self.issues())

    def test_saved_boundary_scope_and_pa_bearing(self):
        self.view["fixed_annotation_parts"]=[dict(id="edge",kind="stroke",role="design_limit",points=[[2,5],[7,5]])]
        lead=self.label["parts"][0]
        lead["points"]=[[4,2],[4,5]]
        self.label["parts"].append(dict(kind="leader",line_role="bearing",points=[[4,5],[7,5]]))
        self.assertEqual(check_write(self.job)["view_report"]["fixed_annotation_hits"][0]["part"],"bearing")
        self.view["fixed_annotation_parts"][0]["points"]=[[1,3],[6,3]]
        self.assertEqual(check_write(self.job)["status"],"READY")
        with tempfile.TemporaryDirectory() as temp:
            dwg,obs=self.saved(temp)
            obs["planting_views"][0]["fixed_annotation_parts"]=[]
            self.assertNotEqual(check_saved(self.job,obs,dwg)["status"],"READY")

    def test_free_leader_through_own_letters_is_rejected_before_write_and_after_save(self):
        self.label["parts"][1]["points"]=[[3.5,3],[4.5,3],[4.5,4],[3.5,4]]
        report=check_write(self.job)["view_report"]
        self.assertIn(["P-01","A1","OWN_FREE_LEADER_OR_CHAIN_HITS_TEXT"],report["missing"])
        with tempfile.TemporaryDirectory() as temp:
            dwg,obs=self.saved(temp)
            self.assertNotEqual(check_saved(self.job,obs,dwg)["status"],"READY")

    def test_tree_endpoint_is_allowed_but_crossing_back_into_own_chain_is_not(self):
        from preflight_tree_groups import own_leader_findings
        label={"family":"tree","parts":[dict(kind="chain",points=[[0,0],[0,4],[5,4]]),
                                       dict(kind="leader",points=[[0,0],[3,2],[6,2]])]}
        self.assertEqual(own_leader_findings(label),[])
        label["parts"][1]["points"]=[[0,0],[3,5],[6,5]]
        self.assertIn("OWN_LEADER_RECROSSES_TREE_CHAIN",own_leader_findings(label))

    def test_counts_do_not_replace_job(self):
        with self.assertRaises((ValueError, KeyError)):
            check_write({"counts":{"tree":16,"pa":6}})
        with self.assertRaises((ValueError, KeyError)):
            check_write({"planting_scope":"planting_batch"})

    def test_rotation_and_candidate_mismatch(self):
        self.label["parts"][1]["paper_baseline"].reverse()
        self.assertIn("PA_PAPER_DIRECTION_MISMATCH", self.issues())
        self.label["parts"][1]["paper_baseline"].reverse()
        self.job["native_pa"]["params"]["items"][0]["grips"][1][0] += 1
        with self.assertRaises(ValueError):
            validate_writer_job(self.job)

    def test_saved_cannot_drop_or_redefine_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            dwg,obs = self.saved(temp)
            scope = obs["groundcover_scope"]
            scope["regions"][0]["net_m2"] = 91.1
            scope["area_partitions"][0]["area_m2"] = 91.1
            scope["regions"][0]["sample_hatch"]["fields"]["pattern"] = "OTHER"
            scope["regions"][0]["actual_hatch"]["pattern"] = "OTHER"
            scope.pop("native_pa",None)
            view=obs["planting_views"][0]
            view["labels"][0]["world_leader"][2][0] += 1
            view["labels"][0]["parts"][1]["paper_baseline"].reverse()
            view["pa_direction"]["degrees"] = 180
            view["visible_hatch_ids"] = []
            result=check_saved(self.job,obs,dwg)
            issues={v["kind"] for v in result["groundcover_semantics"]["issues"]}
            self.assertTrue({"AREA_PARTITION_MISMATCH","HATCH_DIFFERS_FROM_SAMPLE",
                             "HATCH_NOT_VISIBLE_IN_ASSIGNED_VIEW","PA_PAPER_DIRECTION_MISMATCH"} <= issues)
            self.assertIn("PA_SAVED_GRIPS_DIFFER", {v["kind"] for v in result["saved_issues"]})
            self.assertNotEqual(result["status"],"READY")
