// Reuses the native frame-copy layer normalization; never purges unrelated symbols.
using System;using System.Linq;using System.Collections.Generic;using System.Web.Script.Serialization;
using Autodesk.AutoCAD.DatabaseServices;
public static class CadCloneLayerNamesV1 {
 public class ColorPolicy {public string name;public short before_color,source_color;}
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=50000000};
 static void Need(bool value,string message){if(!value)throw new InvalidOperationException(message);}
 static string Style(LayerTableRecord l,Transaction t){return J.Serialize(new{color=l.Color.ToString(),lineweight=(int)l.LineWeight,linetype=((LinetypeTableRecord)t.GetObject(l.LinetypeObjectId,OpenMode.ForRead)).Name,off=l.IsOff,frozen=l.IsFrozen,locked=l.IsLocked,plot=l.IsPlottable,transparency=l.Transparency.ToString()});}
 static bool ExistingEntityUses(Database db,Transaction t,ObjectId layer,HashSet<ObjectId> imported){foreach(ObjectId bid in (BlockTable)t.GetObject(db.BlockTableId,OpenMode.ForRead))foreach(ObjectId id in (BlockTableRecord)t.GetObject(bid,OpenMode.ForRead)){
  if(id.IsErased||imported.Contains(id))continue;var e=t.GetObject(id,OpenMode.ForRead) as Entity;if(e==null)continue;if(e.LayerId==layer)return true;
  var block=e as BlockReference;if(block!=null)foreach(ObjectId aid in block.AttributeCollection){if(aid.IsErased||imported.Contains(aid))continue;var attribute=t.GetObject(aid,OpenMode.ForRead) as Entity;if(attribute!=null&&attribute.LayerId==layer)return true;}
 }return false;}
 public static object Normalize(Database source,Transaction sr,Database dest,Transaction tr,IdMapping map,ColorPolicy[] policies,Dictionary<string,string> retained){
  var allowed=(policies??new ColorPolicy[0]).ToDictionary(x=>x.name,StringComparer.OrdinalIgnoreCase);var applied=new HashSet<string>(StringComparer.OrdinalIgnoreCase);var colorChanges=new List<object>();
  var imported=new HashSet<ObjectId>(map.Cast<IdPair>().Where(x=>x.IsCloned).Select(x=>x.Value));
  var changes=new Dictionary<ObjectId,ObjectId>();var names=new List<object>();var table=(LayerTable)tr.GetObject(dest.LayerTableId,OpenMode.ForRead);
  foreach(IdPair pair in map){if(pair.Value.IsNull)continue;var sl=sr.GetObject(pair.Key,OpenMode.ForRead) as LayerTableRecord;if(sl==null)continue;
   var dl=(LayerTableRecord)tr.GetObject(pair.Value,OpenMode.ForRead);var final=pair.Value;
   if(dl.Name!=sl.Name){if(table.Has(sl.Name)){final=table[sl.Name];var existing=(LayerTableRecord)tr.GetObject(final,OpenMode.ForRead);ColorPolicy policy;
    if(Style(sl,sr)!=Style(existing,tr)&&allowed.TryGetValue(sl.Name,out policy)){
     Need(!existing.IsDependent&&!existing.IsLocked&&dest.Clayer!=existing.ObjectId&&!new[]{"0","Defpoints"}.Contains(existing.Name,StringComparer.OrdinalIgnoreCase),"UNUSED_LAYER_COLOR_SCOPE_REJECTED:"+existing.Name);
     Need(existing.Color.ColorMethod==Autodesk.AutoCAD.Colors.ColorMethod.ByAci&&sl.Color.ColorMethod==Autodesk.AutoCAD.Colors.ColorMethod.ByAci&&existing.Color.ColorIndex==policy.before_color&&sl.Color.ColorIndex==policy.source_color,"UNUSED_LAYER_COLOR_SOURCE_CHANGED:"+existing.Name);
     Need(!ExistingEntityUses(dest,tr,existing.ObjectId,imported),"TARGET_LAYER_IS_USED:"+existing.Name);
     string handle=existing.Handle.ToString();Need(retained.ContainsKey(handle),"ORIGINAL_LAYER_SIGNATURE_REQUIRED");
     var snapshot=J.Deserialize<Dictionary<string,object>>(retained[handle]);var style=J.Deserialize<Dictionary<string,object>>((string)snapshot["style"]);style["color"]=sl.Color.ToString();snapshot["style"]=J.Serialize(style);retained[handle]=J.Serialize(snapshot);
     existing.UpgradeOpen();existing.Color=sl.Color;applied.Add(existing.Name);colorChanges.Add(new{name=existing.Name,handle,before_color=policy.before_color,source_color=policy.source_color,no_existing_entity_or_attribute_uses=true,viewport_overrides_unchanged=true});
    }
    Need(Style(sl,sr)==Style(existing,tr),"IMPORT_LAYER_STYLE_CONFLICT:"+sl.Name);
   }else{Need(pair.IsCloned,"EXISTING_LAYER_RENAME_FORBIDDEN");dl.UpgradeOpen();dl.Name=sl.Name;}}
   changes[pair.Value]=final;names.Add(new{source=sl.Name,target=((LayerTableRecord)tr.GetObject(final,OpenMode.ForRead)).Name});
  }
  foreach(IdPair pair in map)if(pair.IsCloned){var e=tr.GetObject(pair.Value,OpenMode.ForRead) as Entity;if(e!=null&&changes.ContainsKey(e.LayerId)&&changes[e.LayerId]!=e.LayerId){e.UpgradeOpen();e.LayerId=changes[e.LayerId];}}
  var aliases=new ObjectIdCollection(changes.Where(p=>p.Key!=p.Value).Select(p=>p.Key).ToArray());dest.Purge(aliases);foreach(ObjectId id in aliases)tr.GetObject(id,OpenMode.ForWrite).Erase();
  Need(allowed.Keys.All(applied.Contains),"DECLARED_UNUSED_COLOR_POLICY_NOT_APPLIED");return new{layers=names,unused_layer_color_changes=colorChanges,removed_new_unused_alias_layers=aliases.Count,unrelated_definitions_purged=false};
 }
 static string SnapshotLayer(Database db,Transaction t,LayerTableRecord l){
  var views=new List<object>();foreach(DBDictionaryEntry entry in (DBDictionary)t.GetObject(db.LayoutDictionaryId,OpenMode.ForRead)){
   var layout=(Layout)t.GetObject(entry.Value,OpenMode.ForRead);if(layout.ModelType)continue;
   foreach(ObjectId id in (BlockTableRecord)t.GetObject(layout.BlockTableRecordId,OpenMode.ForRead)){var v=t.GetObject(id,OpenMode.ForRead) as Viewport;if(v==null)continue;var o=l.GetViewportOverrides(v.ObjectId);
    views.Add(new{handle=v.Handle.ToString(),frozen=v.GetFrozenLayers().Cast<ObjectId>().Contains(l.ObjectId),color=o.IsColorOverridden?o.Color.ToString():null,weight=o.IsLineWeightOverridden?(int?)o.LineWeight:null,linetype=o.IsLinetypeOverridden?o.LinetypeObjectId.Handle.ToString():null,transparency=o.IsTransparencyOverridden?(int?)o.Transparency.Alpha:null,plotstyle=o.IsPlotStyleOverridden?o.PlotStyleName:null});
   }
  }return J.Serialize(new{l.Name,style=Style(l,t),l.IsDependent,l.ViewportVisibilityDefault,views});
 }
 public static Dictionary<string,string> Capture(Database db,string[] removedXrefs){var rows=new Dictionary<string,string>();using(var t=db.TransactionManager.StartTransaction())foreach(ObjectId id in (LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead)){
  var l=(LayerTableRecord)t.GetObject(id,OpenMode.ForRead);if(l.IsDependent&&removedXrefs.Any(n=>l.Name.StartsWith(n+"|",StringComparison.OrdinalIgnoreCase)))continue;rows[l.Handle.ToString()]=SnapshotLayer(db,t,l);
 }return rows;}
 public static void Verify(Database db,Dictionary<string,string> expected,IEnumerable<string> rebuiltNames=null){var permitted=(rebuiltNames??new string[0]).ToArray();using(var t=db.TransactionManager.StartTransaction())foreach(var row in expected){ObjectId id;var state=J.Deserialize<Dictionary<string,object>>(row.Value);string name=(string)state["Name"];bool byName=(bool)state["IsDependent"]&&permitted.Any(n=>name.StartsWith(n+"|",StringComparison.OrdinalIgnoreCase));if(byName){var layers=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);Need(layers.Has(name),"REBUILT_RETAINED_LAYER_NAME_MISSING:"+name);id=layers[name];}else Need(db.TryGetObjectId(new Handle(Convert.ToInt64(row.Key,16)),out id)&&!id.IsErased,"RETAINED_LAYER_REMOVED:"+row.Key);var l=(LayerTableRecord)t.GetObject(id,OpenMode.ForRead);Need(l.Name==name&&SnapshotLayer(db,t,l)==row.Value,"RETAINED_LAYER_OR_VIEWPORT_STYLE_CHANGED:"+name);}}
}
