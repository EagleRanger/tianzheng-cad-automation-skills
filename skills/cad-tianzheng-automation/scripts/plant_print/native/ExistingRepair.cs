// Build together with GridNative.cs. These commands accept only a dedicated
// grid_host copy and the immutable scope selected for this single run.
using System;
using System.Diagnostics;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;

public partial class NativeGrid {
 public sealed class RepairScope {
  public string sha;
  public string[] sheets, tick_layers, ticks, protect, labels, retire;
  public bool read_trees, paving_only;
   public string[][] paving; public string[] plant_views;
 }
 public sealed class ExistingChange {
  public string kind, key, text, chain;
  public double[] delta,atEnd; public ExistingChange[] sourceGroups;
  public double[][] old, merged, reference; public string sourceKey, source, sourceName, sourceDown; public double sourceHeight;
  public double[] shelfEnd, textShift;
  public string oldName,newName,retiredName,retiredText,retiredLine,retiredChain;
 }
 public sealed class ChangeBatch {public string sha; public ExistingChange[] marks;}
 static RepairScope Scope(Database db) {
  var file=FileAt("existing.json");
  Need(String.Equals(Path.GetFullPath(db.Filename),Path.GetFullPath(FileAt("input.dwg")),StringComparison.OrdinalIgnoreCase),"Not an isolated input");
  Need(Sha(file)==Environment.GetEnvironmentVariable("CAD_REPAIR_SCOPE"),"Scope changed");
  var s=J.Deserialize<RepairScope>(File.ReadAllText(file));
  Need(s.sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA") && s.sha==Sha(db.Filename),"Wrong input");
  return s;
 }
 static bool InScope(RepairScope s,Entity e){
  string h=e.Handle.ToString();
  return !s.protect.Contains(h) && (s.ticks.Contains(h)||s.tick_layers.Contains(e.Layer,StringComparer.OrdinalIgnoreCase));
 }
 static object ReadTip(Point3AngularDimension a){
  var t=InspectTips(a);
  return new{h=a.Handle.ToString(),rx=a.GetRXClass().Name,a.Layer,a.Visible,angle=new{
    first=V(a.XLine1Point),last=V(a.XLine2Point),center=V(a.CenterPoint),arc=V(a.ArcPoint),
    text=V(a.TextPosition),a.TextRotation,a.Measurement,content=t.text,tickProof=TickFact(t)}};
 }
 // These are the same closed surface handles that the planting solver uses
 // to keep its text off hardscape. Layer colour or name is not evidence.
 static string PavingKey(IEnumerable<string> keys) {
   return string.Join("/",keys.Select(h=>h.ToUpperInvariant()).OrderBy(h=>h,StringComparer.Ordinal));
 }
 static List<object> PlantMaterials(Database db,Transaction tx,RepairScope scope,bool apply){
   var rows=new List<object>();
   if(scope.paving==null||scope.paving.Length==0)return rows;
   Need(scope.read_trees&&scope.plant_views!=null&&scope.plant_views.Length==scope.sheets.Length&&
        scope.plant_views.Distinct(StringComparer.OrdinalIgnoreCase).Count()==scope.plant_views.Length,
        "Plant viewport mapping is incomplete");
   var requested=new HashSet<string>(scope.paving.Select(r=>PavingKey(r)));
   Need(requested.Count==scope.paving.Length&&!requested.Contains(""),"Ambiguous paving loops");
   var counts=new Dictionary<ObjectId,int>();
   var found=new Dictionary<string,Hatch>();
   var model=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
   foreach(ObjectId id in model) {
     var e=tx.GetObject(id,OpenMode.ForRead) as Entity;
     if(e==null)continue;
     if(!counts.ContainsKey(e.LayerId))counts[e.LayerId]=0;
     counts[e.LayerId]++;
     var hatch=e as Hatch;
     if(hatch==null||!hatch.Associative)continue;
     var links=hatch.GetAssociatedObjectIds().Cast<ObjectId>().Where(k=>!k.IsNull).Select(k=>k.Handle.ToString());
     var key=PavingKey(links);
     if(!requested.Contains(key))continue;
     Need(!found.ContainsKey(key),"Multiple hatch matches for "+key);
     found.Add(key,hatch);
   }
   var layers=new HashSet<ObjectId>();
   foreach(var kv in found.OrderBy(v=>v.Key)){
     var h=kv.Value;
     var layer=(LayerTableRecord)tx.GetObject(h.LayerId,OpenMode.ForRead);
     bool dedicated=counts[h.LayerId]==found.Values.Count(z=>z.LayerId==h.LayerId);
     bool visible=h.Visible && !layer.IsOff && !layer.IsFrozen && layer.IsPlottable;
     rows.Add(new{h=h.Handle.ToString(),key=kv.Key,layer=layer.Name,h.PatternName,h.PatternScale,
          h.PatternAngle,h.ColorIndex,area=h.Area,dedicated,visible});
     if(dedicated&&visible)layers.Add(h.LayerId);
   }
   if(!apply)return rows;
   Need(found.Count==requested.Count,"Confirm actual paving hatches before writing");
   foreach(var key in scope.plant_views) {
     var vp=At(db,tx,key) as Viewport;
     Need(vp!=null&&vp.Number!=1&&vp.On&&vp.Width>0&&vp.Height>0,"Inactive planting viewport "+key);
     var frozen=vp.GetFrozenLayers().Cast<ObjectId>().ToArray();
     foreach(var h in found.Values) {
       var layer=(LayerTableRecord)tx.GetObject(h.LayerId,OpenMode.ForRead);
       Need(h.Visible&&!layer.IsOff&&!layer.IsFrozen&&layer.IsPlottable,"Hidden model hatch "+h.Handle);
       if(frozen.Contains(h.LayerId))Need(layers.Contains(h.LayerId),"Separate mixed paving layer "+layer.Name);
     }
     var edits=frozen.Where(x=>layers.Contains(x)).ToArray();
     if(edits.Length==0)continue;
     vp.UpgradeOpen();
     vp.ThawLayersInViewport(new ObjectIdCollection(edits).GetEnumerator());
     vp.RecordGraphicsModified(true);
     Need(!vp.GetFrozenLayers().Cast<ObjectId>().Intersect(edits).Any(),"Paving remained frozen");
   }
   return rows;
 }
 [CommandMethod("CADREPAIRREAD")]
 public void ReadExisting(){
  var db=App.DocumentManager.MdiActiveDocument.Database;
  try{
   var s=Scope(db);var rows=new List<object>();var refs=new List<object>();var views=new List<object>();var paper=new List<object>();List<object> paving=null;
   using(var tx=db.TransactionManager.StartTransaction()){
    foreach(ObjectId id in (BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForRead)){
     var b=(BlockTableRecord)tx.GetObject(id,OpenMode.ForRead);
     if(b.IsFromExternalReference)refs.Add(new{b.Name,b.PathName,b.XrefStatus});
    }
    foreach(DBDictionaryEntry key in (DBDictionary)tx.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
     var layout=(Layout)tx.GetObject(key.Value,OpenMode.ForRead);if(layout.ModelType)continue;
     foreach(ObjectId item in (BlockTableRecord)tx.GetObject(layout.BlockTableRecordId,OpenMode.ForRead)){
      var v=tx.GetObject(item,OpenMode.ForRead) as Viewport;
      if(v==null||v.Number==1||!v.On)continue;
      paper.Add(new{h=v.Handle.ToString(),pc=V(v.CenterPoint),layout=layout.LayoutName,clip=v.NonRectClipOn,perspective=v.PerspectiveOn});
      views.Add(new{h=v.Handle.ToString(),v.Width,v.Height,v.CustomScale,v.TwistAngle,
         view=v.ViewCenter.ToArray(),target=V(v.ViewTarget),direction=v.ViewDirection.ToArray(),
         frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(k=>((LayerTableRecord)tx.GetObject(k,OpenMode.ForRead)).Name).OrderBy(x=>x).ToArray()});
     }
    }
    paving=PlantMaterials(db,tx,s,false);
    var model=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
    foreach(ObjectId id in model){
     var e=tx.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;
     string h=e.Handle.ToString(),rx=e.GetRXClass().Name;
     if(e is Point3AngularDimension){rows.Add(ReadTip((Point3AngularDimension)e));continue;}
     if(!s.read_trees) continue;
     if(e is Polyline){rows.Add(Curves((Polyline)e));continue;}
     if(rx=="TDbText" || rx=="TDbSymbMultiLeader"){
      var tt=new List<object>();Text(e,tt,0);
      var gg=Grips(e).Select(V).ToArray();
      rows.Add(new{h,rx,e.Layer,e.Visible,tt,gg,b=B(e),height=Field(e,"Height"),scale=Field(e,"Scale")});
     } else if(e is BlockReference){
      var b=(BlockReference)e;
      rows.Add(new{h,rx,e.Layer,e.Visible,pt=V(b.Position),b.Rotation,b=B(e),scale=new[]{b.ScaleFactors.X,b.ScaleFactors.Y}});
     }
    }
   }
   File.WriteAllLines(FileAt("proof-select.txt"),s.sheets,System.Text.Encoding.ASCII);
   Atomic("native.json",new{status="READ",sha256=s.sha,rows,refs,views,paving,paper,plots=s.sheets.Select(x=>new{code=x}).ToArray()});
  }catch(System.Exception ex){Atomic("native.json",new{status="FAILED",error=ex.Message});}
 }
 static void CheckEditable(Transaction t,Database db,Entity e){
  Need(e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(db)&&e.Visible,"Expected visible model entity");
  var l=(LayerTableRecord)t.GetObject(e.LayerId,OpenMode.ForRead);
  Need(!l.IsLocked&&!l.IsOff&&!l.IsFrozen,"Protected layer "+l.Name);
 }
 static object MoveExistingTree(Transaction t,Database db,ExistingChange mark,RepairScope s){
  Need(s.read_trees&&s.labels.Contains(mark.text)&&!s.protect.Contains(mark.key)&&!s.protect.Contains(mark.text),"Unselected pair");
  var pl=At(db,t,mark.key)as Polyline;var label=At(db,t,mark.text);
  Need(pl!=null&&!pl.Closed&&pl.NumberOfVertices>=2&&pl.NumberOfVertices==mark.old.Length&&
       pl.Normal.IsEqualTo(Vector3d.ZAxis)&&label.GetRXClass().Name=="TDbText","Unsupported callout");
  CheckEditable(t,db,pl);CheckEditable(t,db,label);
  for(int i=0;i<pl.NumberOfVertices;i++)
   Need(pl.GetPoint3dAt(i).DistanceTo(P(mark.old[i]))<1e-6&&Math.Abs(pl.GetBulgeAt(i))<1e-8,"Existing leader changed");
  var delta=P(mark.delta)-Point3d.Origin;
  Need(delta.Length<1e8 && mark.shelfEnd!=null && mark.textShift!=null,"Invalid displacement");
  bool regroup=mark.merged!=null;
  if(regroup){
   Need(mark.sourceGroups!=null&&mark.sourceGroups.Length>1&&mark.merged.Length>=2,"Group change requires original objects");
   var keep=mark.sourceGroups[0];
   Need(keep.text==mark.text && keep.key==mark.key && keep.chain==mark.chain,"Original owner changed");
   var original=new List<Point3d>();
   Polyline source=null;
   var claimed=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
   foreach(var before in mark.sourceGroups){
    Need(s.labels.Contains(before.text)&&claimed.Add(before.text)&&!s.protect.Contains(before.text),"Unapproved plant");
    var oldLabel=At(db,t,before.text);
    var oldLead=At(db,t,before.key) as Polyline;
    Need(oldLead!=null&&!oldLead.Closed&&oldLead.NumberOfVertices==3&&oldLabel.GetRXClass().Name=="TDbText"&&Convert.ToString(Get(oldLabel,"Text"))==before.oldName,"Different original text "+before.text);
    var entities=new List<Entity>{oldLead,oldLabel};
    if(!String.IsNullOrEmpty(before.chain)){
     var cnt=At(db,t,before.chain)as Polyline;
     Need(cnt!=null&&!cnt.Closed&&cnt.NumberOfVertices>=2 && cnt.Normal.IsEqualTo(Vector3d.ZAxis),"Not a count line");
     Need(oldLead.StartPoint.DistanceTo(cnt.StartPoint)<1e-6||oldLead.StartPoint.DistanceTo(cnt.EndPoint)<1e-6,"Source anchor disconnected");
     for(int i=0;i<cnt.NumberOfVertices;i++){
      Need(Math.Abs(cnt.GetBulgeAt(i))<1e-8,"Original count line has arcs");
      original.Add(cnt.GetPoint3dAt(i));
     }
     entities.Add(cnt);if(before==keep)source=cnt;
    }else original.Add(oldLead.StartPoint);
    foreach(var obj in entities){
     CheckEditable(t,db,obj);
     Need(obj.LayerId==label.LayerId&&!s.protect.Contains(obj.Handle.ToString()),"Layer or scope mismatch");
     if(before!=keep){obj.UpgradeOpen();obj.Erase();}
    }
   }
   Need(mark.merged.Length==original.Count && mark.atEnd!=null,"Changed tree quantity");
   foreach(var a in mark.merged){
    var pos=original.FindIndex(v=>v.DistanceTo(P(a))<1e-6);
    Need(pos>=0,"Changed plant centre");original.RemoveAt(pos);
   }
   if(source==null){
    var space=(BlockTableRecord)t.GetObject(pl.OwnerId,OpenMode.ForWrite);
    source=(Polyline)pl.Clone();space.AppendEntity(source);t.AddNewlyCreatedDBObject(source,true);
    mark.chain=source.Handle.ToString();
   }else source.UpgradeOpen();
   while(source.NumberOfVertices>2)source.RemoveVertexAt(source.NumberOfVertices-1);
   for(int j=0;j<mark.merged.Length;j++){
    var vertex=new Point2d(mark.merged[j][0],mark.merged[j][1]);
    if(j<2)source.SetPointAt(j,vertex);else source.AddVertexAt(j,vertex,0,0,0);
   }
   source.RecordGraphicsModified(true);
  }
  var tip=pl.GetPoint3dAt(0);
  if(mark.atEnd!=null){
   Need(pl.NumberOfVertices==3,"Not a three-point leader");
   var dest=P(mark.atEnd);
   Need(!String.IsNullOrEmpty(mark.chain)||dest.DistanceTo(tip)<1e-6,"Single centre protected");
   tip=dest;
  }
  var first=pl.GetPoint3dAt(1)+delta;
  if(!String.IsNullOrEmpty(mark.chain)){
   var chain=At(db,t,mark.chain)as Polyline;
   Need(chain!=null&&chain.NumberOfVertices>=2&&!chain.Closed,"Chain not resolved");
   var atHead=tip.DistanceTo(chain.StartPoint)<1e-6;
   Need(atHead||tip.DistanceTo(chain.EndPoint)<1e-6,"Not a group endpoint");
   var adjacent=chain.GetPoint3dAt(atHead?1:chain.NumberOfVertices-2);
   Need((adjacent-tip).GetAngleTo(first-tip)>=Math.PI/2-1e-9,"Acute chain join");
  }
  pl.UpgradeOpen();label.UpgradeOpen(); if(mark.atEnd!=null)pl.SetPointAt(0,new Point2d(tip.X,tip.Y));
  for(int i=1;i<pl.NumberOfVertices;i++){
   var v=i==pl.NumberOfVertices-1?P(mark.shelfEnd):pl.GetPoint3dAt(i)+delta;
   pl.SetPointAt(i,new Point2d(v.X,v.Y));
  }
  for(int i=1;i<pl.NumberOfVertices-1;i++){
   var k=pl.GetPoint3dAt(i);
   Need((pl.GetPoint3dAt(i-1)-k).GetAngleTo(pl.GetPoint3dAt(i+1)-k)>=Math.PI/2-1e-9,"Acute elbow");
  }
  if(regroup){Set(label,"Text",mark.newName);label.RecordGraphicsModified(true);}
  label.TransformBy(Matrix3d.Displacement(P(mark.textShift)-Point3d.Origin));
  pl.RecordGraphicsModified(true);label.RecordGraphicsModified(true);
  Need(tip.DistanceTo(pl.GetPoint3dAt(0))<1e-7,"Anchor moved");
  return new{mark.kind,mark.key,mark.text,mark.delta,mark.chain,mark.newName,mark.retiredText,mark.shelfEnd,mark.textShift};
 }
 [CommandMethod("CADREPAIRWRITE")]
 public void WriteExisting(){
  var db=App.DocumentManager.MdiActiveDocument.Database;
  try{
   var timer=Stopwatch.StartNew();
   while(!File.Exists(FileAt("job.json"))){
    if(File.Exists(FileAt("stop"))||timer.Elapsed.TotalSeconds>175)return;
    System.Threading.Thread.Sleep(100);
   }
   var s=Scope(db);var path=FileAt("job.json");var data=File.ReadAllText(path);
   var job=J.Deserialize<ChangeBatch>(data);
   Need(job.sha==s.sha&&job.marks.Length>0&&!File.Exists(FileAt("saved.dwg")),"Job mismatch");
   var rows=new List<object>();var touched=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
   using(var t=db.TransactionManager.StartTransaction()){
    PlantMaterials(db,t,s,true);
    if(s.paving_only){
      Need(s.paving!=null&&s.paving.Length>0&&job.marks.Length==1&&job.marks[0].kind=="plant_paving","Invalid display-only job");
      rows.Add(new{kind="plant_paving",views=s.plant_views});
    } else foreach(var mark in job.marks){
     Need(touched.Add(mark.key),"Duplicate root");
     if(mark.kind=="lawn"||mark.kind=="cover"){
      Need(s.read_trees&&s.labels.Contains(mark.key)&&!s.protect.Contains(mark.key),"Not in scope");
      var gc=At(db,t,mark.key);CheckEditable(t,db,gc);
      try{rows.Add(NativeGroundcoverCreateV1.LayoutArea(gc,mark));}catch(System.Exception err){throw new InvalidOperationException("Object "+mark.key+" "+err.Message,err);}
     }else if(mark.kind=="tick"){
      var a=At(db,t,mark.key)as Point3AngularDimension;
      Need(a!=null&&InScope(s,a),"Unselected angle");CheckEditable(t,db,a);
      var it=new NewItem{key=mark.key,center=V(a.CenterPoint),a=V(a.XLine1Point),b=V(a.XLine2Point),guide=V(a.ArcPoint)};
      a.UpgradeOpen();var fix=BindTicks(db,t,a,it);
      rows.Add(new{mark.key,mark.kind,fix});
     }else{
      Need(mark.kind=="tree"&&touched.Add(mark.text),"Not a supported unique tree label");
      rows.Add(MoveExistingTree(t,db,mark,s));
     }
    }
    t.Commit();
   }
   db.SaveAs(FileAt("saved.dwg"),DwgVersion.Current);
   Atomic("write.json",new{status="SAVED",input=s.sha,sha256=Sha(FileAt("saved.dwg")),job_sha256=Sha(path),
     module_sha256=Sha(typeof(NativeGrid).Assembly.Location),pid=Process.GetCurrentProcess().Id,rows});
  }catch(System.Exception ex){Atomic("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}
