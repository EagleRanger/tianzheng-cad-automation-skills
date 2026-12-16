using System;
using System.Linq;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
public static class CadPolylineWidths {
 public class Edit { public double[][] before; public double? default_start,default_end; public double after; }
 public static double[][] Widths(Entity e,Transaction tr){
  var pl=e as Polyline;
  if(pl!=null)return Enumerable.Range(0,pl.NumberOfVertices).Select(i=>new[]{pl.GetStartWidthAt(i),pl.GetEndWidthAt(i)}).ToArray();
  var old=(Polyline2d)e;
  return old.Cast<ObjectId>().Select(id=>(Vertex2d)tr.GetObject(id,OpenMode.ForRead)).Select(v=>new[]{v.StartWidth,v.EndWidth}).ToArray();
 }
 public static object Describe(Entity e,Transaction tr){
  var layer=(LayerTableRecord)tr.GetObject(e.LayerId,OpenMode.ForRead);int entity=(int)e.LineWeight,lw=(int)layer.LineWeight;
  var old=e as Polyline2d;var widths=Widths(e,tr);bool closed=old!=null?old.Closed:((Polyline)e).Closed;
  int segments=closed?widths.Length:Math.Max(0,widths.Length-1);double? uniform=null;
  if(segments>0 && widths.Take(segments).All(w=>w[0]==widths[0][0]&&w[1]==widths[0][0]))uniform=widths[0][0];
  return new{poly_type=old!=null?old.PolyType.ToString():"AcDbPolyline",
   width_type_supported=old==null||old.PolyType==Poly2dType.SimplePoly,
   vertex_widths=widths,segment_count=segments,uniform_segment_width=uniform,default_start=old!=null?(double?)old.DefaultStartWidth:null,default_end=old!=null?(double?)old.DefaultEndWidth:null,
   closed,elevation=old!=null?old.Elevation:((Polyline)e).Elevation,lineweight=entity,layer_lineweight=lw,
   lineweight_source=entity==-1?"layer":entity==-2?"block":entity==-3?"default":"entity",
   resolved_model_lineweight=entity>=0?(int?)entity:entity==-1&&lw>=0?(int?)lw:null};
 }
 public static void Check(Entity e,Transaction tr,Edit edit){
  var old=e as Polyline2d;
  if(!(e is Polyline)&&old==null)throw new InvalidOperationException("WIDTH_NATIVE_TYPE");
  if(old!=null){
   string context="; handle="+e.Handle.ToString()+"; poly_type="+old.PolyType;
   if(old.PolyType!=Poly2dType.SimplePoly)
    throw new InvalidOperationException("WIDTH_NOT_SIMPLE_POLY2D"+context);
   if(old.DefaultStartWidth!=edit.default_start)
    throw new InvalidOperationException("WIDTH_DEFAULT_START_CHANGED"+context+"; actual="+old.DefaultStartWidth.ToString("R",System.Globalization.CultureInfo.InvariantCulture));
   if(old.DefaultEndWidth!=edit.default_end)
    throw new InvalidOperationException("WIDTH_DEFAULT_END_CHANGED"+context+"; actual="+old.DefaultEndWidth.ToString("R",System.Globalization.CultureInfo.InvariantCulture));
  }
  if(old==null && (edit.default_start.HasValue||edit.default_end.HasValue))throw new InvalidOperationException("WIDTH_DEFAULTS_NOT_APPLICABLE");
  var widths=Widths(e,tr);
  if(edit.before==null||edit.before.Length!=widths.Length||!widths.Zip(edit.before,(a,b)=>b!=null&&a.SequenceEqual(b)).All(v=>v)
   ||edit.after<0||double.IsNaN(edit.after)||double.IsInfinity(edit.after))throw new InvalidOperationException("WIDTH_PRECONDITION_CHANGED");
 }
 public static void Set(Entity e,Transaction tr,double w){
  var pl=e as Polyline;
  if(pl!=null){pl.ConstantWidth=w;}
  else {var old=(Polyline2d)e;old.DefaultStartWidth=w;old.DefaultEndWidth=w;
   foreach(ObjectId id in old){var v=(Vertex2d)tr.GetObject(id,OpenMode.ForWrite);v.StartWidth=w;v.EndWidth=w;}}
  if(pl==null && (((Polyline2d)e).DefaultStartWidth!=w || ((Polyline2d)e).DefaultEndWidth!=w))throw new InvalidOperationException("WIDTH_DEFAULT_POSTCONDITION");
  if(!Widths(e,tr).All(row=>row[0]==w&&row[1]==w))throw new InvalidOperationException("WIDTH_POSTCONDITION");
 }
 public static object PathGeometry(Entity e,Transaction tr){
  var pl=e as Polyline;
  if(pl!=null)return new{pl.Closed,pl.Elevation,pl.Thickness,normal=pl.Normal.ToArray(),vertices=Enumerable.Range(0,pl.NumberOfVertices).Select(i=>new{point=pl.GetPoint3dAt(i).ToArray(),bulge=pl.GetBulgeAt(i)}).ToArray()};
  var old=(Polyline2d)e;
  return new{old.Closed,old.Elevation,old.Thickness,normal=old.Normal.ToArray(),kind=(int)old.PolyType,vertices=old.Cast<ObjectId>().Select(id=>(Vertex2d)tr.GetObject(id,OpenMode.ForRead)).Select(v=>new{point=v.Position.ToArray(),v.Bulge,v.VertexType}).ToArray()};
 }
}
