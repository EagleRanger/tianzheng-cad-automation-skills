using System;using System.IO;using System.Linq;using System.Diagnostics;using System.Reflection;using System.Collections.Generic;using System.Web.Script.Serialization;using System.Security.Cryptography;using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public partial class NativeGrid {
 public sealed class Job {public string sha;public NewItem[] marks;}
 public sealed class NewItem{public bool pavingText;public string key,kind,role,sheet,src,template,layer,style;public double scale,rotation,paperHeight,twist;public int segment,textSide;public double expected,radius,leader;public double[] a,b,center,guide,text,point,direction,knee,end;public string[] pred_conflicts;public int pred_cut;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
 static string Sha(string f){using(var s=File.Open(f,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
 static Point3d P(double[] p){return new Point3d(p[0],p[1],0);}
 static double[] V(Point3d p){return new[]{p.X,p.Y,p.Z};}
 static Point3d Flat(Point3d p){return new Point3d(p.X,p.Y,0);}
 static void Need(bool ok,string s){if(!ok)throw new InvalidOperationException(s);}
 static Entity At(Database db,Transaction t,string h,OpenMode m=OpenMode.ForRead){return (Entity)t.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),m);}
 static Point3d[] Grips(Entity e){var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);return g.Cast<GripData>().Select(k=>k.GripPoint).ToArray();}
 static void Move(Entity e,int i,Point3d p){
  var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);var ch=new GripDataCollection();ch.Add(g[i]);
  e.MoveGripPointsAt(ch,p-g[i].GripPoint,(MoveGripPointsFlags)0);e.RecordGraphicsModified(true);
 }
 static object Get(Entity e,string k){var z=e.AcadObject;return z.GetType().InvokeMember(k,BindingFlags.GetProperty,null,z,null);}
 static void Set(Entity e,string k,object val){var z=e.AcadObject;z.GetType().InvokeMember(k,BindingFlags.SetProperty,null,z,new[]{val});}
 static void Add(Transaction t,BlockTableRecord b,Entity e){b.AppendEntity(e);t.AddNewlyCreatedDBObject(e,true);}
 static object Field(Entity e,string k){try{var c=e.AcadObject;return c.GetType().InvokeMember(k,BindingFlags.GetProperty,null,c,null);}catch{return null;}}
 static double[] B(Entity e){try{var v=e.GeometricExtents;return new[]{v.MinPoint.X,v.MinPoint.Y,v.MaxPoint.X,v.MaxPoint.Y};}catch{return null;}}
 static void Text(Entity e,List<object> lines,int depth){
  if(depth>4)return;
  var l=e as DBText;var m=e as MText;
  if(l!=null){lines.Add(new{s=l.TextString,b=B(e),l.Height,l.Rotation});return;}
  if(m!=null){lines.Add(new{s=m.Text,b=B(e),height=m.TextHeight,m.Rotation});return;}
  if(e is Curve||e is Solid||e is Hatch)return;
  var cc=new DBObjectCollection();try{e.Explode(cc);foreach(DBObject x in cc){var n=x as Entity;if(n!=null)Text(n,lines,depth+1);}}catch{}finally{foreach(DBObject q in cc)q.Dispose();}
 }
 static object Curves(Polyline p){
  var v=Enumerable.Range(0,p.NumberOfVertices).Select(i=>new{p=V(p.GetPoint3dAt(i)),b=p.GetBulgeAt(i)}).ToArray();
  return new{h=p.Handle.ToString(),p.Layer,p.Closed,p.Elevation,p.Length,v,b=B(p)};
 }
 static object Ann(Entity e,LayerTableRecord l){
  var x=e as Point3AngularDimension;var y=e as AlignedDimension;var rx=e.GetRXClass().Name;
  var g=Grips(e);var tt=new List<object>();Text(e,tt,0);
  return new{h=e.Handle.ToString(),rx,e.Layer,e.Visible,l.IsOff,l.IsFrozen,l.IsPlottable,g=g.Select(V).ToArray(),b=B(e),tt,
   angle=x==null?null:(object)new{tickProof=TickFact(InspectTips(x)),first=V(x.XLine1Point),last=V(x.XLine2Point),center=V(x.CenterPoint),arc=V(x.ArcPoint),text=V(x.TextPosition),x.Measurement,x.Dimtmove,x.UsingDefaultTextPosition,pavingText=x.Dimtfill==1},
   linear=y==null?null:(object)new{first=V(y.XLine1Point),last=V(y.XLine2Point),guide=V(y.DimLinePoint),text=V(y.TextPosition),y.Measurement,y.Dimtmove,y.UsingDefaultTextPosition},
   ncoord=rx!="TDbSymbCoord"?null:(object)new{x=Field(e,"XValue"),y=Field(e,"YValue"),scale=Field(e,"Scale")},
   tradius=rx!="TDbRadiusDim"?null:(object)new{text=Field(e,"Text"),scale=Field(e,"Scale")},
   tlinear=rx!="TDbDimension2"?null:(object)new{text=Field(e,"Text"),scale=Field(e,"Scale"),style=Field(e,"DimStyle"),childHeight=NativeHeight(e)}};
 }
 // The sheet names, model windows, roots and native templates all come from the current drawing.
 class Sheet {public string code,title,layout;public double[] window;public Viewport viewport;}
 static bool In(double[] box,double x,double y){return x>=box[0]&&x<=box[2]&&y>=box[1]&&y<=box[3];}
 static string Dir(){return Environment.GetEnvironmentVariable("CAD_GRID_RUN");}
 static string FileAt(string n){return Path.Combine(Dir(),n);}
 static void Atomic(string name,object data){
  var p=FileAt(name);File.WriteAllText(p+".part",J.Serialize(data));File.Move(p+".part",p);
 }
 static double[] NativeHeight(Entity e){
   var items=new DBObjectCollection();
   try{
    e.Explode(items);
    var dims=items.Cast<DBObject>().OfType<Dimension>().ToArray();
    if(dims.Length==1 && dims[0].Dimtxt>0 && dims[0].Dimscale>0)
       return new[]{dims[0].Dimtxt,dims[0].Dimscale};
   }catch(Autodesk.AutoCAD.Runtime.Exception){}
   finally{foreach(DBObject obj in items)obj.Dispose();}
   return new[]{0.0,0.0};
 }
 static double Quantity(Entity e,string key){try{return Convert.ToDouble(Field(e,key));}catch{return 0;}}
 static bool InWindow(Viewport v, double[] b){
  if(b==null)return false;
  double dx=v.Width/v.CustomScale/2,dy=v.Height/v.CustomScale/2;
  // Orthographic target-relative WCS -> DCS, including the paper view center.
  double c=Math.Cos(v.TwistAngle),s=Math.Sin(v.TwistAngle);
  double x=(b[0]+b[2])*.5-v.ViewTarget.X,y=(b[1]+b[3])*.5-v.ViewTarget.Y;
  double ex=(b[2]-b[0])*.5,ey=(b[3]-b[1])*.5;
  double U=c*x-s*y-v.ViewCenter.X,V=s*x+c*y-v.ViewCenter.Y;
  return Math.Abs(U)<=dx+Math.Abs(c)*ex+Math.Abs(s)*ey &&
         Math.Abs(V)<=dy+Math.Abs(s)*ex+Math.Abs(c)*ey &&
         Math.Abs(c*U+s*V)<=ex+Math.Abs(c)*dx+Math.Abs(s)*dy &&
         Math.Abs(-s*U+c*V)<=ey+Math.Abs(s)*dx+Math.Abs(c)*dy;
 }
 [CommandMethod("GRIDSCAN")]
 public void Survey(){
  var doc=App.DocumentManager.MdiActiveDocument;var db=doc.Database;
  try{
   string sha=Sha(doc.Name);
   Need(sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA"),"Isolated document mismatch");
   var model=new List<object>();var annotations=new List<object>();var view=new List<object>();
   var plots=new List<object>();var samples=new List<object>();var layers=new List<string>();
   string area=Environment.GetEnvironmentVariable("CAD_GRID_AREA");
   using(var t=db.TransactionManager.StartOpenCloseTransaction()){
    var frames=new List<Sheet>();
    foreach(DBDictionaryEntry q in (DBDictionary)t.GetObject(db.PlotSettingsDictionaryId,OpenMode.ForRead)){
     var ps=(PlotSettings)t.GetObject(q.Value,OpenMode.ForRead);var w=ps.PlotWindowArea;
     frames.Add(new Sheet{code=q.Key,window=new[]{w.MinPoint.X,w.MinPoint.Y,w.MaxPoint.X,w.MaxPoint.Y}});
    }
    var selected=new List<Sheet>();
    foreach(DBDictionaryEntry entry in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
     var layout=(Layout)t.GetObject(entry.Value,OpenMode.ForRead);if(layout.ModelType)continue;
     var block=(BlockTableRecord)t.GetObject(layout.BlockTableRecordId,OpenMode.ForRead);
     var texts=new List<DBText>();var windows=new List<Viewport>();
     foreach(ObjectId id in block){
      var obj=t.GetObject(id,OpenMode.ForRead);
      if(obj is Viewport && ((Viewport)obj).On && ((Viewport)obj).Locked)windows.Add((Viewport)obj);
      if(obj is DBText && ((DBText)obj).Visible)texts.Add((DBText)obj);
     }
     foreach(var ps in frames){
      var seen=texts.Where(x=>In(ps.window,x.Position.X,x.Position.Y)).Select(x=>x.TextString.Replace(" ","")).ToList();
      string title=seen.FirstOrDefault(x=>x.Contains(area)&&x.Contains("网格")&&x.Contains("定位"));
      if(title==null || !seen.Contains(ps.code.Replace(" ","")))continue;
      var matches=windows.Where(v=>In(ps.window,v.CenterPoint.X,v.CenterPoint.Y)).ToArray();
      Need(matches.Length==1,"Need one locked principal viewport: "+ps.code);
      var vp=matches[0];
      Need(!vp.PerspectiveOn&&!vp.NonRectClipOn&&vp.CustomScale>0&&vp.ViewDirection.IsEqualTo(Vector3d.ZAxis),"Need verified plan view");
      selected.Add(new Sheet{title=title,code=ps.code,window=ps.window,layout=layout.LayoutName,viewport=vp});
     }
    }
    Need(selected.Count>0,"No matching grid-location title and plot window");
    foreach(var s in selected.OrderBy(x=>x.code)){
     var v=s.viewport;
     var frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(k=>((LayerTableRecord)t.GetObject(k,OpenMode.ForRead)).Name).OrderBy(x=>x).ToArray();
     view.Add(new{h=v.Handle.ToString(),view=v.ViewCenter.ToArray(),paper=V(v.CenterPoint),target=V(v.ViewTarget),dir=new[]{v.ViewDirection.X,v.ViewDirection.Y,v.ViewDirection.Z},v.Width,v.Height,v.Locked,v.TwistAngle,v.PerspectiveOn,v.NonRectClipOn,v.CustomScale,v.On,frozen});
     plots.Add(new{s.code,s.window,s.title,s.layout});
    }
    foreach(ObjectId i in (LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead)){
     var l=(LayerTableRecord)t.GetObject(i,OpenMode.ForRead);if(!l.IsFrozen&&!l.IsOff&&!l.IsLocked&&l.IsPlottable)layers.Add(l.Name);
    }
    foreach(ObjectId id in (BlockTableRecord)t.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead)){
     var e=t.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;
     var rx=e.GetRXClass().Name;var b=B(e);var h=e.Handle.ToString();bool inside=selected.Any(s=>InWindow(s.viewport,b));
     if(e is Polyline && inside && e.Visible && layers.Contains(e.Layer)){
      model.Add(Curves((Polyline)e));continue;
     }
     if(!(e is Dimension ||rx=="TDbRadiusDim"||rx=="TDbSymbCoord"||rx=="TDbDimension2"))continue;
     var lay=(LayerTableRecord)t.GetObject(e.LayerId,OpenMode.ForRead);
     if(inside)annotations.Add(Ann(e,lay));
     if(!e.Visible||lay.IsOff||lay.IsFrozen)continue;
     var d=e as Dimension;
     var grips=Grips(e);
     var childProps=rx=="TDbDimension2"?NativeHeight(e):new[]{0.0,0.0};
     samples.Add(new{h,rx,e.Layer,dimtxt=childProps[0],dimscale=childProps[1],grips=grips.Select(V).ToArray(),scale=d==null?Quantity(e,"Scale"):d.Dimtxt,
           style=d==null?"":d.DimensionStyleName,text=d==null?"":d.DimensionText});
    }
    File.WriteAllLines(FileAt("proof-select.txt"),selected.OrderBy(x=>x.code).Select(x=>x.code).ToArray(),System.Text.Encoding.ASCII);
    Atomic("native.json",new{status="READ",sha256=sha,model,annotations,view,plots,layers,samples});
   }
  }catch(System.Exception ex){Atomic("native.json",new{status="FAILED",error=ex.ToString()});}
 }
 class Ink{public string text;public Extents3d extent;public double h;}
 static void Find(DBObject obj,int depth,Matrix3d mat,List<Ink> ink){
  if(depth>5)return;var d=obj as DBText;var n=obj as MText;
  if(d!=null||n!=null){
   using(var v=(Entity)obj.Clone()){v.TransformBy(mat);ink.Add(new Ink{text=d!=null?d.TextString:n.Text,extent=v.GeometricExtents,h=d!=null?d.Height:n.TextHeight});}
   return;
  }
  var e=obj as Entity;if(e==null||e is Curve||e is Hatch||e is Solid)return;
  var a=new DBObjectCollection();
  try{e.Explode(a);foreach(DBObject q in a)Find(q,depth+1,mat,ink);}
  catch(Autodesk.AutoCAD.Runtime.Exception ex){if(ex.ErrorStatus!=ErrorStatus.NotApplicable)throw;}
  finally{foreach(DBObject q in a)q.Dispose();}
 }
 static Ink RadiusInk(Entity e,Point3d o,Vector3d u){
  var transform=Matrix3d.Rotation(-Math.Atan2(u.Y,u.X),Vector3d.ZAxis,Point3d.Origin)*Matrix3d.Displacement(Point3d.Origin-o);
  var found=new List<Ink>();Find(e,0,transform,found);
  return found.Single(x=>x.text.TrimStart().StartsWith("R",StringComparison.Ordinal));
 }
 static object ReadAnnotation(Entity n){
  var boxes=new List<Ink>();Find(n,0,Matrix3d.Identity,boxes);
  var d=n as Dimension;var ext=n.GeometricExtents;
  return new{h=n.Handle.ToString(),rx=n.GetRXClass().Name,n.Layer,measure=d==null?(double?)null:d.Measurement,g=Grips(n).Select(V).ToArray(),box=new[]{ext.MinPoint.X,ext.MinPoint.Y,ext.MaxPoint.X,ext.MaxPoint.Y},ink=boxes.Select(k=>new{text=k.text,k.h,box=new[]{k.extent.MinPoint.X,k.extent.MinPoint.Y,k.extent.MaxPoint.X,k.extent.MaxPoint.Y}}).ToArray()};
 }
 static Point3d Above(Point3d a,Point3d b,double effectiveHeight,double twist){
   var u=(b-a).GetNormal();
   var paper=u.RotateBy(twist,Vector3d.ZAxis);
   if(paper.X < -1e-8 || (Math.Abs(paper.X)<1e-8 && paper.Y<0))u=-u;
   var n=new Vector3d(-u.Y,u.X,0);
   return a+(b-a)*.5+n*effectiveHeight;
 }
 // A native width may inherit an old child style even at the correct scale.
 // Never edit a donor, nor any other dimension referring to it.
 static double[] WidthUnits(Entity e){
   var parts=new DBObjectCollection();
   try{
     e.Explode(parts);
     var child=parts.Cast<DBObject>().OfType<Dimension>().Single();
     return new[]{child.Dimtxt*child.Dimscale,child.Dimlfac,child.Measurement};
   }finally{foreach(DBObject part in parts)part.Dispose();}
 }
 static void FitNewWidthStyle(Entity e,double wanted){
   var db=e.Database;var tx=db.TransactionManager.TopTransaction;
   var table=(DimStyleTable)tx.GetObject(db.DimStyleTableId,OpenMode.ForRead);
   string name=Convert.ToString(Field(e,"DimStyle"));
   Need(table.Has(name),"Missing original width style "+name);
   var donor=(DimStyleTableRecord)tx.GetObject(table[name],OpenMode.ForRead);
   var initial=WidthUnits(e);var expected=Grips(e);
   Need(initial[0]>0 && initial[1]>0 && wanted>0 && donor.Dimtxt>0,"Invalid width donor units");
   double adjust=wanted/initial[0];
   for(int pass=0;pass<2;pass++){
     string key="CXPW_"+donor.Handle.ToString()+"_"+(long)Math.Round(adjust*10000000)+"_"+(long)Math.Round(initial[1]*10000);
     if(!table.Has(key)){
       if(!table.IsWriteEnabled)table.UpgradeOpen();
       var dst=(DimStyleTableRecord)donor.Clone();
       dst.Name=key;dst.Dimtxt=donor.Dimtxt*adjust;dst.Dimlfac=initial[1];
       table.Add(dst);tx.AddNewlyCreatedDBObject(dst,true);
     }
     var clone=(DimStyleTableRecord)tx.GetObject(table[key],OpenMode.ForRead);
     Need(Math.Abs(clone.Dimtxt-donor.Dimtxt*adjust)<.000001 &&
          Math.Abs(clone.Dimlfac-initial[1])<.000001 && clone.Dimtxsty==donor.Dimtxsty,"Width style identity collision");
     Set(e,"DimStyle",key);e.RecordGraphicsModified(true);
     var actual=WidthUnits(e);
     Need(Math.Abs(actual[1]-initial[1])<.000001 && Math.Abs(actual[2]-initial[2])<.000001 &&
          expected.Take(4).Zip(Grips(e).Take(4),(a,b)=>a.DistanceTo(b)).Max()<.000001,
          "Width override changed witnesses or units");
     if(Math.Abs(actual[0]-wanted)<.00001)return;
     Need(actual[0]>0,"Invalid resized child");
     adjust*=wanted/actual[0];
   }
   throw new InvalidOperationException("New width donor did not reach requested native height");
 }
 static object SetWidth(Entity e,Point3d a,Point3d b,double scale,double twist,double paperHeight,bool newRoot=false){
   var init=NativeHeight(e);double before=init[0]*init[1];
   var grips=Grips(e);Need(grips.Length==5,"Not a five-grip cross-width object");
   var midpoint=a+(b-a)*.5;
   double wanted=paperHeight>0?paperHeight*scale:before;
   Need(wanted>0&&before>0,"Native width has no effective text height");
   // Check the display at the requested scale, at its adjacent floating-point
   // representation and after a native style refresh. Never scale the witnesses.
   string trace="";var style=Convert.ToString(Field(e,"DimStyle"));
   if(paperHeight>0&&Math.Abs(before-wanted)>.00001){
      foreach(var probe in new[]{scale,scale+1e-9,scale-1e-9}){
         Set(e,"Scale",probe);
         if(!String.IsNullOrEmpty(style))Set(e,"DimStyle",style);
         e.RecordGraphicsModified(true);
         var effective=NativeHeight(e);
         trace+=" ["+probe.ToString("R")+"=>"+effective[0]*effective[1]+"]";
         if(Math.Abs(effective[0]*effective[1]-wanted)<.00001)break;
      }
      var measured=NativeHeight(e);
      if(Math.Abs(measured[0]*measured[1]-wanted)>.00001){
         Set(e,"Scale",scale);
         var items=new DBObjectCollection();
         try{
            e.Explode(items);
            foreach(var dim in items.Cast<DBObject>().OfType<Dimension>()){
               trace+=" donor="+style+" childStyle="+dim.DimensionStyleName+" factor="+dim.Dimlfac;
               using(var rec=dim.GetDimstyleData())trace+=" baseTxt="+rec.Dimtxt+" baseScale="+rec.Dimscale;
            }
         }finally{foreach(DBObject obj in items)obj.Dispose();}
      }
   }
   if(newRoot && paperHeight>=3.5-1e-7 && Math.Abs(WidthUnits(e)[0]-wanted)>.00001){
     FitNewWidthStyle(e,wanted);
     trace+=" derived="+Convert.ToString(Field(e,"DimStyle"));
   }
   var target=Above(a,b,wanted,twist);
   Move(e,4,target);
   var p=Grips(e);var child=NativeHeight(e);
   var normal=(target-midpoint).GetNormal();
   double signed=(p[4]-midpoint).DotProduct(normal);
   double lateral=(p[4]-midpoint).DotProduct((b-a).GetNormal());
   double actual=child[0]*child[1];
   var detail=" desired="+wanted+" initialChild="+before+" dimtxt="+child[0]+" dimscale="+child[1]+
         " child="+actual+" G4normal="+signed+" G4tangent="+lateral+" nativeScale="+Quantity(e,"Scale")+trace;
   Need(p[0].DistanceTo(a)<.0001&&p[1].DistanceTo(b)<.0001&&p[2].DistanceTo(a)<1e-6&&p[3].DistanceTo(b)<1e-6,
      "Width witnesses moved"+detail);
   Need(actual>0&&Math.Abs(actual-wanted)<.00001,"Width effective height differs"+detail);
   Need(p[4].DistanceTo(target)<.0001,"Width grip differs"+detail);
   Need(paperHeight<=0||Math.Abs(Quantity(e,"Scale")-scale)<1e-6,"Width native scale differs"+detail);
   return new{trace,initialChild=before,dimtxt=child[0],dimscale=child[1],effectiveHeight=actual,expectedHeight=wanted,
         controlNormal=signed,controlTangent=lateral,actualScale=Quantity(e,"Scale"),actualWidth=p[2].DistanceTo(p[3])};
 }
 static object RepairWidth(Database db,NewItem it){
   using(var t=db.TransactionManager.StartTransaction()){
     var e=At(db,t,it.template,OpenMode.ForWrite);
     Need(e.Visible && e.GetRXClass().Name=="TDbDimension2" && e.Layer==it.layer,"Unbound target");
     var g=Grips(e);
     Need(g.Length==5 && g[2].DistanceTo(P(it.a))<.0001 && g[3].DistanceTo(P(it.b))<.0001,"Width station mismatch");
     var old=Convert.ToString(Field(e,"DimStyle"));
     if(!String.IsNullOrEmpty(it.style))Set(e,"DimStyle",it.style);
     var a=g[2];var b=g[3];
     if(it.guide!=null&&it.point!=null){
       var nextA=P(it.guide);var nextB=P(it.point);
       Need(Math.Abs(a.DistanceTo(b)-nextA.DistanceTo(nextB))<1e-5,"Cross-width changed");
       var x=b-a;var y=nextB-nextA;
       var theta=Math.Atan2(y.Y,y.X)-Math.Atan2(x.Y,x.X);
       e.TransformBy(Matrix3d.Displacement(nextA-a)*Matrix3d.Rotation(theta,Vector3d.ZAxis,a));
       a=nextA;b=nextB;
     }
     Set(e,"Scale",it.scale);SetWidth(e,a,b,it.scale,it.twist,it.paperHeight);
     var after=Grips(e);
     var info=new{previousStyle=old,actualStyle=Field(e,"DimStyle"),it.key,kind="width",it.src,it.segment,new_handle=it.template,prior=g.Select(V).ToArray(),after=after.Select(V).ToArray(),scale=Get(e,"Scale")};
     t.Commit();
     return info;
   }
 }
 static object ShiftRod(Database db,NewItem it){
   using(var t=db.TransactionManager.StartTransaction()){
    var e=At(db,t,it.template,OpenMode.ForWrite);var g=Grips(e);
    Need(e.Visible && e.GetRXClass().Name=="TDbRadiusDim"&&g.Length==4,"Expected bound TDbRadiusDim");
    Need(Flat(g[0]).DistanceTo(P(it.center))<1e-6 && Flat(g[2]).DistanceTo(P(it.a))<1e-6,"Radius binding changed");
    e.TransformBy(Matrix3d.Rotation(it.rotation,Vector3d.ZAxis,g[0]));
    var revised=Grips(e);
    Need(g[0].DistanceTo(revised[0])<1e-6 && Math.Abs(g[0].DistanceTo(g[2])-revised[0].DistanceTo(revised[2]))<1e-6
       && Flat(revised[2]).DistanceTo(P(it.b))<1e-5,"Arc drift");
    var rec=new{it.key,it.kind,it.src,it.segment,new_handle=it.template,angle=it.rotation};
    t.Commit();return rec;
   }
 }
 // Inspect actual regenerated primitives. A donor name alone is not evidence of a gap.
 sealed class TipPair {
  public List<Point3d> ends=new List<Point3d>();
  public List<Point3d> ticks=new List<Point3d>();
  public List<double> widths=new List<double>();
  public List<double> lengths=new List<double>();
  public string text="";
  public double[] distances=new double[0];
  public double maxGap=-1;
  public double tickDistance=-1;
  public double tickReach=0;
  public List<Point3d> start=new List<Point3d>();public List<Point3d> finish=new List<Point3d>();public double clearance=-1;
  public bool measured=false;
 }
 static void Dash(Entity e,TipPair p,int depth){
  var line=e as Polyline;
  if(line!=null&&line.NumberOfVertices==2&&!line.Closed&&Math.Abs(line.GetBulgeAt(0))<1e-8){
   Point3d x=line.GetPoint3dAt(0),y=line.GetPoint3dAt(1);
   p.start.Add(x);p.finish.Add(y);p.ticks.Add(x+(y-x)*.5);p.widths.Add(Math.Max(line.GetStartWidthAt(0),line.GetEndWidthAt(0)));p.lengths.Add(x.DistanceTo(y));return;
  }
  var block=e as BlockReference;
  if(block==null||depth>0)return;
  var parts=new DBObjectCollection();
  try{block.Explode(parts);foreach(DBObject item in parts)if(item is Entity)Dash((Entity)item,p,depth+1);}
  finally{foreach(DBObject item in parts)item.Dispose();}
 }
 static double TickGap(Point3d p,Point3d a,Point3d b){
  Vector3d d=b-a;
  if(d.Length<1e-9)return 0;
  return p.DistanceTo(a+d*Math.Min(1,Math.Max(0,(p-a).DotProduct(d)/d.DotProduct(d))));
 }
 static double Side(Point3d p,Point3d a,Point3d b){
  return (b.X-a.X)*(p.Y-a.Y)-(b.Y-a.Y)*(p.X-a.X);
 }
 static double Separation(Point3d a,Point3d b,Point3d c,Point3d d){
  if(Side(a,c,d)*Side(b,c,d)<0&&Side(c,a,b)*Side(d,a,b)<0)return 0;
  return Math.Min(Math.Min(TickGap(a,c,d),TickGap(b,c,d)),Math.Min(TickGap(c,a,b),TickGap(d,a,b)));
 }
 static TipPair InspectTips(Point3AngularDimension a){
  var p=new TipPair();var all=new DBObjectCollection();
  try{
   a.Explode(all);
   foreach(DBObject item in all){
    var arc=item as Arc;
    if(arc!=null){
     if(arc.Center.DistanceTo(a.CenterPoint)<1e-5){p.ends.Add(arc.StartPoint);p.ends.Add(arc.EndPoint);}
    }else if(item is MText)p.text=((MText)item).Contents;
    else if(item is Entity)Dash((Entity)item,p,0);
   }
  }finally{foreach(DBObject item in all)item.Dispose();}
  if(p.ticks.Count!=2||p.ends.Count<2)return p;
  double best=double.PositiveInfinity;
  for(int i=0;i<p.ends.Count;i++)for(int j=0;j<p.ends.Count;j++){
   if(i==j||p.ends[i].DistanceTo(p.ends[j])<1e-7)continue;
   double x=p.ticks[0].DistanceTo(p.ends[i]),y=p.ticks[1].DistanceTo(p.ends[j]);
   if(Math.Max(x,y)<best){best=Math.Max(x,y);p.distances=new[]{x,y};}
  }
  if(p.distances.Length!=2)return p;
  p.tickDistance=p.ticks[0].DistanceTo(p.ticks[1]);
  p.tickReach=.5*(p.lengths.Sum()+p.widths.Sum());
  p.clearance=Separation(p.start[0],p.finish[0],p.start[1],p.finish[1])-.5*p.widths.Sum();
  p.measured=true;p.maxGap=best;return p;
 }
 static object TickFact(TipPair p){
  return new{p.measured,p.distances,p.maxGap,p.tickDistance,p.tickReach,p.clearance,strokes=p.start.Zip(p.finish,(a,b)=>new[]{V(a),V(b)}).ToArray(),ends=p.ends.Select(V).ToArray(),ticks=p.ticks.Select(V).ToArray(),p.widths,p.lengths};
 }
 static Polyline Shape(BlockTableRecord rec,Transaction tx){
  ObjectId[] ids=rec.Cast<ObjectId>().ToArray();
  if(ids.Length!=1||rec.IsFromExternalReference||rec.IsLayout)return null;
  var x=tx.GetObject(ids[0],OpenMode.ForRead)as Polyline;
  if(x==null||x.Closed||x.NumberOfVertices!=2||Math.Abs(x.GetBulgeAt(0))>1e-8)return null;
  return x;
 }
 static object BindTicks(Database db,Transaction tx,Point3AngularDimension a,NewItem it){
  TipPair p=InspectTips(a);
  if(!p.measured)return new{action="VERIFY_OTHER_TIP",before=TickFact(p)};
  if(p.maxGap<1e-5){Need(p.clearance>1e-5,"Overlapping terminal strokes "+it.key);return new{action="KEEP_CONTACT",before=TickFact(p)};}
  Need(!a.Dimsah&&a.Dimtsz==0&&!a.Dimblk.IsNull&&a.Dimasz>1e-7,"Unverified tip type "+it.key);
  var donor=(BlockTableRecord)tx.GetObject(a.Dimblk,OpenMode.ForRead);
  // Only repair the importer signature. An intentional custom arrow may
  // have exactly the same stroke and setback. Its name alone is not proof.
  var legacy=System.Text.RegularExpressions.Regex.IsMatch(donor.Name,
    @"\A[^\|*]+_(?:\$[0-9]+\$)+_ARCHTICK_"+donor.Handle.ToString()+@"\z",
    System.Text.RegularExpressions.RegexOptions.IgnoreCase|System.Text.RegularExpressions.RegexOptions.CultureInvariant);
  Need(legacy,"Unverified custom arrow; keep for review "+it.key);
  var x=Shape(donor,tx);
  Need(x!=null,"Unsupported arrow geometry "+it.key);
  var start=x.GetPoint3dAt(0)-donor.Origin;var last=x.GetPoint3dAt(1)-donor.Origin;
  // Only the known symmetric solid slash has these normalized coordinates.
  Need((start+last).Length<1e-6&&Math.Abs(Math.Abs(start.X)-.5)<1e-6&&Math.Abs(start.X-start.Y)<1e-6&&Math.Abs(start.Z)<1e-6
   &&Math.Abs(x.ConstantWidth-.4)<1e-6,"Non-standard dash; keep original and verify "+it.key+" "+start+" / "+last+" width "+x.ConstantWidth);
  Need(p.distances.All(z=>Math.Abs(z-a.Dimasz*a.Dimscale)<1e-4),"Gap is not symmetric arrow retreat "+it.key);
  var table=(BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForRead);const string canonical="_ARCHTICK";ObjectId id;
  if(table.Has(canonical)){
   id=table[canonical];var rec=(BlockTableRecord)tx.GetObject(id,OpenMode.ForRead);var y=Shape(rec,tx);
   Need(y!=null&&rec.Origin.DistanceTo(donor.Origin)<1e-7&&Math.Abs(x.ConstantWidth-y.ConstantWidth)<1e-7&&
     x.GetPoint3dAt(0).DistanceTo(y.GetPoint3dAt(0))<1e-7&&x.GetPoint3dAt(1).DistanceTo(y.GetPoint3dAt(1))<1e-7,"Existing canonical block differs; no replacement "+it.key);
  }else{
   table.UpgradeOpen();var rec=new BlockTableRecord{Name=canonical,Origin=donor.Origin};
   id=table.Add(rec);tx.AddNewlyCreatedDBObject(rec,true);var y=(Entity)x.Clone();rec.AppendEntity(y);tx.AddNewlyCreatedDBObject(y,true);
  }
  Point3d t=a.TextPosition;double rot=a.TextRotation;
  a.Dimblk=id;a.RecomputeDimensionBlock(true);
  TipPair q=InspectTips(a);
  Need(q.measured&&q.maxGap<1e-5&&q.clearance>1e-5&&p.text==q.text&&p.widths.Zip(q.widths,(v,w)=>Math.Abs(v-w)).Max()<1e-6&&
       p.lengths.Zip(q.lengths,(v,w)=>Math.Abs(v-w)).Max()<1e-6&&t.DistanceTo(a.TextPosition)<1e-6&&Math.Abs(rot-a.TextRotation)<1e-7&&
       a.CenterPoint.DistanceTo(P(it.center))<1e-6&&a.XLine1Point.DistanceTo(P(it.a))<1e-6&&a.XLine2Point.DistanceTo(P(it.b))<1e-6&&
       Math.Abs(a.CenterPoint.DistanceTo(a.ArcPoint)-a.CenterPoint.DistanceTo(P(it.guide)))<1e-6,
       "Tick correction changed a protected control or lacks clearance "+it.key);
  return new{action="REBIND_VERIFIED_SLASH",donor=donor.Name,before=TickFact(p),after=TickFact(q)};
 }
 static object New(Database db,NewItem it){
  using(var tx=db.TransactionManager.StartTransaction()){
   var model=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
   var lt=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForRead);
   var id=lt[it.layer];Entity e;object widthEvidence=null,tickEvidence=null;
   var copy=At(db,tx,it.template);
   Need(copy.OwnerId==model.ObjectId,"Invalid donor owner");
   if(it.kind=="angle"){
    var a=(Point3AngularDimension)copy.Clone();
    a.XLine1Point=P(it.a);a.XLine2Point=P(it.b);a.CenterPoint=P(it.center);a.ArcPoint=P(it.guide);
    a.DimensionText="";a.Dimtmove=2;a.UsingDefaultTextPosition=false;a.TextPosition=P(it.text);a.ArcPoint=P(it.guide);e=a;
    a.Dimscale=1;a.Dimexo=3*it.scale;a.Dimexe=2.5*it.scale;a.Dimgap=.4*it.scale;
    a.Dimtxt=it.paperHeight*it.scale;a.Dimasz=1.6*it.scale;a.Dimtad=1;a.Dimtih=false;a.Dimtoh=false;
    a.Dimadec=2;a.Dimazin=0;if(it.pavingText)a.Dimtfill=1;a.Dimlfac=1000;a.TextRotation=it.rotation;
    a.DimensionText="";a.Dimtmove=2;a.UsingDefaultTextPosition=false;
    a.TextPosition=P(it.text);
    e.LayerId=id; e.Visible=true;Add(tx,model,e);a.RecomputeDimensionBlock(true);
    tickEvidence=BindTicks(db,tx,a,it);
    Need(Math.Abs(a.Measurement-it.expected)<1e-6&&a.Dimtmove==2,"Constructed candidate changed measured native angular sector "+a.Measurement);
   }else if(it.kind=="length"){
    var a=(AlignedDimension)copy.Clone();a.XLine1Point=P(it.a);a.XLine2Point=P(it.b);a.DimLinePoint=P(it.guide);a.Dimdec=0;a.DimensionText="";
    a.Dimtmove=2;a.UsingDefaultTextPosition=false;a.TextPosition=P(it.text);e=a;
    a.Dimscale=1;a.Dimexo=3*it.scale;a.Dimexe=2.5*it.scale;a.Dimgap=.4*it.scale;
    a.Dimtxt=it.paperHeight*it.scale;a.Dimasz=1.6*it.scale;a.Dimtad=1;a.Dimtih=false;a.Dimtoh=false;
    a.Dimadec=2;a.Dimlfac=1000;a.TextRotation=it.rotation;
    a.DimensionText="";a.Dimtmove=2;a.UsingDefaultTextPosition=false;
    a.TextPosition=P(it.text);
    e.LayerId=id; e.Visible=true;Add(tx,model,e);a.RecomputeDimensionBlock(true);
    Need(Math.Abs(a.XLine1Point.DistanceTo(a.XLine2Point)-it.expected)<1e-6,"Changed platform finite length");
   }else if(it.kind=="width"){
    var a=P(it.a);var b=P(it.b);var sample=copy;
    var g=Grips(sample);Need(sample.GetRXClass().Name=="TDbDimension2"&&g.Length==5,"Native width mother missing");
    if((g[3]-g[2]).DotProduct(b-a)<0){var qp=a;a=b;b=qp;}
    var u=b-a;var v=g[3]-g[2];var theta=Math.Atan2(u.Y,u.X)-Math.Atan2(v.Y,v.X);
    e=(Entity)sample.Clone();
    e.TransformBy(Matrix3d.Displacement(a-g[2])*Matrix3d.Rotation(theta,Vector3d.ZAxis,g[2]));
    e.LayerId=id;Add(tx,model,e);if(!String.IsNullOrEmpty(it.style))Set(e,"DimStyle",it.style);Set(e,"Scale",it.scale);Move(e,3,b);if(Grips(e)[2].DistanceTo(a)>1e-7)Move(e,2,a);widthEvidence=SetWidth(e,a,b,it.scale,it.twist,it.paperHeight,true);
    var p=Grips(e);Need(p[2].DistanceTo(a)<1e-6&&p[3].DistanceTo(b)<1e-6&&p[4].DistanceTo(Above(a,b,it.paperHeight*it.scale,it.twist))<.0001&&Math.Abs(p[2].DistanceTo(p[3])-it.expected)<.0001,"Width or midline label displaced "+p[2].DistanceTo(a)+" "+p[3].DistanceTo(b)+" "+p[4].DistanceTo(a+u*.5)+" true "+p[2].DistanceTo(p[3]));
   }else if(it.kind=="coord"){
    var sample=copy;var g=Grips(sample);
    var p=P(it.point);var k=P(it.knee);var end=P(it.end);
    Need(sample.GetRXClass().Name=="TDbSymbCoord"&&g.Length==3,"Native coord mother missing");
    e=(Entity)sample.Clone();e.LayerId=id;Add(tx,model,e);e.TransformBy(Matrix3d.Displacement(p-g[0]));
    if(Math.Abs(it.twist)>1e-10)e.TransformBy(Matrix3d.Rotation(-it.twist,Vector3d.ZAxis,p));
    Set(e,"Scale",it.scale);
    Move(e,1,k);Move(e,2,end);Set(e,"XValue",p.Y);Set(e,"YValue",p.X);
    var v=Grips(e);
    Need(v[0].DistanceTo(p)<1e-7&&v[1].DistanceTo(k)<.00005&&v[2].DistanceTo(end)<.00005&&Math.Abs(Convert.ToDouble(Get(e,"XValue"))-p.Y)<1e-7&&Math.Abs(Convert.ToDouble(Get(e,"YValue"))-p.X)<1e-7,"Native coordinate placement or value differs");
   }else{
    Need(it.kind=="radius","Unknown operation");
    var sample=copy;var g=Grips(sample);var c=P(it.center);var p=P(it.point);
    var a=Flat(g[2])-Flat(g[0]);var b=p-c;
    var target=new Vector3d(it.direction[0],it.direction[1],0).GetNormal();
    var theta=Math.Atan2(b.Y,b.X)-Math.Atan2(a.Y,a.X);
    Need(sample.GetRXClass().Name=="TDbRadiusDim"&&g.Length==4&&Math.Abs(b.Length-it.radius)<.00001,"Finite arc check failed");
    e=(Entity)sample.Clone();e.LayerId=id;Add(tx,model,e);
    var anchor=new Point3d(c.X,c.Y,g[0].Z);
    e.TransformBy(Matrix3d.Displacement(anchor-g[0])*Matrix3d.Rotation(theta,Vector3d.ZAxis,g[0])*Matrix3d.Scaling(it.radius/a.Length,g[0]));
    Set(e,"Scale",it.scale);Set(e,"ScaleFactors","1000");e.ColorIndex=3;e.Visible=true;e.RecordGraphicsModified(true);
    var r=Grips(e);
    if(Flat(r[2]).DistanceTo(p)>1e-6)Move(e,2,new Point3d(p.X,p.Y,r[2].Z));
    r=Grips(e);
    Need(Flat(r[0]).DistanceTo(c)<.0001&&Flat(r[2]).DistanceTo(p)<.0001,"New radius true center or arrow differs");
    var u=target;var v=new Vector3d(-u.Y,u.X,0);var arrow=r[2];
    var font=RadiusInk(e,arrow,u);
    double L=Math.Max(it.leader,font.extent.MaxPoint.X-font.extent.MinPoint.X+.40*font.h);
    var foot=arrow+u*L;
    Move(e,1,foot);
    for(int pass=0;pass<4;pass++){
     font=RadiusInk(e,arrow,u);
     var yy=it.textSide>0?.18*font.h-font.extent.MinPoint.Y:-.18*font.h-font.extent.MaxPoint.Y;
     var xx=L-font.extent.MaxPoint.X;
     if(Math.Abs(yy)<.015*font.h&&Math.Abs(xx)<.015*font.h)break;
     Move(e,3,Grips(e)[3]+u*xx+v*yy);
    }
    font=RadiusInk(e,arrow,u);
    var f=Grips(e);var expected="R"+Math.Round(it.radius*1000,MidpointRounding.AwayFromZero).ToString("0");
    Need(font.text.Trim()==expected&&Flat(f[2]).DistanceTo(p)<.0001&&Math.Abs(font.extent.MaxPoint.X-L)<.15*font.h&&f[1].DistanceTo(foot)<.0001,"Radius text or terminal readback: text="+font.text+" expected="+expected+" axis="+Math.Abs(font.extent.MaxPoint.X-L)+" end="+f[1].DistanceTo(foot)+" arrow="+Flat(f[2]).DistanceTo(p));
   }
   e.RecordGraphicsModified(true);
   var read=ReadAnnotation(e);
   tx.Commit();
   return new{it.key,it.role,it.kind,it.sheet,it.src,it.segment,it.pred_conflicts,it.pred_cut,new_handle=e.Handle.ToString(),widthEvidence,tickEvidence,readback=read};
  }
 }
 [CommandMethod("GRIDWRITE")]
 public void Run(){
  var doc=App.DocumentManager.MdiActiveDocument;var db=doc.Database;
  var timer=Stopwatch.StartNew();
  var rows=new List<object>();var failed=new List<object>();
  try{
   while(!File.Exists(FileAt("job.json"))){
    if(timer.Elapsed.TotalSeconds>175||File.Exists(FileAt("stop")))return;
    System.Threading.Thread.Sleep(120);
   }
   var job=J.Deserialize<Job>(File.ReadAllText(FileAt("job.json")));
   Need(Sha(doc.Name)==job.sha&&job.sha==Environment.GetEnvironmentVariable("CAD_GRID_SHA"),"Wrong copy");
   string output=FileAt("saved.dwg");
   Need(!File.Exists(output)&&job.marks.Length>0,"Wrong output or empty batch");
   timer.Restart();
   foreach(var mark in job.marks){
    try { rows.Add(mark.kind=="width_repair"?RepairWidth(db,mark):mark.kind=="slide_radius"?ShiftRod(db,mark):New(db,mark)); }
    catch(System.Exception ex){failed.Add(new{mark.key,mark.kind,message=ex.Message});}
   }
   Need(failed.Count==0,"Partial generation, no commit to delivery");
   double elapsed=timer.Elapsed.TotalSeconds;timer.Restart();
   doc.Editor.Regen();db.SaveAs(output,DwgVersion.AC1032);
   Atomic("write.json",new{status="SAVED",input=job.sha,file=output,sha256=Sha(output),seconds=elapsed,save=timer.Elapsed.TotalSeconds,rows});
  }catch(System.Exception ex){Atomic("write.json",new{status="FAILED",error=ex.Message,failed,rows});}
 }
}
