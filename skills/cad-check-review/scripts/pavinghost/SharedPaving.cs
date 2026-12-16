using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public partial class SharedPaving {
 static JavaScriptSerializer js=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
 static string Folder {get{return Environment.GetEnvironmentVariable("CAD_GRID_RUN");}}
 static string F(string n){return Path.Combine(Folder,n);}
 static string Hash(string name){using(var h=SHA256.Create())using(var s=new FileStream(name,FileMode.Open,FileAccess.Read,FileShare.ReadWrite)){return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}}
 static void Send(string file,object data){File.WriteAllText(F(file+".part"),js.Serialize(data));File.Move(F(file+".part"),F(file));}
 static void Check(bool b,string why){if(!b)throw new InvalidOperationException(why);}
 public class Request{public string[] sheets;public string sha;public double[][] boxes;public bool survey;}
 static Request Scope(Database db){
   Check(String.Equals(Path.GetFullPath(db.Filename),Path.GetFullPath(F("input.dwg")),StringComparison.OrdinalIgnoreCase),"private input only");
   var s=js.Deserialize<Request>(File.ReadAllText(F("existing.json")));
   Check(s.sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA")&&s.sha==Hash(db.Filename)&&Hash(F("existing.json"))==Environment.GetEnvironmentVariable("CAD_REPAIR_SCOPE"),"source mismatch");return s;}
 static double[] P(Point3d p){return new[]{p.X,p.Y};}
 static string H(DBObject x){return x.Handle.ToString();}

 static object Get(Entity e,string n){var o=e.AcadObject;return o.GetType().InvokeMember(n,System.Reflection.BindingFlags.GetProperty,null,o,null);}
 static void Set(Entity e,string n,string s){var o=e.AcadObject;o.GetType().InvokeMember(n,System.Reflection.BindingFlags.SetProperty,null,o,new object[]{s});}
 static double[][] Points(Polyline p){
    return Enumerable.Range(0,p.NumberOfVertices).Select(i=>new[]{p.GetPoint2dAt(i).X,p.GetPoint2dAt(i).Y,p.GetBulgeAt(i),p.GetStartWidthAt(i),p.GetEndWidthAt(i)}).ToArray();
 }
 static double[][] Extract(HatchLoop l){
    if(l.IsPolyline)return l.Polyline.Cast<BulgeVertex>().Select(a=>new[]{a.Vertex.X,a.Vertex.Y,a.Bulge}).ToArray();
    var vs=new List<double[]>();foreach(Curve2d a in l.Curves){
      var c=a as CircularArc2d;double b=0;
      if(c!=null){double t=(c.EndAngle-c.StartAngle)%(2*Math.PI);if(t<0)t+=Math.PI*2;b=(c.IsClockWise?-1:1)*Math.Tan(t/4);}
      else if(!(a is LineSegment2d))return new double[0][];
      vs.Add(new[]{a.StartPoint.X,a.StartPoint.Y,b});
    }return vs.ToArray();
 }
 static object ReadH(Hatch h){
    var loops=new List<object>();
    for(int i=0;i<h.NumberOfLoops;i++){
      var loop=h.GetLoopAt(i);
      loops.Add(new {kind=(int)loop.LoopType,poly=loop.IsPolyline,v=Extract(loop)});
    }
    return new {pattern=h.PatternName,angle=h.PatternAngle,scale=h.PatternScale,origin=new[]{h.Origin.X,h.Origin.Y},loops,assoc=h.Associative,links=(h.Associative?h.GetAssociatedObjectIds().Cast<ObjectId>():Enumerable.Empty<ObjectId>()).Where(i=>!i.IsNull).Select(i=>i.Handle.ToString()).ToArray()};
 }
 static object One(Entity e,Transaction tx){
   var p=e as Polyline;var hat=e as Hatch;var im=e as RasterImage;string rx=e.GetRXClass().Name;
   object data=null;double area=0;
   if(hat!=null){data=ReadH(hat);try{area=hat.Area;}catch{}}
   if(p!=null){data=new{v=Points(p),p.Closed,p.Elevation};if(p.Closed)area=p.Area;}
   if(im!=null){var or=im.Orientation;data=new{origin=P(or.Origin),u=or.Xaxis.ToArray(),v=or.Yaxis.ToArray(),source=((RasterImageDef)tx.GetObject(im.ImageDefId,OpenMode.ForRead)).SourceFileName};}
   if(rx=="TDbSymbMultiLeader")data=new{up=Get(e,"UpText"),down=Get(e,"DownText")};
   if(rx=="TDbRadiusDim"||rx=="AcDb3PointAngularDimension"||rx=="TDbSymbCoord"||rx=="TDbDimension2"){
     var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);data=g.Cast<GripData>().Select(k=>P(k.GripPoint)).ToArray();
   }
   var ex=e.GeometricExtents;var l=(LayerTableRecord)tx.GetObject(e.LayerId,OpenMode.ForRead);
   return new{lw=(int)e.LineWeight,lt=e.Linetype,layerLw=(int)l.LineWeight,layerLt=((LinetypeTableRecord)tx.GetObject(l.LinetypeObjectId,OpenMode.ForRead)).Name,layerColor=l.Color.ColorIndex,l.IsPlottable,l.IsFrozen,l.IsOff,h=H(e),rx,layer=e.Layer,e.Visible,e.ColorIndex,lo=P(ex.MinPoint),hi=P(ex.MaxPoint),area,data};
 }
 [CommandMethod("CADREPAIRREAD")]
 public void Read(){
  var db=App.DocumentManager.MdiActiveDocument.Database;
  try{
    var req=Scope(db);var members=new Dictionary<string,List<string>>();var viewLayers=new List<object>();var rows=new List<object>();var errors=new List<object>();string[] order=null;
    using(var tx=db.TransactionManager.StartTransaction()){
      var lt=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForRead);
      var standards=lt.Cast<ObjectId>().Select(id=>(LayerTableRecord)tx.GetObject(id,OpenMode.ForRead)).Where(l=>new[]{"01-园建","01-广场","01-道路中线","02-绿化-草本地被","A_N04_01-路沿石-压边"}.Contains(l.Name)).ToArray();
      foreach(DBDictionaryEntry ent in (DBDictionary)tx.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
       var ll=(Layout)tx.GetObject(ent.Value,OpenMode.ForRead);if(ll.ModelType)continue;
       foreach(ObjectId ix in (BlockTableRecord)tx.GetObject(ll.BlockTableRecordId,OpenMode.ForRead)){
        var vp=tx.GetObject(ix,OpenMode.ForRead)as Viewport;
        if(vp!=null&&vp.Number!=1&&vp.Width>20)viewLayers.Add(new{h=H(vp),overrides=standards.Select(l=>{var o=l.GetViewportOverrides(vp.ObjectId);return new{l.Name,color=o.IsColorOverridden?(int)o.Color.ColorIndex:-1,weight=o.IsLineWeightOverridden?(int)o.LineWeight:-99,lt=o.IsLinetypeOverridden};}).ToArray(),frozen=vp.GetFrozenLayers().Cast<ObjectId>().Select(x=>((LayerTableRecord)tx.GetObject(x,OpenMode.ForRead)).Name).OrderBy(s=>s).ToArray(),vp.TwistAngle,vp.CustomScale,vp.Locked,center=P(vp.CenterPoint),target=P(vp.ViewTarget)});
       }
      }
      var ms=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
      var draw=(DrawOrderTable)tx.GetObject(ms.DrawOrderTableId,OpenMode.ForRead);order=draw.GetFullDrawOrder(0).Cast<ObjectId>().Select(id=>id.Handle.ToString()).ToArray();
      foreach(ObjectId id in ms){
        var e=tx.GetObject(id,OpenMode.ForRead)as Entity;if(e==null)continue;
        if(!members.ContainsKey(e.Layer))members.Add(e.Layer,new List<string>());members[e.Layer].Add(H(e));
        try{
          var ex=e.GeometricExtents;
          if(!(e is Polyline)&&!(e is Hatch)&&!(e is RasterImage)&&e.GetRXClass().Name!="TDbSymbMultiLeader"&&!req.boxes.Any(b=>ex.MaxPoint.X>=b[0]&&ex.MaxPoint.Y>=b[1]&&ex.MinPoint.X<=b[2]&&ex.MinPoint.Y<=b[3]))continue;
          rows.Add(One(e,tx));
        }catch(System.Exception ex){errors.Add(new{h=H(e),rx=e.GetRXClass().Name,msg=ex.Message});}
      }
    }
    File.WriteAllLines(F("proof-select.txt"),req.sheets,System.Text.Encoding.ASCII);
    Send("native.json",new{status="READ",sha256=req.sha,rows,errors,order,members,viewLayers,lwdisplay=Convert.ToInt32(App.GetSystemVariable("LWDISPLAY")),sortents=App.GetSystemVariable("SORTENTS"),plots=req.sheets.Select(x=>new{code=x})});
  }catch(System.Exception e){Send("native.json",new{status="FAILED",error=e.ToString()});}
 }

 public class Item{
   public string h,layer,action,up,expected,pattern;
   public string[] links,hardscape,fills;public string[] planViews,paving,topLayers;
   public double area;public string roadLayer;public int roadColor;public string[] roadEdges;public Dictionary<string,string[]> boundaryGroups;
   public double[][] before,after;
 }
 public class Job{public string sha;public Item[] marks;}
 static ObjectId Id(Database db,string name){return db.GetObjectId(false,new Handle(Convert.ToInt64(name,16)),0);}
 const string Aux="00-绿化填充辅助边界-不打印";
 static bool Same(double[][] a,double[][] b){
   return a.Length==b.Length&&a.Zip(b,(u,v)=>u.Length==v.Length&&u.Zip(v,(i,j)=>Math.Abs(i-j)).Max()<1e-7).All(x=>x);
 }
 [CommandMethod("CADREPAIRWRITE")]
 public void Write(){
  try{
   var db=App.DocumentManager.MdiActiveDocument.Database;
   var req=Scope(db);var begin=DateTime.UtcNow;
   while(!File.Exists(F("job.json"))){if(File.Exists(F("stop"))||(DateTime.UtcNow-begin).TotalSeconds>135)return;System.Threading.Thread.Sleep(130);}
   var job=js.Deserialize<Job>(File.ReadAllText(F("job.json")));var ops=job.marks;
   Check(job.sha==req.sha&&!File.Exists(F("saved.dwg"))&&ops.Length>0&&ops.Select(x=>x.h).Distinct().Count()==ops.Length,"invalid scope");
   var audit=new List<object>();var ms=SymbolUtilityServices.GetBlockModelSpaceId(db);
   using(var tx=db.TransactionManager.StartTransaction()){
    var lt=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForRead);
    if(ops.Any(m=>m.action=="helper"||m.action=="shared_helper")){
      if(!lt.Has(Aux)){
        lt.UpgradeOpen();var layer=new LayerTableRecord{Name=Aux,IsPlottable=false,IsOff=true};
        lt.Add(layer);tx.AddNewlyCreatedDBObject(layer,true);
      }
      var target=(LayerTableRecord)tx.GetObject(lt[Aux],OpenMode.ForRead);Check(!target.IsPlottable&&target.IsOff,"auxiliary layer should be off and non-plot");
    }
    foreach(var m in ops.Where(q=>q.action!="display")){
     var e=(Entity)tx.GetObject(Id(db,m.h),OpenMode.ForRead);
     Check(e.OwnerId==ms&&e.Layer==m.layer,"wrong model owner or layer");
     var p=e as Polyline;
     if(p!=null){
       Check(p.Closed&&Same(Points(p),m.before),"closed source changed "+m.h);
       p.UpgradeOpen();
       if(m.action=="shared"||m.action=="shared_helper"){
        Check(m.after.Length>=3&&m.after.All(v=>v.Length==5)&&p.Normal.IsEqualTo(Vector3d.ZAxis),"need planar primitive");
        for(int i=p.NumberOfVertices-1;i>=m.after.Length;i--)p.RemoveVertexAt(i);
        for(int i=0;i<m.after.Length;i++){
          var v=m.after[i];var pt=new Point2d(v[0],v[1]);
          if(i<p.NumberOfVertices){p.SetPointAt(i,pt);p.SetBulgeAt(i,v[2]);p.SetStartWidthAt(i,v[3]);p.SetEndWidthAt(i,v[4]);}
          else p.AddVertexAt(i,pt,v[2],v[3],v[4]);
        }
        Check(Math.Abs(p.Area-m.area)<.00005&&Same(Points(p),m.after),"unexpected final boundary "+m.h);
       }
       if(m.action=="helper"||m.action=="shared_helper"){
        Check(m.links.Length>0,"unbound helper");
        foreach(var h in m.links){
         var hatch=(Hatch)tx.GetObject(Id(db,h),OpenMode.ForRead);
         Check(hatch.Associative&&hatch.GetAssociatedObjectIds().Cast<ObjectId>().Contains(p.ObjectId),"stale hatch link");
        }
        p.LayerId=lt[Aux];
       }else Check(m.action=="shared","unknown edit");
       p.RecordGraphicsModified(true);
     }else if(m.action=="area"){
       Check(e.GetRXClass().Name=="TDbSymbMultiLeader"&&Convert.ToString(Get(e,"UpText"))==m.expected,"leader changed");
       e.UpgradeOpen();Set(e,"UpText",m.up);e.RecordGraphicsModified(true);
     }else Check(m.action=="fill"&&e is Hatch,"unsupported entity");
     audit.Add(new{m.h,m.action});
    }
    tx.Commit();
   }
   using(var tx=db.TransactionManager.StartTransaction()){
    foreach(var m in ops.Where(m=>m.action=="fill")){
     var hatch=(Hatch)tx.GetObject(Id(db,m.h),OpenMode.ForWrite);
     Check(hatch.Associative&&hatch.NumberOfLoops==1&&m.links.Length==1&&hatch.PatternName==m.pattern,"do not replace island loops");
     var ids=hatch.GetAssociatedObjectIds();Check(ids.Count==1&&ids[0]==Id(db,m.links[0]),"lost association");
     var link=(Polyline)tx.GetObject(ids[0],OpenMode.ForRead);
     if(Math.Abs(hatch.Area-link.Area)>.00001){
       var flags=hatch.GetLoopAt(0).LoopType;
       hatch.Associative=false;hatch.RemoveLoopAt(0);hatch.Associative=true;hatch.AppendLoop(HatchLoopTypes.External,ids);
     }
     hatch.EvaluateHatch(true);hatch.RecordGraphicsModified(true);
     Check(Math.Abs(hatch.Area-m.area)<.00005&&hatch.Associative,"fill differs from linked edge "+m.h+" actual="+hatch.Area.ToString("R")+" expected="+m.area.ToString("R")+" live="+hatch.Associative+" linkarea="+link.Area.ToString("R"));
    }
    tx.Commit();
   }
   using(var tx=db.TransactionManager.StartTransaction()){
     var space=(BlockTableRecord)tx.GetObject(ms,OpenMode.ForRead);
     var draw=(DrawOrderTable)tx.GetObject(space.DrawOrderTableId,OpenMode.ForWrite);
     var order=draw.GetFullDrawOrder(0).Cast<ObjectId>().ToArray();
     var grouping=ops.Single(z=>z.action=="display");
     var lt=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForRead);
     if(grouping.planViews!=null&&grouping.paving!=null&&grouping.paving.Length>0){
       foreach(ObjectId key in space){
         var element=tx.GetObject(key,OpenMode.ForRead)as Entity;
         if(element!=null&&grouping.paving.Contains(element.Layer))Check(element is Hatch&&grouping.fills.Contains(H(element)),"mixed-use paving layer, isolate first");
       }
       foreach(string name in grouping.planViews){
         var vp=(Viewport)tx.GetObject(Id(db,name),OpenMode.ForRead);
         var ids=vp.GetFrozenLayers().Cast<ObjectId>().Where(id=>grouping.paving.Contains(((LayerTableRecord)tx.GetObject(id,OpenMode.ForRead)).Name)).ToArray();
         if(ids.Length>0){vp.UpgradeOpen();vp.ThawLayersInViewport(new ObjectIdCollection(ids).GetEnumerator());vp.RecordGraphicsModified(true);}
       }
     }
     var helper=new HashSet<ObjectId>(grouping.links.Select(k=>Id(db,k)));
     var hatchIds=new HashSet<ObjectId>(grouping.fills.Select(k=>Id(db,k)));
     var target=new HashSet<string>(grouping.topLayers,StringComparer.OrdinalIgnoreCase);
     var hard=new HashSet<ObjectId>();
     foreach(ObjectId id in space){
       var obj=tx.GetObject(id,OpenMode.ForRead)as Entity;
       if(obj!=null&&target.Contains(obj.Layer))hard.Add(id);
     }
     Check(hard.Count>0&&grouping.hardscape.All(s=>hard.Contains(Id(db,s))),"hardscape layer membership changed");
     Check(!helper.Overlaps(hard)&&!hatchIds.Overlaps(hard)&&!hatchIds.Overlaps(helper),"overlapping display roles");
     foreach(var id in helper){
       var e=tx.GetObject(id,OpenMode.ForRead)as Polyline;Check(e!=null&&e.Layer==Aux&&e.OwnerId==ms,"not a dedicated helper");
     }
     foreach(var id in hatchIds)Check(tx.GetObject(id,OpenMode.ForRead) is Hatch,"fill role");
     var road=new HashSet<ObjectId>();
     if(!String.IsNullOrEmpty(grouping.roadLayer)){
       var groups=grouping.boundaryGroups??new Dictionary<string,string[]>{{grouping.roadLayer,grouping.roadEdges}};
       foreach(var pair in groups) {
        var layer=pair.Key;var ids=new HashSet<ObjectId>();
        Check(target.Contains(layer)&&lt.Has(layer)&&grouping.roadColor>=1&&grouping.roadColor<=255,"missing physical layer");
        var rl=(LayerTableRecord)tx.GetObject(lt[layer],OpenMode.ForWrite);
        Check(!rl.IsDependent&&!rl.IsLocked&&rl.IsPlottable&&!rl.IsOff&&!rl.IsFrozen,"inactive layer");
        foreach(var key in hard)if(((Entity)tx.GetObject(key,OpenMode.ForRead)).LayerId==rl.ObjectId)ids.Add(key);
        Check(ids.Count>0&&ids.SetEquals(pair.Value.Select(s=>Id(db,s)))&&!road.Overlaps(ids),"boundary membership");
        road.UnionWith(ids);
        rl.Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,(short)grouping.roadColor);
        rl.LinetypeObjectId=db.ContinuousLinetype;
        foreach(ObjectId key in ids){
          var e=tx.GetObject(key,OpenMode.ForWrite) as Polyline;
          Check(e!=null,"mixed role on boundary layer");
          e.ColorIndex=256;e.Linetype="ByLayer";e.RecordGraphicsModified(true);
        }
        audit.Add(new{action="restore_road_style",layer=layer,color=grouping.roadColor,handles=pair.Value});
       }
       Check(road.SetEquals(grouping.roadEdges.Select(s=>Id(db,s))),"incomplete physical layers");
     }
     if(helper.Count>0)draw.MoveToBottom(new ObjectIdCollection(order.Where(id=>helper.Contains(id)).ToArray()));
     // One model-wide DRAWORDER operation, after every hatch and layer edit.
     var group=order.Where(id=>hard.Contains(id)).OrderBy(id=>road.Contains(id)?1:0).ToArray();
     Check(group.Length==hard.Count,"missing hardscape object");
     // MoveToTop retains the original relative order; the sorted argument alone is insufficient.
     draw.MoveToTop(new ObjectIdCollection(group));
     if(road.Count>0&&road.Count<group.Length)draw.SetRelativeDrawOrder(new ObjectIdCollection(group));
     if(road.Count>0) {
        var end=draw.GetFullDrawOrder(0).Cast<ObjectId>().Reverse().Take(road.Count);
        Check(road.SetEquals(end),"road must be above the coincident grey ring");
     }
     audit.Add(new{action="hardscape_top",passes=1,layers=grouping.topLayers,handles=group.Select(i=>i.Handle.ToString()).ToArray()});
     tx.Commit();
   }
   // Drawing display only. Leave lineweight, PL widths, CTB and plot flags untouched.
   var prev=App.GetSystemVariable("LWDISPLAY");
   db.LineWeightDisplay=false;
   Check(Convert.ToInt32(App.GetSystemVariable("LWDISPLAY"))==0,"unable to switch off LWDISPLAY");
   db.SaveAs(F("saved.dwg"),DwgVersion.Current);
   Send("write.json",new{status="SAVED",input=req.sha,sha256=Hash(F("saved.dwg")),rows=audit,priorDisplay=prev,lwdisplay=0,module=Hash(typeof(SharedPaving).Assembly.Location)});
  }catch(System.Exception ex){Send("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}
