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
public partial class ViewText {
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

 static readonly List<object> words=new List<object>(),errors=new List<object>();
 static string layout="";static List<double[]> clips=new List<double[]>();static double[] bound;
 static Dictionary<string,object> indices=new Dictionary<string,object>();
 static Dictionary<string,object> rivers=new Dictionary<string,object>();
 static void IndexCircles(Entity e,List<object> circles,int depth){
   var c=e as Circle;
   if(c!=null){circles.Add(new{x=c.Center.X,y=c.Center.Y,r=c.Radius});return;}
   if(depth>=5||e is DBText||e is MText||e is Curve||e is Solid||e is Hatch)return;
   var parts=new DBObjectCollection();
   try{e.Explode(parts);foreach(DBObject part in parts)if(part is Entity)IndexCircles((Entity)part,circles,depth+1);}
   finally{foreach(DBObject part in parts)part.Dispose();}
 }
 static void IndexFacts(Entity e,string root){
   var circles=new List<object>();var parts=new DBObjectCollection();
   try{e.Explode(parts);
    foreach(DBObject part in parts)if(part is Entity)IndexCircles((Entity)part,circles,1);
    indices.Add(root,new{height=Convert.ToDouble(Get(e,"Height")),scale=Convert.ToDouble(Get(e,"Scale")),font=Convert.ToString(Get(e,"FontStyle")),circles,grips=Grips(e).Select(P).ToArray()});
   }finally{foreach(DBObject p in parts)p.Dispose();}
 }
 static void RiverFacts(BlockReference b,string root){
   var parts=new List<object>();
   var rec=(BlockTableRecord)tx.GetObject(b.BlockTableRecord,OpenMode.ForRead);
   foreach(ObjectId id in rec){
     var l=tx.GetObject(id,OpenMode.ForRead)as Line;
     if(l!=null)parts.Add(new[]{P(l.StartPoint.TransformBy(b.BlockTransform)),P(l.EndPoint.TransformBy(b.BlockTransform))});
   }
   foreach(ObjectId id in b.AttributeCollection){
     var a=(AttributeReference)tx.GetObject(id,OpenMode.ForRead);
     var fs=(TextStyleTableRecord)tx.GetObject(a.TextStyleId,OpenMode.ForRead);
     parts.Add(new{style=fs.Name,font=fs.FileName,bigfont=fs.BigFontFileName,text=a.TextString,ht=a.Height,angle=a.Rotation,center=P(a.AlignmentPoint),lo=P(a.GeometricExtents.MinPoint),hi=P(a.GeometricExtents.MaxPoint)});
   }
   using(var x=b.GetXDataForApplication("RIVER_VP_1")){if(x!=null)rivers.Add(root,new{key=x.AsArray()[1].Value.ToString(),parts});}
 }
 static Transaction tx;static Request req;
 static Dictionary<ObjectId,LayerTableRecord> layers=new Dictionary<ObjectId,LayerTableRecord>();
 static void Walk(Entity e,Matrix3d m,string root,string type,string lay,string addr,string via,int depth,HashSet<string> mask){
   if(e==null||!e.Visible)return;
   if(depth>10){errors.Add(new{root,type,reason="too deep"});return;}
   if(e is AttributeDefinition&&!((AttributeDefinition)e).Constant)return;
   if(e is AttributeReference&&((AttributeReference)e).Invisible)return;
   var d=e as DBText;var t=e as MText;var b=e as BlockReference;var dim=e as Dimension;
   string rx=e.GetRXClass().Name;
   if(d==null&&t==null&&b==null&&dim==null&&!rx.StartsWith("TDb")&&!(e is MLeader)&&!(e is Table)&&!(e is Leader))return;
   if(!e.ObjectId.IsNull&&!e.LayerId.IsNull){
    LayerTableRecord l;
    if(!layers.TryGetValue(e.LayerId,out l))layers[e.LayerId]=l=(LayerTableRecord)tx.GetObject(e.LayerId,OpenMode.ForRead);
    if(l.IsOff||l.IsFrozen||!l.IsPlottable)return;
    if(l.Name!="0"||lay==null){lay=l.Name;mask=new HashSet<string>(mask);mask.Add(lay);}
    if(root==null){root=H(e);type=rx;}
   }
   if(type==null)type=rx;
   if(depth==0&&rx=="TDbSymbIndexPointer")IndexFacts(e,root);
   if(depth==0&&b!=null&&lay=="RV-FLOW")RiverFacts(b,root);
   if(d!=null||t!=null){
    string s=d==null?t.Text:d.TextString;
    if(String.IsNullOrWhiteSpace(s))return;
    double ang=d==null?t.Rotation:d.Rotation;
    double height=(d==null?t.TextHeight:d.Height)*new Vector3d(-Math.Sin(ang),Math.Cos(ang),0).TransformBy(m).Length;
    Extents3d ex=e.GeometricExtents;ex.TransformBy(m);
    if(!clips.Any(x=>x[0]<=ex.MaxPoint.X&&x[2]>=ex.MinPoint.X&&x[1]<=ex.MaxPoint.Y&&x[3]>=ex.MinPoint.Y))return;
    words.Add(new{root,type,lay,addr,via,layout,s,mask,lo=P(ex.MinPoint),hi=P(ex.MaxPoint),height,mixed=t!=null&&t.Contents.Contains(@"\H")});return;
   }
   if(b!=null){
    var rec=(BlockTableRecord)tx.GetObject(b.BlockTableRecord,OpenMode.ForRead);
    if(rec.IsFromExternalReference||rec.Name.Contains("嵌入底图")||rec.Name.Contains("地形底图")){via=via+"/"+rec.Name;root=null;type=null;}
    foreach(ObjectId h in b.AttributeCollection)Walk(tx.GetObject(h,OpenMode.ForRead)as Entity,m,root,type,lay,addr+"/"+h.Handle.ToString(),via,depth+1,mask);
    var mm=m*b.BlockTransform;
    foreach(ObjectId h in rec)Walk(tx.GetObject(h,OpenMode.ForRead)as Entity,mm,root,type,lay,addr+"/"+h.Handle.ToString(),via,depth+1,mask);
    return;
   }
   if(rx.StartsWith("TDb")&&!rx.Contains("Text")&&!rx.Contains("Dim")&&!rx.Contains("Symb")&&!rx.Contains("Anno")&&!rx.Contains("Label")&&!rx.Contains("Table"))return;
   if(dim!=null&&e.ObjectId.IsNull&&type=="TDbDimension2"){
    var xy=dim.TextPosition.TransformBy(m);
    if(xy.DistanceTo(Point3d.Origin)<1e-8&&bound!=null)xy=new Point3d((bound[0]+bound[2])/2,(bound[1]+bound[3])/2,0);double hh=dim.Dimtxt*dim.Dimscale;var ht=hh*Vector3d.YAxis.TransformBy(m).Length;
    if(ht>0&&clips.Any(g=>g[0]<=xy.X&&g[1]<=xy.Y&&xy.X<=g[2]&&xy.Y<=g[3])){words.Add(new{root,type,lay,addr,via,layout,s=dim.Measurement.ToString(),mask,lo=P(xy),hi=P(xy),height=ht,mixed=false});}return;
   }
   var parts=new DBObjectCollection();
   try{e.Explode(parts);int index=0;
    foreach(DBObject p in parts)Walk(p as Entity,m,root,type,lay,addr+"."+(index++),via,depth+1,mask);
   }finally{foreach(DBObject p in parts)p.Dispose();}
 }
 [CommandMethod("CADREPAIRREAD")]
 public void Read(){
  try{
   var db=App.DocumentManager.MdiActiveDocument.Database;
   req=Scope(db);var views=new List<object>();
   using(tx=db.TransactionManager.StartTransaction()){
    var bt=(BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForRead);
    foreach(DBDictionaryEntry le in (DBDictionary)tx.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
     var ll=(Layout)tx.GetObject(le.Value,OpenMode.ForRead);if(ll.ModelType)continue;
     var ps=(BlockTableRecord)tx.GetObject(ll.BlockTableRecordId,OpenMode.ForRead);
     foreach(ObjectId h in ps){var v=tx.GetObject(h,OpenMode.ForRead)as Viewport;if(v==null||v.Number==1||v.Width<20)continue;
      views.Add(new{vp=H(v),layout=ll.LayoutName,pc=P(v.CenterPoint),view=v.ViewCenter.ToArray(),target=P(v.ViewTarget),z=v.CustomScale,twist=v.TwistAngle,w=v.Width,h=v.Height,clip=v.NonRectClipOn,perspective=v.PerspectiveOn,on=v.On,dir=v.ViewDirection.ToArray(),frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(x=>((LayerTableRecord)tx.GetObject(x,OpenMode.ForRead)).Name).ToArray()});}
    }
    foreach(DBDictionaryEntry le in (DBDictionary)tx.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
     var ll=(Layout)tx.GetObject(le.Value,OpenMode.ForRead);if(ll.ModelType)continue;
     layout=ll.LayoutName;clips.Clear();var ps=(BlockTableRecord)tx.GetObject(ll.BlockTableRecordId,OpenMode.ForRead);
     foreach(ObjectId h in ps){var v=tx.GetObject(h,OpenMode.ForRead)as Viewport;if(v==null||v.Number==1||v.Width<20)continue;
      clips.Add(new[]{v.CenterPoint.X-v.Width/2,v.CenterPoint.Y-v.Height/2,v.CenterPoint.X+v.Width/2,v.CenterPoint.Y+v.Height/2});}
     foreach(ObjectId h in ps)try{var source=tx.GetObject(h,OpenMode.ForRead)as Entity;bound=null;if(source!=null&&source.GetRXClass().Name=="TDbDimension2"){var ex=source.GeometricExtents;bound=new[]{ex.MinPoint.X,ex.MinPoint.Y,ex.MaxPoint.X,ex.MaxPoint.Y};}Walk(source,Matrix3d.Identity,null,null,null,h.Handle.ToString(),"",0,new HashSet<string>());}catch(System.Exception e){errors.Add(new{root=h.Handle.ToString(),layout,reason=e.Message});}
    }
    layout="";clips.Clear();clips.AddRange(req.boxes);
    var ms=(BlockTableRecord)tx.GetObject(bt[BlockTableRecord.ModelSpace],OpenMode.ForRead);
    foreach(ObjectId id in ms)try{var source=tx.GetObject(id,OpenMode.ForRead)as Entity;bound=null;if(source!=null&&source.GetRXClass().Name=="TDbDimension2"){var ex=source.GeometricExtents;bound=new[]{ex.MinPoint.X,ex.MinPoint.Y,ex.MaxPoint.X,ex.MaxPoint.Y};}Walk(source,Matrix3d.Identity,null,null,null,id.Handle.ToString(),"",0,new HashSet<string>());}catch(System.Exception e){errors.Add(new{root=id.Handle.ToString(),rx=tx.GetObject(id,OpenMode.ForRead).GetRXClass().Name,reason=e.ToString().Substring(0,Math.Min(e.ToString().Length,460))});}
   }
   if(req.sheets!=null)File.WriteAllLines(F("proof-select.txt"),req.sheets,System.Text.Encoding.ASCII);
   Send("native.json",new{status="READ",sha256=req.sha,views,words,errors,indices,rivers,plots=(req.sheets??new string[0]).Select(k=>new{code=k})});
  }catch(System.Exception e){Send("native.json",new{status="FAILED",error=e.ToString()});}
 }
 public class Mark{public string root,rx,lay,lead;public double factor;}
 public class Job{public string sha;public Mark[] marks;}
 static object Get(Entity e,string k){var z=e.AcadObject;return z.GetType().InvokeMember(k,System.Reflection.BindingFlags.GetProperty,null,z,null);}
 static void Set(Entity e,string k,double v){var z=e.AcadObject;z.GetType().InvokeMember(k,System.Reflection.BindingFlags.SetProperty,null,z,new object[]{v});}
 static Point3d[] Grips(Entity e){var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);return g.Cast<GripData>().Select(k=>k.GripPoint).ToArray();}
 static void Move(Entity e,int i,Point3d p){
  var g=new GripDataCollection();e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);var ch=new GripDataCollection();ch.Add(g[i]);
  e.MoveGripPointsAt(ch,p-g[i].GripPoint,(MoveGripPointsFlags)0);e.RecordGraphicsModified(true);
 }
 static double[] Child(Entity e){
   var c=new DBObjectCollection();
   try{e.Explode(c);var a=c.Cast<DBObject>().OfType<Dimension>().ToArray();
       Check(a.Length>0,"no derived text");return new[]{a[0].Dimtxt*a[0].Dimscale,a[0].Dimlfac}.Concat(a.Select(q=>q.Measurement)).ToArray();}
   finally{foreach(DBObject v in c)v.Dispose();}
 }
 static double Resize(Entity e,Mark m){
   Check(e.GetRXClass().Name!="TDbSymbIndexPointer","Preserve TCH native index size");
   var d=e as Dimension;var t=e as DBText;
   if(d!=null){
    double size=d.Dimtxt;var value=d.Measurement;var point=d.TextPosition;var text=d.DimensionText;var manual=!d.UsingDefaultTextPosition;
    d.Dimtxt=size*m.factor;
    if(manual)d.TextPosition=point;
    d.RecomputeDimensionBlock(true);
    Check(Math.Abs(value-d.Measurement)<1e-7&&d.DimensionText==text&&(!manual||point.DistanceTo(d.TextPosition)<1e-5),"dimension measure or anchor");return size;
   }
   if(t!=null){var baseHeight=t.Height;t.Height=baseHeight*m.factor;t.AdjustAlignment(t.Database);return baseHeight;}
   string prop=null;
   switch(m.rx){
     case "TDbText":case "TDbSymbMultiLeader":prop="Height";break;
     case "TDbSymbCoord":case "TDbSymbElevation":prop="TextHeight";break;
     case "TDbRadiusDim":prop="Scale";break;
     case "TDbDimension2":{
       var db=e.Database;var tr=db.TransactionManager.TopTransaction;
       var table=(DimStyleTable)tr.GetObject(db.DimStyleTableId,OpenMode.ForRead);
       var name=Convert.ToString(Get(e,"DimStyle"));
       Check(table.Has(name),"unknown style "+name);
       var src=(DimStyleTableRecord)tr.GetObject(table[name],OpenMode.ForRead);
       var measured=Child(e);var gg=Grips(e);
       double wanted=measured[0]*m.factor;var adjust=m.factor;
       for(int attempt=0;attempt<2;attempt++){
       string key="RVH_"+attempt+"_"+H(src)+"_"+(int)Math.Round(adjust*1000000)+"_"+measured[1].ToString("0.####");
       if(!table.Has(key)){
        table.UpgradeOpen();
        var target=(DimStyleTableRecord)src.Clone();target.Name=key;
        target.Dimtxt=src.Dimtxt*adjust;
        target.Dimlfac=measured[1];
        table.Add(target);tr.AddNewlyCreatedDBObject(target,true);
       }
       var a=e.AcadObject;
       a.GetType().InvokeMember("DimStyle",System.Reflection.BindingFlags.SetProperty,null,a,new object[]{key});
       e.RecordGraphicsModified(true);
       var later=Child(e);
       Check(later.Length==measured.Length&&later.Skip(1).Zip(measured.Skip(1),(x,y)=>Math.Abs(x-y)).Max()<1e-5,"measurement or units changed");
       if(Math.Abs(later[0]-wanted)<1e-5)break;
       adjust*=wanted/later[0];
       }
       Check(Math.Abs(Child(e)[0]-wanted)<1e-5,"child style did not follow");
       Check(gg.Take(4).Zip(Grips(e).Take(4),(x,y)=>x.DistanceTo(y)).Max()<1e-6,"witness moved");
       return src.Dimtxt;
     }
     default:throw new InvalidOperationException("unsupported native type");
   }
   double old=Convert.ToDouble(Get(e,prop));
   Check(old>0&&m.factor>=1&&m.factor<3,"unexpected height change");
   var grips=m.rx=="TDbSymbMultiLeader"?Grips(e):null;
   var pre=e.GeometricExtents;var preCtr=pre.MinPoint+(pre.MaxPoint-pre.MinPoint)*.5;
   if(m.rx=="TDbSymbMultiLeader"&&grips.Length==4){
     var label=Convert.ToString(Get(e,"UpText"));
     double sc=Convert.ToDouble(Get(e,"Scale"));Set(e,"Scale",sc*m.factor);
     var dest=grips[0]+(grips[1]-grips[0])*m.factor;
     if(Grips(e)[0].DistanceTo(grips[0])>1e-7)Move(e,0,grips[0]);
     if(Grips(e)[1].DistanceTo(dest)>1e-7)Move(e,1,dest);
     if(Grips(e)[2].DistanceTo(grips[2])>1e-7)Move(e,2,grips[2]);
     var ctl=e.AcadObject;
     ctl.GetType().InvokeMember("UpText",System.Reflection.BindingFlags.SetProperty,null,ctl,new object[]{label});
   }else{
     if(m.rx=="TDbSymbMultiLeader"&&grips.Length>=4)Move(e,1,grips[0]+(grips[1]-grips[0])*m.factor);
     Set(e,prop,Math.Round(old*m.factor+0.00000005,7));
   }
   e.RecordGraphicsModified(true);
   if(m.rx=="TDbSymbMultiLeader"&&grips.Length>=4){
      var ab=Grips(e);var end=grips[0]+(grips[1]-grips[0])*m.factor;
      if(ab[1].DistanceTo(end)>1e-5)Move(e,1,end);
      var cc=Grips(e);
      Check(grips.Length==cc.Length&&grips[0].DistanceTo(cc[0])<1e-5&&grips[2].DistanceTo(cc[2])<1e-5,"anchor or shelf");
   }
   if(m.rx=="TDbText"&&!String.IsNullOrEmpty(m.lead)){
      var db=e.Database;
      var pl=(Polyline)db.TransactionManager.TopTransaction.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(m.lead,16)),0),OpenMode.ForWrite);
      Check(pl.OwnerId==e.OwnerId&&pl.NumberOfVertices==3&&!pl.Closed&&Math.Abs(pl.GetBulgeAt(1))<1e-6,"tree leader");
      var knee=pl.GetPoint3dAt(1);var end=pl.GetPoint3dAt(2);var axis=(end-knee).GetNormal();
      Check((preCtr-knee).DotProduct(axis)>0&&(preCtr-end).DotProduct(axis)<0&&preCtr.DistanceTo(knee)<end.DistanceTo(knee)+1e-5,"tree binding");
      var target=knee+(end-knee)*m.factor;pl.SetPointAt(2,new Point2d(target.X,target.Y));
      var ex=e.GeometricExtents;var center=ex.MinPoint+(ex.MaxPoint-ex.MinPoint)*.5;
      var delta=(preCtr+(target-end)*.5-center).DotProduct(axis);
      e.TransformBy(Matrix3d.Displacement(axis*delta));e.RecordGraphicsModified(true);
   }
   return old;
 }
 [CommandMethod("CADREPAIRWRITE")]
 public void Write(){
  try{
    var db=App.DocumentManager.MdiActiveDocument.Database;
    var begin=DateTime.UtcNow;
    while(!File.Exists(F("job.json"))){if(File.Exists(F("stop"))||(DateTime.UtcNow-begin).TotalSeconds>135)return;System.Threading.Thread.Sleep(150);}
    var req=Scope(db);var batch=js.Deserialize<Job>(File.ReadAllText(F("job.json")));
    Check(batch.sha==req.sha&&!File.Exists(F("saved.dwg"))&&batch.marks.Length>0&&batch.marks.Select(x=>x.root).Distinct().Count()==batch.marks.Length,"invalid scope");
    var success=new List<object>();var held=new List<object>();
    foreach(var m in batch.marks){
     try{
      using(var tr=db.TransactionManager.StartTransaction()){
       var id=db.GetObjectId(false,new Handle(Convert.ToInt64(m.root,16)),0);
       var e=(Entity)tr.GetObject(id,OpenMode.ForWrite);
       var owner=tr.GetObject(e.OwnerId,OpenMode.ForRead)as BlockTableRecord;
       Check(owner!=null&&owner.IsLayout&&e.Layer==m.lay&&e.GetRXClass().Name==m.rx&&m.factor>=1&&m.factor<3,"scope or owner");
       var size=Resize(e,m);
       tr.Commit();
       success.Add(new{m.root,m.rx,m.factor,size});
      }
     }catch(System.Exception err){held.Add(new{m.root,m.rx,reason=err.Message});}
    }
    db.SaveAs(F("saved.dwg"),DwgVersion.Current);
    Send("write.json",new{status="SAVED",input=req.sha,sha256=Hash(F("saved.dwg")),rows=success,held});
  }catch(System.Exception ex){Send("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}