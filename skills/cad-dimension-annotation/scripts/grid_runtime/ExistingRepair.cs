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
  public bool read_trees;
 }
 public sealed class ExistingChange {
  public string kind, key, text, chain;
  public double[] delta;
  public double[][] old, merged;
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
 [CommandMethod("CADREPAIRREAD")]
 public void ReadExisting(){
  var db=App.DocumentManager.MdiActiveDocument.Database;
  try{
   var s=Scope(db);var rows=new List<object>();var refs=new List<object>();var views=new List<object>();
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
      views.Add(new{h=v.Handle.ToString(),v.Width,v.Height,v.CustomScale,v.TwistAngle,
         view=v.ViewCenter.ToArray(),target=V(v.ViewTarget),direction=v.ViewDirection.ToArray(),
         frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(k=>((LayerTableRecord)tx.GetObject(k,OpenMode.ForRead)).Name).OrderBy(x=>x).ToArray()});
     }
    }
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
   Atomic("native.json",new{status="READ",sha256=s.sha,rows,refs,views,plots=s.sheets.Select(x=>new{code=x}).ToArray()});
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
   Need(s.retire.Contains(mark.retiredText)&&!s.protect.Contains(mark.chain)&&mark.merged.Length>=2,"Unexpected merge");
   var name=Convert.ToString(Get(label,"Text"));
   Need(name==mark.oldName,"Name changed "+name);
   var source=(Polyline)At(db,t,mark.chain,OpenMode.ForWrite);
   CheckEditable(t,db,source);Need(!source.Closed&&source.LayerId==label.LayerId&&pl.LayerId==label.LayerId,"Chain layer changed");
   var removed=At(db,t,mark.retiredText);
   var oldLine=At(db,t,mark.retiredLine)as Polyline;
   var oldChain=At(db,t,mark.retiredChain)as Polyline;
   Need(removed.GetRXClass().Name=="TDbText"&&Convert.ToString(Get(removed,"Text"))==mark.retiredName&&oldLine!=null&&oldChain!=null&&
        !oldChain.Closed&&!oldLine.Closed&&oldLine.NumberOfVertices==3,"Expected original annotation roots");
   var oldPts=new List<Point3d>();
   foreach(var path in new[]{source,oldChain}){
    for(int j=0;j<path.NumberOfVertices;j++){
     Need(Math.Abs(path.GetBulgeAt(j))<1e-8,"Arc chain held");
     oldPts.Add(path.GetPoint3dAt(j));
    }
   }
   Need(oldPts.Count==mark.merged.Length&&P(mark.merged[0]).DistanceTo(pl.GetPoint3dAt(0))<1e-6,"Merged group differs");
   foreach(var raw in mark.merged){
    var pt=P(raw);var ix=oldPts.FindIndex(q=>q.DistanceTo(pt)<1e-6);
    Need(ix>=0,"Unverified centre");oldPts.RemoveAt(ix);
   }
   foreach(var x in new Entity[]{removed,oldLine,oldChain}){
    CheckEditable(t,db,x);
    Need(x.LayerId==label.LayerId&&!s.protect.Contains(x.Handle.ToString())&&
      x.ObjectId!=pl.ObjectId&&x.ObjectId!=source.ObjectId&&x.ObjectId!=label.ObjectId,"Wrong retirement");
    x.UpgradeOpen();x.Erase();
   }
   while(source.NumberOfVertices>2)source.RemoveVertexAt(source.NumberOfVertices-1);
   for(int j=0;j<mark.merged.Length;j++){
    var p=new Point2d(mark.merged[j][0],mark.merged[j][1]);
    if(j<2)source.SetPointAt(j,p);else source.AddVertexAt(j,p,0,0,0);
   }
   source.RecordGraphicsModified(true);
  }
  var tip=pl.GetPoint3dAt(0);var first=pl.GetPoint3dAt(1)+delta;
  if(!String.IsNullOrEmpty(mark.chain)){
   var chain=At(db,t,mark.chain)as Polyline;
   Need(chain!=null&&chain.NumberOfVertices>=2&&!chain.Closed,"Chain not resolved");
   var atHead=tip.DistanceTo(chain.StartPoint)<1e-6;
   Need(atHead||tip.DistanceTo(chain.EndPoint)<1e-6,"Not a group endpoint");
   var adjacent=chain.GetPoint3dAt(atHead?1:chain.NumberOfVertices-2);
   Need((adjacent-tip).GetAngleTo(first-tip)>=Math.PI/2-1e-9,"Acute chain join");
  }
  pl.UpgradeOpen();label.UpgradeOpen();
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
    foreach(var mark in job.marks){
     Need(touched.Add(mark.key),"Duplicate root");
     if(mark.kind=="tick"){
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
