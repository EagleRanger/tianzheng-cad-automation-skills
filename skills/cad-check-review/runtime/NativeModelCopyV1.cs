// Same-document native COPY by one WCS displacement. Caller selects the members.
using System;using System.Linq;using System.Collections.Generic;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
public class NativeModelCopyV1 {
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=50000000};
 static void Need(bool v,string s){if(!v)throw new InvalidOperationException(s);}
 public static object Shape(Entity e){return Shape(e,new Vector3d(0,0,0));}
 static object Shape(Entity e,Vector3d offset){var shape=new{type=e.GetRXClass().Name,layer=e.Layer,color=e.Color.ToString(),linetype=e.Linetype,ltscale=e.LinetypeScale,lineweight=(int)e.LineWeight,visible=e.Visible,pieces=e.GetRXClass().Name=="TDbDimension2"?NativeDimensionStateV1.Read(e,offset):NativeDetailsReadV2.Piece(e,0)};Need(!J.Serialize(shape).Contains("UNEXPANDED"),"COPY_SHAPE_UNAVAILABLE");return shape;}
 public static string Snapshot(Database db,string[] handles){var old=HostApplicationServices.WorkingDatabase;try{HostApplicationServices.WorkingDatabase=db;using(var tr=db.TransactionManager.StartTransaction())return J.Serialize(handles.Select(h=>new{handle=h,shape=Shape((Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),OpenMode.ForRead))}).ToArray());}finally{HostApplicationServices.WorkingDatabase=old;}}
 public static string[] Apply(Database db,BoundCadEditsV1.Target[] targets,double[] translation,Action mutate){
  Need(targets!=null&&targets.Length>0&&targets.All(t=>t!=null)&&targets.Select(t=>t.handle.ToUpperInvariant()).Distinct().Count()==targets.Length,"EXACT_UNIQUE_MODEL_TARGETS_REQUIRED");Need(translation!=null&&translation.Length==3&&translation.All(x=>!Double.IsNaN(x)&&!Double.IsInfinity(x))&&translation.Any(x=>Math.Abs(x)>1e-10),"FINITE_NONZERO_WCS_TRANSLATION_REQUIRED");
  var delta=new Vector3d(translation[0],translation[1],translation[2]);var touched=new HashSet<string>();var erased=new HashSet<string>();ObjectEventHandler changed=(s,a)=>{if(a.DBObject is Entity)touched.Add(a.DBObject.Handle.ToString());};ObjectErasedEventHandler gone=(s,a)=>{if(a.Erased&&a.DBObject is Entity)erased.Add(a.DBObject.Handle.ToString());};
  using(var tr=db.TransactionManager.StartTransaction()){
   var ms=SymbolUtilityServices.GetBlockModelSpaceId(db);var originals=targets.Select(t=>{var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(t.handle,16)),0),OpenMode.ForRead);Need(e.OwnerId==ms&&e.GetRXClass().Name==t.type&&e.Layer==t.layer&&t.bounds!=null&&t.bounds.Length==4&&BoundCadEditsV1.Bounds(e).Zip(t.bounds,(x,y)=>Math.Abs(x-y)<=.001).All(v=>v),"MODEL_SOURCE_IDENTITY_CHANGED");return e;}).ToArray();var before=originals.Select(e=>J.Serialize(Shape(e))).ToArray();var sourceIds=new ObjectIdCollection(originals.Select(e=>e.ObjectId).ToArray());
   db.ObjectModified+=changed;db.ObjectAppended+=changed;db.ObjectErased+=gone;
   try{mutate();var map=new IdMapping();db.DeepCloneObjects(sourceIds,ms,map,false);var allowed=new HashSet<string>(map.Cast<IdPair>().Where(p=>p.IsCloned).Select(p=>p.Value.Handle.ToString()));var result=new List<string>();
    for(int n=0;n<originals.Length;n++){var copy=(Entity)tr.GetObject(map[originals[n].ObjectId].Value,OpenMode.ForWrite);Need(copy.OwnerId==ms&&copy.ObjectId!=originals[n].ObjectId,"NEW_MODEL_ENTITY_REQUIRED");copy.TransformBy(Matrix3d.Displacement(delta));copy.RecordGraphicsModified(true);if(copy.GetRXClass().Name=="TDbDimension2"){Need(CadValueCompareV1.Json(before[n],J.Serialize(Shape(copy,delta))),"COPY_TRANSLATION_CHANGED_NATIVE_DIMENSION");}else using(var inverse=(Entity)copy.Clone()){inverse.TransformBy(Matrix3d.Displacement(-delta));Need(CadValueCompareV1.Json(before[n],J.Serialize(Shape(inverse))),"COPY_TRANSLATION_CHANGED_SHAPE");}Need(CadValueCompareV1.Json(before[n],J.Serialize(Shape(originals[n]))),"COPY_CHANGED_SOURCE");result.Add(copy.Handle.ToString());}
    Need(erased.Count==0&&touched.All(h=>allowed.Contains(h)),"COPY_CHANGED_EXISTING_ENTITY");tr.Commit();Need(erased.Count==0&&touched.All(h=>allowed.Contains(h)),"COPY_CHANGED_EXISTING_ENTITY_ON_COMMIT");return result.ToArray();
   }finally{db.ObjectModified-=changed;db.ObjectAppended-=changed;db.ObjectErased-=gone;}
  }
 }
 [CommandMethod("HLCADMODELCOPYV3",CommandFlags.Session)]public void Run(){new BoundCadEditsV1().Run();}
}
