// Reuse the loaded session's protected close after an exact post-open terrain HOLD.
// No retry of the switch, entity edit, forced process exit, or cleared HOLD.
using System;using System.IO;using System.Linq;using System.Reflection;using System.Collections.Generic;using System.Security.Cryptography;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public class NativeHeldReferenceCloseV1 {
 static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;
 static readonly JavaScriptSerializer J=new JavaScriptSerializer();
 public class Host{public int pid;public long created;public string image;}
 public class Manifest{public Host host;public string session_dir,loaded_dll,loaded_dll_sha256,request,request_sha256,failure,failure_sha256,resolution,close_receipt,recovery_dir;}
 public class Request{public string kind,job_path,job_sha256;}
 public class Job{public string input,input_sha256,save_path,next_path,next_sha256,receipt;}
 static void Need(bool ok,string error){if(!ok)throw new InvalidOperationException(error);}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static string Hash(string p){using(var h=SHA256.Create())using(var s=File.Open(p,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}
 static object Call(Type t,string n,params object[] args){return t.GetMethod(n,F).Invoke(null,args);}
 static Dictionary<string,object> Read(string p){return J.Deserialize<Dictionary<string,object>>(File.ReadAllText(p));}
 static void Write(string p,object v){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(v));}
 [CommandMethod("HLCADHELDREFERENCECLOSEV1",CommandFlags.Session)] public void CloseHeld(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nHeld reference close manifest: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  Manifest m=null;
  try{
   m=J.Deserialize<Manifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   var a=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(a);
   Need(Eq(a.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(a,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need((bool)Get(a,"blocked")&&!(bool)Get(a,"busy")&&Get(a,"pendingView")==null&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"IDLE_HOLD_REQUIRED");
   foreach(string path in new[]{m.request,m.failure,m.resolution,m.close_receipt,m.recovery_dir})Call(a,"CheckPath",path);
   Need(Hash(m.request)==m.request_sha256&&Eq(m.failure,Path.Combine(m.session_dir,"session_failure.json"))&&Hash(m.failure)==m.failure_sha256,"REQUEST_FAILURE_IDENTITY");
   Need(!File.Exists(m.resolution)&&!File.Exists(m.close_receipt)&&!Directory.Exists(m.recovery_dir),"CLOSE_ALREADY_PREPARED");
   var req=J.Deserialize<Request>(File.ReadAllText(m.request));Call(a,"CheckPath",req.job_path);Need(req.kind=="switch"&&Hash(req.job_path)==req.job_sha256,"SWITCH_IDENTITY");var job=J.Deserialize<Job>(File.ReadAllText(req.job_path));
   foreach(string path in new[]{job.receipt,job.save_path,job.next_path})Call(a,"CheckPath",path);
   var failure=Read(m.failure);string error=(string)failure["error"];
   Need((string)failure["status"]=="HOLD"&&Convert.ToInt32(failure["pid"])==p.Id&&error.StartsWith("System.InvalidOperationException: TERRAIN_NOT_RESOLVED")&&error.Contains("V736BaseSession.ResolveTerrain(")&&error.Contains("V736BaseSession.SwitchDocument(")&&Eq((string)failure["live"],job.next_path),"EXACT_POST_OPEN_TERRAIN_FAILURE");
   var saved=Read(job.receipt);Need((string)saved["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Convert.ToInt32(saved["pid"])==p.Id&&Eq((string)saved["saved"],job.save_path)&&Hash(job.save_path)==(string)saved["sha256"]&&Eq((string)saved["next"],job.next_path),"PREVIOUS_DRAWING_PROTECTED");
   Call(a,"VerifyDwg",job.save_path);string emergency=(string)failure["emergency"];Call(a,"CheckPath",emergency);Call(a,"VerifyDwg",emergency);
   Call(a,"CheckLive",job.next_path,job.next_sha256);var doc=(Document)Get(a,"doc");Need(doc==App.DocumentManager.MdiActiveDocument&&Eq(doc.Name,job.next_path)&&doc.Database.TransactionManager.NumberOfActiveTransactions==0,"CURRENT_OPENED_REFERENCE");
   var closeType=a.GetNestedType("CloseJob",BindingFlags.Public|BindingFlags.NonPublic);var close=Activator.CreateInstance(closeType);
   closeType.GetField("input").SetValue(close,job.next_path);closeType.GetField("input_sha256").SetValue(close,job.next_sha256);closeType.GetField("recovery_dir").SetValue(close,m.recovery_dir);closeType.GetField("receipt").SetValue(close,m.close_receipt);
   Call(a,"CloseSafely",close);
   Write(m.resolution,new{status="PROTECTED_CLOSE_QUEUED_NOT_EXITED",pid=p.Id,request=m.request,close_receipt=m.close_receipt,recovery_dir=m.recovery_dir,previous_saved=job.save_path,emergency=emergency,replayed=false,hold_cleared=false});
  }catch(System.Exception e){if(m!=null&&!File.Exists(m.resolution))Write(m.resolution,new{status="HELD_CLOSE_FAILED",error=e.ToString(),replayed=false});}
 }
}
