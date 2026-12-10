// Caller-selected paper frame roots to explicit Model placements. No source save or old-frame erase.
using System;using System.IO;using System.Linq;using System.Collections;using System.Collections.Generic;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
public partial class NativePaperRootsCopyV1 {
 [CommandMethod("HLCADFRAMESPACECOPYV3",CommandFlags.Session)]public void FrameRun(){Execute(false,true);}
 static bool Finite(double x){return !Double.IsNaN(x)&&!Double.IsInfinity(x);}
 static Point3d Pt(double[] a){Need(a!=null&&a.Length==3&&a.All(Finite),"FINITE_POINT_REQUIRED");return new Point3d(a[0],a[1],a[2]);}
 static string LayerShape(LayerTableRecord l,Transaction tr){return J.Serialize(new{color=l.Color.ToString(),lineweight=(int)l.LineWeight,linetype=((LinetypeTableRecord)tr.GetObject(l.LinetypeObjectId,OpenMode.ForRead)).Name,off=l.IsOff,frozen=l.IsFrozen,locked=l.IsLocked,plot=l.IsPlottable,transparency=l.Transparency.ToString()});}
 static object Relayer(object shape,Dictionary<string,string> aliases){var d=shape as Dictionary<string,object>;if(d!=null){foreach(var k in d.Keys.ToArray()){if(k=="layer"&&d[k] is string&&aliases.ContainsKey((string)d[k]))d[k]=aliases[(string)d[k]];else d[k]=Relayer(d[k],aliases);}return d;}var a=shape as object[];if(a!=null)return a.Select(x=>Relayer(x,aliases)).ToArray();var list=shape as ArrayList;if(list!=null)return list.Cast<object>().Select(x=>Relayer(x,aliases)).ToArray();return shape;}
 static Result CopyFrames(Database dest,Job job,Action mutation,Action committed,bool diagnosticOnly=false){
  Need(!File.Exists(job.output)&&NativeGeometryReadV1.Hash(job.input)==job.input_sha256&&NativeGeometryReadV1.Hash(job.source)==job.source_sha256,"SOURCE_CHECKPOINT_CHANGED");
  Need(job.target_layout=="Model"&&job.source_targets!=null&&job.source_targets.Length>0&&job.source_targets.Select(t=>t.handle.ToUpperInvariant()).Distinct().Count()==job.source_targets.Length,"EXACT_FRAME_ROOTS_REQUIRED");
  var accepted=new[]{"AcDbBlockReference","AcDbPolyline","AcDbLine","AcDbArc","AcDbCircle","AcDbText","AcDbMText","TDbText"};Need(job.source_targets.All(t=>accepted.Contains(t.type)),"FRAME_ROOT_TYPE_UNSUPPORTED");
  var origin=Pt(job.source_origin);Need(job.placements!=null&&job.placements.Length>0,"PLACEMENTS_REQUIRED");foreach(var p in job.placements){Pt(p.point);Need(Finite(p.scale)&&p.scale>0&&Finite(p.rotation),"FINITE_POSITIVE_SCALE_REQUIRED");}
  var previous=HostApplicationServices.WorkingDatabase;var model=SymbolUtilityServices.GetBlockModelSpaceId(dest);var oldModel=Roots(dest,model);var result=new Result();var differences=new List<object>();var changed=new HashSet<string>();var added=new HashSet<string>();
  var oldSpaces=new Dictionary<ObjectId,HashSet<string>>();using(var tr=dest.TransactionManager.StartTransaction())foreach(DBDictionaryEntry e in (DBDictionary)tr.GetObject(dest.LayoutDictionaryId,OpenMode.ForRead)){var l=(Layout)tr.GetObject(e.Value,OpenMode.ForRead);if(!l.ModelType)oldSpaces[l.BlockTableRecordId]=Roots(dest,l.BlockTableRecordId);}
  ObjectEventHandler modified=(s,a)=>{if(a.DBObject is Entity&&!a.DBObject.IsNewObject)changed.Add(a.DBObject.Handle.ToString());};ObjectErasedEventHandler erased=(s,a)=>{if(a.Erased&&a.DBObject is Entity)changed.Add(a.DBObject.Handle.ToString());};
  dest.ObjectModified+=modified;dest.ObjectErased+=erased;
  try{using(var tr=dest.TransactionManager.StartTransaction()){
   foreach(var placement in job.placements){using(var source=new Database(false,true)){
    HostApplicationServices.WorkingDatabase=source;source.ReadDwgFile(job.source,FileOpenMode.OpenForReadAndAllShare,true,"");source.CloseInput(true);
    using(var sr=source.TransactionManager.StartTransaction()){
     var from=Space(source,sr,job.source_layout);var ids=new ObjectIdCollection();var transform=Matrix3d.Displacement(Pt(placement.point)-origin)*Matrix3d.Rotation(placement.rotation,Vector3d.ZAxis,origin)*Matrix3d.Scaling(placement.scale,origin);
     foreach(var t in job.source_targets){var e=sr.GetObject(Id(source,t.handle),OpenMode.ForWrite) as Entity;Need(e!=null&&e.OwnerId==from&&e.GetRXClass().Name==t.type&&e.Layer==t.layer,"SOURCE_FRAME_CHANGED:"+t.handle);var b=e as BlockReference;Need(b==null||!((BlockTableRecord)sr.GetObject(b.BlockTableRecord,OpenMode.ForRead)).IsFromExternalReference,"XREF_IS_NOT_FRAME");
      // Capture each attribute before block transform, then apply exactly once from its original state.
      var attrs=new List<AttributeReference>();var originals=new List<AttributeReference>();if(b!=null)foreach(ObjectId id in b.AttributeCollection){var ar=(AttributeReference)sr.GetObject(id,OpenMode.ForWrite);attrs.Add(ar);originals.Add((AttributeReference)ar.Clone());}
      e.TransformBy(transform);var text=e as DBText;if(text!=null)text.AdjustAlignment(source);for(int i=0;i<attrs.Count;i++){originals[i].TransformBy(transform);attrs[i].CopyFrom(originals[i]);attrs[i].AdjustAlignment(source);originals[i].Dispose();}ids.Add(e.ObjectId);
     }
     HostApplicationServices.WorkingDatabase=dest;mutation();var map=new IdMapping();source.WblockCloneObjects(ids,model,map,DuplicateRecordCloning.MangleName,false);
     var layerChanges=new Dictionary<ObjectId,ObjectId>();var aliases=new Dictionary<string,string>();var destLayers=(LayerTable)tr.GetObject(dest.LayerTableId,OpenMode.ForRead);
     foreach(IdPair pair in map){if(pair.IsCloned)added.Add(pair.Value.Handle.ToString());var sl=sr.GetObject(pair.Key,OpenMode.ForRead) as LayerTableRecord;if(sl==null)continue;var dl=(LayerTableRecord)tr.GetObject(pair.Value,OpenMode.ForRead);ObjectId final=pair.Value;
      if(dl.Name!=sl.Name){if(destLayers.Has(sl.Name)){final=destLayers[sl.Name];Need(LayerShape(sl,sr)==LayerShape((LayerTableRecord)tr.GetObject(final,OpenMode.ForRead),tr),"FRAME_LAYER_STYLE_CONFLICT:"+sl.Name);}else{Need(pair.IsCloned,"EXISTING_LAYER_RENAME_FORBIDDEN");dl.UpgradeOpen();dl.Name=sl.Name;}}
      layerChanges[pair.Value]=final;aliases[pair.Value.Handle.ToString()]=final.Handle.ToString();
     }
     foreach(IdPair pair in map)if(pair.IsCloned){var e=tr.GetObject(pair.Value,OpenMode.ForRead) as Entity;if(e!=null&&layerChanges.ContainsKey(e.LayerId)&&layerChanges[e.LayerId]!=e.LayerId){e.UpgradeOpen();e.LayerId=layerChanges[e.LayerId];}}
     foreach(IdPair pair in map)if(pair.IsCloned){var text=tr.GetObject(pair.Value,OpenMode.ForRead) as DBText;if(text!=null){if(!text.IsWriteEnabled)text.UpgradeOpen();text.AdjustAlignment(dest);}}
     foreach(ObjectId id in ids){Need(map.Contains(id)&&map[id].IsCloned,"FRAME_NOT_CLONED");var e=(Entity)tr.GetObject(map[id].Value,OpenMode.ForRead);HostApplicationServices.WorkingDatabase=source;var expected=Relayer(J.DeserializeObject(J.Serialize(Shape((Entity)sr.GetObject(id,OpenMode.ForRead),sr,map))),aliases);HostApplicationServices.WorkingDatabase=dest;var actual=Shape(e,tr);bool equal=e.OwnerId==model&&CadValueCompareV1.Json(J.Serialize(expected),J.Serialize(actual));if(!equal){differences.Add(new{source_handle=id.Handle.ToString(),target_handle=e.Handle.ToString(),expected=expected,actual=actual});if(!diagnosticOnly){Write(job.receipt+".clone-differences.json",differences);Need(false,"FRAME_NATIVE_CLONE_CHANGED:"+id.Handle);}}result.roots.Add(new Row{source_handle=id.Handle.ToString(),target_handle=e.Handle.ToString(),type=e.GetRXClass().Name,shape=actual});}
     // Only newly imported, now unused alias layers can be removed. Existing layers stay untouched.
     var unused=new ObjectIdCollection();foreach(var pair in layerChanges)if(pair.Key!=pair.Value)unused.Add(pair.Key);dest.Purge(unused);foreach(ObjectId id in unused){var l=tr.GetObject(id,OpenMode.ForWrite);l.Erase();}
    }
   }}
   Need(!changed.Except(added).Any(),"EXISTING_FRAME_ENTITY_CHANGED:"+String.Join(",",changed.Except(added)));tr.Commit();committed();Need(!changed.Except(added).Any(),"EXISTING_FRAME_ENTITY_CHANGED_AT_COMMIT");
  }
  Need(Roots(dest,model).SetEquals(oldModel.Concat(result.roots.Select(r=>r.target_handle))),"UNEXPECTED_MODEL_ROOTS");foreach(var pair in oldSpaces)Need(Roots(dest,pair.Key).SetEquals(pair.Value),"PAPER_ROOTS_CHANGED");
  if(diagnosticOnly){Write(job.receipt+".frame-diagnostic.json",new{status="FRAME_SIDE_DATABASE_DIAGNOSED",source_sha256=job.source_sha256,input_sha256=job.input_sha256,differences=differences,source_unchanged=NativeGeometryReadV1.Hash(job.source)==job.source_sha256&&NativeGeometryReadV1.Hash(job.input)==job.input_sha256,production_modified=false});return result;}
  HostApplicationServices.WorkingDatabase=dest;Write(job.receipt+".pre-save.json",new{status="FRAME_PRE_SAVE_STATE",input=job.input,input_sha256=job.input_sha256,source=job.source,source_sha256=job.source_sha256,old_roots=oldModel.OrderBy(x=>x).ToArray(),new_roots=result.roots});dest.SaveAs(job.output,DwgVersion.Current);
  // Native save is confirmed here. Real reopen is performed in the independent
  // delivery/review host; do not open and dispose a second DWG in this writer.
  Need(NativeGeometryReadV1.Hash(job.source)==job.source_sha256&&NativeGeometryReadV1.Hash(job.input)==job.input_sha256,"SOURCE_CHANGED");result.existing_entities_preserved=true;result.native_save_reopen_verified=false;return result;
  }finally{dest.ObjectModified-=modified;dest.ObjectErased-=erased;HostApplicationServices.WorkingDatabase=previous;}
 }
}
