import json
from pathlib import Path
import tempfile
import unittest
import hashlib
from cad_sheet_template import text_policy,check_text_items,saved_text_result,visibility_role_result
from cad_sheet_review import review_result

class SheetTextScope(unittest.TestCase):
    def test_closed_scope_and_style(self):
        slot={"text":"01-02","native_type":"TDbSymbIndexPointer","basis":"同图种已确认母样及实际目标01-02",
              "method":"跟随索引母样","presentation":{"alignment":"end"}}
        sample=tempfile.TemporaryDirectory();self.addCleanup(sample.cleanup)
        source=Path(sample.name)/"sample.json";source.write_text(json.dumps(slot))
        slot["basis_ref"]={"kind":"approved_sample","path":str(source),"sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"location":"detail"}
        policy=text_policy({"code":"A","approved_text_slots":{"detail":slot}})
        obj={"id":"1","slot":"detail","text":"01-02","native_type":"TDbSymbIndexPointer","presentation":{"alignment":"end"}}
        self.assertEqual(check_text_items(policy,[obj])["status"],"MATCH")
        for rows in ([obj,{**obj,"id":"2"}],[{**obj,"native_type":"AcDbText"}],[{**obj,"text":"查阅上方图号"}],
                     [{**obj,"presentation":{"alignment":"middle"}}]):
            self.assertEqual(check_text_items(policy,rows)["status"],"UNLISTED_TEXT")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"text.json";version="a"*64
            def proof(items):
                p.write_text(json.dumps({"code":"A","drawing_sha256":version,"complete":True,"objects":items}))
                return {"path":str(p),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
            step={"review_stage":"final_model","sheets":["A"],"text_policy_by_page":{"A":policy}}
            data={"open_in_scope":[],"verdict":"pass","status":"PASS","pages":[{"code":"A"}]}
            self.assertFalse(review_result(step,data,"sig",version))
            data["text_inventory_by_page"]={"A":proof([obj])}
            self.assertTrue(review_result(step,data,"sig",version))
            self.assertFalse(review_result(step,data,"sig","b"*64))
            data["text_inventory_by_page"]={"A":proof([{**obj,"text":"过程说明"}])}
            self.assertFalse(review_result(step,data,"sig",version))

    def test_visibility_of_paper_and_model_annotations(self):
        version = "a" * 64
        view = {"viewport":"DFF80", "layout":"样例布局", "named_view":"EXAMPLE-C851-02-202"}
        policy = text_policy({"code":"02-202", "visibility_check":{
            **view, "excluded":["coordinate", "radius"], "preserve":["detail_index"]}})
        index = {"id":"F023E", "role":"detail_index"}
        with tempfile.TemporaryDirectory() as temp:
            def put(name, data):
                path = Path(temp) / name
                path.write_bytes(data)
                return {"path":str(path), "sha256":hashlib.sha256(data).hexdigest()}

            def png(blank=False):
                import struct,zlib
                def chunk(k,data):
                    return struct.pack(">I",len(data))+k+data+struct.pack(">I",zlib.crc32(k+data))
                return (bytes.fromhex("89504e470d0a1a0a")+chunk(b"IHDR",struct.pack(">IIBBBBB",2,1,8,2,0,0,0))
                        +chunk(b"IDAT",zlib.compress(bytes([0,0,0,0,0 if blank else 255,0,0])))+chunk(b"IEND",b""))
            def channel(name, rows, blank=False):
                record = {**view, "channel":name, "code":"02-202", "drawing_sha256":version,
                    "complete":True, "required_visible":{"detail_index":["F023E"]},
                    "visible_marks":rows, "capture_kind":"canvas","artifact":put(name,png(blank) if name=="screen" else name.encode())}
                return put(name + ".json", json.dumps(record).encode())

            def result(views):
                return visibility_role_result(policy, {"visibility_observations":views}, version)

            views = {name:channel(name, [index]) for name in ("screen", "plot")}
            self.assertEqual(result(views)["status"], "MATCH")
            blank=channel("screen",[index],blank=True)
            self.assertIn(["screen","blank_canvas"],result({**views,"screen":blank})["issues"])
            views["screen"]=channel("screen",[index])
            self.assertIn(["screen","missing_view"], result({"plot":views["plot"]})["issues"])
            for name, root, kind, role in [
                    ("plot","F023D","TDbSymbCoord","coordinate"),
                    ("screen","R1","AcDbRadialDimension","radius")]:
                ref = channel(name, [index, {"id":root,"native_type":kind,"role":"baseline"}])
                self.assertIn([name,"forbidden_mark",role,root], result({**views,name:ref})["issues"])
                views[name] = channel(name, [index])
            views["screen"] = channel("screen", [])
            self.assertIn(["screen","retained_mark_missing","detail_index","F023E"],result(views)["issues"])

    def test_native_north_root_and_scattered_geometry(self):
        from cad_sheet_template import check_symbols
        p={"symbol_slots":{"north":{"role":"north","native_type":"TDbSymbNorthThumb","layer":"DIM_SYMB","required":True}}}
        row=dict(id="AA",slot="north",role="north",native_type="TDbSymbNorthThumb",layer="DIM_SYMB")
        roots=[dict(h="AA",rx="TDbSymbNorthThumb",layer="DIM_SYMB")]
        self.assertEqual(check_symbols(p,[dict(row,north_elements=roots)],saved=True)["status"],"MATCH")
        self.assertNotEqual(check_symbols(p,[dict(row,north_elements=roots+[dict(h="BB",rx="AcDbText",layer="DIM_SYMB")])],
                                         saved=True)["status"],"MATCH")
        self.assertNotEqual(check_symbols(p,[row],saved=True)["status"],"MATCH")
