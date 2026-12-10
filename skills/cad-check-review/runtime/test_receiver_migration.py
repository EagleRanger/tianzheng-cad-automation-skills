"""Offline migration contract replay. Native and COM successes here are fixtures."""
import subprocess
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from cad_runtime import bound_edits, migration, submission
from cad_runtime.common import ClientError
from cad_runtime.storage import digest, read
from cad_components import MODULE_SOURCES

def put(p,d):
    p.write_text(json.dumps(d),encoding="utf8")
    return p

def refuse(fn):
    try: fn()
    except (ClientError, FileNotFoundError): return
    raise AssertionError("unexpectedly passed")

def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        routes=migration.plan(root/"templates")
        assert len(routes["routes"])==53 and len(list((root/"templates").glob("*.release.json")))==53
        assert all(read(p)["status"]=="DRAFT" for p in (root/"templates").iterdir())
        assert {r["entry"] for r in migration.plan(selected_kind="viewport_layers")["routes"]}=={"HLCADVIEWPORTDOCUMENTV14","HLCADVIEWPORTALPHAV1"}
        source=root/"source";source.mkdir()
        config={"status":"READY"}
        for k in ("garden","planting","terrain"):
            path=source/(k+".dwg");path.write_bytes(("fixture-"+k).encode())
            config[k]=str(path);config[k+"_sha256"]=digest(path)
        base=put(source/"base.json",config)
        folder=root/"test";sample=migration.make_sample(base,folder)
        refuse(lambda:migration.make_sample(base,folder))
        page="page_map"
        layout=folder/"garden.dwg"
        snap={"live_document":str(layout),"last_saved":str(layout),"last_sha256":digest(layout),"pid":12}
        job={"input":str(layout),"input_sha256":digest(layout),"receipt":str(folder/"p.receipt.json")}
        host={"pid":12,"created":123,"image":"acad.exe"}
        bindings={"session_dir":str(folder),"base_job":str(folder/"base_job.json"),"base_job_sha256":sample["job_sha256"],
                  "host":host,"environment":"fixture","loaded_dll":str(folder/"session.dll"),"loaded_dll_sha256":"0"*64}
        command="HLCADPAGEMAPREADV2";dll=root/"test.dll";dll.write_bytes(b"synthetic:"+command.encode())
        record=put(root/"test.build.json",{"status":"COMPILED_NOT_LOADED","module":page,"backend":"autocad2018-tarch20v10",
                                         "dll":str(dll),"sha256":digest(dll),"sources":{n:digest(migration.ROOT/n) for n in MODULE_SOURCES[page]}})
        profile={"backend":"autocad2018-tarch20v10","acad_exe":"acad.exe","com_progid":"AutoCAD.Application.22"}
        state=put(folder/"project-state.json",{"session_client":bindings})
        params={"grid_block_name":"G","frame_block_prefix":"F","layout":"Model","title_contains":"P"}
        snapshot={"can_submit":True,"issues":[],"requests":[],"saved_checkpoint":snap}
        with patch.object(bound_edits,"RUNTIME",root/"test-runtime"),patch.object(migration,"load_profile",return_value=profile),patch.object(bound_edits,"load_profile",return_value=profile):
            with patch.object(submission,"snapshot",return_value=snapshot):
                # Valid parameters can be previewed even with no deployed release.
                before=list(folder.glob("*.job.json"))
                assert submission.submit(bindings,page,params,"preview",True)["state"]=="VALIDATED_NOT_SUBMITTED"
                assert list(folder.glob("*.job.json"))==before
                refuse(lambda:submission.submit(bindings,page,params,"regular"))
            result=migration.trial_release(bindings,page,params,job,snap,record)
            assert result["status"]=="ISOLATED_TRIAL_ONLY"
            put(folder/"session_status.json",dict(snap,status="READY_SAME_DOCUMENT"))
            bindings["base_job_sha256"]=sample["job_sha256"]
            with patch.object(submission,"snapshot",return_value=snapshot),patch.object(
                    bound_edits.subprocess,"run",return_value=subprocess.CompletedProcess([],0,b"",b"")) as transport:
                submitted=submission.submit(bindings,page,params,"through-normal-entry",trial_build=record)
                assert submitted["state"]=="SUBMITTED" and transport.call_count==1
                manifest=read(folder/"through-normal-entry.dispatch.json")
                assert manifest["entry"]==command and read(manifest["request"])["migration_trial"]["kind"]==page

            refuse(lambda:migration.trial_release(bindings,page,params,dict(job,output=str(source/"bad.dwg")),snap,record))
            refuse(lambda:migration.trial_release(dict(bindings,session_dir=str(source)),page,params,job,snap,record))
            jobp=put(folder/"p.job.json",{**job,**params})
            req=put(folder/"request_bound_test.json",{"kind":page,"client_request_id":"p","job_path":str(jobp),"job_sha256":digest(jobp),
                    "migration_trial":{"kind":page,"build_sha256":digest(record)}})
            sent=put(folder/"p.dispatch.receipt.json",{"status":"COMMAND_DISPATCHED_NOT_ACCEPTANCE","pid":12,"request":str(req)})
            put(folder/"p.dispatch.json",{"request":str(req),"request_sha256":digest(req),"host":host,"entry":command,
                "dll_sha256":digest(dll),"dispatch_receipt":str(sent),"document":str(layout),"saved_path":str(layout)})
            native=put(Path(job["receipt"]),{"status":"PAGE_MAP_READ_ONLY","source_sha256":digest(layout),"source_sha256_after":digest(layout),"frameCount":2})
            measured=put(root/"raw-independent.json",{"drawing_sha256":digest(layout),"plots":[{"frames":2}]})
            form=migration.readback_form(state,"p",measured)
            assert form["passed"] is False and form["checked_values"]==[] and form["readback"]["sha256"]==digest(measured)
            assert form["drawing_sha256"]==digest(layout) and form["native_receipt_sha256"]==digest(native)
            refuse(lambda:migration.readback_form(state,"p",native))
            refuse(lambda:migration.qualify(state,"p",record,put(root/"unfilled.json",form)))
            proof={"readback":{"path":measured.name,"sha256":digest(measured)}, "kind":page,"request_id":"p","drawing_sha256":digest(layout),"native_receipt_sha256":digest(native),"passed":True,
                   "checked_values":[{"field":"frameCount","expected":2,"pointer":"/plots/0/frames"}]}
            ck=put(root/"independent.json",{**proof,"drawing_sha256":"0"*64})
            refuse(lambda:migration.qualify(state,"p",record,ck))
            put(ck,{**proof,"checked_values":[{"field":"frameCount","pointer":"/plots/0/frames","expected":3}]})
            refuse(lambda:migration.qualify(state,"p",record,ck))
            put(ck,proof)
            good=migration.qualify(state,"p",record,ck)
            assert good["status"]=="REGISTERED" and bound_edits.verified_release(bindings,page)["entry"]==command
            assert migration.qualify(state,"p",record,ck)==good
            refuse(lambda:bound_edits.verified_release(bindings,"coord_update"))
            assert digest(Path(config["garden"]))==config["garden_sha256"]
    return {"status":"passed","routes":53,"default_bound":67,"inert_templates":53,"preview_without_release":True,
            "production_still_requires_evidence":True,"sample_trial":True,"wrong_scope_rejected":True,"trial_qualification_replayed":True,"cad_started":False}

if __name__=="__main__":
    print(json.dumps(run()))
