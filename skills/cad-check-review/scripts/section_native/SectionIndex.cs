// Existing V736 private-session host. This command never creates or selects a drawing.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;

public class SectionIndex {
 public class Cut {
  public string circle,number_text,west_text,tag,number,bottom,pointer,east_text,title,page;
  public string[] bars;
  public double[][] positions,ends;
  public double[] axis,tip,elbow,center,badge;
  public double mm_per_unit,rotation,height,badge_diameter;
 }
 public class Taken {public string page,number; public string[] pointers;}
 public class Symbol {
   public string id,page,number_text,circle,old,@new;
   public string[] pointers;
   public double[] align,insert;
 }
 public class BoundPointer {public double[][] grips; public string description;}
 static string GetField(Entity e,string name){
   var c=e.AcadObject;
   return Convert.ToString(c.GetType().InvokeMember(name,BindingFlags.GetProperty,null,c,null));
 }
 static void ValidatePointer(Entity e,BoundPointer bound,string page,string label){
   Check(e.GetRXClass().Name=="TDbSymbIndexPointer"&&GetField(e,"DrawingLabel")==page&&
         GetField(e,"IndexLabel")==label&&GetField(e,"UpText")==bound.description,"wrong pointer or sheet");
   var g=Grips(e);
   Check(g.Length>=3&&Enumerable.Range(0,3).All(i=>g[i].DistanceTo(P(bound.grips[i]))<1e-5),"pointer moved");
 }
 [CommandMethod("HLCADSECTIONORDER",CommandFlags.Session)]
 public void Reorder(){
   var doc=App.DocumentManager.MdiActiveDocument;
   var a=doc.Editor.GetString(new PromptStringOptions("Order job:"){AllowSpaces=true});
   if(a.Status!=PromptStatus.OK)return;
   var job=new JavaScriptSerializer().Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));
   Check(job.mode=="reading_order"&&job.symbols.Length>0,"reading order required");
   var host=AppDomain.CurrentDomain.GetAssemblies().Select(s=>s.GetType("V736BaseSession",false)).Single(t=>t!=null);
   var flags=BindingFlags.NonPublic|BindingFlags.Static;
   host.GetMethod("CheckLive",flags).Invoke(null,new object[]{job.input,job.sha});
   host.GetMethod("CheckOutput",flags).Invoke(null,new object[]{job.output,job.receipt});
   using(doc.LockDocument())using(var tr=doc.Database.TransactionManager.StartTransaction()){
     var db=doc.Database;
     var seen=new HashSet<string>();var oldLabels=new HashSet<string>();
     var textIds=new HashSet<string>();int rank=0;
     foreach(var s in job.symbols){
       Check(s.page==job.symbols[0].page&&s.@new==(++rank).ToString()&&oldLabels.Add(s.old)
             &&textIds.Add(s.number_text)&&s.pointers.Length>0,"ambiguous detail order");
       var digit=(DBText)Get(db,tr,s.number_text);
       Check(digit.TextString==s.old&&digit.OwnerId==Get(db,tr,s.circle).OwnerId&&
             digit.AlignmentPoint.DistanceTo(P(s.align))<1e-5&&digit.Position.DistanceTo(P(s.insert))<1e-5,"wrong detail text");
       foreach(string h in s.pointers){
         Check(seen.Add(h),"reused pointer");
         ValidatePointer(Get(db,tr,h),job.pointers[h],s.page,s.old);
       }
     }
     Check(seen.SetEquals(job.pointers.Keys),"missing pointer");
     // Distinct transient labels in one transaction, never committed or plotted.
     var busy=new HashSet<string>(oldLabels);busy.UnionWith(job.symbols.Select(s=>s.@new));
     int slot=0;
     foreach(bool final in new[]{false,true}){
       foreach(var s in job.symbols){
         if(s.old==s.@new)continue;
         if(!final){while(busy.Contains((++slot).ToString())){} busy.Add(slot.ToString());}
         string value=final?s.@new:slot.ToString();
         var digit=(DBText)Get(db,tr,s.number_text,true);
         digit.TextString=value;
         if(final){
           digit.AdjustAlignment(db);
           Check(digit.TextString==s.@new&&digit.AlignmentPoint.DistanceTo(P(s.align))<1e-5,"digit alignment");
         }
         foreach(var h in s.pointers){
           var e=Get(db,tr,h,true);
           Field(e,"IndexLabel",value);e.RecordGraphicsModified(true);
           if(final)ValidatePointer(e,job.pointers[h],s.page,value);
         }
       }
     }
     tr.Commit();
   }
   doc.Editor.Regen();
   host.GetMethod("SaveModified",flags).Invoke(null,new object[]{job.output,job.receipt,new{items=job.items,symbols=job.symbols}});
 }
 public class PaperRow {
   public string handle,layer,top,bottom,display,up,down;
   public double[][] before,after;
 }
 static void SetGrip(Entity e,int index,Point3d target){
   var g=new GripDataCollection();
   e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);
   if(g[index].GripPoint.DistanceTo(target)<1e-6)return;
   var sel=new GripDataCollection();sel.Add(g[index]);
   e.MoveGripPointsAt(sel,target-g[index].GripPoint,(MoveGripPointsFlags)0);
 }
 static void Match(Entity e,PaperRow row,bool final){
   var g=Grips(e);var expected=final?row.after:row.before;
   Check(e.GetRXClass().Name=="TDbSymbIndexPointer"&&e.Layer==row.layer&&g.Length>=3,"wrong index");
   Check(Enumerable.Range(0,3).All(i=>g[i].DistanceTo(P(expected[i]))<1e-5),"index geometry "+row.handle);
   Check(GetField(e,"DrawingLabel")== (final?row.display:row.bottom)&&GetField(e,"IndexLabel")==row.top&&
         GetField(e,"UpText")==row.up&&GetField(e,"DownText")==row.down,"index text "+row.handle);
 }
 [CommandMethod("HLCADINDEXPAPER",CommandFlags.Session)]
 public void Paper(){
   var doc=App.DocumentManager.MdiActiveDocument;
   var a=doc.Editor.GetString(new PromptStringOptions("Paper job:"){AllowSpaces=true});
   if(a.Status!=PromptStatus.OK)return;
   var job=new JavaScriptSerializer().Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));
   Check(job.mode=="index_paper"&&job.edits.Length>0,"paper job required");
   var host=AppDomain.CurrentDomain.GetAssemblies().Select(s=>s.GetType("V736BaseSession",false)).Single(t=>t!=null);
   var flags=BindingFlags.NonPublic|BindingFlags.Static;
   host.GetMethod("CheckLive",flags).Invoke(null,new object[]{job.input,job.sha});
   host.GetMethod("CheckOutput",flags).Invoke(null,new object[]{job.output,job.receipt});
   using(doc.LockDocument())using(var tr=doc.Database.TransactionManager.StartTransaction()){
     var db=doc.Database;var seen=new HashSet<string>();
     foreach(var row in job.edits){
       Check(seen.Add(row.handle)&&P(row.before[2]).DistanceTo(P(row.after[2]))<1e-6,"duplicate or moved anchor");
       Match(Get(db,tr,row.handle),row,false);
     }
     foreach(var row in job.edits){
       var obj=Get(db,tr,row.handle,true);
       if(row.bottom!=row.display)Field(obj,"DrawingLabel",row.display);
       SetGrip(obj,1,P(row.after[1]));SetGrip(obj,0,P(row.after[0]));
       obj.RecordGraphicsModified(true);Match(obj,row,true);
     }
     tr.Commit();
   }
   doc.Editor.Regen();
   host.GetMethod("SaveModified",flags).Invoke(null,new object[]{job.output,job.receipt,new{items=job.items,edits=job.edits}});
 }
 public class Job { public PaperRow[] edits; public Symbol[] symbols; public Dictionary<string,BoundPointer> pointers; public string mode,input,sha,output,receipt; public Cut[] items; public Taken[] reserved; }
 static void Check(bool ok,string msg){if(!ok)throw new InvalidOperationException(msg);}
 static Point3d P(double[] p){return new Point3d(p[0],p[1],0);}
 static string Key(string page,string number){return page.ToUpperInvariant().Replace("-","")+"#"+number;}
 static Entity Get(Database db,Transaction tr,string h,bool write=false){
   return (Entity)tr.GetObject(db.GetObjectId(false,new Handle(Convert.ToInt64(h,16)),0),write?OpenMode.ForWrite:OpenMode.ForRead);
 }
 static Point3d[] Grips(Entity e){
   var g=new GripDataCollection();
   e.GetGripPoints(g,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);
   return g.Cast<GripData>().Select(x=>x.GripPoint).ToArray();
 }
 static void Field(Entity e,string k,string value){
   object c=e.AcadObject;
   c.GetType().InvokeMember(k,BindingFlags.SetProperty,null,c,new object[]{value});
   string actual=Convert.ToString(c.GetType().InvokeMember(k,BindingFlags.GetProperty,null,c,null));
   Check(actual==value,k);
 }
 static void Append(BlockTableRecord owner,Transaction tr,Entity e){
   owner.AppendEntity(e);tr.AddNewlyCreatedDBObject(e,true);
 }
 static Polyline Ring(BlockTableRecord owner, Transaction tr, Entity source, Point3d p){
   var ring=new Polyline(2);
   ring.SetDatabaseDefaults(owner.Database);
   ring.LayerId=source.LayerId;
   ring.Color=source.Color;
   ring.Linetype="Continuous";
   ring.AddVertexAt(0,new Point2d(p.X,p.Y-7),1,.5,.5);
   ring.AddVertexAt(1,new Point2d(p.X,p.Y+7),1,.5,.5);
   ring.Closed=true;
   ring.ConstantWidth=.5;
   ring.Elevation=p.Z;
   Append(owner,tr,ring);
   Check(ring.Closed&&ring.NumberOfVertices==2&&Math.Abs(ring.ConstantWidth-.5)<1e-7,"ring width");
   return ring;
 }
 [CommandMethod("HLCADSECTIONRINGS",CommandFlags.Session)]
 public void Rings(){Execute(true);}
 [CommandMethod("HLCADSECTIONINDEX",CommandFlags.Session)]
 public void Run(){Execute(false);}
 void Execute(bool ringsOnly){
   var doc=App.DocumentManager.MdiActiveDocument;
   var a=doc.Editor.GetString(new PromptStringOptions("Section job:"){AllowSpaces=true});
   if(a.Status!=PromptStatus.OK)return;
   var job=new JavaScriptSerializer().Deserialize<Job>(File.ReadAllText(a.StringResult.Trim('"')));
   Check(ringsOnly?job.mode=="rings_only":job.mode=="paired_ends","wrong command for job");
   var host=AppDomain.CurrentDomain.GetAssemblies().Select(s=>s.GetType("V736BaseSession",false)).Single(t=>t!=null);
   var flags=BindingFlags.NonPublic|BindingFlags.Static;
   host.GetMethod("CheckLive",flags).Invoke(null,new object[]{job.input,job.sha});
   host.GetMethod("CheckOutput",flags).Invoke(null,new object[]{job.output,job.receipt});
   var result=new List<object>();
   using(doc.LockDocument())using(var tr=doc.Database.TransactionManager.StartTransaction()){
     var db=doc.Database;
     var ms=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
     var used=new HashSet<string>();
     foreach(var take in job.reserved){
       Check(used.Add(Key(take.page,take.number)),"reserved detail");
       foreach(var h in take.pointers) Check(Get(db,tr,h).GetRXClass().Name=="TDbSymbIndexPointer","protected pointer");
     }
     foreach(var r in job.items){
       int seq;
       Check(used.Add(Key(r.page,r.number))&&Int32.TryParse(r.number,out seq)&&seq>0&&r.tag!=r.number,"mixed detail");
       if(ringsOnly){
         var old=(Circle)Get(db,tr,r.circle,true);
         var digit=(DBText)Get(db,tr,r.number_text);
         var title0=Get(db,tr,r.title);
         var paper=(BlockTableRecord)tr.GetObject(old.OwnerId,OpenMode.ForWrite);
         Check(paper.IsLayout&&paper.ObjectId!=ms.ObjectId&&digit.OwnerId==old.OwnerId&&
               title0.OwnerId==old.OwnerId&&title0.GetRXClass().Name=="TDbDrawingName","wrong owner");
         Check(digit.TextString==r.number&&digit.AlignmentPoint.DistanceTo(old.Center)<1e-5&&
               old.Center.DistanceTo(P(r.badge))<1e-5&&Math.Abs(old.Radius-7)<1e-6&&
               old.Normal.IsEqualTo(Vector3d.ZAxis),"wrong ring or number");
         var replacement=Ring(paper,tr,old,old.Center);
         old.Erase();
         result.Add(new{r.tag,r.bars,r.east_text,r.pointer,r.title,r.number,r.bottom,
               r.west_text,old_circle=r.circle,circle=replacement.Handle.ToString(),r.number_text});
         continue;
       }
       var ptr=Get(db,tr,r.pointer,true);
       Check(ptr.OwnerId==ms.ObjectId&&ptr.GetRXClass().Name=="TDbSymbIndexPointer","index pointer");
       var east=(DBText)Get(db,tr,r.east_text);
       Check(east.OwnerId==ms.ObjectId&&east.TextString==r.tag&&east.Position.DistanceTo(P(r.positions[0]))<1e-5&&
             Math.Abs(east.Height-r.height)<1e-6&&Math.Abs(Math.IEEERemainder(east.Rotation-r.rotation,2*Math.PI))<1e-6,"protected east tag");
       for(int k=0;k<2;k++){
         var bar=(Polyline)Get(db,tr,r.bars[k]);
         var expected=P(r.ends[k])+new Vector3d(r.axis[0],r.axis[1],0)*((k==0?-8:8)/r.mm_per_unit);
         Check(bar.OwnerId==ms.ObjectId&&bar.NumberOfVertices==2&&bar.GetPoint3dAt(0).DistanceTo(P(r.ends[k]))<1e-5&&
               bar.GetPoint3dAt(1).DistanceTo(expected)<1e-5&&Math.Abs(bar.GetBulgeAt(0))<1e-8,"cut changed");
       }
       var prior=Grips(ptr);
       Check(prior.Length==5&&prior[2].DistanceTo(P(r.ends[1]))<1e-5&&prior[1].DistanceTo(P(r.elbow))<1e-5&&
             prior[0].GetVectorTo(prior[4]).Length>0&&prior[0].Add(prior[0].GetVectorTo(prior[4])*.5).DistanceTo(P(r.center))<1e-5,"rebind existing circle");
       Field(ptr,"IndexLabel",r.number);Field(ptr,"DrawingLabel",r.bottom);
       ptr.RecordGraphicsModified(true);
       var now=Grips(ptr);
       Check(prior.Length==now.Length&&new[]{0,1,2,4}.All(i=>prior[i].DistanceTo(now[i])<1e-5),"pointer displaced");
       var west=(DBText)east.Clone();west.Position=P(r.positions[1]);Append(ms,tr,west);
       var title=Get(db,tr,r.title);
       Check(title.GetRXClass().Name=="TDbDrawingName","target title");
       var ps=(BlockTableRecord)tr.GetObject(title.OwnerId,OpenMode.ForWrite);
       Check(ps.IsLayout&&ps.ObjectId!=ms.ObjectId,"title owner");
       Check(Math.Abs(r.badge_diameter-14)<1e-6,"check badge diameter");
       var badge=Ring(ps,tr,title,P(r.badge));
       var text=new DBText();text.SetDatabaseDefaults(db);text.LayerId=title.LayerId;
       var styles=(TextStyleTable)tr.GetObject(db.TextStyleTableId,OpenMode.ForRead);
       text.TextStyleId=styles["_TCH_DIM"];text.TextString=r.number;text.Height=5.95;
       text.HorizontalMode=TextHorizontalMode.TextCenter;text.VerticalMode=TextVerticalMode.TextVerticalMid;
       text.Position=P(r.badge);text.AlignmentPoint=P(r.badge);
       Append(ps,tr,text);text.AdjustAlignment(db);
       result.Add(new{r.tag,r.bars,r.east_text,r.pointer,r.title,r.number,r.bottom,
                     west_text=west.Handle.ToString(),circle=badge.Handle.ToString(),number_text=text.Handle.ToString()});
     }
     Check(result.Count>0,"empty job");
     tr.Commit();
   }
   doc.Editor.Regen();
   host.GetMethod("SaveModified",flags).Invoke(null,new object[]{job.output,job.receipt,new{items=result}});
 }
}
