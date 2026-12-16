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
public partial class NorthSheet {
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

 static GripDataCollection G(Entity e) {var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);return g;}
 static Point3d[] Grips(Entity e){return G(e).Cast<GripData>().Select(x=>x.GripPoint).ToArray();}
 static double[] Box(Entity e){
   try{var b=e.GeometricExtents;return new[]{b.MinPoint.X,b.MinPoint.Y,b.MaxPoint.X,b.MaxPoint.Y};}catch{return null;}
 }
 static void Parts(Entity e,List<object> parts,int level){
   if(level>5)return;
   var d=e as DBText;var m=e as MText;var c=e as Circle;
   if(c!=null){parts.Add(new{kind="circle",xy=P(c.Center),r=c.Radius,e.ColorIndex});return;}
   if(d!=null||m!=null){parts.Add(new{kind="text",text=d!=null?d.TextString:m.Text,box=Box(e),ht=d!=null?d.Height:m.TextHeight,pos=P(d!=null?d.Position:m.Location),e.ColorIndex});return;}
   if(e is Line||e is Polyline||e is Solid||e is Hatch||e is Curve) {parts.Add(new{kind=e.GetRXClass().Name,box=Box(e),e.ColorIndex});return;}
   if(e is Dimension){var dim=(Dimension)e;parts.Add(new{kind="dimension",angle=dim.Measurement,ht=dim.Dimtxt*dim.Dimscale,at=P(dim.TextPosition),text=dim.DimensionText});}
   var set=new DBObjectCollection();try{e.Explode(set);foreach(DBObject x in set)if(x is Entity)Parts((Entity)x,parts,level+1);}catch{}finally{foreach(DBObject x in set)x.Dispose();}
 }
 static object ReadOne(Entity e,string layout,Transaction t){
    string rx=e.GetRXClass().Name;var l=(LayerTableRecord)t.GetObject(e.LayerId,OpenMode.ForRead);
    var parts=new List<object>();double[][] gs=null;
    if(rx=="TDbSymbNorthThumb"||rx=="TDbDimension2"||rx=="AcDb3PointAngularDimension"){
       gs=Grips(e).Select(P).ToArray();Parts(e,parts,0);
    }
    var line=e as Line;if(line!=null)gs=new[]{P(line.StartPoint),P(line.EndPoint)};
    var v=e as Viewport;
    object vp=null;
    if(v!=null&&v.Number!=1&&v.Width>20)vp=new{pc=P(v.CenterPoint),v.Width,v.Height,v.TwistAngle,v.CustomScale,v.Locked,v.PerspectiveOn,v.NonRectClipOn,dir=v.ViewDirection.ToArray(),target=P(v.ViewTarget),center=v.ViewCenter.ToArray(),v.On,frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(x=>x.Handle.ToString()).OrderBy(x=>x).ToArray()};
    return new{h=H(e),rx,layout,layer=l.Name,e.Visible,e.ColorIndex,l.IsPlottable,l.IsOff,l.IsFrozen,box=Box(e),g=gs,parts,vp};
 }
 [CommandMethod("CADREPAIRREAD")]
 public void Read(){
   try{
    var db=App.DocumentManager.MdiActiveDocument.Database;
    var s=Scope(db);var rows=new List<object>();var errors=new List<object>();var model=new List<string>();
    using(var t=db.TransactionManager.StartTransaction()){
      foreach(DBDictionaryEntry ent in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
        var l=(Layout)t.GetObject(ent.Value,OpenMode.ForRead);
        var space=(BlockTableRecord)t.GetObject(l.BlockTableRecordId,OpenMode.ForRead);
        foreach(ObjectId id in space){
         if(l.ModelType){model.Add(id.Handle.ToString());continue;}
         var e=t.GetObject(id,OpenMode.ForRead)as Entity;
         if(e==null)continue;
         try{rows.Add(ReadOne(e,l.LayoutName,t));}catch(System.Exception err){errors.Add(new{h=H(e),rx=e.GetRXClass().Name,msg=err.Message});}
        }
      }
    }
    File.WriteAllLines(F("proof-select.txt"),s.sheets,System.Text.Encoding.ASCII);
    Send("native.json",new{status="READ",sha256=s.sha,rows,errors,model,lwdisplay=db.LineWeightDisplay,plots=s.sheets.Select(z=>new{code=z})});
   }catch(System.Exception ex){Send("native.json",new{status="FAILED",error=ex.ToString()});}
 }

 public class Mark {public string code,vp,h,angle,axis;public double dx,dy;public double[] word;public double[][] before;}
 public class Job {public string sha;public Mark[] marks;}
 static ObjectId Id(Database db,string h){return db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0);}
 static Entity Edit(Transaction t,Database db,string h){
   return (Entity)t.GetObject(Id(db,h),OpenMode.ForWrite);
 }
 static Point3d Point(double[] v){return new Point3d(v[0],v[1],0);}
 static void RestoreWord(Entity e,Point3d target){
    var data=G(e);
    Check(data.Count==3,"unknown north grips");
    var sel=new GripDataCollection();sel.Add(data[2]);
    e.MoveGripPointsAt(sel,target-data[2].GripPoint,(MoveGripPointsFlags)0);e.RecordGraphicsModified(true);
 }
 [CommandMethod("CADREPAIRWRITE")]
 public void Write(){
   try{
     var db=App.DocumentManager.MdiActiveDocument.Database;var req=Scope(db);
     var start=DateTime.UtcNow;
     while(!File.Exists(F("job.json"))){if(File.Exists(F("stop"))||(DateTime.UtcNow-start).TotalSeconds>135)return;System.Threading.Thread.Sleep(120);}
     var job=js.Deserialize<Job>(File.ReadAllText(F("job.json")));
     Check(job.sha==req.sha&&!File.Exists(F("saved.dwg"))&&job.marks.Length>0,"invalid north edit");
     var touched=new HashSet<string>();var log=new List<object>();
     using(var t=db.TransactionManager.StartTransaction()){
      foreach(var m in job.marks){
        Check(req.sheets.Contains(m.code)&&touched.Add(m.h),"unbound or repeated sheet symbol");
        var e=Edit(t,db,m.h);var g=Grips(e);
        var vp=(Viewport)t.GetObject(Id(db,m.vp),OpenMode.ForRead);
        Check(vp.OwnerId==e.OwnerId && vp.On && vp.Locked && !vp.PerspectiveOn && !vp.NonRectClipOn && vp.ViewDirection.IsEqualTo(Vector3d.ZAxis),"invalid projection");
        Check(e.GetRXClass().Name=="TDbSymbNorthThumb"&&g.Length==3&&m.before.Length==3&&g.Zip(m.before,(p,q)=>p.DistanceTo(Point(q))).Max()<1e-6,"north changed");
        var direction=Vector3d.YAxis.RotateBy(vp.TwistAngle,Vector3d.ZAxis);
        Check((direction-(g[1]-g[0]).GetNormal()).Length<1e-6,"wrong bearing");
        bool rot=(direction-Vector3d.YAxis).Length>1e-6;
        Check(rot==(!String.IsNullOrEmpty(m.angle)&&!String.IsNullOrEmpty(m.axis)),"wrong companion pair");
        Vector3d delta=new Vector3d(m.dx,m.dy,0);
        if(rot){
          Check(touched.Add(m.angle)&&touched.Add(m.axis),"duplicate angle");
          var dim=Edit(t,db,m.angle);var ln=Edit(t,db,m.axis)as Line;
          Check(ln!=null&&dim.GetRXClass().Name=="TDbDimension2"&&ln.OwnerId==e.OwnerId&&dim.OwnerId==e.OwnerId&&ln.Layer==dim.Layer,"wrong companion types");
          var d=Grips(dim);
          Check(d.Length==5&&Math.Min(ln.StartPoint.DistanceTo(g[0]),ln.EndPoint.DistanceTo(g[0]))<1e-5,"unrelated angle assembly");
          dim.TransformBy(Matrix3d.Displacement(delta));ln.TransformBy(Matrix3d.Displacement(delta));
          Check(Grips(dim).Zip(d,(p,q)=>p.DistanceTo(q+delta)).Max()<1e-5,"angle or extension changed");
          dim.RecordGraphicsModified(true);ln.RecordGraphicsModified(true);
        }
        if(m.word!=null)RestoreWord(e,Point(m.word));
        e.TransformBy(Matrix3d.Displacement(delta));e.RecordGraphicsModified(true);
        var after=Grips(e);Check(after[0].DistanceTo(g[0]+delta)<1e-5&&after[1].DistanceTo(g[1]+delta)<1e-5,"circle or tip drift");
        Check(after[2].DistanceTo((m.word==null?g[2]:Point(m.word))+delta)<1e-5,"word grip drift "+m.code);
        log.Add(new{m.h,m.code,m.vp,m.dx,m.dy,angle=m.angle,axis=m.axis,wordAdjusted=m.word!=null,after=after.Select(P).ToArray()});
      }
      t.Commit();
     }
     db.LineWeightDisplay=false;
     db.SaveAs(F("saved.dwg"),DwgVersion.Current);
     Send("write.json",new{status="SAVED",input=req.sha,sha256=Hash(F("saved.dwg")),rows=log,module=Hash(typeof(NorthSheet).Assembly.Location)});
   }catch(System.Exception ex){Send("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}
