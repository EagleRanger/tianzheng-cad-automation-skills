using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Collections.Generic;
using System.Diagnostics;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
[assembly:CommandClass(typeof(LayoutEdits))]
public class LayoutEdits{
 [CommandMethod("GRIDSCAN")]
 public void Read(){new NativeGrid().Survey();NativeGrid.ReadBound();}
 [CommandMethod("GRIDWRITE")]
 public void Write(){NativeGrid.Refine();}
}
public partial class River {
 public static object Replace(Database db,Transaction t,Mark m){
   var lt=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);
   var ts=(TextStyleTable)t.GetObject(db.TextStyleTableId,OpenMode.ForRead);
   var vp=(Viewport)t.GetObject(Id(db,m.vp),OpenMode.ForRead);
   var b=(BlockTableRecord)t.GetObject(vp.OwnerId,OpenMode.ForRead);
   var old=b.Cast<ObjectId>().Select(id=>t.GetObject(id,OpenMode.ForRead)as BlockReference).SingleOrDefault(r=>r!=null&&r.Layer==Layer&&Code(r)==Key(m));
   Check(old!=null&&old.AttributeCollection.Count==1&&((AttributeReference)t.GetObject(old.AttributeCollection[0],OpenMode.ForRead)).TextString==m.river,"river identity changed");
   return PutMark(db,t,m,vp,lt[Layer],ts["_TCH_DIM"],true);
 }
 public static object Info(Transaction t,Entity e,string layout){return ReadMark(t,e,layout);}
}
public partial class NativeGrid {
 public class Delta{
   public string kind,h,layer,donor,axis,ownerVp;
   public int segment;
   public double[] a,b,guide,text;
   public double scale,height,maxInk;
   public string[] handles;
   public double[][] before;
   public double[] knee,tail,center,mid;
   public double offset,normal,value,rotation,extensionLimit;
   public int color;
   public River.Mark symbol;
 }
 public class Revision{public string sha;public Delta[] marks;}
 public static void ReadBound(){
   var db=App.DocumentManager.MdiActiveDocument.Database;
   var straights=new List<object>();var output=new List<object>();var paper=new List<object>();var north=new List<object>();var hatch=new List<object>();
   using(var t=db.TransactionManager.StartTransaction()){
    foreach(DBDictionaryEntry de in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
     var ll=(Layout)t.GetObject(de.Value,OpenMode.ForRead);
     var space=(BlockTableRecord)t.GetObject(ll.BlockTableRecordId,OpenMode.ForRead);
     foreach(ObjectId id in space){
      var e=t.GetObject(id,OpenMode.ForRead)as Entity;if(e==null)continue;
      var y=e as AlignedDimension;
      if(y!=null){
        straights.Add(new{layout=ll.LayoutName,model=ll.ModelType,obj=ReadAnnotation(e),y.Dimscale,y.Dimdec,y.Dimlfac,y.Dimexe,y.Dimexo,y.Dimgap,y.Dimasz,y.Dimtxt,y.TextRotation,y.DimensionText,y.DimensionStyleName,y.Dimtad,y.Dimtih,y.Dimtoh,y.Dimtmove,y.Dimatfit,y.Dimtofl,y.Dimsoxd,y.Dimjust,y.Dimzin});
      }
      if(ll.ModelType){
       if(e.Layer=="01-广场"||e.Layer=="01-园建"){
        var lay=(LayerTableRecord)t.GetObject(e.LayerId,OpenMode.ForRead);
        output.Add(new{h=e.Handle.ToString(),e.Layer,e.ColorIndex,e.Linetype,weight=(int)e.LineWeight,layerACI=lay.Color.ColorIndex,lt=((LinetypeTableRecord)t.GetObject(lay.LinetypeObjectId,OpenMode.ForRead)).Name});
       }
       var h=e as Hatch;if(h!=null&&h.Associative&&h.PatternName=="ANSI31")hatch.Add(new{h=e.Handle.ToString(),e.Layer,e.ColorIndex,h.PatternName,h.PatternAngle,h.PatternScale,h.Area,ids=h.GetAssociatedObjectIds().Cast<ObjectId>().Select(ix=>ix.Handle.ToString()).ToArray()});
      }else if(e.Layer=="RV-FLOW")paper.Add(River.Info(t,e,ll.LayoutName));
      else if(e.GetRXClass().Name=="TDbSymbNorthThumb")north.Add(new{h=e.Handle.ToString(),g=Grips(e).Select(V).ToArray()});
     }
    }
   }
   Atomic("links.json",new{output,paper,north,hatch,straights,db.LineWeightDisplay});
 }
 static object TransferLinear(Database db,Transaction tr,Delta m){
    var ms=SymbolUtilityServices.GetBlockModelSpaceId(db);
    var model=(BlockTableRecord)tr.GetObject(ms,OpenMode.ForWrite);
    var vp=At(db,tr,m.ownerVp) as Viewport;
    var old=At(db,tr,m.h,OpenMode.ForWrite) as AlignedDimension;
    var refDim=At(db,tr,m.donor) as AlignedDimension;
    var line=At(db,tr,m.axis) as Polyline;
    Need(vp!=null && !vp.PerspectiveOn && vp.ViewDirection.GetNormal().IsEqualTo(Vector3d.ZAxis) && vp.Locked && Math.Abs(vp.CustomScale*m.scale-1)<1e-8,"unsupported paper projection");
    Need(old!=null&&old.OwnerId==vp.OwnerId&&old.OwnerId!=ms&&old.Visible&&String.IsNullOrEmpty(old.DimensionText),"old mark is not a measured paper dimension");
    Need(refDim!=null && refDim.OwnerId==ms && refDim.Layer==m.layer && refDim.Visible && Math.Abs(refDim.Dimlfac-1000)<1e-6,"need a model dimension in metres");
    Need(line!=null&&line.OwnerId==ms&&line.GetSegmentType(m.segment)==SegmentType.Line,"expected finite straight");
    var a=P(m.a);var b=P(m.b);var edge=line.GetLineSegmentAt(m.segment);
    Need(a.DistanceTo(edge.StartPoint)<1e-6&&b.DistanceTo(edge.EndPoint)<1e-6,"segment changed");
    var p=vp.CenterPoint+(a-vp.ViewTarget).RotateBy(vp.TwistAngle,Vector3d.ZAxis)*vp.CustomScale;
    var q=vp.CenterPoint+(b-vp.ViewTarget).RotateBy(vp.TwistAngle,Vector3d.ZAxis)*vp.CustomScale;
    var shift=new Vector3d(vp.ViewCenter.X,vp.ViewCenter.Y,0)*vp.CustomScale;
    p-=shift;q-=shift;
    Need(Math.Min(old.XLine1Point.DistanceTo(p)+old.XLine2Point.DistanceTo(q),old.XLine2Point.DistanceTo(p)+old.XLine1Point.DistanceTo(q))<1e-4&&Math.Abs(old.Measurement-m.value)<1e-4,"paper witnesses do not coincide");
    var dim=(AlignedDimension)refDim.Clone();
    dim.XLine1Point=a;dim.XLine2Point=b;dim.DimLinePoint=P(m.guide);dim.DimensionText="";
    dim.Dimscale=1;dim.Dimdec=0;dim.Dimlfac=1000;
    dim.Dimexo=3*m.scale;dim.Dimexe=2.5*m.scale;dim.Dimgap=.4*m.scale;dim.Dimasz=1.6*m.scale;
    dim.Dimtxt=m.height*m.scale;dim.Dimtad=1;dim.Dimtih=false;dim.Dimtoh=false;
    dim.Dimtmove=2;dim.UsingDefaultTextPosition=false;dim.TextRotation=m.rotation;
    dim.TextPosition=P(m.text);dim.DimLinePoint=P(m.guide);
    Add(tr,model,dim);dim.RecomputeDimensionBlock(true);
    // Keep the automatic <> field and the glyph height. Tight tracking can
    // join digits, so test proportional widths on this mark only.
    var sample=new List<double>();var fit="";double span=0;
    if(m.maxInk>0){
      var mtx=Matrix3d.Rotation(-m.rotation,Vector3d.ZAxis,Point3d.Origin);
      double best=0;
      foreach(var code in new[]{"","0.92","0.87","0.84","0.81","0.79","0.77","0.75","0.73","0.70","0.66","0.63","0.60","0.58","0.56"}){
         dim.DimensionText=code==""?"":@"{\W"+code+";<>}";
         dim.TextPosition=P(m.text);dim.DimLinePoint=P(m.guide);dim.RecomputeDimensionBlock(true);
         var ink=new List<Ink>();Find(dim,0,mtx,ink);
         var glyph=ink.Single();
         Need(Math.Abs(glyph.h/m.scale-m.height)<.001 && glyph.text.Trim()==Math.Round(m.value).ToString("0"),"font height or measurement changed");
         var width=(glyph.extent.MaxPoint.X-glyph.extent.MinPoint.X)/m.scale;
         if(span==0)span=width;
         sample.Add(width);
         if(width<=m.maxInk&&width>=.74*span&&width>best){best=width;fit=dim.DimensionText;break;}
      }
      Need(best>0,"no native label width fits "+String.Join(",",sample));
      dim.DimensionText=fit;dim.TextPosition=P(m.text);dim.DimLinePoint=P(m.guide);dim.RecomputeDimensionBlock(true);
    }
    Need(dim.TextPosition.DistanceTo(P(m.text))<1e-5&&Math.Abs(dim.Measurement-m.value)<1e-4,"linear mark lost position or length");
    old.Erase();
    return new{m.kind,m.h,fit,sample,new_handle=dim.Handle.ToString(),m.axis,m.segment,model=ReadAnnotation(dim)};
 }
 static void Border(Database db,Transaction t,Delta m){
    var ms=(BlockTableRecord)t.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
    var table=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);
    var lay=(LayerTableRecord)t.GetObject(table[m.layer],OpenMode.ForWrite);
    var objects=ms.Cast<ObjectId>().Select(id=>t.GetObject(id,OpenMode.ForRead)as Entity).Where(e=>e!=null&&e.LayerId==lay.ObjectId).ToArray();
    Need(lay.IsPlottable&&!lay.IsOff&&!lay.IsFrozen&&!lay.IsDependent&&!lay.IsLocked&&m.color>0&&m.color<256,"inactive physical layer");
    Need(objects.Length==m.handles.Length&&objects.All(e=>e is Polyline&&m.handles.Contains(e.Handle.ToString())),"mixed hatch/control layer requires separation");
    lay.Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,(short)m.color);
    lay.LinetypeObjectId=db.ContinuousLinetype;
    foreach(var e in objects){e.UpgradeOpen();e.ColorIndex=256;e.Linetype="ByLayer";e.RecordGraphicsModified(true);}
 }
 public static void Refine(){
  var doc=App.DocumentManager.MdiActiveDocument;var db=doc.Database;var timer=Stopwatch.StartNew();
  try{
   while(!File.Exists(FileAt("job.json"))){if(timer.Elapsed.TotalSeconds>175||File.Exists(FileAt("stop")))return;Thread.Sleep(100);}
   var job=J.Deserialize<Revision>(File.ReadAllText(FileAt("job.json")));
   Need(job.sha==Sha(doc.Name)&&job.sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA")&&Path.GetFullPath(doc.Name).Equals(Path.GetFullPath(FileAt("input.dwg")),StringComparison.OrdinalIgnoreCase),"stale base");
   var log=new List<object>();var done=new HashSet<string>();
   using(var t=db.TransactionManager.StartTransaction()){
    foreach(var m in job.marks){
     Need(done.Add(m.h),"repeated root");
     if(m.kind=="paper_linear"){log.Add(TransferLinear(db,t,m));continue;}
     if(m.kind=="river"){log.Add(River.Replace(db,t,m.symbol));continue;}
     if(m.kind=="plaza"){Border(db,t,m);log.Add(new{m.kind,m.handles});continue;}
     var e=At(db,t,m.h,OpenMode.ForWrite);var g=Grips(e);
     Need(e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(db)&&e.Layer==m.layer&&g.Length==m.before.Length && g.Zip(m.before,(p,q)=>Flat(p).DistanceTo(P(q))).Max()<1e-5,"source changed "+m.h);
     if(m.kind=="shared_arc"){
      var ad=e as Point3AngularDimension;
      Need(ad!=null?Math.Abs(ad.Measurement-m.value)<1e-7:
        e.GetRXClass().Name=="TDbRadiusDim"&&g.Length==4&&Math.Abs(g[0].DistanceTo(g[2])-m.value)<1e-5,"expected plaza dimension");
      var road=At(db,t,m.axis) as Polyline;
      Need(road!=null&&road.GetSegmentType(m.segment)==SegmentType.Arc&&m.handles.Length==3,"road support lost");
      foreach(string k in m.handles){
        var keeper=At(db,t,k);
        Need(keeper.Visible&&keeper.OwnerId==e.OwnerId&&keeper.LayerId==e.LayerId&&
            !job.marks.Any(o=>o.kind=="shared_arc"&&o.h==k),"cannot discard road support");
      }
      log.Add(new{m.kind,m.h,m.handles,m.axis,m.segment,pre=ReadAnnotation(e)});
      e.Erase();continue;
     }
     if(m.kind=="flip_radius"||m.kind=="radius_end"){
      Need(e.GetRXClass().Name=="TDbRadiusDim"&&g.Length==4&&Math.Abs(g[0].DistanceTo(g[2])-m.value)<1e-5,"radius source");
      if(m.kind=="radius_end" && Math.Abs(m.rotation)>1e-12)e.TransformBy(Matrix3d.Rotation(m.rotation,Vector3d.ZAxis,g[0]));
      var arrow=Grips(e)[2];
      if(m.kind=="radius_end")Need(Flat(arrow).DistanceTo(P(m.mid))<1e-5,"arrow outside planned station");
      var foot=P(m.tail);var u=(foot-arrow).GetNormal();
      var v=new Vector3d(-u.Y,u.X,0);var L=arrow.DistanceTo(foot);
      Need((arrow-g[0]).GetNormal().CrossProduct(u).Length<1e-6,"not radial");
      if(Grips(e)[1].DistanceTo(foot)>1e-6)Move(e,1,foot);
      for(int i=0;i<4;i++){
        var ink=RadiusInk(e,arrow,u);
        var dx=L-ink.extent.MaxPoint.X;
        var dy=m.normal>0?.18*ink.h-ink.extent.MinPoint.Y:-.18*ink.h-ink.extent.MaxPoint.Y;
        if(Math.Max(Math.Abs(dx),Math.Abs(dy))<.01*ink.h)break;
        Move(e,3,Grips(e)[3]+u*dx+v*dy);
      }
      var end=Grips(e);var label=RadiusInk(e,arrow,u);
      Need(end[0].DistanceTo(g[0])<1e-5&&end[2].DistanceTo(arrow)<1e-5&&end[1].DistanceTo(foot)<1e-5&&
       Math.Abs(label.extent.MaxPoint.X-L)<.1*label.h&&label.extent.MinPoint.X>0,"misaligned radius");
     }else if(m.kind=="coordinate"){
      Need(e.GetRXClass().Name=="TDbSymbCoord"&&g.Length==3,"wrong coordinate type");
      double x=Convert.ToDouble(Get(e,"XValue")),y=Convert.ToDouble(Get(e,"YValue"));
      Move(e,1,P(m.knee));Move(e,2,P(m.tail));var z=Grips(e);
      Need(z[0].DistanceTo(g[0])<1e-6&&z[1].DistanceTo(P(m.knee))<.00005&&z[2].DistanceTo(P(m.tail))<.00005&&Math.Abs(Convert.ToDouble(Get(e,"XValue"))-x)<1e-6&&Math.Abs(Convert.ToDouble(Get(e,"YValue"))-y)<1e-6,"coordinate draft changed");
      Need((z[0]-z[1]).GetNormal().DotProduct((z[2]-z[1]).GetNormal())<1e-6,"acute turn");
     }else if(m.kind=="radius"){
      Need(e.GetRXClass().Name=="TDbRadiusDim"&&g.Length==4&&Math.Abs(g[0].DistanceTo(g[2])-m.value)<1e-5,"radius changed");
      var mat=Matrix3d.Rotation(m.rotation,Vector3d.ZAxis,g[0]);
      e.TransformBy(mat);var z=Grips(e);
      Need(Flat(z[2]).DistanceTo(P(m.mid))<.00001&&z.Zip(g,(u,w)=>u.DistanceTo(w.TransformBy(mat))).Max()<.0001,"radius station off arc");
     }else if(m.kind=="angle"){
      var dim=e as Point3AngularDimension;Need(dim!=null && Math.Abs(dim.Measurement-m.value)<1e-7,"wrong angle");
      var c=dim.CenterPoint;var a=dim.XLine1Point;var b=dim.XLine2Point;
      var mid=((a-c).GetNormal()+(b-c).GetNormal()).GetNormal();
      var r=a.DistanceTo(c)+m.offset;
      Need(r>0&&r+m.normal>0&&Math.Abs(m.offset)>0&&Math.Abs(m.normal)>0,"bad radius");
      dim.Dimtmove=2;dim.UsingDefaultTextPosition=false;dim.Dimadec=2;dim.Dimazin=0;
      dim.ArcPoint=c+mid*r;dim.TextPosition=c+mid*(r+m.normal);dim.ArcPoint=c+mid*r;
      if(m.extensionLimit>0){
        Need(dim.Dimscale>0 && m.extensionLimit < Math.Abs(m.offset),"invalid extension cap");
        dim.Dimexe=Math.Min(dim.Dimexe,m.extensionLimit/dim.Dimscale);
      }
      dim.RecomputeDimensionBlock(true);
      Need(Math.Abs(dim.Measurement-m.value)<1e-6&&dim.XLine1Point.DistanceTo(a)<1e-6&&dim.XLine2Point.DistanceTo(b)<1e-6&&Math.Abs(dim.ArcPoint.DistanceTo(c)-r)<1e-5&&dim.TextPosition.DistanceTo(c+mid*(r+m.normal))<1e-5,"dimension changed sector "+m.h);
     }else throw new InvalidOperationException("unknown placement");
     e.RecordGraphicsModified(true);
     log.Add(new{m.kind,m.h,old=g.Select(V).ToArray(),now=Grips(e).Select(V).ToArray()});
    }
    t.Commit();
   }
   doc.Editor.Regen();db.LineWeightDisplay=false;string output=FileAt("saved.dwg");Need(!File.Exists(output),"protect existing output");db.SaveAs(output,DwgVersion.AC1032);
   Atomic("write.json",new{status="SAVED",input=job.sha,sha256=Sha(output),rows=log,module=Sha(typeof(NativeGrid).Assembly.Location)});
  }catch(System.Exception ex){Atomic("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}