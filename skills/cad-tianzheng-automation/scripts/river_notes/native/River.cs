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
public partial class River {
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
 static List<double[]> Lines(Entity e,Transaction tx,Matrix3d m){
   var vs=new List<double[]>();var a=e as Polyline;var b=e as Polyline2d;var c=e as Line;
   if(a!=null)for(int i=0;i<a.NumberOfVertices;i++)vs.Add(P(a.GetPoint3dAt(i).TransformBy(m)));
   if(b!=null)foreach(ObjectId h in b)vs.Add(P(((Vertex2d)tx.GetObject(h,OpenMode.ForRead)).Position.TransformBy(m)));
   if(c!=null){vs.Add(P(c.StartPoint.TransformBy(m)));vs.Add(P(c.EndPoint.TransformBy(m)));}
   return vs;
 }
 static void Survey(Transaction t,BlockTableRecord ms,Matrix3d m,string parent,int depth,Request req,List<object> rows,Dictionary<string,int> layers){
   foreach(ObjectId id in ms) {
     var e=t.GetObject(id,OpenMode.ForRead)as Entity;
     if(e==null||!e.Visible)continue;var br=e as BlockReference;
     var rec=br==null?null:t.GetObject(br.BlockTableRecord,OpenMode.ForRead)as BlockTableRecord;
     if(rec!=null&&depth<4&&(rec.IsFromExternalReference||rec.Name.Split('|').Last().Contains("嵌入底图")||rec.Name.Split('|').Last().Contains("地形底图"))){
       rows.Add(new{kind="ref",parent,block=rec.Name,layer=e.Layer,pos=P(br.Position),size=rec.Cast<ObjectId>().Count()});
       Survey(t,rec,m*br.BlockTransform,parent+"/"+rec.Name,depth+1,req,rows,layers);continue;}
     Extents3d ext;
     try{ext=e.GeometricExtents;ext.TransformBy(m);}catch{continue;}
     if(!req.boxes.Any(b=>b[0]<=ext.MaxPoint.X&&b[2]>=ext.MinPoint.X&&b[1]<=ext.MaxPoint.Y&&b[3]>=ext.MinPoint.Y))continue;
     string layer=e.Layer,key=layer+" / "+(br==null?e.GetRXClass().Name:rec.Name);
     if(!layers.ContainsKey(key))layers[key]=0;layers[key]++;
     string name=layer.ToUpperInvariant();var txt=e as DBText;
     bool hydro=name.Contains("SX")||name.Contains("水")||name.Contains("河")||name.Contains("堤")||name.Contains("岸")||name.Contains("流")||name.Contains("HD")||name.Contains("H-L")||name.Contains("HYD")||name.Contains("ZBT")||name.Contains("DMTZ");
     if(txt!=null&&(txt.TextString.Contains("溪")||txt.TextString.Contains("河")||txt.TextString.Contains("江")||txt.TextString.Contains("流")||hydro))
       rows.Add(new{kind="name",layer,parent,h=H(e),txt=txt.TextString,pos=P(txt.Position.TransformBy(m)),rot=txt.Rotation,ht=txt.Height,style=txt.TextStyleName});
     if(br!=null && (hydro||rec.Name.ToLowerInvariant().Contains("gc086")||rec.Name.Contains("流向"))){
       var part=new List<object>();
       if(rec.Cast<ObjectId>().Take(16).Count()<=15)foreach(ObjectId h in rec){var x=t.GetObject(h,OpenMode.ForRead)as Entity;if(x!=null){var vv=Lines(x,t,m*br.BlockTransform);if(vv.Count>0)part.Add(vv);}}
       rows.Add(new{kind="symbol",parent,layer,h=H(e),block=rec.Name,pos=P(br.Position.TransformBy(m)),rot=br.Rotation,part});}
     if(hydro&&br==null) {
       var v=Lines(e,t,m);if(v.Count>=2)rows.Add(new{kind="line",h=H(e),parent,layer,v});}
   }
 }
 static void Date(Entity e,Transaction t,Matrix3d m,int depth,List<object> rows){
   if(depth>5||e==null||!e.Visible)return;
   var br=e as BlockReference;
   if(br!=null){
     var def=(BlockTableRecord)t.GetObject(br.BlockTableRecord,OpenMode.ForRead);
     if(def.IsFromExternalReference)return;
     foreach(ObjectId key in br.AttributeCollection)Date(t.GetObject(key,OpenMode.ForRead)as Entity,t,m,depth+1,rows);
     foreach(ObjectId key in def)Date(t.GetObject(key,OpenMode.ForRead)as Entity,t,m*br.BlockTransform,depth+1,rows);
     return;
   }
   var tx=e as DBText;var mt=e as MText;
   string value=tx!=null?tx.TextString:mt!=null?mt.Text:null;
   if(value==null||(!value.Contains("2026")&&!value.Contains("日期")&&!value.Contains("2025")))return;
   var pos=tx!=null?tx.Position:mt.Location;
   double hh=tx!=null?tx.Height:mt.TextHeight;
   var ext=e.GeometricExtents;ext.TransformBy(m);
   rows.Add(new{h=H(e),text=value,ht=hh*Vector3d.YAxis.TransformBy(m).Length,pos=P(pos.TransformBy(m)),lo=P(ext.MinPoint),hi=P(ext.MaxPoint),layer=e.Layer,rx=e.GetRXClass().Name});
 }
 [CommandMethod("CADREPAIRREAD")]
 public void Read(){
  var db=App.DocumentManager.MdiActiveDocument.Database;
  try{
   var dates=new List<object>();var req=Scope(db);var rows=new List<object>();var views=new List<object>();var names=new List<object>();var layers=new Dictionary<string,int>();var marks=new List<object>();
   using(var t=db.TransactionManager.StartTransaction()){
    var bt=(BlockTable)t.GetObject(db.BlockTableId,OpenMode.ForRead);
    foreach(DBDictionaryEntry le in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
      var ll=(Layout)t.GetObject(le.Value,OpenMode.ForRead);if(ll.ModelType)continue;
      var ps=(BlockTableRecord)t.GetObject(ll.BlockTableRecordId,OpenMode.ForRead);
      foreach(ObjectId id in ps){
        var ent=t.GetObject(id,OpenMode.ForRead)as Entity;if(ent==null)continue;
        try{Date(ent,t,Matrix3d.Identity,0,dates);}catch{} Viewport v=ent as Viewport;if(v!=null&&v.Width>20&&v.Number!=1)
        views.Add(new{vp=H(v),layout=ll.LayoutName,pc=P(v.CenterPoint),view=v.ViewCenter.ToArray(),target=P(v.ViewTarget),dir=v.ViewDirection.ToArray(),w=v.Width,h=v.Height,z=v.CustomScale,twist=v.TwistAngle,clip=v.NonRectClipOn,perspective=v.PerspectiveOn,on=v.On,locked=v.Locked,frozen=v.GetFrozenLayers().Cast<ObjectId>().Select(x=>((LayerTableRecord)t.GetObject(x,OpenMode.ForRead)).Name).Where(x=>x.ToUpperInvariant().Contains("SX")||x.Contains("河")||x.Contains("流")).ToArray()});
        if(ent.Layer.Contains("河名")||ent.Layer.Contains("流向")||ent.Layer=="RV-FLOW")marks.Add(ReadMark(t,ent,ll.LayoutName));
      }
    }
    var vt=(ViewTable)t.GetObject(db.ViewTableId,OpenMode.ForRead);
    foreach(ObjectId id in vt){var v=(ViewTableRecord)t.GetObject(id,OpenMode.ForRead);if(v.Name.Contains("C85"))names.Add(new{code=v.Name,center=v.CenterPoint.ToArray(),w=v.Width,h=v.Height,ps=v.IsPaperspaceView});}
    var ms=(BlockTableRecord)t.GetObject(bt[BlockTableRecord.ModelSpace],OpenMode.ForRead);
    if(req.survey)Survey(t,ms,Matrix3d.Identity,"model",0,req,rows,layers);
    foreach(ObjectId id in ms){var e=t.GetObject(id,OpenMode.ForRead)as Entity;if(e!=null&&e.Layer=="RV-FLOW")marks.Add(ReadMark(t,e,"model"));}
    t.Commit();
   }
   File.WriteAllLines(F("proof-select.txt"),req.sheets,System.Text.Encoding.ASCII);
   Send("native.json",new{status="READ",sha256=req.sha,views,names,rows,layers,marks,dates,plots=req.sheets.Select(x=>new{code=x})});
  }catch(System.Exception e){Send("native.json",new{status="FAILED",error=e.ToString()});}
 }

 const string Tag="RIVER_VP_1";
 const string Layer="RV-FLOW";
 public class Mark{
   public string vp,code,river,source,space,action,reach;
   public double[] tail,head,at;
   public double azimuth;
   public double height;
   public double[] fingerprint;
 }
 public class Job{public string sha; public Mark[] marks;}
 static Point3d W(double[] p){return new Point3d(p[0],p[1],0);}
 static double[] Stamp(Viewport v){return new[]{v.CenterPoint.X,v.CenterPoint.Y,v.ViewCenter.X,v.ViewCenter.Y,v.ViewTarget.X,v.ViewTarget.Y,v.CustomScale,v.TwistAngle,v.Width,v.Height};}
 static Point3d Project(Viewport v,double[] w) {
   var rel=(W(w)-v.ViewTarget).RotateBy(v.TwistAngle,Vector3d.ZAxis);
   return v.CenterPoint+new Vector3d(rel.X-v.ViewCenter.X,rel.Y-v.ViewCenter.Y,0)*v.CustomScale;
 }
 static double Readable(double a){double t=Math.IEEERemainder(a,Math.PI);return t;}
 static string Code(Entity e) {
   using(var x=e.GetXDataForApplication(Tag)){
    if(x==null)return null;return (string)x.AsArray()[1].Value;
   }
 }
 static object ReadMark(Transaction tx,Entity e,string l){
   var b=e as BlockReference;
   var key=Code(e);
   if(b==null||key==null)return new{h=H(e),l,e.Layer};
   var parts=new List<object>();
   foreach(ObjectId z in (BlockTableRecord)tx.GetObject(b.BlockTableRecord,OpenMode.ForRead)){
    var o=tx.GetObject(z,OpenMode.ForRead)as Entity;
    if(o is Line)parts.Add(Lines(o,tx,b.BlockTransform));
   }
   foreach(ObjectId z in b.AttributeCollection){
    var attr=tx.GetObject(z,OpenMode.ForRead)as AttributeReference;
    if(attr==null)continue;
    var ts=(TextStyleTableRecord)tx.GetObject(attr.TextStyleId,OpenMode.ForRead);
    parts.Add(new{style=ts.Name,font=ts.FileName,bigfont=ts.BigFontFileName,text=attr.TextString,pos=P(attr.Position),center=P(attr.AlignmentPoint),angle=attr.Rotation,ht=attr.Height,lo=P(attr.GeometricExtents.MinPoint),hi=P(attr.GeometricExtents.MaxPoint)});
   }
   return new{h=H(b),l,key,position=P(b.Position),parts,record=e.GetXDataForApplication(Tag).AsArray().Skip(2).Select(q=>q.Value.ToString()).ToArray()};
 }
 static void Add(BlockTableRecord b,Entity e,Transaction t){b.AppendEntity(e);t.AddNewlyCreatedDBObject(e,true);}
 static string Key(Mark m){return m.space+"|"+m.vp+"|"+m.code+"|"+m.reach;}
 static object PutMark(Database db,Transaction tx,Mark m,Viewport vp,ObjectId layer,ObjectId style,bool checkStamp) {
    bool ps=m.space=="paper";
    Check(ps||m.space=="model","space");
    Check(vp.On&&vp.ViewDirection.IsEqualTo(Vector3d.ZAxis)&&!vp.PerspectiveOn&&!vp.NonRectClipOn,"not a supported plan");
    if(checkStamp)Check(m.fingerprint.Length==10&&Stamp(vp).Zip(m.fingerprint,(x,y)=>Math.Abs(x-y)).Max()<1e-6,"stale viewport");
    var owner=ps?vp.OwnerId:SymbolUtilityServices.GetBlockModelSpaceId(db);
    var b=(BlockTableRecord)tx.GetObject(owner,OpenMode.ForWrite);
    var tail=ps?Project(vp,m.tail):W(m.tail);
    var head=ps?Project(vp,m.head):W(m.head);
    var at=ps?Project(vp,m.at):W(m.at);
    double ang=Readable(m.azimuth+(ps?vp.TwistAngle:0)),ht=m.height/(ps?1:vp.CustomScale);
    var vec=head-tail;
    Check(vec.Length>1e-7&&m.height>=3.5&&ht>0&&ht<=20&&(m.river.Length>0||m.action=="flow"),"bad geometry");
    string key=Key(m);
    var matched=b.Cast<ObjectId>().Select(id=>tx.GetObject(id,OpenMode.ForRead)as BlockReference).Where(r=>r!=null&&r.Layer==Layer&&Code(r)==key).ToArray();
    Check(matched.Length<=1,"duplicate");
    var refTable=(BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForRead);
    var dir=vec.GetNormal();var normal=Vector3d.ZAxis.CrossProduct(dir);
    bool draw=m.action!="reuse";
    string name="RV_"+vp.Handle.ToString()+"_"+m.space+"_"+m.reach;
    BlockReference blk=null;
    if(matched.Length==0){
      Check(!refTable.Has(name),"existing block name reserved");
      refTable.UpgradeOpen();
      var def=new BlockTableRecord{Name=name,Origin=Point3d.Origin};refTable.Add(def);tx.AddNewlyCreatedDBObject(def,true);
      if(draw)for(int i=0;i<3;i++)Add(def,new Line(Point3d.Origin,Point3d.Origin+Vector3d.XAxis){Layer="0",ColorIndex=0,LineWeight=LineWeight.ByBlock},tx);
      blk=new BlockReference(tail,def.ObjectId){LayerId=layer,ColorIndex=7,LineWeight=LineWeight.LineWeight018};
      Add(b,blk,tx);
      if(m.action!="flow"){
      var ad=new AttributeDefinition();ad.SetDatabaseDefaults(db);ad.Layer="0";ad.Tag="RIVER";ad.Prompt="River";ad.TextString=m.river;ad.Height=ht;ad.TextStyleId=style;ad.Position=Point3d.Origin;
      Add(def,ad,tx);
      var r=new AttributeReference();r.SetAttributeFromBlock(ad,blk.BlockTransform);blk.AttributeCollection.AppendAttribute(r);tx.AddNewlyCreatedDBObject(r,true);}
    }else{
      blk=matched[0];blk.UpgradeOpen();blk.Position=tail;
      Check(Math.Abs(blk.Rotation)<1e-8&&Math.Abs(blk.ScaleFactors.X-1)<1e-8&&Math.Abs(blk.ScaleFactors.Y-1)<1e-8,"manual transform needs review");
    }
    var rec=(BlockTableRecord)tx.GetObject(blk.BlockTableRecord,OpenMode.ForRead);
    var lines=rec.Cast<ObjectId>().Select(o=>tx.GetObject(o,OpenMode.ForRead)as Line).Where(x=>x!=null).ToArray();
    Check(lines.Length==(draw?3:0),"source role changed");
    if(draw)for(int i=0;i<3;i++){
      var line=lines[i];if(!line.IsWriteEnabled)line.UpgradeOpen();
      var end=Point3d.Origin+vec;
      line.StartPoint=(i==0?Point3d.Origin:end);
      line.EndPoint=(i==0?end:end-dir*(.13853333333*vec.Length)+normal*((i==1?1:-1)*.08*vec.Length));
    }
    AttributeReference a=null;
    if(m.action!="flow"){
    foreach(ObjectId oi in rec){
     var defattr=tx.GetObject(oi,OpenMode.ForRead) as AttributeDefinition;
     if(defattr!=null && defattr.Tag=="RIVER" && (defattr.TextStyleId!=style||defattr.Height!=ht||defattr.TextString!=m.river)){
       defattr.UpgradeOpen();defattr.TextStyleId=style;defattr.Height=ht;defattr.TextString=m.river;defattr.RecordGraphicsModified(true);
     }
    }
    a=(AttributeReference)tx.GetObject(blk.AttributeCollection[0],OpenMode.ForWrite);
    a.TextStyleId=style;a.Height=ht;a.Layer="0";a.ColorIndex=0;a.WidthFactor=1;a.TextString=m.river;a.Rotation=ang;
    a.Justify=AttachmentPoint.MiddleCenter;a.AlignmentPoint=at;a.AdjustAlignment(db);
    a.RecordGraphicsModified(true);}else Check(blk.AttributeCollection.Count==0,"Unexpected name");
    using(var data=new ResultBuffer(new TypedValue(1001,Tag),new TypedValue(1000,key),new TypedValue(1005,m.vp),
        new TypedValue(1000,m.source),new TypedValue(1000,m.action),new TypedValue(1010,W(m.tail)),
        new TypedValue(1010,W(m.head)),new TypedValue(1010,W(m.at)),new TypedValue(1040,m.azimuth),
        new TypedValue(1040,m.height),new TypedValue(1000,m.river)))blk.XData=data;
    blk.RecordGraphicsModified(true);
    if(ps){
     foreach(var p in (a==null?new[]{tail,head}:new[]{tail,head,a.GeometricExtents.MinPoint,a.GeometricExtents.MaxPoint}))
      Check(Math.Abs(p.X-vp.CenterPoint.X)<vp.Width*.5-.6&&Math.Abs(p.Y-vp.CenterPoint.Y)<vp.Height*.5-.6,"sheet clip");
    }
    return new{m.code,key,handle=H(blk),updated=matched.Length==1,start=P(tail),end=P(head),center=P(at),angle=ang,ht};
 }
 static ObjectId Id(Database db,string handle){return db.GetObjectId(false,new Handle(Convert.ToInt64(handle,16)),0);}
 [CommandMethod("CADREPAIRWRITE")]
 public void Write(){
   try{
    var db=App.DocumentManager.MdiActiveDocument.Database;
    var begin=DateTime.UtcNow;
    while(!File.Exists(F("job.json"))){if(File.Exists(F("stop"))||(DateTime.UtcNow-begin).TotalSeconds>135)return;System.Threading.Thread.Sleep(150);}
    var req=Scope(db);var batch=js.Deserialize<Job>(File.ReadAllText(F("job.json")));
    Check(batch.sha==req.sha&&!File.Exists(F("saved.dwg"))&&batch.marks.Length>0&&batch.marks.Select(Key).Distinct().Count()==batch.marks.Length,"invalid scope");
    var output=new List<object>();var repeats=new List<object>();string styleName="_TCH_DIM";
    using(var t=db.TransactionManager.StartTransaction()){
      var reg=(RegAppTable)t.GetObject(db.RegAppTableId,OpenMode.ForWrite);
      if(!reg.Has(Tag)){var item=new RegAppTableRecord{Name=Tag};reg.Add(item);t.AddNewlyCreatedDBObject(item,true);}
      var layers=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForWrite);
      if(!layers.Has(Layer)){var l=new LayerTableRecord{Name=Layer};layers.Add(l);t.AddNewlyCreatedDBObject(l,true);}
      var styles=(TextStyleTable)t.GetObject(db.TextStyleTableId,OpenMode.ForRead);
      Check(styles.Has(styleName),"Missing native TCH text style: provide drawing template");
      var sty=(TextStyleTableRecord)t.GetObject(styles[styleName],OpenMode.ForRead);
      Check(!sty.IsDependent && !sty.IsShapeFile && sty.TextSize==0 && Math.Abs(sty.XScale-1)<1e-6
           && String.Equals(Path.GetFileNameWithoutExtension(sty.FileName),"SIMPLEX",StringComparison.OrdinalIgnoreCase)
           && String.Equals(Path.GetFileNameWithoutExtension(sty.BigFontFileName),"GBCBIG",StringComparison.OrdinalIgnoreCase),"Confirm drawing's native TCH font pair");
      foreach(var m in batch.marks){
        Check(req.sheets.Contains(m.code),"unregistered sheet");
        var vp=(Viewport)t.GetObject(Id(db,m.vp),OpenMode.ForRead);
        output.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],true));
      }
      t.Commit();
    }
    using(var t=db.TransactionManager.StartTransaction()){
      var layers=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);
      var styles=(TextStyleTable)t.GetObject(db.TextStyleTableId,OpenMode.ForRead);
      foreach(var m in batch.marks){
        var vp=(Viewport)t.GetObject(Id(db,m.vp),OpenMode.ForRead);
        repeats.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],true));
      }
      t.Commit();
    }
    var trial=new List<object>();
    if(batch.marks[0].space=="paper"){
     using(var t=db.TransactionManager.StartTransaction()){
      var layers=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);
      var styles=(TextStyleTable)t.GetObject(db.TextStyleTableId,OpenMode.ForRead);
      var m=(Environment.GetEnvironmentVariable("CAD_RV_TEST")=="1"?batch.marks.First():null);if(m!=null){var vp=(Viewport)t.GetObject(Id(db,m.vp),OpenMode.ForWrite);
      var c=vp.CenterPoint;var original=vp.ViewCenter;var ratio=vp.CustomScale;var twist=vp.TwistAngle;
      vp.Locked=false; vp.CenterPoint=c+new Vector3d(8,-4,0);
      trial.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],false));
      vp.ViewCenter=original+new Vector2d(1.5,2.5);
      trial.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],false));
      vp.CustomScale=ratio*.90;
      trial.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],false));
      vp.TwistAngle=twist+.08;
      trial.Add(PutMark(db,t,m,vp,layers[Layer],styles[styleName],false));
      }t.Abort();
     }
    }
    db.SaveAs(F("saved.dwg"),DwgVersion.Current);
    Send("write.json",new{status="SAVED",input=req.sha,sha256=Hash(F("saved.dwg")),rows=output,repeats,trial,module=Hash(typeof(River).Assembly.Location)});
   }catch(System.Exception ex){Send("write.json",new{status="FAILED",error=ex.ToString()});}
 }
}
