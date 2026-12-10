// Native text-format read/patch; exact shared-definition impact, unchanged contents.

using System;using System.IO;using System.Linq;using System.Collections.Generic;using System.Reflection;using System.Web.Script.Serialization;

using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;using Autodesk.AutoCAD.EditorInput;using Autodesk.AutoCAD.ApplicationServices;

using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;

public class NativeTextFormatV1 {

 public class Format {public string style;public double height,width,line_spacing_factor;public int attachment,line_spacing_style;}

 public class Owner {public string handle,name;public string[] instances;}

 public class Edit {public string handle,layer,text,contents;public double[] location;public Owner owner;public Format before,after;}

 public class EraseTarget {public string handle,block,text;}

 public class Job {public EraseTarget[] targets;public string input,input_sha256,source,source_sha256,output,receipt;public string[] handles,styles,keywords;public Edit[] texts;}

 public class Host {public int pid;public long created;public string image;}

 public class Manifest {public string request,request_sha256,loaded_dll,loaded_dll_sha256,session_dir;public Host host;}

 public class Request {public string kind,job_path,job_sha256;}

 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=100000000,RecursionLimit=100};static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;

 static void Need(bool b,string m){if(!b)throw new InvalidOperationException(m);}static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}

 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}static object Call(Type t,string n,params object[] a){return t.GetMethod(n,F).Invoke(null,a);}

 static void Write(string p,object o){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(o));}

 static string H(ObjectId id){return id.IsNull?null:id.Handle.ToString();}static double[] P(Point3d p){return new[]{p.X,p.Y,p.Z};}static double[] V(Vector3d p){return new[]{p.X,p.Y,p.Z};}

 static Entity Open(Database db,Transaction tr,string h,OpenMode mode){ObjectId id;Need(db.TryGetObjectId(new Handle(Convert.ToInt64(h,16)),out id)&&!id.IsErased,"TEXT_HANDLE_MISSING:"+h);var e=tr.GetObject(id,mode) as Entity;Need(e!=null,"ENTITY_REQUIRED:"+h);return e;}

 static double[] Bounds(Entity e){try{var x=e.GeometricExtents;return new[]{x.MinPoint.X,x.MinPoint.Y,x.MaxPoint.X,x.MaxPoint.Y};}catch{return null;}}

 static ObjectId[] Refs(BlockTableRecord b){return b.IsLayout?new ObjectId[0]:b.GetBlockReferenceIds(false,true).Cast<ObjectId>().Where(x=>!x.IsErased).OrderBy(x=>x.Handle.Value).ToArray();}

 static object References(Transaction tr,BlockTableRecord b){return Refs(b).Select(id=>{var x=(BlockReference)tr.GetObject(id,OpenMode.ForRead);return new{handle=x.Handle.ToString(),owner=H(x.OwnerId),definition=H(x.BlockTableRecord),name=((BlockTableRecord)tr.GetObject(x.BlockTableRecord,OpenMode.ForRead)).Name,matrix=x.BlockTransform.ToArray(),layer=x.Layer,color=x.Color.ToString(),dynamic=x.IsDynamicBlock};}).ToArray();}

 static Format Fmt(Transaction tr,MText t){return new Format{style=((TextStyleTableRecord)tr.GetObject(t.TextStyleId,OpenMode.ForRead)).Name,height=t.TextHeight,width=t.Width,attachment=(int)t.Attachment,line_spacing_style=(int)t.LineSpacingStyle,line_spacing_factor=t.LineSpacingFactor};}

 static object Stable(MText t,bool allowContents=false,bool allowLocation=false){return new{text=allowContents?null:t.Contents,plain_text=t.Text,location=allowLocation?null:P(t.Location),normal=V(t.Normal),rotation=t.Rotation,direction=V(t.Direction),layer=t.Layer,color=t.Color.ToString(),linetype=t.Linetype,lineweight=(int)t.LineWeight,background=t.BackgroundFill,background_color=t.BackgroundFill?Convert.ToString(t.BackgroundFillColor):null,background_scale=t.BackgroundFill?t.BackgroundScaleFactor:1.0,column_type=t.ColumnType.ToString(),column_count=(int)t.ColumnType==0?0:t.ColumnCount};}

 static object ReadBlock(Transaction tr,BlockTableRecord b){

  var children=new List<object>();foreach(ObjectId id in b){if(id.IsErased)continue;var e=tr.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;object data;

   if(e is BlockReference){var br=(BlockReference)e;data=new{definition=H(br.BlockTableRecord),name=((BlockTableRecord)tr.GetObject(br.BlockTableRecord,OpenMode.ForRead)).Name,matrix=br.BlockTransform.ToArray()};}

   else if(e is MText){var t=(MText)e;data=new{text=t.Contents,plain_text=t.Text,location=P(t.Location)};}

   else try{data=NativeGeometryReadV1.Geometry(e,false);}catch(NotSupportedException){data=new{status="GEOMETRY_UNAVAILABLE_FOR_TYPE"};}

   children.Add(new{handle=H(id),type=e.GetRXClass().Name,layer=e.Layer,color=e.Color.ToString(),data=data});

  }

  return new{handle=H(b.ObjectId),type=b.GetRXClass().Name,name=b.Name,coordinates="block definition coordinates; hatch geometry includes OCS normal/elevation",children=children};

 }

 public static object Read(Database db,string[] handles,bool referenceDetails=false){Need(handles!=null&&handles.Length>0,"TEXT_HANDLES_REQUIRED");var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction())foreach(var h in handles){ObjectId targetId;Need(db.TryGetObjectId(new Handle(Convert.ToInt64(h,16)),out targetId)&&!targetId.IsErased,"HANDLE_MISSING:"+h);var target=tr.GetObject(targetId,OpenMode.ForRead);if(target is BlockTableRecord){rows.Add(ReadBlock(tr,(BlockTableRecord)target));continue;}var e=Open(db,tr,h,OpenMode.ForRead);var b=(BlockTableRecord)tr.GetObject(e.OwnerId,OpenMode.ForRead);object data;if(e is MText){var t=(MText)e;var style=(TextStyleTableRecord)tr.GetObject(t.TextStyleId,OpenMode.ForRead);data=new{text=t.Contents,plain_text=t.Text,actual_width=t.ActualWidth,actual_height=t.ActualHeight,format=Fmt(tr,t),stable=Stable(t),font=new{style=style.Name,file=style.FileName,bigfont=style.BigFontFileName}};}else if(e is DBPoint){var point=(DBPoint)e;data=new{kind="POINT",position=new[]{point.Position.X,point.Position.Y,point.Position.Z},normal=new[]{point.Normal.X,point.Normal.Y,point.Normal.Z},thickness=point.Thickness};}else if(e is DBText)data=NativeGeometryReadV1.Geometry(e);else if(e is BlockReference){var br=(BlockReference)e;data=new{definition=H(br.BlockTableRecord),name=((BlockTableRecord)tr.GetObject(br.BlockTableRecord,OpenMode.ForRead)).Name,matrix=br.BlockTransform.ToArray()};}else data=NativeDetailsReadV2.Piece(e,0);rows.Add(new{handle=e.Handle.ToString(),type=e.GetRXClass().Name,layer=e.Layer,color=e.Color.ToString(),color_index=e.ColorIndex,linetype=e.Linetype,linetype_scale=e.LinetypeScale,bounds=Bounds(e),owner=new{handle=b.Handle.ToString(),name=b.Name,layout=b.IsLayout,external=b.IsFromExternalReference||b.IsDependent,dynamic=b.IsDynamicBlock,instances=Refs(b).Select(H).ToArray()},references=referenceDetails?References(tr,b):null,data=data});}return rows;}

 static object Protect(Database db,Edit[] edits){var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction())foreach(var i in edits){var t=Open(db,tr,i.handle,OpenMode.ForRead) as MText;Need(t!=null,"MTEXT_REQUIRED");var b=(BlockTableRecord)tr.GetObject(t.OwnerId,OpenMode.ForRead);rows.Add(new{handle=i.handle,stable=Stable(t,i.contents!=null,i.location!=null),references=References(tr,b)});}return rows;}

 public static object Apply(Document doc,Job job,Action mutate){Need(job.texts!=null&&job.texts.Length>0&&job.texts.Select(i=>i.handle.ToUpperInvariant()).Distinct().Count()==job.texts.Length,"UNIQUE_TEXT_TARGETS_REQUIRED");var db=doc.Database;var selected=new HashSet<string>(job.texts.Select(i=>i.handle),StringComparer.OrdinalIgnoreCase);var permitted=new HashSet<string>(selected,StringComparer.OrdinalIgnoreCase);var touched=new HashSet<string>();object before=Protect(db,job.texts);

  ObjectEventHandler changed=(sender,e)=>{if(e.DBObject is Entity&&!permitted.Contains(e.DBObject.Handle.ToString()))touched.Add(e.DBObject.Handle.ToString());};ObjectErasedEventHandler erased=(sender,e)=>{if(e.Erased&&e.DBObject is Entity)touched.Add(e.DBObject.Handle.ToString());};

  using(var tr=db.TransactionManager.StartTransaction()){var styles=(TextStyleTable)tr.GetObject(db.TextStyleTableId,OpenMode.ForRead);

   foreach(var i in job.texts){var t=Open(db,tr,i.handle,OpenMode.ForRead) as MText;Need(t!=null&&t.Layer==i.layer&&t.Contents==i.text,"MTEXT_LAYER_OR_CONTENT_CHANGED");var b=(BlockTableRecord)tr.GetObject(t.OwnerId,OpenMode.ForRead);Need(!b.IsDependent&&!b.IsFromExternalReference&&!b.IsDynamicBlock,"EXTERNAL_OR_DYNAMIC_DEFINITION_NOT_SUPPORTED");Need(i.owner!=null&&H(t.OwnerId)==i.owner.handle&&b.Name==i.owner.name,"EXACT_OWNER_REQUIRED");var refs=Refs(b);Need(i.owner.instances==null||new HashSet<string>(refs.Select(H),StringComparer.OrdinalIgnoreCase).SetEquals(i.owner.instances),"AFFECTED_BLOCK_REFERENCES_CHANGED");foreach(var id in refs){var br=(BlockReference)tr.GetObject(id,OpenMode.ForRead);Need(!br.IsDynamicBlock,"DYNAMIC_REFERENCE_NOT_SUPPORTED");permitted.Add(br.Handle.ToString());}Need(i.before!=null&&i.after!=null&&CadValueCompareV1.Json(J.Serialize(i.before),J.Serialize(Fmt(tr,t))),"TEXT_FORMAT_BEFORE_CHANGED");Need(styles.Has(i.after.style)&&i.after.height>0&&i.after.width>=0&&i.after.line_spacing_factor>=.25&&i.after.line_spacing_factor<=4&&i.after.attachment>=1&&i.after.attachment<=9&&(i.after.line_spacing_style==1||i.after.line_spacing_style==2),"INVALID_FORMAT_OR_MISSING_STYLE");if(i.contents!=null)using(var probe=new MText()){probe.Contents=i.contents;Need(probe.Text==t.Text,"PLAIN_TEXT_MUST_REMAIN_IDENTICAL");}Need(i.location==null||(i.location.Length==3&&i.location.All(v=>!Double.IsNaN(v)&&!Double.IsInfinity(v))),"FINITE_LOCATION_REQUIRED");}

   db.ObjectModified+=changed;db.ObjectAppended+=changed;db.ObjectErased+=erased;try{mutate();foreach(var i in job.texts){var t=(MText)Open(db,tr,i.handle,OpenMode.ForWrite);var loc=i.location==null?t.Location:new Point3d(i.location[0],i.location[1],i.location[2]);if(i.contents!=null)t.Contents=i.contents;t.TextStyleId=styles[i.after.style];t.TextHeight=i.after.height;t.Width=i.after.width;t.Attachment=(AttachmentPoint)i.after.attachment;t.Location=loc;t.LineSpacingStyle=(LineSpacingStyle)i.after.line_spacing_style;t.LineSpacingFactor=i.after.line_spacing_factor;t.RecordGraphicsModified(true);Need(t.Contents==(i.contents??i.text)&&t.Location.DistanceTo(loc)<1e-8&&CadValueCompareV1.Json(J.Serialize(i.after),J.Serialize(Fmt(tr,t))),"TEXT_FORMAT_WRITEBACK_FAILED");var b=(BlockTableRecord)tr.GetObject(t.OwnerId,OpenMode.ForRead);foreach(var id in Refs(b)){var br=(BlockReference)tr.GetObject(id,OpenMode.ForWrite);br.RecordGraphicsModified(true);}}Need(touched.Count==0,"UNSELECTED_ENTITY_TOUCHED:"+String.Join(",",touched));tr.Commit();Need(touched.Count==0,"UNSELECTED_ENTITY_TOUCHED_ON_COMMIT");}finally{db.ObjectModified-=changed;db.ObjectAppended-=changed;db.ObjectErased-=erased;}}

  Need(CadValueCompareV1.Json(J.Serialize(before),J.Serialize(Protect(db,job.texts))),"CONTENTS_POSITION_STYLE_OR_REFERENCES_CHANGED");doc.Editor.Regen();return new{operation="text_format",plain_text_preserved=true,all_references_checked=true,unselected_entity_write_guard=true,entities=Read(db,job.texts.Select(i=>i.handle).ToArray())};

 }

 static string TextValue(Entity e){if(e is MText)return ((MText)e).Contents;if(e is DBText)return ((DBText)e).TextString;throw new InvalidOperationException("NATIVE_TEXT_REQUIRED");}

 static object EraseProtected(Database db,EraseTarget[] targets){

  var selected=new HashSet<string>(targets.Select(t=>t.handle),StringComparer.OrdinalIgnoreCase);var rows=new List<object>();

  using(var tr=db.TransactionManager.StartTransaction()){var bt=(BlockTable)tr.GetObject(db.BlockTableId,OpenMode.ForRead);foreach(var name in targets.Select(t=>t.block).Distinct().OrderBy(x=>x)){

   Need(bt.Has(name),"BLOCK_MISSING:"+name);var b=(BlockTableRecord)tr.GetObject(bt[name],OpenMode.ForRead);

   rows.Add(new{handle=H(b.ObjectId),name=b.Name,children=b.Cast<ObjectId>().Where(id=>!id.IsErased&&!selected.Contains(H(id))).Select(H).OrderBy(x=>x).ToArray(),references=References(tr,b)});

  }}return rows;

 }

 static void VerifyErased(Database db,EraseTarget[] targets){foreach(var t in targets){ObjectId id;Need(!db.TryGetObjectId(new Handle(Convert.ToInt64(t.handle,16)),out id)||id.IsErased,"TEXT_STILL_EXISTS:"+t.handle);}}

 static object ApplyErase(Document doc,Job job,Action mutate){

  Need(job.targets!=null&&job.targets.Length>0&&job.targets.Select(x=>x.handle.ToUpperInvariant()).Distinct().Count()==job.targets.Length,"UNIQUE_TEXT_TARGETS_REQUIRED");

  var db=doc.Database;var selected=new HashSet<string>(job.targets.Select(t=>t.handle),StringComparer.OrdinalIgnoreCase);var permitted=new HashSet<string>(selected,StringComparer.OrdinalIgnoreCase);var refs=new HashSet<ObjectId>();var touched=new HashSet<string>();string before=J.Serialize(EraseProtected(db,job.targets));

  ObjectEventHandler changed=(sender,e)=>{if(e.DBObject is Entity&&!permitted.Contains(H(e.DBObject.ObjectId)))touched.Add(H(e.DBObject.ObjectId));};

  ObjectErasedEventHandler erased=(sender,e)=>{if(e.Erased&&e.DBObject is Entity&&!selected.Contains(H(e.DBObject.ObjectId)))touched.Add(H(e.DBObject.ObjectId));};

  using(var tr=db.TransactionManager.StartTransaction()){

   foreach(var t in job.targets){var e=Open(db,tr,t.handle,OpenMode.ForRead);var b=(BlockTableRecord)tr.GetObject(e.OwnerId,OpenMode.ForRead);Need(b.Name==t.block&&!b.IsLayout&&!b.IsDependent&&!b.IsFromExternalReference&&!b.IsDynamicBlock,"EXACT_STATIC_BLOCK_REQUIRED");Need(TextValue(e)==t.text,"BLOCK_TEXT_CHANGED");foreach(var id in Refs(b)){Need(!((BlockReference)tr.GetObject(id,OpenMode.ForRead)).IsDynamicBlock,"DYNAMIC_REFERENCE_NOT_SUPPORTED");refs.Add(id);permitted.Add(H(id));}}

   db.ObjectModified+=changed;db.ObjectAppended+=changed;db.ObjectErased+=erased;

   try{mutate();foreach(var t in job.targets)Open(db,tr,t.handle,OpenMode.ForWrite).Erase();foreach(var id in refs)((BlockReference)tr.GetObject(id,OpenMode.ForWrite)).RecordGraphicsModified(true);Need(touched.Count==0,"UNSELECTED_ENTITY_TOUCHED");tr.Commit();}finally{db.ObjectModified-=changed;db.ObjectAppended-=changed;db.ObjectErased-=erased;}

  }

  VerifyErased(db,job.targets);Need(CadValueCompareV1.Json(before,J.Serialize(EraseProtected(db,job.targets))),"BLOCK_SIBLINGS_OR_REFERENCES_CHANGED");doc.Editor.Regen();

  return new{operation="erase",identity="block_handle_text",erased=job.targets.Select(t=>t.handle).ToArray(),other_children_and_references_preserved=true};

 }

 static void VerifyEraseSaved(Job job,string before){using(var saved=new Database(false,true)){saved.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");saved.CloseInput(true);VerifyErased(saved,job.targets);Need(CadValueCompareV1.Json(before,J.Serialize(EraseProtected(saved,job.targets))),"SAVED_BLOCK_CHANGED");}}

 [CommandMethod("HLCADTEXTDELETECHECKV5",CommandFlags.Session)]public void TestErase(){

  var original=App.DocumentManager.MdiActiveDocument;var prior=HostApplicationServices.WorkingDatabase;var a=original.Editor.GetString(new PromptStringOptions("\nIsolated block text erase job: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Job j=null;Document copy=null;bool started=false;

  try{j=J.Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));Need(NativeGeometryReadV1.Hash(j.source)==j.source_sha256&&!File.Exists(j.receipt)&&!File.Exists(j.output),"SOURCE_OUTPUT_IDENTITY");string stage=j.output+".staging.dwg";File.Copy(j.source,stage,false);copy=App.DocumentManager.Open(stage,false);App.DocumentManager.MdiActiveDocument=copy;HostApplicationServices.WorkingDatabase=copy.Database;object changes;string expected;

   using(copy.LockDocument()){expected=J.Serialize(EraseProtected(copy.Database,j.targets));changes=ApplyErase(copy,j,()=>started=true);copy.Database.SaveAs(j.output,DwgVersion.Current);VerifyEraseSaved(j,expected);}

   App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=prior;copy.CloseAndDiscard();copy=null;copy=App.DocumentManager.Open(j.output,true);App.DocumentManager.MdiActiveDocument=copy;HostApplicationServices.WorkingDatabase=copy.Database;

   using(copy.LockDocument()){VerifyErased(copy.Database,j.targets);Need(CadValueCompareV1.Json(expected,J.Serialize(EraseProtected(copy.Database,j.targets))),"REAL_REOPEN_BLOCK_CHANGED");}

   Write(j.receipt,new{status="ISOLATED_BLOCK_TEXT_ERASE_VERIFIED",source_unchanged=NativeGeometryReadV1.Hash(j.source)==j.source_sha256,native_save_reopen_verified=true,output=j.output,sha256=NativeGeometryReadV1.Hash(j.output),changes=changes});

  }catch(System.Exception e){if(j!=null&&!File.Exists(j.receipt))Write(j.receipt,new{status=started?"ERASE_TEST_FAILED":"REJECTED_BEFORE_WRITE",write_started=started,error=e.ToString()});}finally{App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=prior;if(copy!=null)copy.CloseAndDiscard();}

 }

 static void VerifySaved(Job job,string expected){using(var saved=new Database(false,true)){saved.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");saved.CloseInput(true);Need(CadValueCompareV1.Json(expected,J.Serialize(Read(saved,job.texts.Select(i=>i.handle).ToArray(),true))),"SAVED_FORMAT_OR_REFERENCES_CHANGED");}}

 [CommandMethod("HLCADTEXTSTYLEIMPORTTESTV1",CommandFlags.Session)]public void StyleImportTest(){var original=App.DocumentManager.MdiActiveDocument;var prior=HostApplicationServices.WorkingDatabase;var a=original.Editor.GetString(new PromptStringOptions("\nIsolated style import job: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Job j=null;Document copy=null;try{j=J.Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));Need(NativeGeometryReadV1.Hash(j.source)==j.source_sha256&&NativeGeometryReadV1.Hash(j.input)==j.input_sha256&&!File.Exists(j.output)&&!File.Exists(j.receipt),"INPUT_OUTPUT_IDENTITY");string stage=j.output+".staging.dwg";File.Copy(j.input,stage,false);copy=App.DocumentManager.Open(stage,false);App.DocumentManager.MdiActiveDocument=copy;HostApplicationServices.WorkingDatabase=copy.Database;object changes;string expected;using(copy.LockDocument()){using(var source=new Database(false,true)){source.ReadDwgFile(j.source,FileOpenMode.OpenForReadAndAllShare,true,"");source.CloseInput(true);changes=NativeTextStylesV1.Import(copy.Database,source,j.styles,()=>{});}expected=J.Serialize(NativeTextStylesV1.Snapshot(copy.Database,true));copy.Database.SaveAs(j.output,DwgVersion.Current);using(var saved=new Database(false,true)){saved.ReadDwgFile(j.output,FileOpenMode.OpenForReadAndAllShare,true,"");saved.CloseInput(true);Need(CadValueCompareV1.Json(expected,J.Serialize(NativeTextStylesV1.Snapshot(saved,true))),"STYLE_SAVE_REOPEN_MISMATCH");}}Write(j.receipt,new{status="ISOLATED_TEXT_STYLE_IMPORT_VERIFIED",output=j.output,sha256=NativeGeometryReadV1.Hash(j.output),source_unchanged=NativeGeometryReadV1.Hash(j.source)==j.source_sha256,input_unchanged=NativeGeometryReadV1.Hash(j.input)==j.input_sha256,native_save_reopen_verified=true,changes});}catch(System.Exception e){if(j!=null&&!File.Exists(j.receipt))Write(j.receipt,new{status="STYLE_IMPORT_TEST_FAILED",error=e.ToString()});}finally{App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=prior;if(copy!=null)copy.CloseAndDiscard();}}

 [CommandMethod("HLCADTEXTFORMATTESTV10",CommandFlags.Session)]public void Test(){var original=App.DocumentManager.MdiActiveDocument;var prior=HostApplicationServices.WorkingDatabase;var a=original.Editor.GetString(new PromptStringOptions("\nIsolated text job: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Job j=null;Document copy=null;bool started=false;try{j=J.Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));Need(NativeGeometryReadV1.Hash(j.source)==j.source_sha256&&!File.Exists(j.receipt),"SOURCE_IDENTITY");if(j.texts==null){using(var db=new Database(false,true)){db.ReadDwgFile(j.source,FileOpenMode.OpenForReadAndAllShare,true,"");db.CloseInput(true);Write(j.receipt,new{status="ISOLATED_TEXT_READ_VERIFIED",source_unchanged=NativeGeometryReadV1.Hash(j.source)==j.source_sha256,entities=Read(db,j.handles)});}return;}

  Need(!File.Exists(j.output),"OUTPUT_EXISTS");string stage=j.output+".staging.dwg";File.Copy(j.source,stage,false);copy=App.DocumentManager.Open(stage,false);App.DocumentManager.MdiActiveDocument=copy;HostApplicationServices.WorkingDatabase=copy.Database;object changes;string expected;using(copy.LockDocument()){changes=Apply(copy,j,()=>started=true);expected=J.Serialize(Read(copy.Database,j.texts.Select(i=>i.handle).ToArray(),true));copy.Database.SaveAs(j.output,DwgVersion.Current);VerifySaved(j,expected);}App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=prior;copy.CloseAndDiscard();copy=null;copy=App.DocumentManager.Open(j.output,true);App.DocumentManager.MdiActiveDocument=copy;HostApplicationServices.WorkingDatabase=copy.Database;using(copy.LockDocument())Need(CadValueCompareV1.Json(expected,J.Serialize(Read(copy.Database,j.texts.Select(i=>i.handle).ToArray(),true))),"REAL_REOPEN_FORMAT_CHANGED");Write(j.receipt,new{status="ISOLATED_TEXT_FORMAT_VERIFIED",output=j.output,sha256=NativeGeometryReadV1.Hash(j.output),source_unchanged=NativeGeometryReadV1.Hash(j.source)==j.source_sha256,native_save_reopen_verified=true,changes=changes});

 }catch(System.Exception e){if(j!=null&&!File.Exists(j.receipt))Write(j.receipt,new{status=started?"TEXT_FORMAT_TEST_FAILED":"REJECTED_BEFORE_WRITE",write_started=started,error=e.ToString()});}finally{App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=prior;if(copy!=null)copy.CloseAndDiscard();}}

 [CommandMethod("HLCADTEXTFORMATV14",CommandFlags.Session)]public void Run(){var a=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nText format manifest: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Type adapter=null;Job job=null;bool owned=false,started=false,committed=false;try{

  var m=J.Deserialize<Manifest>(File.ReadAllText(a.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(adapter);Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&NativeGeometryReadV1.Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY");Need(!(bool)Get(adapter,"busy")&&!(bool)Get(adapter,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"SESSION_BUSY");Need(Eq(Path.GetDirectoryName(m.request),m.session_dir)&&NativeGeometryReadV1.Hash(m.request)==m.request_sha256,"REQUEST_IDENTITY");var req=J.Deserialize<Request>(File.ReadAllText(m.request));Need((req.kind=="text_read"||req.kind=="text_format"||req.kind=="text_style_import"||req.kind=="erase")&&NativeGeometryReadV1.Hash(req.job_path)==req.job_sha256,"JOB_IDENTITY");Call(adapter,"CheckPath",req.job_path);job=J.Deserialize<Job>(File.ReadAllText(req.job_path));Call(adapter,"CheckLive",job.input,job.input_sha256);var doc=(Document)Get(adapter,"doc");Need(doc==App.DocumentManager.MdiActiveDocument,"ACTIVE_DOCUMENT_CHANGED");if(req.kind!="text_read")Call(adapter,"CheckOutput",job.output,job.receipt);else{Call(adapter,"CheckPath",job.receipt);Need(!File.Exists(job.receipt),"RECEIPT_EXISTS");}adapter.GetField("busy",F).SetValue(null,true);owned=true;

  using(doc.LockDocument()){if(req.kind=="text_read"){object rows;var dirty=App.GetSystemVariable("DBMOD");if(job.source==null)rows=job.keywords!=null?NativeReferencedTextSearchV1.Read(doc.Database,job.keywords):job.styles==null?Read(doc.Database,job.handles):NativeTextStylesV1.Read(doc.Database,job.styles);else{Call(adapter,"CheckPath",job.source);string sha;Need(((Dictionary<string,string>)Get(adapter,"approved")).TryGetValue(Path.GetFullPath(job.source),out sha)&&sha==job.source_sha256&&NativeGeometryReadV1.Hash(job.source)==sha,"APPROVED_SOURCE_REQUIRED");using(var src=new Database(false,true)){src.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,"");src.CloseInput(true);rows=job.keywords!=null?NativeReferencedTextSearchV1.Read(src,job.keywords):job.styles==null?Read(src,job.handles):NativeTextStylesV1.Read(src,job.styles);}}Need(Equals(dirty,App.GetSystemVariable("DBMOD")),"READ_CHANGED_DOCUMENT");Write(job.receipt,new{status="BOUND_TEXT_READ",source_sha256=job.source==null?job.input_sha256:job.source_sha256,read_only=true,entities=job.styles==null?rows:null,styles=job.styles==null?null:rows});return;}

   if(req.kind=="text_style_import"){Call(adapter,"CheckPath",job.source);string sourceHash;Need(((Dictionary<string,string>)Get(adapter,"approved")).TryGetValue(Path.GetFullPath(job.source),out sourceHash)&&sourceHash==job.source_sha256&&NativeGeometryReadV1.Hash(job.source)==sourceHash,"APPROVED_SOURCE_REQUIRED");object imported;using(var src=new Database(false,true)){src.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,"");src.CloseInput(true);imported=NativeTextStylesV1.Import(doc.Database,src,job.styles,()=>started=true);}committed=true;Need(NativeGeometryReadV1.Hash(job.source)==job.source_sha256,"SOURCE_STYLE_FILE_CHANGED");string styleExpected=J.Serialize(NativeTextStylesV1.Snapshot(doc.Database,true));doc.Database.SaveAs(job.output,DwgVersion.Current);using(var saved=new Database(false,true)){saved.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");saved.CloseInput(true);Need(CadValueCompareV1.Json(styleExpected,J.Serialize(NativeTextStylesV1.Snapshot(saved,true))),"STYLE_SAVE_REOPEN_MISMATCH");}string stylePath=Path.GetFullPath(job.output),styleHash=NativeGeometryReadV1.Hash(stylePath);((Dictionary<string,string>)Get(adapter,"approved"))[stylePath]=styleHash;CadReferenceRoleV1.Inherit(adapter,job.input,stylePath);adapter.GetField("currentPath",F).SetValue(null,stylePath);adapter.GetField("currentHash",F).SetValue(null,styleHash);Write(job.receipt,new{status="SAVED_STILL_OPEN",output=stylePath,sha256=styleHash,pid=p.Id,native_save_reopen_verified=true,changes=imported});Call(adapter,"State");return;}

   if(req.kind=="erase"){string expectedErase=J.Serialize(EraseProtected(doc.Database,job.targets));var eraseChanges=ApplyErase(doc,job,()=>started=true);committed=true;doc.Database.SaveAs(job.output,DwgVersion.Current);VerifyEraseSaved(job,expectedErase);string erasePath=Path.GetFullPath(job.output),eraseHash=NativeGeometryReadV1.Hash(erasePath);((Dictionary<string,string>)Get(adapter,"approved"))[erasePath]=eraseHash;CadReferenceRoleV1.Inherit(adapter,job.input,erasePath);adapter.GetField("currentPath",F).SetValue(null,erasePath);adapter.GetField("currentHash",F).SetValue(null,eraseHash);Write(job.receipt,new{status="SAVED_STILL_OPEN",output=erasePath,sha256=eraseHash,pid=p.Id,native_save_reopen_verified=true,changes=eraseChanges});Call(adapter,"State");return;}

   var changes=Apply(doc,job,()=>started=true);committed=true;string expected=J.Serialize(Read(doc.Database,job.texts.Select(i=>i.handle).ToArray(),true));doc.Database.SaveAs(job.output,DwgVersion.Current);VerifySaved(job,expected);string path=Path.GetFullPath(job.output),shaOut=NativeGeometryReadV1.Hash(path);((Dictionary<string,string>)Get(adapter,"approved"))[path]=shaOut;CadReferenceRoleV1.Inherit(adapter,job.input,path);adapter.GetField("currentPath",F).SetValue(null,path);adapter.GetField("currentHash",F).SetValue(null,shaOut);Write(job.receipt,new{status="SAVED_STILL_OPEN",output=path,sha256=shaOut,pid=p.Id,native_save_reopen_verified=true,changes=changes});Call(adapter,"State");}

 }catch(System.Exception e){string emergency=null;if(started&&adapter!=null){adapter.GetField("blocked",F).SetValue(null,true);try{var doc=(Document)Get(adapter,"doc");emergency=Path.Combine((string)Get(adapter,"dir"),"text_format_emergency_"+Guid.NewGuid().ToString("N")+".dwg");using(doc.LockDocument())doc.Database.SaveAs(emergency,DwgVersion.Current);}catch{}}if(job!=null&&!File.Exists(job.receipt))Write(job.receipt,new{status=started?"BOUND_MODULE_FAILED":"REJECTED_BEFORE_WRITE",source_sha256=job.input_sha256,write_started=started,committed=committed,replayed=false,emergency=emergency,error=e.ToString()});}finally{if(owned)adapter.GetField("busy",F).SetValue(null,false);}}

}

