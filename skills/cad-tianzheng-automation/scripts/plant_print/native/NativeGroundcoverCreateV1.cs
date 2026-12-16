// Whole native TDbSymbCoord clones. Input positions are an engineering decision.
using System;using System.IO;using System.Linq;using System.Collections.Generic;using System.Reflection;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;using Autodesk.AutoCAD.EditorInput;using Autodesk.AutoCAD.ApplicationServices;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public partial class NativeGroundcoverCreateV1 {
 public class Expected{public string up,down,height;public double scale,rotation;public double[][] grips;}
 public class Item{public string template_handle,side_template,layer,up_text,down_text,layout;public Expected expected;public double[][] grips;public double? scale,rotation;public double[] text_grip,display_delta;}
 public class Job{public string input,input_sha256,output,receipt;public Item[] items;public bool update_existing;}
 public class Host {public int pid;public long created;public string image;}
 public class Manifest {public string request,request_sha256,loaded_dll,loaded_dll_sha256,session_dir;public Host host;}
 public class Request {public string kind,job_path,job_sha256;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=100000000,RecursionLimit=100};
 static readonly BindingFlags F=BindingFlags.Static|BindingFlags.NonPublic;
 static void Need(bool x,string why){if(!x)throw new InvalidOperationException(why);}
 static bool Eq(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
 static object Get(Type t,string n){return t.GetField(n,F).GetValue(null);}static object Call(Type t,string n,params object[] a){return t.GetMethod(n,F).Invoke(null,a);}
 static void Write(string p,object o){using(var f=new FileStream(p,FileMode.CreateNew))using(var w=new StreamWriter(f,new System.Text.UTF8Encoding(false)))w.Write(J.Serialize(o));}
 static Point3d P(double[] p){Need(p!=null&&p.Length==3&&p.All(x=>!Double.IsNaN(x)&&!Double.IsInfinity(x)),"FINITE_3D_POINT_REQUIRED");return new Point3d(p[0],p[1],p[2]);}
 static GripDataCollection AllGrips(Entity e){var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);return g;}
 static GripDataCollection Grips(Entity e){var g=AllGrips(e);Need(g.Count==4,"SINGLE_UPTEXT_LEADER_FOUR_GRIPS_REQUIRED");return g;}
 static bool MoveTo(Entity e,int index,Point3d target){var g=AllGrips(e);Need(index<g.Count,"GRIP_INDEX_CHANGED");var delta=target-g[index].GripPoint;if(delta.Length<=1e-8)return false;var one=new GripDataCollection();one.Add(g[index]);e.MoveGripPointsAt(one,delta,(MoveGripPointsFlags)0);return true;}
 static void Topology(Entity e){var g=Grips(e);var pieces=new DBObjectCollection();try{e.Explode(pieces);var lines=pieces.Cast<DBObject>().OfType<Line>().ToArray();Need(lines.Length==2,"SINGLE_BRANCH_NATIVE_LEADER_REQUIRED");Func<Line,Point3d,Point3d,bool> connects=(l,a,b)=>(l.StartPoint.DistanceTo(a)<1e-8&&l.EndPoint.DistanceTo(b)<1e-8)||(l.StartPoint.DistanceTo(b)<1e-8&&l.EndPoint.DistanceTo(a)<1e-8);Need(lines.Any(l=>connects(l,g[0].GripPoint,g[1].GripPoint))&&lines.Any(l=>connects(l,g[0].GripPoint,g[2].GripPoint)),"NATIVE_LEADER_GRIP_ROLE_MISMATCH");}finally{foreach(DBObject o in pieces)o.Dispose();}}
 static object Prop(Entity e,string n){var c=e.AcadObject;return c.GetType().InvokeMember(n,BindingFlags.GetProperty,null,c,null);}
 static void Put(Entity e,string n,object v){var c=e.AcadObject;c.GetType().InvokeMember(n,BindingFlags.SetProperty,null,c,new[]{v});}
 static double AngleError(double a,double b){return Math.Abs((a-b+540)%360-180);}
 static void TextParts(Entity e,List<string> rows,int depth){Need(depth<8,"TEXT_EXPLODE_DEPTH");var text=e as DBText;if(text!=null){rows.Add(J.Serialize(new{text=text.TextString,height=Math.Round(text.Height,9),width=Math.Round(text.WidthFactor,9),style=text.TextStyleId.Handle.ToString()}));return;}if(e is Line||e is Polyline||e is Arc||e is Circle)return;var parts=new DBObjectCollection();try{e.Explode(parts);foreach(DBObject p in parts){var x=p as Entity;if(x!=null)TextParts(x,rows,depth+1);}}finally{foreach(DBObject p in parts)p.Dispose();}}
 static string TextFormat(Entity e){var rows=new List<string>();TextParts(e,rows,0);Need(rows.Count>0,"NATIVE_DISPLAY_TEXT_REQUIRED");return J.Serialize(rows);}
 // Explicit single-anchor, two-line mode. Five grips alone are not a topology proof.
 // Check all derived text fragments in the local shelf frame. Neither the
 // text control grips nor the object's global bounds are ink extents.
 static void InkParts(Entity e,Matrix3d local,List<Extents3d> ink,int depth){
  Need(depth<8,"SHELF_EXPLODE_DEPTH");
  var text=e as DBText;
  if(text!=null){using(var clone=(DBText)text.Clone()){
    clone.TransformBy(local);Need(Math.Abs(Math.IEEERemainder(clone.Rotation,Math.PI))<.002,"SHELF_ROTATION");
    ink.Add(clone.GeometricExtents);}return;}
  if(e is Line||e is Polyline||e is Arc||e is Circle)return;
  var parts=new DBObjectCollection();
  try{e.Explode(parts);foreach(DBObject part in parts)if(part is Entity)InkParts((Entity)part,local,ink,depth+1);}
  finally{foreach(DBObject part in parts)part.Dispose();}
 }
 public static double[] VerifyShelf(Entity e){
  var g=AllGrips(e);Need(g.Count==5 && e.GetRXClass().Name=="TDbSymbMultiLeader","DUAL_LINE_GRIPS");
  var start=g[0].GripPoint;var axis=g[1].GripPoint-start;var leg=g[2].GripPoint-start;
  Need(axis.Length>1e-7&&leg.Length>1e-7&&axis.DotProduct(leg)<=1e-8*axis.Length*leg.Length,"LEADER_ACUTE_OR_EMPTY");
  var ink=new List<Extents3d>();
  InkParts(e,Matrix3d.Rotation(-Math.Atan2(axis.Y,axis.X),Vector3d.ZAxis,start),ink,0);
  Need(ink.Count>=2,"DUAL_TEXT_INK_MISSING");
  var span=new[]{ink.Min(t=>t.MinPoint.X)-start.X,start.X+axis.Length-ink.Max(t=>t.MaxPoint.X),
    ink.Min(t=>Math.Max(t.MinPoint.Y-start.Y,start.Y-t.MaxPoint.Y))};
  Need(span[0]>=-1e-6 && span[1]>=-1e-6,"ROW_OUTSIDE_SHELF "+String.Join(",",span));
  Need(span[2]>1e-6&&ink.Any(t=>t.MinPoint.Y>start.Y)&&ink.Any(t=>t.MaxPoint.Y<start.Y),"ROW_ON_SHELF");
  return span;
 }
 // Caller owns the transaction. Supply a qualified same-direction native
 // donor. Never mirror an opposite-facing block or move the two text grips.
 public static Entity PlaceDual(Transaction tx,BlockTableRecord space,Entity donor,Entity target,
   Point3d root,Point3d bend,Point3d free,string up,string down,double ratio){
  Need(donor.GetRXClass().Name=="TDbSymbMultiLeader"&&donor.OwnerId==space.ObjectId&&ratio>0&&ratio<1e6,"SHELF_DONOR");
  Need(!String.IsNullOrWhiteSpace(up)&&!String.IsNullOrWhiteSpace(down),"DUAL_CONTENT");
  var d=AllGrips(donor);Need(d.Count==5,"SHELF_GRIPS");
  var want=free-bend;var side=d[1].GripPoint-d[0].GripPoint;
  Need(want.Length>1e-7&&side.Length>1e-7&&side.GetNormal().DotProduct(want.GetNormal())>1-1e-9,"REQUIRE_SAME_SIDE_TEMPLATE");
  string original=null;ObjectId oldId=ObjectId.Null;
  if(target!=null){
   Need(target.OwnerId==space.ObjectId&&target.GetRXClass().Name==donor.GetRXClass().Name,"UPDATE_TARGET");
   var old=AllGrips(target);Need(old.Count==5&&old[2].GripPoint.DistanceTo(root)<1e-7,"TARGET_ANCHOR");
   Need((string)Prop(target,"UpText")==up&&(string)Prop(target,"DownText")==down,"TARGET_TEXT");
   oldId=target.ObjectId;original=TextFormat(target);
  }
  var made=(Entity)donor.Clone();space.AppendEntity(made);tx.AddNewlyCreatedDBObject(made,true);
  if(Math.Abs(ratio-1)>1e-10)made.TransformBy(Matrix3d.Scaling(ratio,d[0].GripPoint));
  made.TransformBy(Matrix3d.Displacement(bend-AllGrips(made)[0].GripPoint));
  Put(made,"UpText",up);Put(made,"DownText",down);
  MoveTo(made,1,free);MoveTo(made,2,root);made.RecordGraphicsModified(true);
  VerifyShelf(made);
  if(target!=null){
   var layer=target.LayerId;var color=target.Color;var line=target.LinetypeId;var pen=target.LineWeight;
   target.CopyFrom(made);target.LayerId=layer;target.Color=color;target.LinetypeId=line;target.LineWeight=pen;
   target.RecordGraphicsModified(true);made.Erase();made=target;
   Need(made.ObjectId==oldId&&original==TextFormat(made),"SHELF_STYLE_CHANGED");
  }
  var after=AllGrips(made);
  Need(after.Count==5&&after[0].GripPoint.DistanceTo(bend)<1e-7&&after[1].GripPoint.DistanceTo(free)<1e-7&&after[2].GripPoint.DistanceTo(root)<1e-7,"SHELF_CONTROL_CHANGED");
  Need((string)Prop(made,"UpText")==up&&(string)Prop(made,"DownText")==down,"SHELF_TEXT_CHANGED");
  VerifyShelf(made);return made;
 }
 static void DualLineTopology(Entity e){
  var g=AllGrips(e);Need(g.Count==5&&!String.IsNullOrWhiteSpace((string)Prop(e,"UpText"))&&!String.IsNullOrWhiteSpace((string)Prop(e,"DownText")),"DUAL_LINE_FIVE_GRIPS_REQUIRED");
  var parts=new DBObjectCollection();try{e.Explode(parts);var lines=parts.Cast<DBObject>().OfType<Line>().ToArray();
   Func<Line,Point3d,Point3d,bool> joins=(l,a,b)=>(l.StartPoint.DistanceTo(a)<1e-8&&l.EndPoint.DistanceTo(b)<1e-8)||(l.StartPoint.DistanceTo(b)<1e-8&&l.EndPoint.DistanceTo(a)<1e-8);
   Need(lines.Length==2&&lines.Any(l=>joins(l,g[0].GripPoint,g[1].GripPoint))&&lines.Any(l=>joins(l,g[0].GripPoint,g[2].GripPoint)),"DUAL_LINE_SINGLE_ANCHOR_TOPOLOGY_REQUIRED");
   var dots=parts.Cast<DBObject>().OfType<Polyline>().ToArray();Need(dots.Length==1&&dots[0].Closed&&dots[0].NumberOfVertices==2,"DUAL_LINE_ANCHOR_DOT_REQUIRED");
   var ex=dots[0].GeometricExtents;Need((ex.MinPoint+(ex.MaxPoint-ex.MinPoint)*.5).DistanceTo(g[2].GripPoint)<1e-8,"DUAL_LINE_ANCHOR_ROLE_MISMATCH");
   Need(DisplayTexts(e).Count==2,"DUAL_LINE_TWO_DISPLAY_TEXTS_REQUIRED");
  }finally{foreach(DBObject o in parts)o.Dispose();}
 }
 class DisplayText{public Point3d position;public string format;}
 static void DisplayTextsCore(Entity e,List<DisplayText> rows,int depth){
  Need(depth<8,"TEXT_EXPLODE_DEPTH");var t=e as DBText;
  if(t!=null){rows.Add(new DisplayText{position=t.Position,format=J.Serialize(new{text=t.TextString,height=t.Height,width=t.WidthFactor,rotation=t.Rotation,normal=new[]{t.Normal.X,t.Normal.Y,t.Normal.Z},style=t.TextStyleId.Handle.ToString(),oblique=t.Oblique,isMirroredInX=t.IsMirroredInX,isMirroredInY=t.IsMirroredInY})});return;}
  if(e is Line||e is Polyline||e is Arc||e is Circle)return;
  var parts=new DBObjectCollection();try{e.Explode(parts);foreach(DBObject o in parts){var child=o as Entity;if(child!=null)DisplayTextsCore(child,rows,depth+1);}}finally{foreach(DBObject o in parts)o.Dispose();}
 }
 static List<DisplayText> DisplayTexts(Entity e){var rows=new List<DisplayText>();DisplayTextsCore(e,rows,0);return rows;}
 static void CheckDisplayMove(Entity e,Item i){
  Need(i.grips==null&&i.up_text==null&&i.down_text==null&&!i.scale.HasValue&&!i.rotation.HasValue&&i.text_grip==null,"DISPLAY_MOVE_ONLY_REQUIRED");
  Need(i.expected!=null&&i.expected.grips!=null&&i.expected.grips.Length==5,"DUAL_LINE_FULL_EXPECTED_REQUIRED");
  var delta=P(i.display_delta)-Point3d.Origin;Need(delta.Length>1e-8&&Math.Abs(delta.Z)<1e-8,"NONZERO_PLANAR_DISPLAY_DELTA_REQUIRED");DualLineTopology(e);
  var g=AllGrips(e);Need((g[0].GripPoint+delta).DistanceTo(g[2].GripPoint)>1e-6,"DISPLAY_BEND_COLLAPSES_TO_ANCHOR");
 }
 static void MoveDisplay(Entity e,Item i){
  var delta=P(i.display_delta)-Point3d.Origin;var texts=DisplayTexts(e);
  // Re-read every native follower. Never translate the whole object or drag text alone.
  MoveTo(e,0,P(i.expected.grips[0])+delta);MoveTo(e,1,P(i.expected.grips[1])+delta);MoveTo(e,2,P(i.expected.grips[2]));
  e.RecordGraphicsModified(true);DualLineTopology(e);var after=AllGrips(e);
  for(int k=0;k<5;k++)Need(after[k].GripPoint.DistanceTo(P(i.expected.grips[k])+(k==2?new Vector3d(0,0,0):delta))<1e-8,"DUAL_LINE_FOLLOWER_OR_ANCHOR_CHANGED");
  var now=DisplayTexts(e);Need(texts.Count==now.Count,"DUAL_LINE_DISPLAY_COUNT_CHANGED");
  for(int k=0;k<texts.Count;k++)Need(texts[k].format==now[k].format&&now[k].position.DistanceTo(texts[k].position+delta)<1e-8,"DUAL_LINE_DISPLAY_FORMAT_OR_POSITION_CHANGED");
 }
 static void CheckTemplate(Entity e,Item i){Need(e.GetRXClass().Name=="TDbSymbMultiLeader"&&i.expected!=null,"NATIVE_LEADER_EXPECTED_REQUIRED");Topology(e);var g=Grips(e);Need(i.expected.grips!=null&&i.expected.grips.Length==4,"EXPECTED_TEMPLATE_GRIPS");for(int k=0;k<4;k++)Need(g[k].GripPoint.DistanceTo(P(i.expected.grips[k]))<1e-8,"TEMPLATE_GRIP_CHANGED");Need((string)Prop(e,"UpText")==i.expected.up&&(string)Prop(e,"DownText")==i.expected.down&&i.expected.down==""&&(string)Prop(e,"Height")==i.expected.height&&Math.Abs(Convert.ToDouble(Prop(e,"Scale"))-i.expected.scale)<1e-10&&Math.Abs(Convert.ToDouble(Prop(e,"LayoutRotation"))-i.expected.rotation)<1e-8,"TEMPLATE_PROPERTIES_CHANGED");}
 static string Shape(Database db,string[] handles){var previous=HostApplicationServices.WorkingDatabase;try{HostApplicationServices.WorkingDatabase=db;return ShapeCore(db,handles);}finally{HostApplicationServices.WorkingDatabase=previous;}}
 static string ShapeCore(Database db,string[] handles){var rows=new List<object>();using(var tr=db.TransactionManager.StartTransaction())foreach(var h in handles){var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),OpenMode.ForRead);var g=AllGrips(e);rows.Add(new{up=Prop(e,"UpText"),down=Prop(e,"DownText"),height=Prop(e,"Height"),scale=Prop(e,"Scale"),rotation=Prop(e,"LayoutRotation"),handle=e.Handle.ToString(),owner=e.OwnerId.Handle.ToString(),type=e.GetRXClass().Name,layer=e.Layer,color=e.Color.ToString(),linetype=e.Linetype,lineweight=(int)e.LineWeight,grips=g.Cast<GripData>().Select(x=>new[]{x.GripPoint.X,x.GripPoint.Y,x.GripPoint.Z}).ToArray(),display=NativeDetailsReadV2.Piece(e,0)});}return J.Serialize(rows);}
 static void CheckUpdate(Entity e,Item i){
  Need(e.GetRXClass().Name=="TDbSymbMultiLeader"&&i.expected!=null,"NATIVE_LEADER_EXPECTED_REQUIRED");var g=AllGrips(e);
  Need((string)Prop(e,"UpText")==i.expected.up&&(string)Prop(e,"DownText")==i.expected.down,"TEMPLATE_TEXT_CHANGED");
  if(i.grips==null&&i.expected.grips==null){i.expected.grips=g.Cast<GripData>().Select(x=>new[]{x.GripPoint.X,x.GripPoint.Y,x.GripPoint.Z}).ToArray();i.expected.height=(string)Prop(e,"Height");if(!i.scale.HasValue)i.expected.scale=Convert.ToDouble(Prop(e,"Scale"));i.expected.rotation=Convert.ToDouble(Prop(e,"LayoutRotation"));}
Need(g.Count>=3&&i.expected.grips!=null&&g.Count==i.expected.grips.Length,"EXPECTED_LEADER_GRIPS");for(int k=0;k<g.Count;k++)Need(g[k].GripPoint.DistanceTo(P(i.expected.grips[k]))<1e-8,"TEMPLATE_GRIP_CHANGED");
  Need((string)Prop(e,"UpText")==i.expected.up&&(string)Prop(e,"DownText")==i.expected.down&&(string)Prop(e,"Height")==i.expected.height&&Math.Abs(Convert.ToDouble(Prop(e,"Scale"))-i.expected.scale)<1e-10&&Math.Abs(Convert.ToDouble(Prop(e,"LayoutRotation"))-i.expected.rotation)<1e-8,"TEMPLATE_PROPERTIES_CHANGED");
 }
 static void CheckUpdateDisplayProperties(Entity e,Item i,string style){
  Need((string)Prop(e,"UpText")==i.expected.up&&(string)Prop(e,"DownText")==i.expected.down&&(string)Prop(e,"Height")==i.expected.height&&Math.Abs(Convert.ToDouble(Prop(e,"Scale"))-i.expected.scale)<1e-10&&Math.Abs(Convert.ToDouble(Prop(e,"LayoutRotation"))-i.expected.rotation)<1e-8,"DISPLAY_MOVE_PROPERTIES_CHANGED");
  Need(style==J.Serialize(new{owner=e.OwnerId.Handle.ToString(),layer=e.Layer,color=e.Color.ToString(),lt=e.Linetype,lw=(int)e.LineWeight}),"DISPLAY_MOVE_ENTITY_STYLE_CHANGED");
 }
 static ObjectId UpdateOwner(Database db,Transaction tr,string layout){
  if(String.IsNullOrEmpty(layout)||layout=="Model")return SymbolUtilityServices.GetBlockModelSpaceId(db);
  var layouts=(DBDictionary)tr.GetObject(db.LayoutDictionaryId,OpenMode.ForRead);Need(layouts.Contains(layout),"NAMED_PAPER_LAYOUT_REQUIRED");
  var row=(Layout)tr.GetObject(layouts.GetAt(layout),OpenMode.ForRead);Need(!row.ModelType,"PAPER_LAYOUT_REQUIRED");return row.BlockTableRecordId;
 }
 static string[] Update(Document doc,Job job,Action mutate){
  Need(job.items!=null&&job.items.Length>0&&job.items.Select(i=>i.template_handle.ToUpperInvariant()).Distinct().Count()==job.items.Length,"UNIQUE_UPDATE_TARGETS_REQUIRED");var db=doc.Database;var selected=new HashSet<string>(job.items.Select(i=>i.template_handle),StringComparer.OrdinalIgnoreCase);var touched=new HashSet<string>();
  ObjectEventHandler modified=(sender,e)=>{if(e.DBObject is Entity&&!selected.Contains(e.DBObject.Handle.ToString()))touched.Add(e.DBObject.Handle.ToString());};
  ObjectErasedEventHandler erased=(sender,e)=>{if(e.Erased&&e.DBObject is Entity)touched.Add(e.DBObject.Handle.ToString());};
  using(var tr=db.TransactionManager.StartTransaction()){
   foreach(var i in job.items){var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(i.template_handle,16)),0),OpenMode.ForRead);Need(e.OwnerId==UpdateOwner(db,tr,i.layout)&&e.Layer==i.layer,"EXACT_LAYOUT_TARGET_LAYER_CHANGED");if(i.display_delta!=null)CheckDisplayMove(e,i);CheckUpdate(e,i);Need(i.text_grip==null,"TEXT_GRIP_NOT_TRANSLATION_USE_LEDGE_CONTROL");if(i.rotation.HasValue){Need(job.items.Length==1&&i.grips!=null&&!i.scale.HasValue&&i.up_text==null&&i.down_text==null&&!Double.IsNaN(i.rotation.Value)&&!Double.IsInfinity(i.rotation.Value)&&Math.Abs(i.rotation.Value)<=360,"ROTATION_SINGLE_GEOMETRY_ONLY");}Need(i.grips!=null||i.up_text!=null||i.down_text!=null||i.scale.HasValue||i.display_delta!=null,"UPDATE_ACTION_REQUIRED");if(i.scale.HasValue)Need(i.scale.Value>0&&!Double.IsInfinity(i.scale.Value)&&i.expected.scale>0,"POSITIVE_SCALE_AND_EXPECTED_SCALE_REQUIRED");if(i.grips!=null){CheckTemplate(e,i);Need(i.grips.Length==3&&(i.down_text==null||i.down_text==""),"SINGLE_UPTEXT_MOVE_REQUIRED");var u=P(i.grips[1])-P(i.grips[0]);var v=P(i.grips[2])-P(i.grips[0]);Need(u.Length>1e-6&&v.Length>1e-6&&Math.Abs(u.DotProduct(v)/(u.Length*v.Length))<1e-7,"ORTHOGONAL_LEADER_REQUIRED");}}
   db.ObjectModified+=modified;db.ObjectAppended+=modified;db.ObjectErased+=erased;
   try{mutate();foreach(var i in job.items){var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(i.template_handle,16)),0),OpenMode.ForWrite);string textFormat=i.rotation.HasValue?TextFormat(e):null;string style=J.Serialize(new{owner=e.OwnerId.Handle.ToString(),layer=e.Layer,color=e.Color.ToString(),lt=e.Linetype,lw=(int)e.LineWeight});
    if(i.display_delta!=null){MoveDisplay(e,i);VerifyShelf(e);CheckUpdateDisplayProperties(e,i,style);continue;}
    if(i.rotation.HasValue)Put(e,"LayoutRotation",(i.rotation.Value%360+360)%360);
    if(i.up_text!=null)Put(e,"UpText",i.up_text);if(i.down_text!=null)Put(e,"DownText",i.down_text);if(i.scale.HasValue)Put(e,"Scale",i.scale.Value);
    if(i.grips!=null||i.scale.HasValue){var targets=i.grips??i.expected.grips;for(int k=0;k<3;k++){MoveTo(e,k,P(targets[k]));}}
    e.RecordGraphicsModified(true);if(i.grips!=null)Topology(e);var actual=AllGrips(e);Need(actual.Count>=3,"NATIVE_LEADER_GEOMETRY_MISSING");var target=i.grips??i.expected.grips;for(int k=0;k<3;k++)Need(actual[k].GripPoint.DistanceTo(P(target[k]))<1e-8,"UPDATE_GRIP_MISMATCH");
    Need((string)Prop(e,"UpText")== (i.up_text??i.expected.up)&&(string)Prop(e,"DownText")== (i.down_text??i.expected.down)&&(string)Prop(e,"Height")==i.expected.height&&Math.Abs(Convert.ToDouble(Prop(e,"Scale"))-(i.scale??i.expected.scale))<1e-10&&AngleError(Convert.ToDouble(Prop(e,"LayoutRotation")),i.rotation??i.expected.rotation)<1e-8,"UPDATE_TEXT_STYLE_CHANGED");if(actual.Count==5&&!String.IsNullOrWhiteSpace((string)Prop(e,"DownText")))VerifyShelf(e);if(i.rotation.HasValue)Need(textFormat==TextFormat(e),"ROTATION_DISPLAY_TEXT_FORMAT_CHANGED");Need(style==J.Serialize(new{owner=e.OwnerId.Handle.ToString(),layer=e.Layer,color=e.Color.ToString(),lt=e.Linetype,lw=(int)e.LineWeight}),"UPDATE_ENTITY_STYLE_CHANGED");}
    Need(touched.Count==0,"UNSELECTED_ENTITY_TOUCHED:"+String.Join(",",touched));tr.Commit();Need(touched.Count==0,"UNSELECTED_ENTITY_TOUCHED_ON_COMMIT:"+String.Join(",",touched));}
   finally{db.ObjectModified-=modified;db.ObjectAppended-=modified;db.ObjectErased-=erased;}
  }return job.items.Select(i=>i.template_handle).ToArray();
 }
 static string[] ApplyShelves(Document doc,Job job,Action mutate){
  var db=doc.Database;var result=new List<string>();
  Need(job.items.All(i=>i.side_template!=null&&i.expected!=null&&i.grips!=null&&i.grips.Length==3&&i.layout==null),"SHELF_ONLY_MODEL_BATCH");
  using(var tx=db.TransactionManager.StartTransaction()){
   var space=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
   var layers=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForRead);
   Func<string,Entity> lookup=h=>(Entity)tx.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),OpenMode.ForRead);
   foreach(var i in job.items){
    Entity before=lookup(i.template_handle),source=lookup(i.side_template);
    Need(source.OwnerId==space.ObjectId&&before.OwnerId==space.ObjectId&&layers.Has(i.layer),"MODEL_SHELF_REQUIRED");
    Need(i.expected.grips!=null&&i.expected.grips.Length==5&&AllGrips(source).Count==5,"SHELF_EXPECTED_5");
    CheckUpdate(before,i);
    if(job.update_existing)Need(before.Layer==i.layer && i.up_text==null&&i.down_text==null,"DISPLAY_ONLY_UPDATE");
    else Need(before.ObjectId==source.ObjectId,"SAME_CREATE_DONOR_REQUIRED");
    Need(Math.Abs(Convert.ToDouble(Prop(source,"LayoutRotation"))-i.expected.rotation)<1e-7&&
      (string)Prop(source,"Height")==i.expected.height,"SHELF_DONOR_STYLE");
   }
   mutate();
   foreach(var i in job.items){
    Entity donor=lookup(i.side_template),target=job.update_existing?lookup(i.template_handle):null;
    double ratio=(i.scale??i.expected.scale)/Convert.ToDouble(Prop(donor,"Scale"));
    if(target!=null){Need(!i.scale.HasValue,"KEEP_TARGET_SCALE");target.UpgradeOpen();}
    var obj=PlaceDual(tx,space,donor,target,P(i.grips[2]),P(i.grips[0]),P(i.grips[1]),i.up_text??i.expected.up,i.down_text??i.expected.down,ratio);
    if(target==null)obj.LayerId=layers[i.layer];
    Need(Math.Abs(Convert.ToDouble(Prop(obj,"Scale"))-(i.scale??i.expected.scale))<1e-7&&
       Math.Abs(Convert.ToDouble(Prop(obj,"LayoutRotation"))-i.expected.rotation)<1e-7,"SHELF_FINAL_STYLE");
    result.Add(obj.Handle.ToString());
   }
   tx.Commit();
  }
  return result.ToArray();
 }
 public static string[] Apply(Document doc,Job job,Action mutate){if(job.items!=null&&job.items.Any(i=>i.side_template!=null))return ApplyShelves(doc,job,mutate);if(job.update_existing)return Update(doc,job,mutate);Need(job.items!=null&&job.items.Length>0,"ITEMS_REQUIRED");var db=doc.Database;var result=new List<string>();using(var tr=db.TransactionManager.StartTransaction()){var ms=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);var lt=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
  foreach(var i in job.items){Need(i.grips!=null&&i.grips.Length==3&&lt.Has(i.layer)&&!String.IsNullOrWhiteSpace(i.up_text),"THREE_TARGET_GRIPS_TEXT_LAYER_REQUIRED");var e=(Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(i.template_handle,16)),0),OpenMode.ForRead);Need(e.OwnerId==ms.ObjectId,"MODEL_TEMPLATE_REQUIRED");CheckTemplate(e,i);var u=P(i.grips[1])-P(i.grips[0]);var v=P(i.grips[2])-P(i.grips[0]);Need(u.Length>1e-6&&v.Length>1e-6&&Math.Abs(u.DotProduct(v)/(u.Length*v.Length))<1e-7,"ORTHOGONAL_LEADER_REQUIRED");}
  mutate();ms.UpgradeOpen();foreach(var i in job.items){var id=db.GetObjectId(false,new Handle(Convert.ToInt64(i.template_handle,16)),0);var map=new IdMapping();db.DeepCloneObjects(new ObjectIdCollection(new[]{id}),ms.ObjectId,map,false);var e=(Entity)tr.GetObject(map[id].Value,OpenMode.ForWrite);e.LayerId=lt[i.layer];Put(e,"UpText",i.up_text);for(int k=0;k<3;k++){MoveTo(e,k,P(i.grips[k]));}e.RecordGraphicsModified(true);Topology(e);var actual=Grips(e);for(int k=0;k<3;k++)Need(actual[k].GripPoint.DistanceTo(P(i.grips[k]))<1e-8,"LEADER_GRIP_MISMATCH");Need((string)Prop(e,"UpText")==i.up_text&&(string)Prop(e,"DownText")==""&&(string)Prop(e,"Height")==i.expected.height&&Math.Abs(Convert.ToDouble(Prop(e,"Scale"))-i.expected.scale)<1e-10&&Math.Abs(Convert.ToDouble(Prop(e,"LayoutRotation"))-i.expected.rotation)<1e-8,"LEADER_STYLE_OR_TEXT_CHANGED");result.Add(e.Handle.ToString());}tr.Commit();}return result.ToArray();}
 static string Read(Document d,string[] h){return J.Serialize(NativeDetailsReadV2.Read(d,h));}
 [CommandMethod("HLCADGROUNDCOVERTESTV12",CommandFlags.Session)]public void Test(){
  var original=App.DocumentManager.MdiActiveDocument;var previous=HostApplicationServices.WorkingDatabase;var a=original.Editor.GetString(new PromptStringOptions("\nIsolated coordinate job: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Job job=null;Document staging=null;
  try{job=J.Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));Need(NativeGeometryReadV1.Hash(job.input)==job.input_sha256&&!File.Exists(job.output)&&!File.Exists(job.receipt),"INPUT_OUTPUT_IDENTITY");string copy=job.output+".staging.dwg";File.Copy(job.input,copy,false);staging=App.DocumentManager.Open(copy,false);App.DocumentManager.MdiActiveDocument=staging;HostApplicationServices.WorkingDatabase=staging.Database;var templates=job.items.Select(i=>i.template_handle).Distinct().ToArray();string before,expected;string[] created;
   using(staging.LockDocument()){before=Read(staging,templates);created=Apply(staging,job,()=>{});staging.Editor.Regen();if(!job.update_existing)Need(CadValueCompareV1.Json(before,Read(staging,templates)),"TEMPLATE_CHANGED");expected=Read(staging,created);staging.Database.SaveAs(job.output,DwgVersion.Current);}
   App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=previous;staging.CloseAndDiscard();staging=App.DocumentManager.Open(job.output,true);App.DocumentManager.MdiActiveDocument=staging;HostApplicationServices.WorkingDatabase=staging.Database;string actual;
   using(staging.LockDocument()){actual=Read(staging,created);if(!job.update_existing)Need(CadValueCompareV1.Json(before,Read(staging,templates)),"REOPEN_TEMPLATE_CHANGED");Need(CadValueCompareV1.Json(expected,actual),"REOPEN_COORD_CHANGED");}
   Write(job.receipt,new{status="ISOLATED_NATIVE_GROUNDCOVER_VERIFIED",output=job.output,sha256=NativeGeometryReadV1.Hash(job.output),source_unchanged=NativeGeometryReadV1.Hash(job.input)==job.input_sha256,template_unchanged=!job.update_existing,updated_in_place=job.update_existing,unselected_entity_write_guard=job.update_existing,native_save_reopen_verified=true,created=job.update_existing?new string[0]:created,updated=job.update_existing?created:new string[0],entities=J.DeserializeObject(actual)});
  }catch(System.Exception e){if(job!=null&&!File.Exists(job.receipt))Write(job.receipt,new{status="GROUNDCOVER_TEST_FAILED",error=e.ToString()});}
  finally{App.DocumentManager.MdiActiveDocument=original;HostApplicationServices.WorkingDatabase=previous;if(staging!=null)staging.CloseAndDiscard();}
 }
 [CommandMethod("HLCADGROUNDCOVERV4",CommandFlags.Session)]public void Run(){RunBound("groundcover_create");}
 [CommandMethod("HLCADGROUNDCOVERUPDATEV13",CommandFlags.Session)]public void RunUpdate(){RunBound("groundcover_update");}
 void RunBound(string kind){
  var a=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("\nCoordinate manifest: "){AllowSpaces=true});if(a.Status!=PromptStatus.OK)return;Type adapter=null;Job job=null;bool owned=false,started=false,committed=false;
  try{var m=J.Deserialize<Manifest>(File.ReadAllText(a.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");adapter=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(adapter);Need(Eq(adapter.Assembly.Location,m.loaded_dll)&&NativeGeometryReadV1.Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(adapter,"dir"),m.session_dir),"ADAPTER_IDENTITY");Need(!(bool)Get(adapter,"busy")&&!(bool)Get(adapter,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"SESSION_BUSY");Need(Eq(Path.GetDirectoryName(m.request),m.session_dir)&&NativeGeometryReadV1.Hash(m.request)==m.request_sha256,"REQUEST_IDENTITY");var req=J.Deserialize<Request>(File.ReadAllText(m.request));Need(req.kind==kind&&NativeGeometryReadV1.Hash(req.job_path)==req.job_sha256,"JOB_IDENTITY");Call(adapter,"CheckPath",req.job_path);job=J.Deserialize<Job>(File.ReadAllText(req.job_path));job.update_existing=kind=="groundcover_update";Call(adapter,"CheckLive",job.input,job.input_sha256);Call(adapter,"CheckOutput",job.output,job.receipt);var doc=(Document)Get(adapter,"doc");Need(doc==App.DocumentManager.MdiActiveDocument,"ACTIVE_DOCUMENT_CHANGED");adapter.GetField("busy",F).SetValue(null,true);owned=true;
   using(doc.LockDocument()){var templates=job.items.Select(i=>i.template_handle).Distinct().ToArray();string before=Read(doc,templates);var created=Apply(doc,job,()=>started=true);committed=true;doc.Editor.Regen();if(!job.update_existing)Need(CadValueCompareV1.Json(before,Read(doc,templates)),"TEMPLATE_CHANGED");var rows=NativeDetailsReadV2.Read(doc,created);string expected=Shape(doc.Database,created);doc.Database.SaveAs(job.output,DwgVersion.Current);if(job.update_existing)using(var saved=new Database(false,true)){saved.ReadDwgFile(job.output,FileOpenMode.OpenForReadAndAllShare,true,"");saved.CloseInput(true);Need(CadValueCompareV1.Json(expected,Shape(saved,created)),"UPDATE_SAVE_REOPEN_MISMATCH");}string path=Path.GetFullPath(job.output),sha=NativeGeometryReadV1.Hash(path);((Dictionary<string,string>)Get(adapter,"approved"))[path]=sha;var optional=(HashSet<string>)Get(adapter,"gardenPaths");if(optional.Contains(Path.GetFullPath(job.input)))optional.Add(path);adapter.GetField("currentPath",F).SetValue(null,path);adapter.GetField("currentHash",F).SetValue(null,sha);Write(job.receipt,new{status="SAVED_STILL_OPEN",output=path,sha256=sha,pid=p.Id,changes=new{operation=kind,created=job.update_existing?new string[0]:created,updated=job.update_existing?created:new string[0],template_unchanged=!job.update_existing,text_style_preserved=true,unselected_entity_write_guard=job.update_existing,native_save_reopen_verified=job.update_existing,entities=rows}});Call(adapter,"State");}
  }catch(System.Exception e){string emergency=null;if(started&&adapter!=null){adapter.GetField("blocked",F).SetValue(null,true);try{var doc=(Document)Get(adapter,"doc");emergency=Path.Combine((string)Get(adapter,"dir"),"groundcover_emergency_"+Guid.NewGuid().ToString("N")+".dwg");using(doc.LockDocument())doc.Database.SaveAs(emergency,DwgVersion.Current);}catch{}}
   if(job!=null&&!File.Exists(job.receipt))Write(job.receipt,new{status=started?"BOUND_MODULE_FAILED":"REJECTED_BEFORE_WRITE",source_sha256=job.input_sha256,write_started=started,committed=committed,replayed=false,emergency=emergency,error=e.ToString()});
  }finally{if(owned)adapter.GetField("busy",F).SetValue(null,false);}
 }
}
