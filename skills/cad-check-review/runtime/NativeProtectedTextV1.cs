// Defining text/anchor/style state only. GeometricExtents is a font display cache.
using System;using System.Linq;using System.Collections.Generic;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
public static class NativeProtectedTextV1 {
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=50000000};
 static double[] P(Point3d p){return new[]{p.X,p.Y,p.Z};}
 static double[] V(Vector3d p){return new[]{p.X,p.Y,p.Z};}
 public static bool Supports(Entity e){return e is DBText||e is MText;}
 static object Style(Entity e,ObjectId id){using(var t=e.Database.TransactionManager.StartOpenCloseTransaction()){
  var s=(TextStyleTableRecord)t.GetObject(id,OpenMode.ForRead);var f=s.Font;
  return new{handle=s.Handle.ToString(),s.Name,s.FileName,s.BigFontFileName,s.TextSize,s.XScale,s.ObliquingAngle,s.IsVertical,s.IsShapeFile,s.FlagBits,font=new{f.TypeFace,f.Bold,f.Italic,f.CharacterSet,f.PitchAndFamily}};
 }}
 public static string Signature(Entity e){object native;var text=e as DBText;
  if(text!=null)native=new{text.TextString,position=P(text.Position),alignment=P(text.AlignmentPoint),justify=text.Justify.ToString(),horizontal=text.HorizontalMode.ToString(),vertical=text.VerticalMode.ToString(),text.Height,text.WidthFactor,text.Rotation,text.Oblique,normal=V(text.Normal),text.Thickness,text.IsMirroredInX,text.IsMirroredInY,annotative=text.Annotative.ToString(),style=Style(e,text.TextStyleId)};
  else{var m=e as MText;if(m==null)throw new InvalidOperationException("PROTECTED_DBTEXT_OR_MTEXT_REQUIRED");native=new{m.Contents,location=P(m.Location),m.TextHeight,m.Width,m.Rotation,normal=V(m.Normal),direction=V(m.Direction),attachment=m.Attachment.ToString(),m.LineSpacingFactor,line_spacing=m.LineSpacingStyle.ToString(),m.BackgroundFill,m.UseBackgroundColor,background=m.BackgroundFill&&!m.UseBackgroundColor?m.BackgroundFillColor.ToString():null,annotative=m.Annotative.ToString(),style=Style(e,m.TextStyleId)};}
  return J.Serialize(new{type=e.GetRXClass().Name,owner=e.OwnerId.Handle.ToString(),e.Layer,layer_id=e.LayerId.Handle.ToString(),color=e.Color.ToString(),linetype=e.LinetypeId.Handle.ToString(),e.LinetypeScale,e.LineWeight,e.Visible,transparency=e.Transparency.ToString(),native});
 }
 public static Dictionary<string,string> Capture(Database db,IEnumerable<string> handles){var result=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);using(var t=db.TransactionManager.StartTransaction())foreach(var h in handles){var e=(Entity)t.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),OpenMode.ForRead);if(Supports(e))result[h]=Signature(e);}return result;}
}
