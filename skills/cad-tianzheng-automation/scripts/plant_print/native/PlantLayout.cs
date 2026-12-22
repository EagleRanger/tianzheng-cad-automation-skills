
using System;
using System.Linq;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
public partial class NativeGroundcoverCreateV1 {

 static void CheckAreaShape(Entity e){
   var g=AllGrips(e);var pieces=new DBObjectCollection();
   try{
    e.Explode(pieces);var ll=pieces.Cast<DBObject>().OfType<Line>().ToArray();
    Func<Line,int,bool> linked=(ln,ix)=>(ln.StartPoint.DistanceTo(g[0].GripPoint)<1e-6&&ln.EndPoint.DistanceTo(g[ix].GripPoint)<1e-6)||(ln.EndPoint.DistanceTo(g[0].GripPoint)<1e-6&&ln.StartPoint.DistanceTo(g[ix].GripPoint)<1e-6);
    Need(ll.Length==2&&ll.Any(a=>linked(a,1))&&ll.Any(a=>linked(a,2)),"Displaced shelf or leg");
    var dot=pieces.Cast<DBObject>().OfType<Polyline>().Single();
    var ex=dot.GeometricExtents;
    Need(dot.Closed&&dot.NumberOfVertices==2&&(ex.MinPoint+(ex.MaxPoint-ex.MinPoint)*.5).DistanceTo(g[2].GripPoint)<1e-6,"Missing leader dot");
    var words=DisplayTexts(e);Need(words.Count==3 && ((string)Prop(e,"DownText")).EndsWith("m^U2^U"),"Need plant, area and superscript");
   }finally{foreach(DBObject p in pieces)p.Dispose();}
 }
 public static object LayoutArea(Entity e, NativeGrid.ExistingChange m) {
    var g=AllGrips(e);
    Need(e.GetRXClass().Name=="TDbSymbMultiLeader"&&g.Count==5&&m.old.Length==5,"Expected original dual row");
    for(int j=0;j<5;j++)Need(g[j].GripPoint.DistanceTo(P(m.old[j]))<1e-6,"Source grips changed");
    string up=(string)Prop(e,"UpText"),down=(string)Prop(e,"DownText"),style=TextFormat(e);
    Need(up.Trim()==m.oldName&&down.Trim()==m.newName,"Different plant or quantity: "+up+" / "+down);
    var root=P(m.merged[0]);var knee=P(m.merged[1]);var end=P(m.merged[2]);
    var leg=root-knee;var axis=end-knee;
    var prev=g[1].GripPoint-g[0].GripPoint;
    Need(leg.Length>1e-4&&axis.Length>1e-4&&leg.DotProduct(axis)<1e-7,"Acute angle");
    Need(Math.Abs(prev.GetNormal().DotProduct(axis.GetNormal()))>1-1e-9,"Unexpected rotation");
    var id=e.ObjectId;
    e.UpgradeOpen();
    if(prev.DotProduct(axis)<0){
      Need(m.kind=="lawn"&&!string.IsNullOrEmpty(m.sourceKey),"Missing confirmed same-side template");
      var db=e.Database;
      var tx=db.TransactionManager.TopTransaction;
      var ms=(BlockTableRecord)tx.GetObject(e.OwnerId,OpenMode.ForWrite);
      var donor=tx.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(m.sourceKey,16)),0),OpenMode.ForRead) as Entity;
      Need(donor!=null && donor.LayerId==e.LayerId && donor.GetRXClass().Name==e.GetRXClass().Name,"Wrong shelf template");
      Need((string)Prop(donor,"UpText")==up && Math.Abs(Convert.ToDouble(Prop(donor,"Scale"))-Convert.ToDouble(Prop(e,"Scale")))<1e-8,"Different template");
      MoveTo(e,2,root);
      PlaceDual(tx,ms,donor,e,root,knee,end,up,down,1);
    }else{
      e.TransformBy(Matrix3d.Displacement(knee-AllGrips(e)[0].GripPoint));
      MoveTo(e,2,root); MoveTo(e,1,end);
    }
    e.RecordGraphicsModified(true);
    string content=up.Trim()+" "+down.Trim();
    bool inline=m.kind=="lawn";
    if(inline) {
      Put(e,"DownText","");Put(e,"UpText",content);e.RecordGraphicsModified(true);
      Need((string)Prop(e,"UpText")==content&&String.IsNullOrEmpty((string)Prop(e,"DownText")),"Inline not stored");
    }else{
      Need((string)Prop(e,"UpText")==up&&(string)Prop(e,"DownText")==down,"Content changed");
    }
    var final=AllGrips(e);
    Need(final.Count==(inline?4:5)&&final[0].GripPoint.DistanceTo(knee)<1e-6&&final[1].GripPoint.DistanceTo(end)<1e-6&&final[2].GripPoint.DistanceTo(root)<1e-6,"Shelf grip mismatch");
    Need(style==TextFormat(e)&&id==e.ObjectId,"Style or root changed");
    if(inline)Topology(e);else CheckAreaShape(e);
    if(!inline)return new{m.key,m.kind,up,down,margin=VerifyShelf(e)};
    var ink=new List<Extents3d>();
    var dir=axis.X<0?-axis:axis;
    InkParts(e,Matrix3d.Rotation(-Math.Atan2(dir.Y,dir.X),Vector3d.ZAxis,knee),ink,0);

    // A native leader can wrap just the exponent even though the whole label fits the shelf.
    var firstPass=ink.Select(bb=>new[]{bb.MinPoint.X-knee.X,bb.MinPoint.Y-knee.Y,bb.MaxPoint.X-knee.X,bb.MaxPoint.Y-knee.Y}).ToArray();
    bool corrected=false;
    if(ink.Count==3 && (ink[2].MinPoint.X < ink[1].MaxPoint.X ||
          ink[1].MinPoint.X <= ink[0].MaxPoint.X || ink[2].MinPoint.Y<=ink[1].MinPoint.Y)) {
      // Height is exposed as a rounded string. Preserve the actual derived height.
      double effective=Convert.ToDouble(J.Deserialize<Dictionary<string,object>>(DisplayTexts(e)[0].format)["height"]);
      Need(effective>0 && !Double.IsInfinity(effective),"Missing native body height");
      Put(e,"Height","3.0");Put(e,"Scale",effective/3.0);
      e.RecordGraphicsModified(true);
      MoveTo(e,0,knee); MoveTo(e,1,end); MoveTo(e,2,root);
      Put(e,"UpText",content);e.RecordGraphicsModified(true);
      ink.Clear();InkParts(e,Matrix3d.Rotation(-Math.Atan2(dir.Y,dir.X),Vector3d.ZAxis,knee),ink,0);
      Need(style==TextFormat(e),"Scale normalization changed effective style");
      corrected=true;
    }
    Need(ink.Count==3&&ink[2].MinPoint.X>=ink[1].MaxPoint.X && ink[2].MinPoint.Y>ink[1].MinPoint.Y && ink[1].MinPoint.X>ink[0].MaxPoint.X,"Superscript line wrap: "+J.Serialize(firstPass));
    double a=knee.X+Math.Min(0,axis.X<0?-axis.Length:axis.Length);
    var margin=new[]{ink.Min(x=>x.MinPoint.X)-a,a+axis.Length-ink.Max(x=>x.MaxPoint.X),ink.Min(x=>x.MinPoint.Y)-knee.Y};
    Need(ink.Count==3&&margin.Min()>0,"Ink outside shelf: "+string.Join(",",margin));
    return new{m.key,m.kind,content,margin,corrected,firstPass};
 }
}
