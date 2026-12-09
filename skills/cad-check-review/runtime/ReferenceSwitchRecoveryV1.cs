// Complete only a saved/opened reference switch rejected by the legacy terrain gate.
// No switch replay, entity mutation, source overwrite or process restart.
using System;using System.IO;using System.Linq;using System.Reflection;using System.Collections.Generic;using System.Security.Cryptography;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public class ReferenceSwitchRecoveryV1 {
 static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;
 static readonly JavaScriptSerializer J=new JavaScriptSerializer();
 public class Host{public int pid;public long created;public string image;}
 public class Proof{public string receipt,sha256;}
 public class SavedProof{public string request,request_sha256,receipt_sha256;}
 public class Manifest{public string request,request_sha256,loaded_dll,loaded_dll_sha256,session_dir,failure,failure_sha256,resolution,archive,terrain_path,terrain_sha256;public Host host;public Proof[] registrations;public SavedProof[] saved_lineage;}
 public class Request{public string kind,job_path,job_sha256;}
 public class Job{public string input,input_sha256,save_path,next_path,next_sha256,receipt,output;}
 static void Need(bool ok,string error){if(!ok)throw new InvalidOperationException(error);}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static string Hash(string p){using(var h=SHA256.Create())using(var s=File.Open(p,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}
 static object Call(Type t,string n,params object[] args){return t.GetMethod(n,F).Invoke(null,args);}
 static Dictionary<string,object> Read(string p){return J.Deserialize<Dictionary<string,object>>(File.ReadAllText(p));}
 static void Write(string p,object v){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(v));}
 [CommandMethod("HLCADREFERENCESWITCHRECOVERV3",CommandFlags.Session)] public void Run(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nRecovery manifest: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  Manifest m=null;Type a=null;string oldTerrain=null;object actualConfig=null;var added=new List<string>();HashSet<string> optional=null;
  try{
   m=J.Deserialize<Manifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   a=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(a);
   Need(Eq(a.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(a,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need((bool)Get(a,"blocked")&&!(bool)Get(a,"busy")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"IDLE_HOLD_REQUIRED");
   Call(a,"CheckPath",m.request);Need(Hash(m.request)==m.request_sha256,"REQUEST_IDENTITY");var req=J.Deserialize<Request>(File.ReadAllText(m.request));Call(a,"CheckPath",req.job_path);
   Need(req.kind=="switch"&&Hash(req.job_path)==req.job_sha256,"SWITCH_IDENTITY");var job=J.Deserialize<Job>(File.ReadAllText(req.job_path));
   foreach(var path in new[]{m.failure,m.resolution,m.archive,job.receipt,job.save_path,job.next_path})Call(a,"CheckPath",path);
   Need(Eq(m.failure,Path.Combine(m.session_dir,"session_failure.json"))&&Hash(m.failure)==m.failure_sha256&&!File.Exists(m.resolution)&&!File.Exists(m.archive),"FAILURE_IDENTITY");
   var failure=Read(m.failure);string error=(string)failure["error"];
   Need((string)failure["status"]=="HOLD"&&Convert.ToInt32(failure["pid"])==p.Id&&error.StartsWith("System.InvalidOperationException: TERRAIN_NOT_RESOLVED")&&error.Contains("V736BaseSession.ResolveTerrain(")&&error.Contains("V736BaseSession.SwitchDocument("),"EXPECTED_POST_OPEN_TERRAIN_FAILURE");
   var saved=Read(job.receipt);Need((string)saved["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Eq((string)saved["saved"],job.save_path)&&Hash(job.save_path)==(string)saved["sha256"]&&Eq((string)saved["next"],job.next_path),"PREVIOUS_DRAWING_PROTECTED");
   Call(a,"VerifyDwg",job.save_path);Call(a,"CheckLive",job.next_path,job.next_sha256);
   var doc=(Document)Get(a,"doc");Need(doc==App.DocumentManager.MdiActiveDocument&&Eq(doc.Name,job.next_path)&&doc.Database.TransactionManager.NumberOfActiveTransactions==0,"CURRENT_OPENED_REFERENCE");
   string emergency=(string)failure["emergency"];Call(a,"CheckPath",emergency);Call(a,"VerifyDwg",emergency);
   if(!String.IsNullOrEmpty(m.terrain_path)){
    Call(a,"CheckPath",m.terrain_path);string replacement=Path.GetFullPath(m.terrain_path);oldTerrain=(string)Get(a,"terrain");string terrainHash=(string)Get(a,"terrainHash");
    Need(!Eq(oldTerrain,replacement)&&Hash(oldTerrain)==terrainHash&&Hash(replacement)==terrainHash&&m.terrain_sha256==terrainHash,"IDENTICAL_TERRAIN_ALIAS_REQUIRED");
    bool found=false;string xrefName=null;using(doc.LockDocument())using(var tr=doc.Database.TransactionManager.StartTransaction()){var bt=(BlockTable)tr.GetObject(doc.Database.BlockTableId,OpenMode.ForRead);foreach(ObjectId id in bt){var b=(BlockTableRecord)tr.GetObject(id,OpenMode.ForRead);if(!b.IsFromExternalReference||b.XrefStatus!=XrefStatus.Resolved)continue;string resolved=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(doc.Name),b.PathName));if(Eq(resolved,replacement)){Need(!found,"AMBIGUOUS_TERRAIN_REFERENCE");found=true;xrefName=b.Name;}}tr.Commit();}Need(found,"ACTUAL_RESOLVED_ALIAS_REQUIRED");
    object dirtyBefore=App.GetSystemVariable("DBMOD");actualConfig=Get(a,"config");a.GetField("terrain",F).SetValue(null,replacement);actualConfig.GetType().GetField("terrain").SetValue(actualConfig,replacement);
    Call(a,"ResolveTerrain",doc);Call(a,"CheckLive",job.next_path,job.next_sha256);Need(doc==App.DocumentManager.MdiActiveDocument&&Equals(dirtyBefore,App.GetSystemVariable("DBMOD")),"DOCUMENT_CHANGED");Call(a,"State");
    Write(m.resolution,new{status="TERRAIN_ALIAS_SWITCH_RECOVERED",request=m.request,failure_sha256=m.failure_sha256,live_document=doc.Name,source_sha256=job.next_sha256,previous_saved=job.save_path,previous_sha256=Hash(job.save_path),old_terrain=oldTerrain,actual_terrain=replacement,terrain_sha256=terrainHash,xref_name=xrefName,pid=p.Id,dbmod_unchanged=true,dwg_written=false,replayed=false});File.Move(m.failure,m.archive);a.GetField("blocked",F).SetValue(null,false);oldTerrain=null;return;
   }
   var approved=(Dictionary<string,string>)Get(a,"approved");optional=(HashSet<string>)Get(a,"gardenPaths");var paths=new List<string>();var known=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
   object config=Get(a,"config");var primary=new[]{"garden","planting","terrain"}.Select(k=>(string)config.GetType().GetField(k).GetValue(config)).ToArray();
   Need(m.registrations!=null&&m.registrations.Length>0,"REFERENCE_PROOFS_REQUIRED");
   foreach(var proof in m.registrations){Call(a,"CheckPath",proof.receipt);Need(Hash(proof.receipt)==proof.sha256,"REGISTRATION_PROOF_CHANGED");var r=Read(proof.receipt);string path=Path.GetFullPath((string)r["registered_path"]);string hash=(string)r["registered_sha256"];Call(a,"CheckPath",path);
    Need((string)r["status"]=="SOURCE_REGISTERED_NO_DRAWING_CHANGE"&&(string)r["role"]=="reference"&&Convert.ToInt32(r["pid"])==p.Id&&(bool)r["document_unchanged"]&&!(bool)r["dwg_written"]&&Hash(path)==hash&&approved.ContainsKey(path)&&approved[path]==hash&&!primary.Any(x=>Eq(x,path)),"EXACT_REGISTERED_REFERENCE_REQUIRED");paths.Add(path);known[path]=hash;}
   foreach(var proof in m.saved_lineage??new SavedProof[0]){
    Call(a,"CheckPath",proof.request);Need(Hash(proof.request)==proof.request_sha256,"LINEAGE_REQUEST_CHANGED");var rq=J.Deserialize<Request>(File.ReadAllText(proof.request));Call(a,"CheckPath",rq.job_path);Need(Hash(rq.job_path)==rq.job_sha256,"LINEAGE_JOB_CHANGED");var sj=J.Deserialize<Job>(File.ReadAllText(rq.job_path));
    foreach(string x in new[]{sj.receipt,sj.input})Call(a,"CheckPath",x);Need(Hash(sj.receipt)==proof.receipt_sha256,"LINEAGE_RECEIPT_CHANGED");var sr=Read(sj.receipt);string parent=Path.GetFullPath(sj.input);string ph;
    Need(known.TryGetValue(parent,out ph)&&ph==sj.input_sha256&&Hash(parent)==ph&&approved.ContainsKey(parent)&&approved[parent]==ph&&Convert.ToInt32(sr["pid"])==p.Id,"UNPROVEN_SAVE_PARENT");
    bool switched=rq.kind=="switch";string path=Path.GetFullPath(switched?sj.save_path:sj.output);Call(a,"CheckPath",path);
    Need((string)sr["status"]==(switched?"CURRENT_SAVED_BEFORE_SWITCH":"SAVED_STILL_OPEN")&&Eq((string)sr[switched?"saved":"output"],path)&&(!switched||Eq((string)sr["next"],sj.next_path)),"LINEAGE_SAVE_RECEIPT");
    string hash=(string)sr["sha256"];Need(!Eq(path,parent)&&!primary.Any(x=>Eq(x,path))&&Hash(path)==hash&&approved.ContainsKey(path)&&approved[path]==hash,"LINEAGE_APPROVED_SAVED_IDENTITY");known[path]=hash;paths.Add(path);
   }
   Need(paths.Any(x=>Eq(x,job.next_path)),"CURRENT_REFERENCE_NOT_PROVEN");object dirty=App.GetSystemVariable("DBMOD");
   foreach(string path in paths)if(optional.Add(path))added.Add(path);
   Call(a,"ResolveTerrain",doc);Call(a,"CheckLive",job.next_path,job.next_sha256);Need(doc==App.DocumentManager.MdiActiveDocument&&Equals(dirty,App.GetSystemVariable("DBMOD")),"DOCUMENT_CHANGED");
   Call(a,"State");
   Write(m.resolution,new{status="REFERENCE_SWITCH_RECOVERED",request=m.request,job_sha256=req.job_sha256,failure_sha256=m.failure_sha256,source_sha256=job.next_sha256,live_document=doc.Name,registered_optional_references=paths,saved_lineage_count=(m.saved_lineage??new SavedProof[0]).Length,pid=p.Id,created=m.host.created,previous_saved=job.save_path,previous_sha256=Hash(job.save_path),emergency=emergency,emergency_sha256=Hash(emergency),dbmod_unchanged=true,dwg_written=false,replayed=false});
   File.Move(m.failure,m.archive);a.GetField("blocked",F).SetValue(null,false);
  }catch(System.Exception e){if(a!=null){if(oldTerrain!=null){a.GetField("terrain",F).SetValue(null,oldTerrain);if(actualConfig!=null)actualConfig.GetType().GetField("terrain").SetValue(actualConfig,oldTerrain);}a.GetField("blocked",F).SetValue(null,true);if(optional!=null)foreach(string path in added)optional.Remove(path);}if(m!=null&&!File.Exists(m.resolution))Write(m.resolution,new{status="RECOVERY_FAILED",error=e.ToString()});}
 }
}
