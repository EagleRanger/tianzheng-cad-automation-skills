"""Exercise the installed task reader with ordinary instructions, not project-specific handles."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).with_name("cad.py")


def invoke(*args, success=True):
    env=dict(os.environ)
    for name in ("CAD_SKILLS_ROOT","CAD_AUTOMATION_ROOT","PYTHONPATH"):
        env.pop(name, None)
    r=subprocess.run([sys.executable,"-B","-X","utf8",str(ENTRY),*map(str,args)],
                     env=env,capture_output=True,encoding="utf8",timeout=25)
    if (r.returncode==0)!=success:
        raise AssertionError((args,r.returncode,r.stderr[-350:],r.stdout[:220]))
    return json.loads(r.stdout)


class ReceiverTests(unittest.TestCase):
    def test_river_sheet_entry(self):
        key="layout/river_after_tiling"
        self.assertIn(key,invoke("--query","河道标注","--compact")["methods"])
        method=invoke("--method-id",key)
        self.assertEqual(method["status"],"METHOD_READY")
        for name,cmd in [("河道标注","river-labels --job"),("河道名称标注换窗重投","--refresh"),
                         ("河名和流向校审","--audit"),("只查河道标注规范","--method-id "+key)]:
            with self.subTest(name=name):
                row=invoke("task",name)
                self.assertEqual(row["key"],key)
                self.assertIn(cmd,row["next"])
                self.assertIn("_TCH_DIM",row["check"])
                self.assertFalse(row["executed"] or row["grants_runtime_authority"])
        for other in ("复核河道岸线标注","断面图水位标注","坡向箭头标注"):
            self.assertNotIn(key,invoke("task",other).get("methods",[]))


    def test_standard_project_attachments_share_one_catalogue(self):
        with tempfile.TemporaryDirectory() as temp:
            entries=[]
            for name in ("园建 甲","种植乙"):
                f=Path(temp)/name/"原清单.md"
                setup=invoke("start-project","--record",f)
                self.assertTrue(setup["created"])
                status=invoke("project-check","--record",f)
                self.assertTrue(status["guide_current"])
                entries.append(status["catalogue"])
                self.assertFalse(list(f.parent.rglob("*.py")))
                self.assertEqual(invoke("start-project","--record",f)["project_guide"]["status"],"current")
            self.assertEqual(entries[0],entries[1])
            agents=f.parent/"AGENTS.md"
            agents.write_bytes(agents.read_bytes().replace(b"--compact", b"--compact modified",1))
            self.assertFalse(invoke("project-check","--record",f)["guide_current"])
            self.assertEqual(invoke("start-project","--record",f,"--sync-guide")["project_guide"]["status"],
                             "edited_block_preserved")

    def test_real_shared_entry_and_registered_kernel_match(self):
        shared=invoke("session","capabilities")
        self.assertEqual(shared["kernel"],"cad-execution/1")
        self.assertEqual(shared["sha256"],invoke("project-check")["catalogue"]["kernel_sha256"])
        self.assertEqual(shared["sha256"],invoke("doctor")["kernel_sha256"])

    def test_range_read_and_mixed_planting(self):
        for query in ("列出框内图元清单","按范围取对象","在窗口内读取实体"):
            guide=invoke("task",query)
            self.assertEqual(guide["operation"],"inspect")
            self.assertFalse(guide["executed"])
        plant=invoke("task","给下个节点批量画草坪和乔木标注")
        self.assertEqual(plant["practice"],"plant")
        self.assertTrue({"tree","groundcover"}<={m.split("/")[0] for m in plant["methods"]})

    def test_natural_sheet_requests_and_ambiguous(self):
        for query,family,practice in (
                ("平面标高索引图","vertical","grade"),("种植分幅索引图","division","layout"),
                ("尺寸定位图，半径文字核查","dimensions","radius"),("园建尺寸标注图","dimensions","continuous"),
                ("坐标外引与半径杆交线","dimensions","coords"),
                ("绿化标注挪动后又撞上了其他引线","plant","plant")):
            result=invoke("task",query)
            self.assertEqual((result["family"],result["practice"]),(family,practice))
        self.assertEqual(invoke("task","分幅图、竖向索引图",success=False)["status"],"CHOOSE_SHEET_TYPE")
        self.assertEqual(invoke("task","未登记例子abcXYZ",success=False)["status"],"NO_MATCH")

    def test_short_rules_retain_instructions_and_conditions(self):
        args=["--sheet-kind","尺寸定位图","--practice","continuous"]
        full=invoke(*args); brief=invoke(*args,"--compact")
        self.assertEqual([r["key"] for r in full["methods"]],[r[0] for r in brief["rules"]])
        for fullrow,row in zip(full["methods"],brief["rules"]):
            for method in fullrow["methods"]:
                self.assertIn(method["instruction"],row)
                if method.get("condition"):self.assertIn(method["condition"],row)
        again=invoke(*args,"--compact","--if-practice-key",brief["practice_key"])
        self.assertEqual(again["status"],"PRACTICE_UNCHANGED")
        self.assertIn("rules",invoke(*args,"--compact","--if-practice-key","0"*64))

    def test_packet_shape_and_session_description(self):
        example=ENTRY.parents[2]/"cad-tree-group-annotation/examples/planting-batch.json"
        self.assertEqual(invoke("planting","write",example)["status"],"READY")
        self.assertEqual(invoke("host","check-params","--kind","groundcover_update","--params",example)["status"],
                         "PARAMETERS_VALID")
        schema=invoke("session","describe","inspect")["input_contract"]
        self.assertIn("bounds",schema["optional"])
        self.assertIn("status",invoke("session","capabilities")["commands"])

    def test_directory_uses_source_roles_and_preserves_conflicts(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"册.csv"
            f.write_text("编号,图名,文件\nA,台阶详图,标准图\nB,水面竖向索引图,主图\nC,种植平面图,标准图\nD,无从判断,主图\n", encoding="utf-8-sig")
            v=invoke("project-check","--sheets",f)["directory"]
            self.assertEqual([r["family"] for r in v["sheets"]],["standard","vertical",None,None])
            self.assertEqual(v["unresolved"],["C","D"])
            self.assertTrue(v["read_only"])
            with f.open("a",encoding="utf8") as fp:fp.write("A,铺装详图,标准图\n")
            r=subprocess.run([sys.executable,"-B","-X","utf8",str(ENTRY),"project-check","--sheets",str(f)],
                             capture_output=True,timeout=20)
            self.assertNotEqual(r.returncode,0)

    def test_legacy_receipt_path_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            f=p/"项目要求.md"
            f.write_text("任务 N04\n<!-- HISTORY_BEGIN -->\nN09",encoding="utf8")
            (p/"AGENTS.md").write_text("项目要求.md scripts/read_current.py",encoding="utf8")
            (p/"scripts").mkdir()
            reader=p/"scripts/read_current.py"
            reader.write_text("# --steps-only\nraise RuntimeError('never auto-import the project')",encoding="utf8")
            for role in ("execution","review"):
                v=invoke("next","--record",f,"--role",role,"--node","N04")
                self.assertFalse(v["grants_runtime_authority"])
                self.assertEqual(v["reader_args"][-5:],["--role",role,"--node","N04","--steps-only"])
                self.assertIsNone(v["current"])
                self.assertIn("error",invoke("next","--record",f,"--role",role,"--node","N09",success=False))
                self.assertIn("error",invoke("next","--record",f,"--role",role,"--node","N05",success=False))

    def test_native_radius_isolated_path_and_one_submission(self):
        import hashlib
        sys.path.insert(0,str(ENTRY.parents[2]/"cad-check-review/runtime"))
        try:
            from cad_runtime import execution_kernel as kernel
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            wd=root/"batch"
            wd.mkdir()
            src,mod,save,receipt=wd/"in.dwg",root/"source.dll",wd/"out.dwg",wd/"result.json"
            src.write_bytes(b"test-input-not-a-drawing")
            mod.write_bytes(b"fingerprint-only-never-executed")
            digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
            shp=digest(src)
            item=dict(source="AB",sourceLayer="axis",existing="CA",template="D9",sheet="A",layer="D",
                      viewport="E5",segment=1,leaderH=2,paperScale=.5,fraction=.44,side=1,textSide=-1,measurement=8.1)
            packet=dict(input=str(src),output=str(save),receipt=str(receipt),annotationModule="dimension",items=[item],sha256=shp)
            calls=[]
            def isolated(ticket):
                calls.append(ticket)
                self.assertEqual(json.loads(ticket.read_bytes()),packet)
                save.write_bytes(b"test-output-not-a-drawing")
                record=dict(item,h=item["existing"],type="TDbRadiusDim",radius_m=item["measurement"])
                receipt.write_text(json.dumps(dict(input=str(src),output=str(save),status="SAVED_PENDING_REOPEN_AND_PLOT",
                                                   input_sha256=shp,sha256=digest(save),unresolved=[],results=[record])))
                return dict(exit_code=0,timed_out=False,private_cad_observed_foreground=False)
            def run(job, **kw):
                return kernel.submit_private_radius(wd,"trial",job,source_sha256=shp,module=mod,
                                                    module_sha256=digest(mod),dispatch=isolated,**kw)
            for bad in (dict(packet,output=str(root/"cross.dwg")),dict(packet,output=str(src)),
                        dict(packet,sha256="0"*64),dict(packet,items=[item,item]),
                        dict(packet,items=[dict(item,fraction=1.01)])):
                with self.assertRaises(kernel.ClientError):run(bad)
            self.assertEqual(run(packet,dry_run=True)["state"],"VALIDATED_NOT_SUBMITTED")
            self.assertEqual(len(calls),0)
            self.assertEqual(run(packet)["state"],"SAVED_PENDING_REOPEN_AND_PLOT")
            self.assertEqual(run(packet)["state"],"ALREADY_SUBMITTED")
            with self.assertRaises(kernel.ClientError):run(dict(packet,items=[dict(item,fraction=.5)]))
            self.assertEqual(len(calls),1)
            self.assertEqual(digest(src),shp)
