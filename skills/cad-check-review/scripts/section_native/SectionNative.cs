using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Linq;
using System.Diagnostics;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
[assembly:CommandClass(typeof(SectionCommands))]
public class SectionCommands{
 [CommandMethod("CADREPAIRREAD")]public void Scan(){NativeGrid.SectionRead();}
 [CommandMethod("CADREPAIRWRITE")]public void Make(){NativeGrid.SectionWrite();}
}
public partial class NativeGrid{
 public class SectionRequest{
   public string sha,plan_view,section_view,cut;
   public string[] sheets,roles,controls,replace;public string layer;
 }
 static SectionRequest SectionScope(Database db){
    Need(Sha(FileAt("existing.json"))==Environment.GetEnvironmentVariable("CAD_REPAIR_SCOPE"),"scope changed");
    var m=J.Deserialize<SectionRequest>(File.ReadAllText(FileAt("existing.json")));
    Need(m.sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA")&&Sha(db.Filename)==m.sha&&
      String.Equals(Path.GetFullPath(FileAt("input.dwg")),Path.GetFullPath(db.Filename),StringComparison.OrdinalIgnoreCase),"isolated input only");
    return m;
 }
 static Point3d WorldOf(Viewport v, Point3d p){
    Need(v.On && v.Locked&&!v.NonRectClipOn&&!v.PerspectiveOn&&v.CustomScale>0&&v.ViewDirection.GetNormal().IsEqualTo(Vector3d.ZAxis),"unsupported viewport");
    var w=(p-v.CenterPoint)/v.CustomScale+new Vector3d(v.ViewCenter.X,v.ViewCenter.Y,0);
    return v.ViewTarget+w.RotateBy(-v.TwistAngle,Vector3d.ZAxis);
 }
 static object Camera(Viewport v){
   return new{h=v.Handle.ToString(),v.Width,v.Height,v.CustomScale,v.TwistAngle,center=V(v.CenterPoint),target=V(v.ViewTarget),view=v.ViewCenter.ToArray(),mid=V(WorldOf(v,v.CenterPoint)),v.Locked,v.On};
 }
 static object Examine(Transaction t,Entity a){
    var rx=a.GetRXClass().Name;
    object geometry=null;
    var ln=a as Line;var poly=a as Polyline;var br=a as BlockReference;var ht=a as Hatch;var txt=a as DBText;
    if(ln!=null)geometry=new{p=new[]{V(ln.StartPoint),V(ln.EndPoint)}};
    if(poly!=null)geometry=new{closed=poly.Closed,verts=Enumerable.Range(0,poly.NumberOfVertices).Select(i=>new[]{poly.GetPoint2dAt(i).X,poly.GetPoint2dAt(i).Y,poly.GetBulgeAt(i),poly.GetStartWidthAt(i),poly.GetEndWidthAt(i)}).ToArray()};
    if(br!=null)geometry=new{name=br.Name,ins=V(br.Position),scale=br.ScaleFactors.X,angle=br.Rotation};
    if(txt!=null)geometry=new{txt.TextString,txt.Height,txt.Rotation,txt.WidthFactor,pos=V(txt.Position)};
    if(ht!=null)geometry=new{ht.PatternName,ht.Associative,ht.NumberOfLoops,ht.PatternScale};
    var g=new Point3d[0];var children=new List<object>();
    bool special=rx.StartsWith("TDb")||rx.StartsWith("TDB")||a is Dimension;
    if(special||txt!=null||a is MText){
      if(special)g=Grips(a);
      Text(a,children,0);
    }
    var props=new Dictionary<string,object>();
    if(special)foreach(var k in new[]{"Text","Text1","Text2","UpText","DownText","Scale","Height","Value","DimStyle","Elevation","ElevValue","Style","Level","ScaleFactors"}){
      var z=Field(a,k);if(z is string||z is double||z is int||z is bool)props[k]=z;
    }
    var measurement=rx=="TDbDimension2"?DimRead(a):null;
    return new{measurement,h=a.Handle.ToString(),rx,a.Layer,a.Visible,a.ColorIndex,lt=a.Linetype,lts=a.LinetypeScale,lw=(int)a.LineWeight,b=B(a),geometry,g=g.Select(V).ToArray(),props,children};
 }
 public static void SectionRead(){
   var db=App.DocumentManager.MdiActiveDocument.Database;
   try{
     var req=SectionScope(db);var sources=new List<object>();var members=new List<object>();var control=new List<object>();
     using(var tr=db.TransactionManager.StartOpenCloseTransaction()){
       var pv=(Viewport)At(db,tr,req.plan_view);
       var sv=(Viewport)At(db,tr,req.section_view);
       var cut=At(db,tr,req.cut);
       Need(cut.GetRXClass().Name=="TDbSymbSection"&&cut.OwnerId==pv.OwnerId,"section reference must live on source layout");
       var gc=Grips(cut);Need(gc.Length>=4,"section direction missing");
       var a=WorldOf(pv,gc[2]);var z=WorldOf(pv,gc[3]);
       var sectionMid=WorldOf(sv,sv.CenterPoint);
       var width=sv.Width/sv.CustomScale;var height=sv.Height/sv.CustomScale;
       var ms=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
       var hidden=new HashSet<ObjectId>(sv.GetFrozenLayers().Cast<ObjectId>());
       foreach(ObjectId id in ms){
         var entity=tr.GetObject(id,OpenMode.ForRead) as Entity;
         if(entity==null)continue;
         var layer=(LayerTableRecord)tr.GetObject(entity.LayerId,OpenMode.ForRead);
         if(req.controls.Contains(entity.Handle.ToString()))control.Add(Examine(tr,entity));
         var bb=B(entity);
         if(bb==null)continue;
         if(req.roles.Contains(entity.Layer)&&entity is Polyline&&bb[0]<Math.Max(a.X,z.X)+2&&bb[2]>Math.Min(a.X,z.X)-2&&bb[1]<Math.Max(a.Y,z.Y)+2&&bb[3]>Math.Min(a.Y,z.Y)-2)sources.Add(Examine(tr,entity));
         if(hidden.Contains(entity.LayerId)||layer.IsOff||layer.IsFrozen||!layer.IsPlottable||!entity.Visible||layer.IsDependent)continue;
         if(bb[0]>sectionMid.X+width*.5||bb[2]<sectionMid.X-width*.5||bb[1]>sectionMid.Y+height*.5||bb[3]<sectionMid.Y-height*.5)continue;
         if(entity is RasterImage||entity is DBPoint)continue;
         if(entity is BlockReference && ((BlockTableRecord)tr.GetObject(((BlockReference)entity).BlockTableRecord,OpenMode.ForRead)).IsFromExternalReference)continue;
         members.Add(Examine(tr,entity));
       }
       File.WriteAllLines(FileAt("proof-select.txt"),req.sheets,System.Text.Encoding.ASCII);
       Atomic("native.json",new{status="READ",sha256=req.sha,plan=Camera(pv),section=Camera(sv),cut=Examine(tr,cut),start=V(a),end=V(z),members,sources,control,plots=req.sheets.Select(x=>new{code=x}),db.LineWeightDisplay});
     }
   }catch(System.Exception ex){Atomic("native.json",new{status="FAILED",error=ex.ToString()});}
 }
 public class WorkObj{
   public string id,kind,seed,label;
   public double[][] pts;
   public double size;
 }
 public class SectionJob{public string sha;public WorkObj[] marks;}
 static double[] DimRead(Entity obj){
   var c=new DBObjectCollection();
   try{
    obj.Explode(c);
    var v=c.Cast<DBObject>().OfType<Dimension>().ToList();
    Need(v.Count==1,"expected one native measured span");
    var d=v[0];Need(String.IsNullOrEmpty(d.DimensionText)||d.DimensionText=="<>","overridden native measurement");
    return new[]{d.Measurement,d.Dimtxt*d.Dimscale,d.Dimlfac};
   }finally{foreach(DBObject q in c)q.Dispose();}
 }
 static void Shift(Entity e,Point3d from,Point3d dest){
    if(from.DistanceTo(dest)>1e-9)e.TransformBy(Matrix3d.Displacement(dest-from));
 }
 static void Pin(Entity e,int index,Point3d dest){
    if(Flat(Grips(e)[index]).DistanceTo(dest)>.0000001)Move(e,index,dest);
 }
 static Entity PutSection(WorkObj m,Entity seed,Transaction tr,BlockTableRecord model){
   Entity obj=null;var pts=m.pts.Select(k=>P(k)).ToArray();
   var rx=seed.GetRXClass().Name;
   if(m.kind=="profile"){
      Need(seed is Polyline&&pts.Length>=2,"invalid contour source");
      var curve=new Polyline();
      curve.SetPropertiesFrom(seed);
      for(int i=0;i<pts.Length;i++){
       if(i!=0)Need(pts[i-1].DistanceTo(pts[i])>1e-7,"zero profile span "+m.id);
       curve.AddVertexAt(i,new Point2d(pts[i].X,pts[i].Y),0,0,0);
      }
      obj=curve;
   }else if(m.kind=="stroke"){
      Need(seed is Line&&pts.Length==2&&pts[0].DistanceTo(pts[1])>1e-7,"invalid line");
      obj=new Line(pts[0],pts[1]);obj.SetPropertiesFrom(seed);
   }else{
      obj=(Entity)seed.Clone();
   }
   obj.LayerId=seed.LayerId;obj.Visible=true;
   Add(tr,model,obj);
   if(m.kind=="distance"){
      Need(rx=="TDbDimension2"&&pts.Length==2&&pts[1].X>pts[0].X,"invalid measurement");
      var prev=Grips(obj);var txt=prev[4].Y-prev[2].Y;
      Shift(obj,prev[2],pts[0]);Pin(obj,3,pts[1]);Pin(obj,2,pts[0]);Pin(obj,0,pts[0]);Pin(obj,1,pts[1]);
      Pin(obj,4,pts[0]+(pts[1]-pts[0])*.5+new Vector3d(0,txt,0));
      var g=Grips(obj);
      for(int i=0;i<4;i++)Need(Flat(g[i]).DistanceTo(pts[i%2])<.00001,"witness moved "+m.id);
      var measured=DimRead(obj);
      Need(Math.Abs(measured[0]-1000*pts[0].DistanceTo(pts[1]))<.001,"wrong numeric length "+m.id);
   }else if(m.kind=="label"){
      Need(rx=="TDbText"&&m.label.Length>0,"text seed");
      if(Convert.ToString(Get(obj,"Text"))!=m.label)Set(obj,"Text",m.label);
      if(m.size>0){
        var ink=new List<Ink>();Find(obj,0,Matrix3d.Identity,ink);
        Need(ink.Count>0,"no label geometry");
        double low=ink.Min(q=>q.h);
        if(low<m.size-.000001){
          double sc=Convert.ToDouble(Get(obj,"Scale"));
          Set(obj,"Scale",sc*m.size/low);obj.RecordGraphicsModified(true);
        }
      }
      var box=obj.GeometricExtents;
      Shift(obj,new Point3d((box.MinPoint.X+box.MaxPoint.X)/2,(box.MinPoint.Y+box.MaxPoint.Y)/2,0),pts[0]);
   }else if(m.kind=="elevation"){
      Need(rx=="TDbSymbElevation","elevation seed");
      if(Convert.ToString(Get(obj,"Text"))!=m.label)Set(obj,"Text",m.label);
      Shift(obj,Grips(obj)[0],pts[0]);
      if(m.size>.0001)Pin(obj,4,Flat(Grips(obj)[4])+Vector3d.YAxis*m.size);
      Need(Flat(Grips(obj)[0]).DistanceTo(pts[0])<.000001,"misplaced spot");
   }else if(m.kind=="leader"){
      Need(rx=="TDbSymbMultiLeader","leader seed");
      if(Convert.ToString(Get(obj,"UpText"))!=m.label)Set(obj,"UpText",m.label);
      Shift(obj,Grips(obj)[2],pts[0]);
   }else if(m.kind=="symbol"){
      Need(obj is BlockReference,"block seed");
      var block=(BlockReference)obj;
      Shift(obj,block.Position,pts[0]);
   }else Need(m.kind=="profile"||m.kind=="stroke","unsupported section role");
   obj.RecordGraphicsModified(true);
   return obj;
 }
 public static void SectionWrite(){
   var doc=App.DocumentManager.MdiActiveDocument;var db=doc.Database;
   try{
    var req=SectionScope(db);
    var clock=Stopwatch.StartNew();
    while(!File.Exists(FileAt("job.json"))){if(clock.Elapsed.TotalSeconds>150||File.Exists(FileAt("stop")))return;Thread.Sleep(80);}
    var job=J.Deserialize<SectionJob>(File.ReadAllText(FileAt("job.json")));
    Need(job.sha==req.sha && job.marks.Length>0,"wrong input");
    var log=new List<object>();
    using(var t=db.TransactionManager.StartTransaction()){
      var ms=(BlockTableRecord)t.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
      var v=At(db,t,req.section_view)as Viewport;
      var center=WorldOf(v,v.CenterPoint);
      var accepted=new Dictionary<string,Entity>();
      Need(req.replace.Length>0 && req.replace.Length==req.replace.Distinct().Count(),"incomplete scope");
      foreach(var k in req.replace){
       var ent=At(db,t,k);
       var bounds=B(ent);
       Need(ent.OwnerId==ms.ObjectId&&ent.Layer==req.layer&&bounds!=null&&ent.Visible,"unsafe scope "+k);
       foreach(int i in new[]{0,2}) Need(Math.Abs(bounds[i]-center.X)<v.Width/v.CustomScale*.5&&Math.Abs(bounds[i+1]-center.Y)<v.Height/v.CustomScale*.5,"not fully in section "+k);
       accepted.Add(k,ent);
      }
      var done=new HashSet<string>();
      foreach(var mark in job.marks){
        Need(done.Add(mark.id)&&accepted.ContainsKey(mark.seed),"missing donor "+mark.id);
        var item=PutSection(mark,accepted[mark.seed],t,ms);
        var bounds=B(item);
        Need(bounds!=null&&Math.Max(Math.Abs(bounds[0]-center.X),Math.Abs(bounds[2]-center.X))<v.Width/v.CustomScale*.5&&Math.Max(Math.Abs(bounds[1]-center.Y),Math.Abs(bounds[3]-center.Y))<v.Height/v.CustomScale*.5,"clipped "+mark.id);
        log.Add(new{mark.id,mark.seed,mark.kind,h=item.Handle.ToString()});
      }
      foreach(var src in accepted.Values){src.UpgradeOpen();src.Erase();}
      t.Commit();
    }
    db.LineWeightDisplay=false;doc.Editor.Regen();
    var output=FileAt("saved.dwg");Need(!File.Exists(output),"existing result");
    db.SaveAs(output,DwgVersion.AC1032);
    Atomic("write.json",new{status="SAVED",input=req.sha,sha256=Sha(output),rows=log,retired=req.replace,module=Sha(typeof(NativeGrid).Assembly.Location)});
   }catch(System.Exception ex){Atomic("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}
