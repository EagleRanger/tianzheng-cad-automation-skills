using System;using System.IO;using System.Linq;using System.Collections.Generic;using System.Reflection;using System.Security.Cryptography;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public class NativeViewportSaveDiffV1 {
 public class Host {public int pid;public long created;public string image;}
 public class Manifest {public Host host;public string request,request_sha256,failure,failure_sha256,failed_dll,failed_dll_sha256,baseline,baseline_sha256,candidate,candidate_sha256,receipt,loaded_dll,loaded_dll_sha256,session_dir;}
 public class Request {public string kind,job_path,job_sha256;}
 public class Target {public string handle;}
 public class Pair {public Target target;}
 public class Job {public string input,input_sha256,output,receipt,source,source_sha256;public Pair[] pairs;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=200000000};
 static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;
 static void Need(bool b,string s){if(!b)throw new InvalidOperationException(s);}
 static string Hash(string p){using(var f=new FileStream(p,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static void Write(string p,object v){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(v));}
 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}
 static string CallString(Type t,string n,params object[] a){return (string)t.GetMethod(n,F).Invoke(null,a);}
 class Row {public string layout,handle,type,layer,data;public int? number;}
 static Dictionary<string,Row> Rows(Database db,Job job,Type original){
  var rows=new Dictionary<string,Row>();var selected=new HashSet<string>(job.pairs.Select(p=>p.target.handle),StringComparer.OrdinalIgnoreCase);
  using(var tr=db.TransactionManager.StartTransaction()){
   var ld=(DBDictionary)tr.GetObject(db.LayoutDictionaryId,OpenMode.ForRead);
   foreach(DBDictionaryEntry item in ld){var layout=(Layout)tr.GetObject(item.Value,OpenMode.ForRead);if(layout.ModelType)continue;
    var b=(BlockTableRecord)tr.GetObject(layout.BlockTableRecordId,OpenMode.ForRead);
    foreach(ObjectId id in b){var e=tr.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;var v=e as Viewport;
     string data=v==null?CallString(original,"PaperBounds",e):J.Serialize(new{center=v.CenterPoint.ToString(),width=v.Width,height=v.Height,locked=v.Locked,clip=v.NonRectClipEntityId.IsNull?null:v.NonRectClipEntityId.Handle.ToString(),clip_on=v.NonRectClipOn,camera=selected.Contains(v.Handle.ToString())?null:new{target=v.ViewTarget.ToString(),direction=v.ViewDirection.ToString(),center=v.ViewCenter.ToString(),scale=v.CustomScale,twist=v.TwistAngle},frozen=v.GetFrozenLayers().Cast<ObjectId>().Where(x=>!x.IsErased).Select(x=>((LayerTableRecord)tr.GetObject(x,OpenMode.ForRead)).Name).OrderBy(x=>x,StringComparer.Ordinal).ToArray()});
     var row=new Row{layout=layout.LayoutName,handle=e.Handle.ToString(),type=e.GetRXClass().Name,layer=e.Layer,number=v==null?(int?)null:v.Number,data=data};rows.Add(row.layout+"|"+row.handle,row);
    }
   }
  }return rows;
 }
 [CommandMethod("HLCADVIEWPORTSAVEDIFFV3",CommandFlags.Session)]public void Run(){
  var doc=App.DocumentManager.MdiActiveDocument;var a=doc.Editor.GetString(new PromptStringOptions("Save difference manifest: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;
  Manifest m=null;var previous=HostApplicationServices.WorkingDatabase;string name=doc.Name;object dirty=App.GetSystemVariable("DBMOD");
  try{
   m=J.Deserialize<Manifest>(File.ReadAllText(a.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   var adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);
   Need(!(bool)Get(adapter,"busy")&&(Document)Get(adapter,"doc")==doc&&Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY_OR_BUSY");
   Need(Hash(m.request)==m.request_sha256&&Hash(m.failure)==m.failure_sha256&&!File.Exists(m.receipt),"FAILURE_IDENTITY");
   var q=J.Deserialize<Request>(File.ReadAllText(m.request));Need(q.kind=="viewport_camera"&&Hash(q.job_path)==q.job_sha256,"JOB_IDENTITY");var j=J.Deserialize<Job>(File.ReadAllText(q.job_path));
   var fail=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.failure));
   Need((string)fail["status"]=="VIEWPORT_SIDE_FAILED"&&!(bool)fail["active_document_changed"]&&((string)fail["error"]).Contains("NATIVE_SAVE_CHANGED")&&Eq(m.candidate,j.output)&&Eq(j.receipt,m.failure),"EXACT_SAVE_FAILURE_REQUIRED");
   Need(Hash(j.input)==j.input_sha256&&Hash(m.baseline)==m.baseline_sha256&&Hash(m.candidate)==m.candidate_sha256&&Hash(m.failed_dll)==m.failed_dll_sha256,"SOURCE_IDENTITY");
   var original=AppDomain.CurrentDomain.GetAssemblies().Where(x=>!x.IsDynamic&&!String.IsNullOrEmpty(x.Location)).Single(x=>Eq(x.Location,m.failed_dll)).GetType("ViewportDocumentV5",true);
   Dictionary<string,Row> before,after;string beforeModel,afterModel,savedViews;var viewsMethod=original.GetMethod("Views",F);object typedJob=J.Deserialize(File.ReadAllText(q.job_path),viewsMethod.GetParameters()[1].ParameterType);object cameraRows;using(var source=new Database(false,true)){source.ReadDwgFile(j.source,FileOpenMode.OpenForReadAndAllShare,true,"");source.CloseInput(true);HostApplicationServices.WorkingDatabase=source;cameraRows=original.Assembly.GetType("ViewportCameraDataV3",true).GetMethod("Read").Invoke(null,new object[]{source,typedJob});}string savedCameraError=null,liveCameraError=null;
   using(var db=new Database(false,true)){db.ReadDwgFile(m.baseline,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;before=Rows(db,j,original);beforeModel=CallString(original,"Model",db);}
   using(var db=new Database(false,true)){db.ReadDwgFile(m.candidate,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;after=Rows(db,j,original);afterModel=CallString(original,"Model",db);savedViews=(string)viewsMethod.Invoke(null,new object[]{db,typedJob});try{original.GetMethod("VerifyCamera",F).Invoke(null,new object[]{db,typedJob,cameraRows});}catch(System.Exception cameraError){savedCameraError=cameraError.GetBaseException().Message;}}
   var changed=before.Keys.Intersect(after.Keys).Where(k=>J.Serialize(before[k])!=J.Serialize(after[k])).Select(k=>new{before=before[k],after=after[k]}).ToArray();
   HostApplicationServices.WorkingDatabase=doc.Database;Dictionary<string,Row> liveRows;string liveModel,liveViews;using(doc.LockDocument()){liveRows=Rows(doc.Database,j,original);liveModel=CallString(original,"Model",doc.Database);liveViews=(string)viewsMethod.Invoke(null,new object[]{doc.Database,typedJob});try{original.GetMethod("VerifyCamera",F).Invoke(null,new object[]{doc.Database,typedJob,cameraRows});}catch(System.Exception cameraError){liveCameraError=cameraError.GetBaseException().Message;}}
   Func<Row,string> core=row=>J.Serialize(new{row.layout,row.handle,row.type,row.layer,row.data});
   var liveChanged=before.Keys.Intersect(liveRows.Keys).Where(k=>core(before[k])!=core(liveRows[k])).Select(k=>new{before=before[k],after=liveRows[k]}).ToArray();
   Need(doc==App.DocumentManager.MdiActiveDocument&&doc.Name==name&&Equals(dirty,App.GetSystemVariable("DBMOD"))&&Hash(j.input)==j.input_sha256&&Hash(m.baseline)==m.baseline_sha256&&Hash(m.candidate)==m.candidate_sha256,"READ_CHANGED_STATE");
   Write(m.receipt,new{status="READ_ONLY_NATIVE_SAVE_DIFF",model_equal=beforeModel==afterModel,added=after.Keys.Except(before.Keys).ToArray(),removed=before.Keys.Except(after.Keys).ToArray(),changed=changed,live_model_equal=beforeModel==liveModel,live_added=liveRows.Keys.Except(before.Keys).ToArray(),live_removed=before.Keys.Except(liveRows.Keys).ToArray(),live_changed=liveChanged,saved_views=J.DeserializeObject(savedViews),live_views=J.DeserializeObject(liveViews),raw_views_equal=savedViews==liveViews,saved_camera_source_matches=savedCameraError==null,saved_camera_error=savedCameraError,live_camera_source_matches=liveCameraError==null,live_camera_error=liveCameraError,live_document_unchanged=true,dbmod_unchanged=true,dwg_written=false,pid=p.Id});
  }catch(System.Exception e){if(m!=null&&!File.Exists(m.receipt))Write(m.receipt,new{status="SAVE_DIFF_READ_FAILED",error=e.ToString(),dwg_written=false});}
  finally{HostApplicationServices.WorkingDatabase=previous;}
 }
}
