// Read only: walk actual layout instances, not the whole block table.
using System;using System.Linq;using System.Collections.Generic;using System.Reflection;
using Autodesk.AutoCAD.DatabaseServices;
public sealed class NativeReferencedTextSearchV1 {
 Transaction tr;string[] words;Dictionary<ObjectId,ObjectId[]> definitions=new Dictionary<ObjectId,ObjectId[]>();
 Dictionary<ObjectId,Dictionary<string,object>> texts=new Dictionary<ObjectId,Dictionary<string,object>>();
 List<object> hits=new List<object>(),errors=new List<object>();int xrefs,instances,layouts;
 NativeReferencedTextSearchV1(Transaction t,string[] w){tr=t;words=w;}
 Dictionary<string,object> Text(Entity e){
  Dictionary<string,object> cached;if(texts.TryGetValue(e.ObjectId,out cached))return cached;
  string value=null,tag=null,style=null;bool invisible=false;double? height=null;
  try{
   var ad=e as AttributeDefinition;var ar=e as AttributeReference;var dt=e as DBText;var mt=e as MText;
   if(ad!=null&&!ad.Constant){texts[e.ObjectId]=null;return null;}
   if(ar!=null){if(ar.IsMTextAttribute){using(var am=ar.MTextAttribute)value=am.Text;}else value=ar.TextString;tag=ar.Tag;invisible=ar.Invisible;}
   else if(dt!=null){value=dt.TextString;if(ad!=null){tag=ad.Tag;invisible=ad.Invisible;}}
   else if(mt!=null)value=mt.Text;
   else if(e.GetRXClass().Name=="TDbText"){var c=e.AcadObject;value=Convert.ToString(c.GetType().InvokeMember("Text",BindingFlags.GetProperty,null,c,null));}
   if(dt!=null){style=((TextStyleTableRecord)tr.GetObject(dt.TextStyleId,OpenMode.ForRead)).Name;height=dt.Height;}
   else if(mt!=null){style=((TextStyleTableRecord)tr.GetObject(mt.TextStyleId,OpenMode.ForRead)).Name;height=mt.TextHeight;}
   if(value!=null&&words.Any(w=>value.Contains(w))){cached=new Dictionary<string,object>{{"handle",e.Handle.ToString()},{"owner",e.OwnerId.Handle.ToString()},{"type",e.GetRXClass().Name},{"layer",e.Layer},{"visible",e.Visible},{"text",value},{"tag",tag},{"attribute_invisible",invisible},{"text_style",style},{"height",height}};}
  }catch(System.Exception ex){errors.Add(new{handle=e.Handle.ToString(),stage="text",error=ex.Message});}
  texts[e.ObjectId]=cached;return cached;
 }
 void Walk(ObjectId def,string layout,List<object> chain,HashSet<ObjectId> stack){
  if(!stack.Add(def)){errors.Add(new{layout,stage="cycle",definition=def.Handle.ToString(),chain=chain.ToArray()});return;}
  try{
   var b=(BlockTableRecord)tr.GetObject(def,OpenMode.ForRead);
   if(b.IsFromExternalReference||b.IsFromOverlayReference||b.IsDependent){xrefs++;return;}
   ObjectId[] ids;if(!definitions.TryGetValue(def,out ids)){ids=b.Cast<ObjectId>().ToArray();definitions[def]=ids;}
   foreach(var id in ids){if(id.IsErased)continue;var e=tr.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;
    var br=e as BlockReference;
    if(br!=null){var target=(BlockTableRecord)tr.GetObject(br.BlockTableRecord,OpenMode.ForRead);
     if(target.IsFromExternalReference||target.IsFromOverlayReference||target.IsDependent){xrefs++;continue;}
     instances++;var next=new List<object>(chain);next.Add(new{handle=br.Handle.ToString(),definition=target.Handle.ToString(),name=target.Name,matrix=br.BlockTransform.ToArray(),layer=br.Layer,visible=br.Visible,dynamic=br.IsDynamicBlock});
     foreach(ObjectId aid in br.AttributeCollection){if(aid.IsErased)continue;var attr=tr.GetObject(aid,OpenMode.ForRead) as Entity;if(attr==null)continue;var at=Text(attr);if(at!=null)hits.Add(new{layout,chain=next.ToArray(),entity=at,position_space="attribute in parent definition"});}
     Walk(br.BlockTableRecord,layout,next,stack);
    }else {var row=Text(e);if(row!=null)hits.Add(new{layout,chain=chain.ToArray(),entity=row,position_space="definition local"});}
   }
  }finally{stack.Remove(def);}
 }
 public static object Read(Database db,string[] words){
  if(words==null||words.Length==0||words.Any(String.IsNullOrWhiteSpace))throw new InvalidOperationException("NONEMPTY_KEYWORDS_REQUIRED");
  var prior=HostApplicationServices.WorkingDatabase;try{HostApplicationServices.WorkingDatabase=db;
   using(var tr=db.TransactionManager.StartTransaction()){var scan=new NativeReferencedTextSearchV1(tr,words);var dict=(DBDictionary)tr.GetObject(db.LayoutDictionaryId,OpenMode.ForRead);
    foreach(DBDictionaryEntry item in dict){var l=(Layout)tr.GetObject(item.Value,OpenMode.ForRead);scan.layouts++;scan.Walk(l.BlockTableRecordId,l.LayoutName,new List<object>(),new HashSet<ObjectId>());}
    return new{keywords=words,read_only=true,scan_complete=scan.errors.Count==0,layouts_scanned=scan.layouts,local_block_instances=scan.instances,cached_definitions=scan.definitions.Count,skipped_xref_instances=scan.xrefs,match_count=scan.hits.Count,matches=scan.hits,errors=scan.errors,scope="Actual Model/Paper block instances and their attribute references; constant definitions included; variable defaults, unreferenced definitions and XREFs excluded. Visibility reported, not judged as plotted."};
   }
  }finally{HostApplicationServices.WorkingDatabase=prior;}
 }
}
