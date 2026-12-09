// Reuse CXNATIVEDIMENDPOINTREPAIR's native g2/g3 adjustment; caller supplies exact endpoints.
using System;using System.Linq;using System.Collections.Generic;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
public class NativeDimensionEndpointsV1 {
 public class Edit {public string handle,layout,layer;public double[][] expected_grips;public double[] grip2,grip3;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=50000000};
 static void Need(bool v,string s){if(!v)throw new InvalidOperationException(s);}
 static Point3d P(double[] p){Need(p!=null&&p.Length==3&&p.All(v=>!Double.IsNaN(v)&&!Double.IsInfinity(v)),"FINITE_DIMENSION_POINT_REQUIRED");return new Point3d(p[0],p[1],p[2]);}
 static GripDataCollection Grips(Entity e){var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);return g;}
 static Point3d[] Points(Entity e){return Grips(e).Cast<GripData>().Select(g=>g.GripPoint).ToArray();}
 // Measured 8-grip straight topology: source moves project onto the dimension line;
 // text follows the projected midpoint; the three linked extension controls follow sources.
 public static Point3d[] LinkedPoints(Point3d[] p,Point3d a,Point3d b){
  Need(p.Length==8&&p[0].DistanceTo(p[1])>1e-7,"EIGHT_GRIP_STRAIGHT_DIMENSION_REQUIRED");var u=(p[1]-p[0]).GetNormal();
  Need(Math.Abs((p[2]-p[0]).DotProduct(u))<1e-7&&Math.Abs((p[3]-p[1]).DotProduct(u))<1e-7&&(p[3]-p[2]).CrossProduct(u).Length<1e-7,"DIMENSION_SOURCE_PROJECTION_TOPOLOGY");
  Need(Math.Abs((p[5]-p[2]).DotProduct(u))<1e-7&&Math.Abs((p[7]-p[3]).DotProduct(u))<1e-7&&(p[7]-p[5]).CrossProduct(u).Length<1e-7&&p[6].DistanceTo(p[5]+(p[7]-p[5])*.5)<1e-7,"DIMENSION_LINKED_EXTENSION_TOPOLOGY");
  Need((b-a).CrossProduct(u).Length<1e-7&&(b-a).DotProduct(u)>1e-7,"DIMENSION_TARGET_DIRECTION_CHANGED");
  var da=a-p[2];var db=b-p[3];return new[]{p[0]+u*da.DotProduct(u),p[1]+u*db.DotProduct(u),a,b,p[4]+u*((da+db).DotProduct(u)*.5),p[5]+da,p[6]+(da+db)*.5,p[7]+db};
 }
 static string Content(Entity e){var v=J.Deserialize<Dictionary<string,object>>(J.Serialize(NativeDimensionStateV1.Read(e,new Vector3d(0,0,0))));v.Remove("grips");return J.Serialize(v);}
 static string Style(Entity e){return J.Serialize(new{owner=e.OwnerId.Handle.ToString(),layer=e.Layer,color=e.Color.ToString(),linetype=e.Linetype,ltscale=e.LinetypeScale,lineweight=(int)e.LineWeight,visible=e.Visible});}
 static Entity Target(Transaction tr,Database db,Edit i){var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(i.handle,16)),0),OpenMode.ForRead);Need(e.GetRXClass().Name=="TDbDimension2"&&e.Layer==i.layer&&e.OwnerId==BoundCadEditsV1.Space(tr,db,i.layout),"EXACT_DIMENSION_IDENTITY_CHANGED");return e;}
 public static object Apply(Database db,Edit[] edits,Action mutate){
  Need(edits!=null&&edits.Length>0&&edits.All(i=>i!=null&&!String.IsNullOrEmpty(i.handle))&&edits.Select(i=>i.handle.ToUpperInvariant()).Distinct().Count()==edits.Length,"UNIQUE_DIMENSION_TARGETS_REQUIRED");
  var selected=new HashSet<string>(edits.Select(i=>i.handle),StringComparer.OrdinalIgnoreCase);var touched=new HashSet<string>();
  ObjectEventHandler modified=(s,a)=>{if(a.DBObject is Entity&&!selected.Contains(a.DBObject.Handle.ToString()))touched.Add(a.DBObject.Handle.ToString());};
  ObjectErasedEventHandler erased=(s,a)=>{if(a.Erased&&a.DBObject is Entity)touched.Add(a.DBObject.Handle.ToString());};
  var rows=new List<object>();var prior=HostApplicationServices.WorkingDatabase;HostApplicationServices.WorkingDatabase=db;
  try{using(var tr=db.TransactionManager.StartTransaction()){
   foreach(var i in edits){var g=Points(Target(tr,db,i));Need(i.expected_grips!=null&&g.Length==i.expected_grips.Length,"DIMENSION_GRIP_COUNT_CHANGED");for(int k=0;k<g.Length;k++)Need(g[k].DistanceTo(P(i.expected_grips[k]))<1e-7,"EXPECTED_DIMENSION_GRIP_CHANGED");LinkedPoints(g,P(i.grip2),P(i.grip3));}
   db.ObjectModified+=modified;db.ObjectAppended+=modified;db.ObjectErased+=erased;
   try{foreach(var i in edits){var e=Target(tr,db,i);var before=NativeDimensionStateV1.Read(e,new Vector3d(0,0,0));var points=Points(e);var content=Content(e);var style=Style(e);var a=P(i.grip2);var b=P(i.grip3);int iterations=0;
    mutate();e.UpgradeOpen();
    // Refresh native GripData after every move; coupled source grips may need convergence.
    for(;iterations<16;iterations++){
     var g=Grips(e);Need(g.Count==points.Length,"DIMENSION_TOPOLOGY_CHANGED");if(g[2].GripPoint.DistanceTo(a)>1e-7){e.MoveGripPointsAt(new GripDataCollection{g[2]},a-g[2].GripPoint,(MoveGripPointsFlags)0);e.RecordGraphicsModified(true);}
     g=Grips(e);Need(g.Count==points.Length,"DIMENSION_TOPOLOGY_CHANGED");if(g[3].GripPoint.DistanceTo(b)>1e-7){e.MoveGripPointsAt(new GripDataCollection{g[3]},b-g[3].GripPoint,(MoveGripPointsFlags)0);e.RecordGraphicsModified(true);}
     g=Grips(e);Need(g.Count==points.Length,"DIMENSION_TOPOLOGY_CHANGED");if(g[2].GripPoint.DistanceTo(a)<1e-7&&g[3].GripPoint.DistanceTo(b)<1e-7){iterations++;break;}
    }
    var after=Points(e);Need(after.Length==points.Length&&after[2].DistanceTo(a)<1e-7&&after[3].DistanceTo(b)<1e-7,"DIMENSION_ENDPOINT_READBACK_FAILED");
    var linked=LinkedPoints(points,a,b);for(int k=0;k<points.Length;k++)Need(linked[k].DistanceTo(after[k])<1e-7,"DIMENSION_LINKED_GRIP_MISMATCH:"+k);
    Need(CadValueCompareV1.Json(content,Content(e))&&style==Style(e),"DIMENSION_TEXT_SCALE_OR_STYLE_CHANGED");
    rows.Add(new{handle=i.handle,before,after=NativeDimensionStateV1.Read(e,new Vector3d(0,0,0)),iterations,source_endpoints_exact=true,native_linked_grips_verified=true,dimension_line_normal_position_preserved=true,text_normal_position_preserved=true});
   }Need(touched.Count==0,"DIMENSION_UNSELECTED_ENTITY_CHANGED");tr.Commit();Need(touched.Count==0,"DIMENSION_UNSELECTED_ENTITY_CHANGED_ON_COMMIT");}
   finally{db.ObjectModified-=modified;db.ObjectAppended-=modified;db.ObjectErased-=erased;}
  }}finally{HostApplicationServices.WorkingDatabase=prior;}
  return new{operation="dimension_endpoints",dimensions=rows,unselected_entity_write_guard=true};
 }
 [CommandMethod("HLCADDIMENSIONENDPOINTSV2",CommandFlags.Session)]public void Run(){new BoundCadEditsV1().Run();}
}
