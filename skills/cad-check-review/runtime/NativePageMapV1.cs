// Read the requested layout through a bound extension, including legacy hosts without page_map.
using System;using System.IO;using System.Linq;using System.Reflection;using System.Collections.Generic;using System.Security.Cryptography;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public class NativePageMapV1 {
 static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=250000000};
 public class Host{public int pid;public long created;public string image;}
 public class Manifest{public string request,request_sha256,loaded_dll,loaded_dll_sha256,session_dir,failure,failure_sha256,resolution,archive;public Host host;}
 public class Request{public string kind,job_path,job_sha256;}
 public class Job{public string input,input_sha256,layout,title_contains,frame_block_prefix,grid_block_name,receipt;}
 static void Need(bool ok,string error){if(!ok)throw new InvalidOperationException(error);}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static string Hash(string p){using(var h=SHA256.Create())using(var s=File.Open(p,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}
 static object Call(Type t,string n,params object[] args){return t.GetMethod(n,F).Invoke(null,args);}
 static void Write(string p,object v){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(v));}
 static string TextOf(Entity e){return e is DBText?((DBText)e).TextString:e is MText?((MText)e).Contents:null;}
 static Dictionary<string,object> Describe(Entity e,Transaction tr){
  var row=new Dictionary<string,object>{{"handle",e.Handle.ToString()},{"type",e.GetRXClass().Name},{"dxf",e.GetRXClass().DxfName},{"layer",e.Layer},{"color",e.ColorIndex}};
  try{var x=e.GeometricExtents;row["bounds"]=new[]{x.MinPoint.X,x.MinPoint.Y,x.MaxPoint.X,x.MaxPoint.Y};row["center"]=new[]{(x.MinPoint.X+x.MaxPoint.X)/2,(x.MinPoint.Y+x.MaxPoint.Y)/2};}catch(System.Exception ex){row["bounds_error"]=ex.Message;}
  string text=TextOf(e);if(text!=null){row["text"]=text;var p=e is DBText?((DBText)e).Position:((MText)e).Location;row["position"]=new[]{p.X,p.Y,p.Z};}
  var br=e as BlockReference;if(br!=null){row["block"]=((BlockTableRecord)tr.GetObject(br.BlockTableRecord,OpenMode.ForRead)).Name;row["insert"]=new[]{br.Position.X,br.Position.Y,br.Position.Z};row["rotation"]=br.Rotation;}
  var vp=e as Viewport;if(vp!=null){row["viewportNumber"]=vp.Number;row["viewportCenter"]=new[]{vp.CenterPoint.X,vp.CenterPoint.Y};row["viewportSize"]=new[]{vp.Width,vp.Height};row["viewCenter"]=new[]{vp.ViewCenter.X,vp.ViewCenter.Y};row["viewHeight"]=vp.ViewHeight;row["viewTarget"]=new[]{vp.ViewTarget.X,vp.ViewTarget.Y,vp.ViewTarget.Z};row["twistAngle"]=vp.TwistAngle;row["customScale"]=vp.CustomScale;}
  return row;
 }
 [CommandMethod("HLCADPAGEMAPREADV2",CommandFlags.Session)] public void Run(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nPage map manifest: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  Manifest m=null;Type a=null;Job job=null;bool own=false,recovery=false;
  try{
   m=J.Deserialize<Manifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   a=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(a);
   Need(Eq(a.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(a,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need(!(bool)Get(a,"busy")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"SESSION_BUSY");
   Call(a,"CheckPath",m.request);Need(Hash(m.request)==m.request_sha256,"REQUEST_IDENTITY");var req=J.Deserialize<Request>(File.ReadAllText(m.request));Call(a,"CheckPath",req.job_path);
   Need(req.kind=="page_map"&&Hash(req.job_path)==req.job_sha256,"PAGE_MAP_IDENTITY");job=J.Deserialize<Job>(File.ReadAllText(req.job_path));Call(a,"CheckLive",job.input,job.input_sha256);Call(a,"CheckPath",job.receipt);Need(!File.Exists(job.receipt),"RECEIPT_EXISTS");
   recovery=!String.IsNullOrEmpty(m.failure);
   if(recovery){
    foreach(string path in new[]{m.failure,m.resolution,m.archive})Call(a,"CheckPath",path);
    Need((bool)Get(a,"blocked")&&a.GetMethod("PageMap",F)==null,"LEGACY_PAGE_MAP_NOT_IMPLEMENTED");
    Need(Eq(m.failure,Path.Combine(m.session_dir,"session_failure.json"))&&Hash(m.failure)==m.failure_sha256&&!File.Exists(m.resolution)&&!File.Exists(m.archive),"FAILURE_IDENTITY");
    var f=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.failure));string err=(string)f["error"];
    Need((string)f["status"]=="HOLD"&&Convert.ToInt32(f["pid"])==p.Id&&Eq((string)f["live"],job.input)&&(err.StartsWith("System.InvalidOperationException: JOB_KIND\r\n")||err.StartsWith("System.InvalidOperationException: JOB_KIND\n"))&&err.Contains("V736BaseSession.Pump("),"REJECTED_BEFORE_PAGE_MAP_REQUIRED");
    Call(a,"CheckPath",(string)f["emergency"]);Call(a,"VerifyDwg",(string)f["emergency"]);
   }else Need(!(bool)Get(a,"blocked"),"SESSION_BLOCKED");
   var doc=(Document)Get(a,"doc");Need(doc==App.DocumentManager.MdiActiveDocument&&doc.Database.TransactionManager.NumberOfActiveTransactions==0,"CURRENT_DOCUMENT_IDLE");object dirty=App.GetSystemVariable("DBMOD");
   a.GetField("busy",F).SetValue(null,true);own=true;object result;
   using(doc.LockDocument())using(var tr=doc.Database.TransactionManager.StartTransaction()){
    var layouts=(DBDictionary)tr.GetObject(doc.Database.LayoutDictionaryId,OpenMode.ForRead);Need(layouts.Contains(job.layout),"LAYOUT_NOT_FOUND:"+job.layout);
    var layout=(Layout)tr.GetObject(layouts.GetAt(job.layout),OpenMode.ForRead);var space=(BlockTableRecord)tr.GetObject(layout.BlockTableRecordId,OpenMode.ForRead);
    var entities=new List<Entity>();foreach(ObjectId id in space){var e=tr.GetObject(id,OpenMode.ForRead,false) as Entity;if(e!=null&&!e.IsErased)entities.Add(e);}
    var titles=entities.Where(x=>TextOf(x)!=null&&TextOf(x).Contains(job.title_contains)).ToArray();var vps=entities.OfType<Viewport>().ToArray();
    var frames=entities.OfType<BlockReference>().Where(x=>((BlockTableRecord)tr.GetObject(x.BlockTableRecord,OpenMode.ForRead)).Name.StartsWith(job.frame_block_prefix,StringComparison.OrdinalIgnoreCase)).ToArray();
    var grids=entities.OfType<BlockReference>().Where(x=>String.Equals(((BlockTableRecord)tr.GetObject(x.BlockTableRecord,OpenMode.ForRead)).Name,job.grid_block_name,StringComparison.OrdinalIgnoreCase)).ToArray();
    Func<Entity,object> describe=x=>Describe(x,tr);
    result=new{status="PAGE_MAP_READ_ONLY",document=doc.Name,source_sha256=job.input_sha256,source_sha256_after=Hash(job.input),layout=layout.LayoutName,titleContains=job.title_contains,frameBlockPrefix=job.frame_block_prefix,gridBlockName=job.grid_block_name,paperSpaceEntityCount=entities.Count,titleCount=titles.Length,viewportCount=vps.Length,frameCount=frames.Length,gridCount=grids.Length,titles=titles.Select(describe).ToArray(),viewports=vps.Select(describe).ToArray(),frames=frames.Select(describe).ToArray(),grids=grids.Select(describe).ToArray(),entities=entities.Select(describe).ToArray(),pid=p.Id,read_only=true,legacy_rejected_before_dispatch=recovery};
    tr.Commit();
   }
   Call(a,"CheckLive",job.input,job.input_sha256);Need(doc==App.DocumentManager.MdiActiveDocument&&Equals(dirty,App.GetSystemVariable("DBMOD")),"DOCUMENT_CHANGED_DURING_READ");Write(job.receipt,result);
   if(recovery){Write(m.resolution,new{status="LEGACY_PAGE_MAP_READ_RECOVERED",request=m.request,failure_sha256=m.failure_sha256,receipt=job.receipt,source_sha256=job.input_sha256,pid=p.Id,dwg_written=false,previous_operation_started=false});File.Move(m.failure,m.archive);Call(a,"State");a.GetField("blocked",F).SetValue(null,false);}
  }catch(System.Exception ex){if(job!=null&&!File.Exists(job.receipt))Write(job.receipt,new{status="PAGE_MAP_READ_FAILED",source_sha256=job.input_sha256,error=ex.ToString(),dwg_written=false});}
  finally{if(own)a.GetField("busy",F).SetValue(null,false);}
 }
}
