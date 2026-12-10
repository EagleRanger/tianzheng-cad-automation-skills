"""Exercise the 2018 receiver's exact fields through the packaged CLI, without an active CAD."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
from cad_runtime.migration import plan
from cad_runtime.protocol import KINDS, parameter_contract, validate
from cad_runtime.workflow import describe
ROOT=Path(__file__).resolve().parent

def invoke(entry,args):
    job=subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/entry),*map(str,args)],capture_output=True,encoding="utf8")
    return job.returncode,json.loads(job.stdout)

def run():
    from cad_runtime.common import ClientError
    clean={"axis_order":"YX","items":[{"template_handle":"24AC0","expected_template_rotation":0,
           "grips":[[0,0,0],[0,5,0],[7,5,0]],"layer":"test"}]}
    bad={"axis_order":"YX","items":[clean["items"][0],dict(clean["items"][0],layout="Model",world_xy=[0,0])]}
    result=plan()
    shown={k:row["parameters"] for route in result["routes"] for k,row in route["kinds"].items()}
    shown.update(result["session_parameters"])
    assert set(shown)==set(KINDS)
    for k,(need,opt) in KINDS.items():
        assert shown[k]["required"]==sorted(need) and shown[k]["optional"]==sorted(opt)
    assert describe("coord_create")["input_contract"]==shown["coord_create"]
    assert set(shown["coord_create"]["item_fields"]["items[]"]["required"])==set(clean["items"][0])
    with tempfile.TemporaryDirectory() as temp:
        tmp=Path(temp);params=tmp/"params.json"
        params.write_text(json.dumps(bad))
        methods=[("cad_components.py",["check-params","--kind","coord_create","--params",params])]
        for op in ("prepare","trial","submit"):
            methods.append(("cad_session_client.py",["--state",tmp/"absent.json",op,"coord_create","--params",params,
                           "--id","one"]+(["--build",tmp/"absent.build.json"] if op=="trial" else [])))
        for entry,args in methods:
            code,res=invoke(entry,args)
            assert code==2 and all(word in res["error"] for word in ("COORD_ITEM_FIELDS","items[1]","unexpected","layout","world_xy")),res
        params.write_text(json.dumps(clean))
        code,res=invoke("cad_components.py",methods[0][1]);assert code==0 and not res["submitted"] and not res["cad_started"]
        assert list(tmp.iterdir())==[params]
    grips=clean["items"][0]["grips"]
    row={"template_handle":"24AC0","layout":"Model","layer":"test","grips":grips,
         "expected":{"rotation":0,"x_value":0,"y_value":0,"grips":grips}}
    validate("coord_update",{"axis_order":"YX","display_only":True,"items":[row]})
    validate("coord_update",{"axis_order":"YX","items":[dict(row,layout="Layout1",world_xy=[1,2])]})
    try:validate("coord_update",{"axis_order":"YX","items":[row]})
    except ClientError as exc:assert "MODEL_UPDATE_DISPLAY_ONLY at items[0].layout" in str(exc)
    else:raise AssertionError("Model value update incorrectly accepted")
    return {"status":"passed","operation_contracts":len(shown),"invalid_input_before_session":True,
            "model_and_paper_modes_checked":True,"cad_started":False}

if __name__=="__main__":
    print(json.dumps(run()))
