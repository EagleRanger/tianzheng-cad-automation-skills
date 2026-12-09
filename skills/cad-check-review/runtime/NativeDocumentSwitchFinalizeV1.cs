// Complete only the metadata of an already-open native switch after a bad layer assertion.
using System;using System.IO;using System.Linq;using System.Collections.Generic;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public partial class NativeReferenceReadV1 {
 public class SwitchFinishManifest:Manifest {public string failure_sha256,protection_sha256,native_receipt;public string[] absent_layer_assertions;}
 public class SwitchFinishJob {public string input,input_sha256,save_path,next_path,next_sha256,receipt;public string[] required_layers;}
 static string SwitchRootInventory(Database db){using(var t=db.TransactionManager.StartTransaction()){
  var rows=new List<string>();foreach(DBDictionaryEntry x in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
   var l=(Layout)t.GetObject(x.Value,OpenMode.ForRead);foreach(ObjectId id in (BlockTableRecord)t.GetObject(l.BlockTableRecordId,OpenMode.ForRead)){
    var e=t.GetObject(id,OpenMode.ForRead) as Entity;if(e!=null)rows.Add(l.LayoutName+"|"+H(id)+"|"+e.GetRXClass().Name+"|"+e.Layer);
   }
  }rows.Sort(StringComparer.Ordinal);return J.Serialize(rows);
 }}
 static string[] SwitchLayerNames(Database db){using(var t=db.TransactionManager.StartTransaction())return ((LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead)).Cast<ObjectId>().Select(id=>((LayerTableRecord)t.GetObject(id,OpenMode.ForRead)).Name).OrderBy(x=>x,StringComparer.Ordinal).ToArray();}
 static string SwitchReferences(Database db){using(var t=db.TransactionManager.StartTransaction()){
  var rows=new List<string>();foreach(ObjectId id in (BlockTable)t.GetObject(db.BlockTableId,OpenMode.ForRead)){
   var b=(BlockTableRecord)t.GetObject(id,OpenMode.ForRead);if(b.IsFromExternalReference)rows.Add(H(id)+"|"+b.Name+"|"+b.PathName+"|"+b.XrefStatus);
  }rows.Sort(StringComparer.Ordinal);return J.Serialize(rows);
 }}
 [CommandMethod("HLCADDOCUMENTSWITCHFINALIZEV1",CommandFlags.Session)]public void FinishOpenedSwitch(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("Finalize already opened switch:"){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  SwitchFinishManifest m=null;Type adapter=null;bool owned=false,released=false;var prior=HostApplicationServices.WorkingDatabase;
  try{
   m=J.Deserialize<SwitchFinishManifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(adapter);
   Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need((bool)Get(adapter,"blocked")&&!(bool)Get(adapter,"busy")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"EXACT_IDLE_HOLD_REQUIRED");
   Need(Hash(m.request)==m.request_sha256,"REQUEST_CHANGED");var req=J.Deserialize<Request>(File.ReadAllText(m.request));Need(req.kind=="switch"&&Hash(req.job_path)==req.job_sha256,"SWITCH_JOB_CHANGED");
   var job=J.Deserialize<SwitchFinishJob>(File.ReadAllText(req.job_path));Call(adapter,"CheckPath",m.native_receipt);Need(!File.Exists(m.native_receipt),"RECOVERY_RECEIPT_EXISTS");
   var failurePath=job.receipt+".open-failure.json";Need(Hash(failurePath)==m.failure_sha256&&Hash(job.save_path)==m.protection_sha256,"FAILURE_OR_PROTECTION_CHANGED");
   var failed=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(failurePath));Need((string)failed["status"]=="NATIVE_SWITCH_FAILED"&&(bool)failed["started"]&&((string)failed["error"]).Contains("EXPECTED_LAYER_MISSING:")&&!(bool)failed["replayed"],"EXACT_POST_OPEN_LAYER_FAILURE_REQUIRED");
   var saved=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(job.receipt));Need((string)saved["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Eq((string)saved["saved"],job.save_path)&&(string)saved["sha256"]==m.protection_sha256&&Eq((string)saved["next"],job.next_path)&&Convert.ToInt32(saved["pid"])==p.Id,"PROTECTED_SWITCH_RECEIPT_IDENTITY");
   Call(adapter,"CheckLive",job.next_path,job.next_sha256);Need(Hash(job.input)==job.input_sha256&&Hash(job.next_path)==job.next_sha256,"SWITCH_FILES_CHANGED");
   var doc=(Document)Get(adapter,"doc");Need(doc==App.DocumentManager.MdiActiveDocument&&Eq(doc.Name,job.next_path),"ACTUAL_TARGET_NOT_OPEN");
   Need(m.absent_layer_assertions!=null&&m.absent_layer_assertions.Length==1&&job.required_layers.Contains(m.absent_layer_assertions[0])&&((string)failed["error"]).Contains("EXPECTED_LAYER_MISSING:"+m.absent_layer_assertions[0]),"EXACT_CALLER_ASSERTION_REQUIRED");
   adapter.GetField("busy",F).SetValue(null,true);owned=true;object dbmod=App.GetSystemVariable("DBMOD");string[] liveNames;string liveRoots,liveRefs;
   using(doc.LockDocument()){
    HostApplicationServices.WorkingDatabase=doc.Database;liveNames=SwitchLayerNames(doc.Database);liveRoots=SwitchRootInventory(doc.Database);liveRefs=SwitchReferences(doc.Database);
    using(var disk=new Database(false,true)){try{
     HostApplicationServices.WorkingDatabase=disk;disk.ReadDwgFile(job.next_path,FileOpenMode.OpenForReadAndAllShare,true,"");disk.CloseInput(true);disk.ResolveXrefs(false,false);
     var diskNames=SwitchLayerNames(disk);Need(J.Serialize(liveNames)==J.Serialize(diskNames),"LIVE_SAVED_LAYER_INVENTORY_DIFFERS");
     Need(liveRoots==SwitchRootInventory(disk)&&liveRefs==SwitchReferences(disk),"LIVE_SAVED_ROOT_OR_REFERENCE_INVENTORY_DIFFERS");
     Need(m.absent_layer_assertions.All(n=>!liveNames.Contains(n)&&!diskNames.Contains(n)),"ASSERTION_PRESENT_IN_SAVED_OR_LIVE");
    }finally{HostApplicationServices.WorkingDatabase=doc.Database;}}
   }
   var required=job.required_layers.Except(m.absent_layer_assertions).ToArray();Need(required.Length>0&&required.All(n=>liveNames.Contains(n)),"OTHER_REQUIRED_LAYER_MISSING");
   Need(doc==App.DocumentManager.MdiActiveDocument&&Equals(dbmod,App.GetSystemVariable("DBMOD"))&&Hash(job.next_path)==job.next_sha256&&Hash(job.save_path)==m.protection_sha256,"STATE_CHANGED_DURING_READ");
   adapter.GetField("blocked",F).SetValue(null,false);released=true;Call(adapter,"State");
   Write(m.native_receipt,new{status="OPENED_NATIVE_WITH_INVALID_LAYER_ASSERTION_RECOVERED",target=doc.Name,sha256=job.next_sha256,pid=p.Id,source_protected=job.save_path,source_protected_sha256=m.protection_sha256,verified_required_layers=required,absent_layer_assertions=m.absent_layer_assertions,layer_count=liveNames.Length,root_inventory_equal=true,layer_inventory_equal=true,reference_inventory_equal=true,dbmod_unchanged=true,dwg_target_written=false,replayed=false,switched_again=false,metadata_only=true,original_failure_preserved=true});
  }catch(System.Exception e){if(e is System.Reflection.TargetInvocationException&&e.InnerException!=null)e=e.InnerException;if(released&&adapter!=null)adapter.GetField("blocked",F).SetValue(null,true);if(m!=null&&!File.Exists(m.native_receipt+".error.json"))Write(m.native_receipt+".error.json",new{status="SWITCH_FINALIZE_FAILED",error=e.ToString(),replayed=false,dwg_written=false});}
  finally{if(owned)adapter.GetField("busy",F).SetValue(null,false);var active=App.DocumentManager.MdiActiveDocument;HostApplicationServices.WorkingDatabase=active==null?prior:active.Database;}
 }
}
