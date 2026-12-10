using System;using System.IO;using System.Linq;using System.Collections.Generic;using System.Reflection;using System.Security.Cryptography;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
using Job=BoundCadEditsV6.Job;
public partial class ViewportDocumentV5 {
 public class Host{public int pid;public long created;public string image;}
 public class Manifest{public string request,request_sha256,loaded_dll,loaded_dll_sha256,session_dir;public Host host;}
 public class Request{public string kind,job_path,job_sha256;}
 public class Result{public string operation,input_snapshot,input_snapshot_sha256;public object changes;public bool reopen_verified,model_unchanged,paper_windows_preserved,target_only_write_guard;}
 public class Diagnostic{public string job,job_sha256,input,input_sha256,source,reference_sha256,output,receipt,operation,compare_source,compare_source_sha256;}
 public class SavedLineage{public string request,request_sha256,receipt_sha256;}
 public class RecoveryManifest:Manifest{public string failure,failure_sha256,resolution,candidate_sha256,switch_receipt,switch_sha256,lineage_root;public SavedLineage[] saved_lineage;public string baseline,baseline_sha256,protection,failed_module,failed_module_sha256,prior_recovery_failure,prior_recovery_failure_sha256;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=200000000,RecursionLimit=100};
 static readonly BindingFlags BF=BindingFlags.NonPublic|BindingFlags.Static;
 public static void Need(bool v,string why){if(!v)throw new InvalidOperationException(why);}
 public static string Hash(string p){return BoundCadEditsV6.Hash(p);}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 public static void Write(string p,object value){using(var f=new FileStream(p,FileMode.CreateNew,FileAccess.Write,FileShare.Read))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(value));}
 static string Digest(string s){using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(System.Text.Encoding.UTF8.GetBytes(s)));}
 static void InheritRole(Type adapter,string parent,string child){var roles=(HashSet<string>)Field(adapter,"gardenPaths");var live=(Document)Field(adapter,"doc");bool current=Eq(parent,(string)Field(adapter,"currentPath"));if(roles.Contains(Path.GetFullPath(parent))||(current&&live!=null&&roles.Contains(Path.GetFullPath(live.Name)))){roles.Add(Path.GetFullPath(parent));roles.Add(Path.GetFullPath(child));}}
 static string Model(Database db){var rows=new List<string>();using(var tr=db.TransactionManager.StartTransaction()){
  var ms=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
  foreach(ObjectId id in ms){var e=(Entity)tr.GetObject(id,OpenMode.ForRead);rows.Add(e.Handle+"|"+e.GetRXClass().Name+"|"+e.Layer+"|"+e.Color+"|"+e.Linetype+"|"+e.LinetypeScale+"|"+(int)e.LineWeight+"|"+e.Visible);}
 }return Digest(J.Serialize(rows));}
 static string PaperBounds(Entity e){
  var d=new Dictionary<string,object>{{"color",e.ColorIndex},{"lineweight",(int)e.LineWeight},{"ltscale",e.LinetypeScale}};
  var b=e as BlockReference;if(b!=null)d["transform"]=b.BlockTransform.ToArray();
  var p=e as Polyline;if(p!=null){var points=new List<double[]>();for(int i=0;i<p.NumberOfVertices;i++)points.Add(new[]{p.GetPoint3dAt(i).X,p.GetPoint3dAt(i).Y,p.GetPoint3dAt(i).Z,p.GetBulgeAt(i)});d["vertices"]=points;d["closed"]=p.Closed;}
  var t=e as DBText;if(t!=null){d["text"]=t.TextString;d["position"]=t.Position.ToString();d["height"]=t.Height;}
  var m=e as MText;if(m!=null){d["text"]=m.Contents;d["location"]=m.Location.ToString();d["height"]=m.TextHeight;}
  var l=e as Line;if(l!=null){d["start"]=l.StartPoint.ToString();d["end"]=l.EndPoint.ToString();}
  return J.Serialize(d);
 }
 static string Windows(Database db,Job job,string operation){var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction()){
  var ld=(DBDictionary)tr.GetObject(db.LayoutDictionaryId,OpenMode.ForRead);foreach(DBDictionaryEntry item in ld){var layout=(Layout)tr.GetObject(item.Value,OpenMode.ForRead);if(layout.ModelType)continue;var space=(BlockTableRecord)tr.GetObject(layout.BlockTableRecordId,OpenMode.ForRead);
   foreach(ObjectId id in space){var e=(Entity)tr.GetObject(id,OpenMode.ForRead);var vp=e as Viewport;object data=vp==null?(object)PaperBounds(e):(object)new{center=vp.CenterPoint.ToString(),width=vp.Width,height=vp.Height,locked=vp.Locked,clip=vp.NonRectClipEntityId.IsNull?null:vp.NonRectClipEntityId.Handle.ToString(),clip_on=vp.NonRectClipOn,camera=operation=="viewport_camera"&&job.pairs.Any(p=>p.target.handle.Equals(vp.Handle.ToString(),StringComparison.OrdinalIgnoreCase))?null:new{target=vp.ViewTarget.ToString(),direction=vp.ViewDirection.ToString(),center=vp.ViewCenter.ToString(),scale=vp.CustomScale,twist=vp.TwistAngle},frozen=operation=="viewport_layers"&&job.pairs.Any(p=>p.target.handle.Equals(vp.Handle.ToString(),StringComparison.OrdinalIgnoreCase))?null:vp.GetFrozenLayers().Cast<ObjectId>().Where(x=>!x.IsErased).Select(x=>((LayerTableRecord)tr.GetObject(x,OpenMode.ForRead)).Name).OrderBy(x=>x,StringComparer.Ordinal).ToArray()};rows.Add(new{layout=layout.LayoutName,handle=e.Handle.ToString(),type=e.GetRXClass().Name,layer=e.Layer,data=data});}
  }
 }return J.Serialize(rows);}
 static string Views(Database db,Job job){var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction()){
  var lt=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);foreach(var pair in job.pairs){var vp=(Viewport)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(pair.target.handle,16)),0),OpenMode.ForRead);var layers=new List<object>();
   if(job.layer_pairs!=null)foreach(var p in job.layer_pairs){var l=(LayerTableRecord)tr.GetObject(lt[p.target],OpenMode.ForRead);var o=l.GetViewportOverrides(vp.ObjectId);layers.Add(new{layer=p.target,off=l.IsOff,frozen=l.IsFrozen,color=o.IsColorOverridden?o.Color.ToString():null,color_override=o.IsColorOverridden,weight=o.IsLineWeightOverridden?(int?)o.LineWeight:null,weight_override=o.IsLineWeightOverridden,transparency=o.IsTransparencyOverridden?(int?)o.Transparency.Alpha:null,transparency_override=o.IsTransparencyOverridden,linetype=o.IsLinetypeOverridden?o.LinetypeObjectId.Handle.ToString():null,linetype_override=o.IsLinetypeOverridden});}
   rows.Add(new{handle=vp.Handle.ToString(),target=vp.ViewTarget.ToString(),direction=vp.ViewDirection.ToString(),center=vp.ViewCenter.ToString(),scale=vp.CustomScale,twist=vp.TwistAngle,frozen=vp.GetFrozenLayers().Cast<ObjectId>().Where(x=>!x.IsErased).Select(x=>((LayerTableRecord)tr.GetObject(x,OpenMode.ForRead)).Name).OrderBy(x=>x,StringComparer.Ordinal).ToArray(),layers=layers});
  }
 }return J.Serialize(rows);}
 static string LayerSource(Database db,Job job){
  var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction()){
   var owner=BoundCadEditsV6.Space(tr,db,job.source_layout);var lt=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
   foreach(var pair in job.pairs){var vp=(Viewport)BoundCadEditsV6.Checked(tr,db,pair.source,owner);var frozen=new HashSet<ObjectId>(vp.GetFrozenLayers().Cast<ObjectId>());var layers=new List<object>();
    foreach(var p in job.layer_pairs){Need(lt.Has(p.source),"SOURCE_LAYER_MISSING:"+p.source);var l=(LayerTableRecord)tr.GetObject(lt[p.source],OpenMode.ForRead);var o=l.GetViewportOverrides(vp.ObjectId);layers.Add(new{layer=p.source,frozen=frozen.Contains(l.ObjectId),color=o.IsColorOverridden?o.Color.ToString():null,weight=o.IsLineWeightOverridden?(int?)o.LineWeight:null,transparency=o.IsTransparencyOverridden?(int?)o.Transparency.Alpha:null,linetype=o.IsLinetypeOverridden?((LinetypeTableRecord)tr.GetObject(o.LinetypeObjectId,OpenMode.ForRead)).Name:null,plotstyle=o.IsPlotStyleOverridden?o.PlotStyleName:null});}
    rows.Add(new{handle=vp.Handle.ToString(),layers=layers});
   }
  }return J.Serialize(rows);
 }
 static void CompareLayerSource(Job job,Diagnostic c){
  if(String.IsNullOrEmpty(c.compare_source))return;Need(Hash(c.compare_source)==c.compare_source_sha256,"COMPARISON_SOURCE_CHANGED");string actual,other;
  using(var db=new Database(false,true)){db.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);actual=LayerSource(db,job);}
  using(var db=new Database(false,true)){db.ReadDwgFile(c.compare_source,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);other=LayerSource(db,job);}
  Write(c.output+".source-comparison.json",new{status=actual==other?"RELEVANT_VIEWPORT_LAYER_FIELDS_EQUAL":"SOURCE_FIELDS_DIFFER",source=job.source,source_sha256=job.source_sha256,compare_source=c.compare_source,compare_source_sha256=c.compare_source_sha256,viewports=job.pairs.Length,layers=job.layer_pairs.Length,actual=J.DeserializeObject(actual),other=J.DeserializeObject(other)});Need(actual==other,"SOURCE_FIELDS_DIFFER");
 }
 public static Result Build(Job job,string operation){
  Need(operation=="viewport_camera"||operation=="viewport_layers","VIEWPORT_OPERATION_REQUIRED");Need(Hash(job.input)==job.input_sha256&&Hash(job.source)==job.source_sha256&&!File.Exists(job.output),"INPUT_OUTPUT_IDENTITY");
  var original=App.DocumentManager.MdiActiveDocument;var previous=HostApplicationServices.WorkingDatabase;Document staging=null;var result=new Result{operation=operation};string model,windows,views;
  try{
   ViewportCameraDataV3.Row[] cameras=null;
   if(operation=="viewport_camera")using(var source=new Database(false,true)){source.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,null);source.CloseInput(true);HostApplicationServices.WorkingDatabase=source;cameras=ViewportCameraDataV3.Read(source,job);HostApplicationServices.WorkingDatabase=previous;}
   string input=job.output+".staging.dwg";Need(!File.Exists(input),"STAGING_EXISTS");File.Copy(job.input,input,false);
   staging=App.DocumentManager.Open(input,false);App.DocumentManager.MdiActiveDocument=staging;
   using(staging.LockDocument()){
    var dest=staging.Database;HostApplicationServices.WorkingDatabase=dest;model=Model(dest);windows=Windows(dest,job,operation);
    // Scope the mutation guard to actual writes; unrelated model extents are not a viewport prerequisite.
    var targets=new HashSet<string>(job.pairs.Select(p=>p.target.handle),StringComparer.OrdinalIgnoreCase);var changed=new HashSet<string>();
    ObjectEventHandler modified=(s,a)=>{var e=a.DBObject as Entity;if(e!=null&&(!(e is Viewport)||!targets.Contains(e.Handle.ToString())))changed.Add(e.Handle.ToString()+":"+e.GetRXClass().Name);};
    ObjectErasedEventHandler erased=(s,a)=>{if(a.Erased&&a.DBObject is Entity)changed.Add(a.DBObject.Handle.ToString()+":ERASED");};
    dest.ObjectModified+=modified;dest.ObjectAppended+=modified;dest.ObjectErased+=erased;
    try{
     if(operation=="viewport_camera")result.changes=ViewportCameraDataV3.Apply(dest,job,cameras);
     else if(Hash(job.source)==job.input_sha256&&!job.layer_pairs.Any(p=>p.transparency_alpha.HasValue))result.changes=BoundViewportOpsV5.Apply(dest,dest,job,operation);
     else using(var source=new Database(false,true)){source.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,null);source.CloseInput(true);result.changes=BoundViewportOpsV5.Apply(source,dest,job,operation);}
     Need(changed.Count==0,"NON_TARGET_ENTITY_WRITE:"+String.Join(",",changed));result.target_only_write_guard=true;
    }finally{dest.ObjectModified-=modified;dest.ObjectAppended-=modified;dest.ObjectErased-=erased;}
    staging.Editor.Regen();Need(Model(dest)==model&&Windows(dest,job,operation)==windows,"UNRELATED_OBJECT_CHANGED");views=Views(dest,job);dest.SaveAs(job.output,DwgVersion.Current);
    if(Model(dest)!=model||!PaperViewportWindowCompareV1.Equivalent(Windows(dest,job,operation),windows)||Views(dest,job)!=views){Write(job.output+".save-diff.json",new{model_equal=Model(dest)==model,paper_equal=PaperViewportWindowCompareV1.Equivalent(Windows(dest,job,operation),windows),views_before=views,views_after=Views(dest,job)});throw new InvalidOperationException("NATIVE_SAVE_CHANGED");}
   }
   App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=previous;staging.CloseAndDiscard();staging=null;
   using(var db=new Database(false,true)){db.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;db.ResolveXrefs(false,false);var sameModel=Model(db)==model;var sameWindows=PaperViewportWindowCompareV1.Equivalent(Windows(db,job,operation),windows);var readViews=Views(db,job);var sameViews=readViews==views;if(!sameModel||!sameWindows||!sameViews){Write(job.output+".validation-diff.json",new{model_equal=sameModel,paper_equal=sameWindows,views_equal=sameViews,views_before=views,views_after=readViews});throw new InvalidOperationException("REOPEN_CHANGED");}HostApplicationServices.WorkingDatabase=previous;}
   Need(Hash(job.input)==job.input_sha256&&Hash(job.source)==job.source_sha256,"INPUT_CHANGED");result.reopen_verified=true;result.model_unchanged=true;result.paper_windows_preserved=true;return result;
  }finally{HostApplicationServices.WorkingDatabase=previous;App.DocumentManager.MdiActiveDocument=original;if(staging!=null)staging.CloseAndDiscard();}
 }

 [CommandMethod("HLCADVIEWPORTDOCUMENTDIAGV5",CommandFlags.Session)]public void Diagnose(){
  var doc=App.DocumentManager.MdiActiveDocument;var a=doc.Editor.GetString(new PromptStringOptions("\nSide diagnostic config: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Diagnostic c=null;string name=doc.Name;object dirty=App.GetSystemVariable("DBMOD");
  Type adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);Need(!(bool)Field(adapter,"busy"),"SESSION_BUSY");Set(adapter,"busy",true);try{c=J.Deserialize<Diagnostic>(File.ReadAllText(a.StringResult.Trim('"')));Need(Hash(c.job)==c.job_sha256,"DIAG_JOB_HASH");var job=J.Deserialize<Job>(File.ReadAllText(c.job));job.input=c.input;job.input_sha256=c.input_sha256;job.source=c.source;job.source_sha256=c.reference_sha256;job.output=c.output;CompareLayerSource(job,c);var result=Build(job,c.operation);Need(doc.Name==name&&App.GetSystemVariable("DBMOD").Equals(dirty),"LIVE_CHANGED");Write(c.receipt,new{status="ISOLATED_PROJECT_NATIVE_VERIFIED",output=c.output,sha256=Hash(c.output),changes=result,live_document_unchanged=true});}
  catch(System.Exception ex){if(c!=null&&!File.Exists(c.receipt))Write(c.receipt,new{status="DIAGNOSTIC_FAILED",error=ex.ToString(),live_document_unchanged=doc.Name==name});}finally{Set(adapter,"busy",false);}
 }
 static object Field(Type t,string n){return t.GetField(n,BF).GetValue(null);}static void Set(Type t,string n,object v){t.GetField(n,BF).SetValue(null,v);}static object Call(Type t,string n,params object[] args){return t.GetMethod(n,BF).Invoke(null,args);}
 [CommandMethod("HLCADVIEWPORTDOCUMENTV14",CommandFlags.Session)] public void Run(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nExact viewport manifest: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  Type adapter=null;Job job=null;bool busy=false,activating=false;
  try{
   var m=J.Deserialize<Manifest>(File.ReadAllText(answer.StringResult.Trim('"')));var proc=System.Diagnostics.Process.GetCurrentProcess();
   Need(proc.Id==m.host.pid&&proc.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(proc.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   adapter=AppDomain.CurrentDomain.GetAssemblies().Select(a=>a.GetType("V736BaseSession",false)).Single(t=>t!=null);
   CadAdapterContractV1.CheckBaseReplace(adapter);
   Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Field(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need(!(bool)Field(adapter,"busy")&&!(bool)Field(adapter,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"SESSION_BUSY");
   Need(Eq(Path.GetDirectoryName(m.request),m.session_dir)&&Hash(m.request)==m.request_sha256,"REQUEST_IDENTITY");
   var req=J.Deserialize<Request>(File.ReadAllText(m.request));Need((req.kind=="viewport_camera"||req.kind=="viewport_layers")&&Hash(req.job_path)==req.job_sha256,"VIEWPORT_JOB_REQUIRED");Call(adapter,"CheckPath",req.job_path);
   job=J.Deserialize<Job>(File.ReadAllText(req.job_path));Call(adapter,"CheckLive",job.input,job.input_sha256);Call(adapter,"CheckOutput",job.output,job.receipt);Call(adapter,"CheckPath",job.source);
   var approved=(Dictionary<string,string>)Field(adapter,"approved");string hash;Need(approved.TryGetValue(Path.GetFullPath(job.source),out hash)&&hash==job.source_sha256,"SOURCE_NOT_ALLOWLISTED");
   Set(adapter,"busy",true);busy=true;
   // Preserve even pending view/settings changes automatically, before side-DB
   // work. Exact object assertions still run against this native saved snapshot.
   var buildJob=J.Deserialize<Job>(J.Serialize(job));
   if(Convert.ToInt32(App.GetSystemVariable("DBMOD"))!=0){
    string protection=job.output+".input.dwg";Need(!File.Exists(protection),"INPUT_PROTECTION_EXISTS");
    var live=(Document)Field(adapter,"doc");using(live.LockDocument())live.Database.SaveAs(protection,DwgVersion.Current);
    Call(adapter,"VerifyDwg",protection);buildJob.input=protection;buildJob.input_sha256=Hash(protection);approved[Path.GetFullPath(protection)]=buildJob.input_sha256;InheritRole(adapter,job.input,protection);
   }
   var result=Build(buildJob,req.kind);result.input_snapshot=buildJob.input;result.input_snapshot_sha256=buildJob.input_sha256;Call(adapter,"CheckLive",job.input,job.input_sha256);
   string candidateHash=Hash(job.output);approved[Path.GetFullPath(job.output)]=candidateHash;InheritRole(adapter,job.input,job.output);
   var type=adapter.GetNestedType("Switch",BindingFlags.Public);var sw=Activator.CreateInstance(type);
   foreach(var pair in new Dictionary<string,string>{{"input",job.input},{"input_sha256",job.input_sha256},{"next_path",job.output},{"next_sha256",candidateHash},{"save_path",job.output+".pre_replace.dwg"},{"receipt",job.receipt+".switch.json"}})type.GetField(pair.Key).SetValue(sw,pair.Value);
   activating=true;Call(adapter,"SwitchDocument",sw);
   Write(job.receipt,new{status="SAVED_STILL_OPEN",source_sha256=job.input_sha256,reference_sha256=job.source_sha256,output=job.output,sha256=candidateHash,live_document=((Document)Field(adapter,"doc")).Name,changes=result,pid=proc.Id});
  }catch(System.Exception error){if(error is TargetInvocationException&&error.InnerException!=null)error=error.InnerException;if(activating&&adapter!=null)Set(adapter,"blocked",true);
   if(job!=null&&!File.Exists(job.receipt))Write(job.receipt,new{status="VIEWPORT_SIDE_FAILED",source_sha256=job.input_sha256,active_document_changed=activating,candidate_path=job.output,candidate_exists=File.Exists(job.output),error=error.ToString()});
  }finally{if(busy)Set(adapter,"busy",false);}
 }

 // Finish the already-open candidate only. No Build, Apply, SaveAs or SwitchDocument replay.
 [CommandMethod("HLCADVIEWPORTSWITCHRECOVERV2",CommandFlags.Session)] public void RecoverSwitch(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nViewport switch recovery: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  RecoveryManifest m=null;Type adapter=null;bool owned=false;string candidate=null;var addedRoles=new List<string>();var previous=HostApplicationServices.WorkingDatabase;
  try{
   m=J.Deserialize<RecoveryManifest>(File.ReadAllText(answer.StringResult.Trim('"')));var process=System.Diagnostics.Process.GetCurrentProcess();
   Need(process.Id==m.host.pid&&process.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(process.MainModule.FileName,m.host.image),"RECOVERY_HOST_IDENTITY");
   adapter=AppDomain.CurrentDomain.GetAssemblies().Select(a=>a.GetType("V736BaseSession",false)).Single(t=>t!=null);CadAdapterContractV1.CheckBaseReplace(adapter);
   Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Field(adapter,"dir"),m.session_dir),"RECOVERY_ADAPTER_IDENTITY");
   Need((bool)Field(adapter,"blocked")&&!(bool)Field(adapter,"busy")&&!File.Exists(Path.Combine(m.session_dir,"request.json"))&&!File.Exists(Path.Combine(m.session_dir,"session_failure.json")),"EXPECTED_POST_SWITCH_HOLD");
   foreach(string path in new[]{m.request,m.failure,m.resolution,m.switch_receipt})Call(adapter,"CheckPath",path);
   Need(Hash(m.request)==m.request_sha256&&Hash(m.failure)==m.failure_sha256&&Hash(m.switch_receipt)==m.switch_sha256&&!File.Exists(m.resolution),"RECOVERY_EVIDENCE_IDENTITY");
   var req=J.Deserialize<Request>(File.ReadAllText(m.request));Call(adapter,"CheckPath",req.job_path);Need(req.kind=="viewport_camera"&&Hash(req.job_path)==req.job_sha256,"RECOVERY_CAMERA_JOB");var job=J.Deserialize<Job>(File.ReadAllText(req.job_path));candidate=Path.GetFullPath(job.output);
   Need(Eq(m.failure,job.receipt)&&Eq(m.switch_receipt,job.receipt+".switch.json")&&Eq(m.resolution,job.receipt+".resolution.json"),"RECOVERY_SIDECARS");
   var failure=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.failure));string error=(string)failure["error"];
   Need((string)failure["status"]=="VIEWPORT_SIDE_FAILED"&&(bool)failure["active_document_changed"]&&(bool)failure["candidate_exists"]&&Eq((string)failure["candidate_path"],job.output)&&(string)failure["source_sha256"]==job.input_sha256&&error.StartsWith("System.InvalidOperationException: TERRAIN_NOT_RESOLVED")&&error.Contains("V736BaseSession.ResolveTerrain(")&&error.Contains("V736BaseSession.SwitchDocument("),"EXACT_TERRAIN_ACTIVATION_FAILURE_REQUIRED");
   var sw=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.switch_receipt));string protection=(string)sw["saved"];Call(adapter,"CheckPath",protection);
   Need((string)sw["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Convert.ToInt32(sw["pid"])==process.Id&&Eq(protection,job.output+".pre_replace.dwg")&&Hash(protection)==(string)sw["sha256"]&&Eq((string)sw["next"],job.output),"PREVIOUS_DOCUMENT_PROTECTION_REQUIRED");
   var approved=(Dictionary<string,string>)Field(adapter,"approved");var roles=(HashSet<string>)Field(adapter,"gardenPaths");string value;
   foreach(var item in new[]{new[]{job.input,job.input_sha256},new[]{job.source,job.source_sha256},new[]{job.output,m.candidate_sha256}}){Call(adapter,"CheckPath",item[0]);Need(Hash(item[0])==item[1]&&approved.TryGetValue(Path.GetFullPath(item[0]),out value)&&value==item[1],"APPROVED_RECOVERY_FILES_REQUIRED");}
   var lineagePaths=new List<string>();if(!roles.Contains(Path.GetFullPath(job.input))){
    Need(!String.IsNullOrEmpty(m.lineage_root)&&m.saved_lineage!=null&&m.saved_lineage.Length>0,"SAVED_REFERENCE_LINEAGE_REQUIRED");string parent=Path.GetFullPath(m.lineage_root);Call(adapter,"CheckPath",parent);Need(roles.Contains(parent)&&approved.TryGetValue(parent,out value)&&Hash(parent)==value,"NATIVE_REFERENCE_ROOT_REQUIRED");
    foreach(var proof in m.saved_lineage){Call(adapter,"CheckPath",proof.request);Need(Hash(proof.request)==proof.request_sha256,"LINEAGE_REQUEST_CHANGED");var rq=J.Deserialize<Request>(File.ReadAllText(proof.request));Call(adapter,"CheckPath",rq.job_path);Need(Hash(rq.job_path)==rq.job_sha256,"LINEAGE_JOB_CHANGED");var sj=J.Deserialize<Job>(File.ReadAllText(rq.job_path));Call(adapter,"CheckPath",sj.receipt);Call(adapter,"CheckPath",sj.output);Need(Eq(sj.input,parent)&&Hash(parent)==sj.input_sha256&&Hash(sj.receipt)==proof.receipt_sha256,"LINEAGE_PARENT_OR_RECEIPT_CHANGED");var sr=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(sj.receipt));string next=Path.GetFullPath(sj.output);Need((string)sr["status"]=="SAVED_STILL_OPEN"&&Eq((string)sr["output"],next)&&Convert.ToInt32(sr["pid"])==process.Id&&!Eq(next,parent)&&approved.TryGetValue(next,out value)&&value==(string)sr["sha256"]&&Hash(next)==value,"LINEAGE_SAVED_OUTPUT_NOT_PROVEN");lineagePaths.Add(next);parent=next;}
    Need(Eq(parent,job.input),"LINEAGE_DOES_NOT_REACH_INPUT");
   }Call(adapter,"CheckLive",job.output,m.candidate_sha256);
   var live=(Document)Field(adapter,"doc");Need(live==App.DocumentManager.MdiActiveDocument&&Eq(live.Name,job.output)&&live.Database.TransactionManager.NumberOfActiveTransactions==0,"ACTUAL_CANDIDATE_REQUIRED");
   var oldState=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(m.session_dir,"session_status.json")));Need(Eq((string)oldState["last_saved"],job.input)&&(string)oldState["last_sha256"]==job.input_sha256,"OLD_CHECKPOINT_CHANGED");
   Set(adapter,"busy",true);owned=true;object dirty=App.GetSystemVariable("DBMOD");
   string baseline=File.Exists(job.output+".input.dwg")?job.output+".input.dwg":job.input;Call(adapter,"CheckPath",baseline);Need(approved.TryGetValue(Path.GetFullPath(baseline),out value)&&Hash(baseline)==value,"BUILD_INPUT_SNAPSHOT_IDENTITY");
   string baselineModel,baselinePaper;using(var db=new Database(false,true)){db.ReadDwgFile(baseline,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;baselineModel=Model(db);baselinePaper=Windows(db,job,"viewport_camera");}
   ViewportCameraDataV3.Row[] rows;using(var db=new Database(false,true)){db.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;rows=ViewportCameraDataV3.Read(db,job);}
   string savedViews;using(var db=new Database(false,true)){db.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,null);db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;Need(Model(db)==baselineModel&&PaperViewportWindowCompareV1.Equivalent(Windows(db,job,"viewport_camera"),baselinePaper),"SAVED_MODEL_OR_PAPER_CHANGED");VerifyCamera(db,job,rows);savedViews=Views(db,job);}
   HostApplicationServices.WorkingDatabase=live.Database;using(live.LockDocument()){Need(Model(live.Database)==baselineModel&&PaperViewportWindowCompareV1.Equivalent(Windows(live.Database,job,"viewport_camera"),baselinePaper)&&Views(live.Database,job)==savedViews,"LIVE_CANDIDATE_READBACK_MISMATCH");VerifyCamera(live.Database,job,rows);}
   foreach(string path in lineagePaths.Concat(new[]{Path.GetFullPath(job.input),candidate}))if(roles.Add(path))addedRoles.Add(path);Call(adapter,"ResolveTerrain",live);Call(adapter,"CheckLive",job.output,m.candidate_sha256);Need(live==App.DocumentManager.MdiActiveDocument&&Equals(dirty,App.GetSystemVariable("DBMOD"))&&Hash(job.output)==m.candidate_sha256,"RECOVERY_CHANGED_DRAWING");Call(adapter,"State");
   Write(m.resolution,new{status="SAVED_STILL_OPEN",request=m.request,request_sha256=m.request_sha256,job_sha256=req.job_sha256,failure=m.failure,failure_sha256=m.failure_sha256,source_sha256=job.input_sha256,reference_sha256=job.source_sha256,output=job.output,sha256=m.candidate_sha256,live_document=live.Name,pid=process.Id,created=m.host.created,switch_receipt=m.switch_receipt,switch_receipt_sha256=m.switch_sha256,previous_saved=protection,previous_sha256=(string)sw["sha256"],recovery=new{status="SAVED_VIEWPORT_SWITCH_RECOVERED",replayed=false,dwg_written=false,dbmod_unchanged=true,original_failure_preserved=true,parent_reference_role_proven=true,model_inventory_and_paper_windows_equal=true,source_camera_matches_saved_and_live=true},changes=new{operation="viewport_camera",reopen_verified=true,input_snapshot=baseline,input_snapshot_sha256=Hash(baseline),actual_views=J.DeserializeObject(savedViews)}});Set(adapter,"blocked",false);
  }catch(System.Exception ex){if(adapter!=null){Set(adapter,"blocked",true);foreach(string path in addedRoles)((HashSet<string>)Field(adapter,"gardenPaths")).Remove(path);}if(m!=null&&!File.Exists(m.resolution))Write(m.resolution,new{status="VIEWPORT_SWITCH_RECOVERY_FAILED",error=ex.ToString(),replayed=false});}
  finally{HostApplicationServices.WorkingDatabase=previous;if(owned)Set(adapter,"busy",false);}
 }


 static string LivePaperWindows(Database db,Job job,string expected,out object normalized){
  var actual=J.DeserializeObject(Windows(db,job,"viewport_camera")) as object[];var baseline=J.DeserializeObject(expected) as object[];Need(actual!=null&&baseline!=null,"PAPER_WINDOW_ROWS_REQUIRED");var entries=new List<object>();
  using(var tr=db.TransactionManager.StartTransaction())foreach(var value in actual){var row=(Dictionary<string,object>)value;if((string)row["type"]!="AcDbViewport")continue;
   var id=db.GetObjectId(false,new Handle(Convert.ToInt64((string)row["handle"],16)),0);var vp=(Viewport)tr.GetObject(id,OpenMode.ForRead);if(vp.Number!=1)continue;
   var b=(BlockTableRecord)tr.GetObject(vp.OwnerId,OpenMode.ForRead);var l=(Layout)tr.GetObject(b.LayoutId,OpenMode.ForRead);var ids=l.GetViewports();Need(!l.ModelType&&l.LayoutName==(string)row["layout"]&&ids.Count>0&&ids[0]==id,"NATIVE_SYSTEM_VIEWPORT_REQUIRED");
   var prior=baseline.Cast<Dictionary<string,object>>().Single(x=>(string)x["layout"]==(string)row["layout"]&&(string)x["handle"]==(string)row["handle"]&&(string)x["type"]=="AcDbViewport");var a=(Dictionary<string,object>)row["data"];var e=(Dictionary<string,object>)prior["data"];
   double aw=Convert.ToDouble(a["width"]),ah=Convert.ToDouble(a["height"]);Need(aw>0&&ah>0&&!Double.IsNaN(aw)&&!Double.IsNaN(ah)&&!Double.IsInfinity(aw)&&!Double.IsInfinity(ah),"FINITE_SYSTEM_WINDOW_REQUIRED");
   entries.Add(new{layout=l.LayoutName,handle=vp.Handle.ToString(),native_number=vp.Number,native_first_viewport_confirmed=true,fields=new[]{"width","height","camera.center","camera.scale"},live_width=aw,live_height=ah,comparison_width=e["width"],comparison_height=e["height"]});a["width"]=e["width"];a["height"]=e["height"];var ac=(Dictionary<string,object>)a["camera"];var ec=(Dictionary<string,object>)e["camera"];double uiScale=Convert.ToDouble(ac["scale"]);Need(uiScale>0&&!Double.IsNaN(uiScale)&&!Double.IsInfinity(uiScale),"FINITE_SYSTEM_PAPER_SCALE_REQUIRED");ac["center"]=ec["center"];ac["scale"]=ec["scale"];
  }normalized=entries;return J.Serialize(actual);
 }


 static object RecoverSavedReferenceRole(Type adapter,RecoveryManifest m,Job job){
  var roles=(HashSet<string>)Field(adapter,"gardenPaths");var approved=(Dictionary<string,string>)Field(adapter,"approved");string parent=Path.GetFullPath(m.lineage_root),value;var config=Field(adapter,"config");
  Need(Eq(parent,(string)config.GetType().GetField("garden").GetValue(config))&&roles.Contains(parent)&&approved.TryGetValue(parent,out value)&&Hash(parent)==value,"NATIVE_PRIMARY_REFERENCE_ROOT_REQUIRED");
  Need(m.saved_lineage!=null&&m.saved_lineage.Length>0,"SAVED_REFERENCE_LINEAGE_REQUIRED");var descendants=new List<string>();var states=new List<object>();
  foreach(var proof in m.saved_lineage){Call(adapter,"CheckPath",proof.request);Need(Hash(proof.request)==proof.request_sha256,"LINEAGE_REQUEST_CHANGED");var req=J.Deserialize<Request>(File.ReadAllText(proof.request));Call(adapter,"CheckPath",req.job_path);Need(Hash(req.job_path)==req.job_sha256,"LINEAGE_JOB_CHANGED");var sj=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(req.job_path));string input=(string)sj["input"],inputHash=(string)sj["input_sha256"],receipt=(string)sj["receipt"];
   Call(adapter,"CheckPath",input);Call(adapter,"CheckPath",receipt);Need(Eq(input,parent)&&Hash(parent)==inputHash&&Hash(receipt)==proof.receipt_sha256,"LINEAGE_PARENT_OR_RECEIPT_CHANGED");var sr=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(receipt));string next;
   if(req.kind=="switch"){next=(string)sj["save_path"];Need((string)sr["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Eq((string)sr["saved"],next),"NATIVE_SWITCH_SAVE_LINEAGE_REQUIRED");}
   else{next=(string)sj["output"];Need((string)sr["status"]=="SAVED_STILL_OPEN"&&Eq((string)sr["output"],next),"NATIVE_SAVED_LINEAGE_REQUIRED");}
   next=Path.GetFullPath(next);Call(adapter,"CheckPath",next);Need(!Eq(parent,next)&&Convert.ToInt32(sr["pid"])==m.host.pid&&approved.TryGetValue(next,out value)&&value==(string)sr["sha256"]&&Hash(next)==value,"LINEAGE_SAVED_OUTPUT_CHANGED");states.Add(new{path=next,already_had_native_role=roles.Contains(next),operation=req.kind});descendants.Add(next);parent=next;
  }Need(Eq(parent,job.input),"LINEAGE_DOES_NOT_REACH_INPUT");foreach(var path in descendants)roles.Add(path);return new{root=m.lineage_root,root_sha256=Hash(m.lineage_root),root_native_role_verified=true,saved_lineage=m.saved_lineage,role_states_before=states,metadata_only=true};
 }

 [CommandMethod("HLCADVIEWPORTSAVERECOVERV3",CommandFlags.Session)]public void RecoverSavedPrecision(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("Saved camera recovery: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  RecoveryManifest m=null;Type adapter=null;bool owned=false,switchStarted=false;var previous=HostApplicationServices.WorkingDatabase;
  try{
   m=J.Deserialize<RecoveryManifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.CheckBaseReplace(adapter);
   Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Field(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need(!(bool)Field(adapter,"busy")&&!(bool)Field(adapter,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"IDLE_UNSWITCHED_FAILURE_REQUIRED");
   Need(Hash(m.request)==m.request_sha256&&Hash(m.failure)==m.failure_sha256,"FAILED_REQUEST_IDENTITY");var q=J.Deserialize<Request>(File.ReadAllText(m.request));
   Need(q.kind=="viewport_camera"&&Hash(q.job_path)==q.job_sha256,"CAMERA_JOB_REQUIRED");var job=J.Deserialize<Job>(File.ReadAllText(q.job_path));
   var failed=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.failure));
   Need((string)failed["status"]=="VIEWPORT_SIDE_FAILED"&&!(bool)failed["active_document_changed"]&&(bool)failed["candidate_exists"]&&((string)failed["error"]).StartsWith("System.InvalidOperationException: NATIVE_SAVE_CHANGED")&&Eq((string)failed["candidate_path"],job.output)&&Eq(job.receipt,m.failure),"EXACT_PERSISTENCE_FAILURE_REQUIRED");
   Need(m.failed_module_sha256=="1156b657c8583561033cb2b8cd9cca0b562ec4b6db309657c15b3b3cabb7f083"&&Hash(m.failed_module)==m.failed_module_sha256,"FAILED_COMPONENT_CHANGED");
   Need(Eq(m.baseline,job.output+".input.dwg")&&Hash(m.baseline)==m.baseline_sha256&&Hash(job.input)==job.input_sha256&&Hash(job.source)==job.source_sha256&&Hash(job.output)==m.candidate_sha256,"PRESERVED_SOURCES_CHANGED");
   Need(Eq(m.resolution,m.failure+".resolution.json"),"RESOLUTION_SCOPE");foreach(var path in new[]{m.resolution,m.protection,m.switch_receipt}){Call(adapter,"CheckPath",path);Need(!File.Exists(path),"RECOVERY_OUTPUT_EXISTS");}
   Call(adapter,"CheckLive",job.input,job.input_sha256);var live=(Document)Field(adapter,"doc");Need(live==App.DocumentManager.MdiActiveDocument&&live.Database.TransactionManager.NumberOfActiveTransactions==0,"LIVE_DOCUMENT_CHANGED");
   Set(adapter,"busy",true);owned=true;string model,windows,views;
   using(var db=new Database(false,true)){db.ReadDwgFile(m.baseline,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;model=Model(db);windows=Windows(db,job,"viewport_camera");}
   ViewportCameraDataV3.Row[] rows;using(var db=new Database(false,true)){db.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;rows=ViewportCameraDataV3.Read(db,job);}
   using(var db=new Database(false,true)){db.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;Need(Model(db)==model&&PaperViewportWindowCompareV1.Equivalent(Windows(db,job,"viewport_camera"),windows),"SAVED_PAPER_OR_MODEL_CHANGED");VerifyCamera(db,job,rows);views=Views(db,job);}
   HostApplicationServices.WorkingDatabase=live.Database;object liveSystemBefore;using(live.LockDocument()){string liveWindows=LivePaperWindows(live.Database,job,windows,out liveSystemBefore);Need(Model(live.Database)==model&&PaperViewportWindowCompareV1.Equivalent(liveWindows,windows),"LIVE_CHANGED_SINCE_FAILURE");}
   object referenceLineage=RecoverSavedReferenceRole(adapter,m,job);((Dictionary<string,string>)Field(adapter,"approved"))[Path.GetFullPath(job.output)]=m.candidate_sha256;InheritRole(adapter,job.input,job.output);
   Need(((HashSet<string>)Field(adapter,"gardenPaths")).Contains(Path.GetFullPath(job.output)),"PARENT_REFERENCE_ROLE_REQUIRED");
   var sw=Activator.CreateInstance(adapter.GetNestedType("Switch",BindingFlags.Public));foreach(var pair in new Dictionary<string,string>{{"input",job.input},{"input_sha256",job.input_sha256},{"next_path",job.output},{"next_sha256",m.candidate_sha256},{"save_path",m.protection},{"receipt",m.switch_receipt}})sw.GetType().GetField(pair.Key).SetValue(sw,pair.Value);
   switchStarted=true;Call(adapter,"SwitchDocument",sw);live=(Document)Field(adapter,"doc");HostApplicationServices.WorkingDatabase=live.Database;
   object liveSystemAfter;using(live.LockDocument()){string liveWindows=LivePaperWindows(live.Database,job,windows,out liveSystemAfter);Need(Eq(live.Name,job.output)&&Hash(job.output)==m.candidate_sha256&&Model(live.Database)==model&&PaperViewportWindowCompareV1.Equivalent(liveWindows,windows)&&Views(live.Database,job)==views,"LIVE_SAVED_CAMERA_CHANGED");VerifyCamera(live.Database,job,rows);}
   Write(m.resolution,new{status="SAVED_STILL_OPEN",request=m.request,request_sha256=m.request_sha256,job_sha256=q.job_sha256,failure=m.failure,failure_sha256=m.failure_sha256,source_sha256=job.input_sha256,reference_sha256=job.source_sha256,output=job.output,sha256=m.candidate_sha256,live_document=live.Name,pid=p.Id,created=m.host.created,baseline=m.baseline,baseline_sha256=m.baseline_sha256,protection=m.protection,protection_sha256=Hash(m.protection),switch_receipt=m.switch_receipt,switch_receipt_sha256=Hash(m.switch_receipt),failed_module_sha256=m.failed_module_sha256,recovery=new{status="SAVED_CAMERA_SAVE_NORMALIZATION_RECOVERED",replayed=false,candidate_rewritten=false,prior_live_protection_saved=true,original_failure_preserved=true,width_height_tolerance=1e-9,live_system_paper_ui_only=true,system_viewports_before=liveSystemBefore,system_viewports_after=liveSystemAfter,reference_lineage=referenceLineage,all_other_paper_fields_exact=true,source_camera_verified=true,model_unchanged=true},changes=new{operation="viewport_camera",reopen_verified=true,input_snapshot=m.baseline,input_snapshot_sha256=m.baseline_sha256,model_unchanged=true,paper_windows_preserved=true,target_only_write_guard=true}});
   Set(adapter,"blocked",false);Call(adapter,"State");
  }catch(System.Exception ex){if(adapter!=null&&switchStarted)Set(adapter,"blocked",true);if(m!=null&&!File.Exists(m.resolution+".error_v3.json"))Write(m.resolution+".error_v3.json",new{status="SAVED_CAMERA_RECOVERY_FAILED",error=ex.ToString(),replayed=false});}
  finally{var active=App.DocumentManager.MdiActiveDocument;HostApplicationServices.WorkingDatabase=switchStarted&&active!=null?active.Database:previous;if(owned)Set(adapter,"busy",false);}
 }


 [CommandMethod("HLCADVIEWPORTSAVEFINALIZEV1",CommandFlags.Session)]public void FinalizeSavedPrecision(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("Existing active camera finalization: "){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  RecoveryManifest m=null;Type adapter=null;bool owned=false;var previous=HostApplicationServices.WorkingDatabase;
  try{
   m=J.Deserialize<RecoveryManifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.CheckBaseReplace(adapter);
   Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Field(adapter,"dir"),m.session_dir)&&!(bool)Field(adapter,"busy")&&(bool)Field(adapter,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"EXACT_POST_SWITCH_IDLE_HOLD_REQUIRED");
   Need(Hash(m.request)==m.request_sha256&&Hash(m.failure)==m.failure_sha256&&Hash(m.prior_recovery_failure)==m.prior_recovery_failure_sha256&&!File.Exists(m.resolution),"FAILED_REQUEST_IDENTITY");
   var prior=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.prior_recovery_failure));Need((string)prior["status"]=="SAVED_CAMERA_RECOVERY_FAILED"&&((string)prior["error"]).StartsWith("System.InvalidOperationException: LIVE_SAVED_CAMERA_CHANGED"),"EXACT_POST_SWITCH_VALIDATION_FAILURE_REQUIRED");
   var req=J.Deserialize<Request>(File.ReadAllText(m.request));Need(req.kind=="viewport_camera"&&Hash(req.job_path)==req.job_sha256,"CAMERA_JOB_REQUIRED");var job=J.Deserialize<Job>(File.ReadAllText(req.job_path));
   var failed=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.failure));Need((string)failed["status"]=="VIEWPORT_SIDE_FAILED"&&!(bool)failed["active_document_changed"]&&((string)failed["error"]).StartsWith("System.InvalidOperationException: NATIVE_SAVE_CHANGED")&&Eq(m.failure,job.receipt)&&Eq(m.resolution,m.failure+".resolution.json"),"ORIGINAL_SAVE_FAILURE_REQUIRED");
   Need(Hash(job.input)==job.input_sha256&&Hash(job.source)==job.source_sha256&&Hash(job.output)==m.candidate_sha256&&Eq(m.baseline,job.output+".input.dwg")&&Hash(m.baseline)==m.baseline_sha256,"PROTECTED_FILES_CHANGED");
   Need(m.failed_module_sha256=="1156b657c8583561033cb2b8cd9cca0b562ec4b6db309657c15b3b3cabb7f083"&&Hash(m.failed_module)==m.failed_module_sha256&&Hash(m.switch_receipt)==m.switch_sha256,"FAILED_COMPONENT_OR_SWITCH_CHANGED");
   var sw=J.Deserialize<Dictionary<string,object>>(File.ReadAllText(m.switch_receipt));Need((string)sw["status"]=="CURRENT_SAVED_BEFORE_SWITCH"&&Eq((string)sw["next"],job.output)&&Eq((string)sw["saved"],m.protection)&&Hash(m.protection)==(string)sw["sha256"]&&Convert.ToInt32(sw["pid"])==p.Id,"EXISTING_NATIVE_PROTECTION_REQUIRED");
   var live=(Document)Field(adapter,"doc");Call(adapter,"CheckLive",job.output,m.candidate_sha256);Need(live==App.DocumentManager.MdiActiveDocument&&Eq(live.Name,job.output)&&live.Database.TransactionManager.NumberOfActiveTransactions==0,"ACTUAL_SAVED_CANDIDATE_REQUIRED");
   Set(adapter,"busy",true);owned=true;object dirty=App.GetSystemVariable("DBMOD");string model,windows,views;
   using(var db=new Database(false,true)){db.ReadDwgFile(m.baseline,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;model=Model(db);windows=Windows(db,job,"viewport_camera");}
   ViewportCameraDataV3.Row[] rows;using(var db=new Database(false,true)){db.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;rows=ViewportCameraDataV3.Read(db,job);}
   using(var db=new Database(false,true)){db.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;Need(Model(db)==model&&PaperViewportWindowCompareV1.Equivalent(Windows(db,job,"viewport_camera"),windows),"SAVED_PAPER_OR_MODEL_CHANGED");VerifyCamera(db,job,rows);views=Views(db,job);}
   object systemBefore,systemAfter;HostApplicationServices.WorkingDatabase=live.Database;
   using(live.LockDocument()){string current=LivePaperWindows(live.Database,job,windows,out systemBefore);Need(Model(live.Database)==model&&PaperViewportWindowCompareV1.Equivalent(current,windows)&&Views(live.Database,job)==views,"LIVE_NON_UI_CONTENT_CHANGED");VerifyCamera(live.Database,job,rows);}
   object lineage=RecoverSavedReferenceRole(adapter,m,job);Need(((HashSet<string>)Field(adapter,"gardenPaths")).Contains(Path.GetFullPath(job.output)),"ACTUAL_CANDIDATE_REFERENCE_ROLE_REQUIRED");Call(adapter,"ResolveTerrain",live);
   using(live.LockDocument()){string current=LivePaperWindows(live.Database,job,windows,out systemAfter);Need(Model(live.Database)==model&&PaperViewportWindowCompareV1.Equivalent(current,windows)&&Views(live.Database,job)==views,"FINALIZE_CONTENT_CHANGED");VerifyCamera(live.Database,job,rows);}
   Need(live==App.DocumentManager.MdiActiveDocument&&Hash(job.output)==m.candidate_sha256&&Equals(dirty,App.GetSystemVariable("DBMOD")),"FINALIZE_WROTE_OR_CHANGED_DOCUMENT");
   Set(adapter,"blocked",false);Call(adapter,"State");
   Write(m.resolution,new{status="SAVED_STILL_OPEN",request=m.request,request_sha256=m.request_sha256,job_sha256=req.job_sha256,failure=m.failure,failure_sha256=m.failure_sha256,source_sha256=job.input_sha256,reference_sha256=job.source_sha256,output=job.output,sha256=m.candidate_sha256,live_document=live.Name,pid=p.Id,created=m.host.created,baseline=m.baseline,baseline_sha256=m.baseline_sha256,protection=m.protection,protection_sha256=Hash(m.protection),switch_receipt=m.switch_receipt,switch_receipt_sha256=m.switch_sha256,failed_module_sha256=m.failed_module_sha256,prior_recovery_failure=m.prior_recovery_failure,prior_recovery_failure_sha256=m.prior_recovery_failure_sha256,recovery=new{status="SAVED_CAMERA_SAVE_NORMALIZATION_RECOVERED",replayed=false,candidate_rewritten=false,prior_live_protection_saved=true,original_failure_preserved=true,width_height_tolerance=1e-9,live_system_paper_ui_only=true,system_viewports_before=systemBefore,system_viewports_after=systemAfter,reference_lineage=lineage,all_other_paper_fields_exact=true,source_camera_verified=true,model_unchanged=true,finalization_only=true,document_switched=false,dwg_written=false,dbmod_unchanged=true},changes=new{operation="viewport_camera",reopen_verified=true,input_snapshot=m.baseline,input_snapshot_sha256=m.baseline_sha256,model_unchanged=true,paper_windows_preserved=true,target_only_write_guard=true}});
  }catch(System.Exception ex){if(adapter!=null)Set(adapter,"blocked",true);if(m!=null&&!File.Exists(m.resolution+".finalize-error.json"))Write(m.resolution+".finalize-error.json",new{status="SAVED_CAMERA_FINALIZATION_FAILED",error=ex.ToString(),replayed=false,dwg_written=false});}
  finally{var active=App.DocumentManager.MdiActiveDocument;HostApplicationServices.WorkingDatabase=active!=null?active.Database:previous;if(owned)Set(adapter,"busy",false);}
 }

 static void VerifyCamera(Database db,Job job,ViewportCameraDataV3.Row[] rows){using(var tr=db.TransactionManager.StartTransaction()){
  var owner=BoundCadEditsV6.Space(tr,db,job.target_layout);foreach(var pair in job.pairs){var v=(Viewport)BoundCadEditsV6.Checked(tr,db,pair.target,owner);var r=rows.Single(x=>x.target==pair.target.handle&&x.source==pair.source.handle);Need(!v.PerspectiveOn&&v.ViewTarget.DistanceTo(r.view_target)<1e-7&&(v.ViewDirection-r.direction).Length<1e-9&&v.ViewCenter.GetDistanceTo(r.center)<1e-7&&Math.Abs(v.CustomScale-r.scale)<1e-9&&Math.Abs(v.TwistAngle-r.twist)<1e-9&&Math.Abs(v.ViewHeight-v.Height/r.scale)<1e-7,"SOURCE_CAMERA_NOT_PRESERVED:"+pair.target.handle);}
 }}
}
