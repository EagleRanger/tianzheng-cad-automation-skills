// Open the exact delivered file read-only, in place. Keep the production document loaded.
// Reuses reference metadata and existing private-desktop capture; no save or image reload.
using System;using System.IO;using System.Linq;using System.Collections.Generic;
using Autodesk.AutoCAD.Runtime;using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.ApplicationServices;using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
public partial class NativeReferenceReadV1 {
 public class DeliveryManifest:Manifest {
  public string document,saved_path,source_sha256,target,target_sha256,receipt,view_receipt,close_receipt,layout;
  public Dictionary<string,string> assets;public double x,y,width,height;
 }
 static DeliveryManifest delivery;static Document deliveryOriginal,deliveryTarget;static Type deliveryAdapter;
 static object deliveryOriginalMod;static bool deliveryOwnsBusy;
 static void DeliveryPhase(DeliveryManifest m,string phase){File.WriteAllText(m.receipt+".progress.json",J.Serialize(new{status="DELIVERY_PROGRESS_NOT_ACCEPTANCE",phase=phase,pid=System.Diagnostics.Process.GetCurrentProcess().Id,target=m.target,at=DateTime.UtcNow.ToString("o")}));}
 static void DeliveryFiles(DeliveryManifest m){
  Need(Path.IsPathRooted(m.target)&&Path.GetExtension(m.target).Equals(".dwg",StringComparison.OrdinalIgnoreCase)&&Hash(m.target)==m.target_sha256,"DELIVERY_DWG_IDENTITY");
  Need(m.assets!=null,"DELIVERY_ASSETS_REQUIRED");
  foreach(var x in m.assets){Need(!Path.IsPathRooted(x.Key)&&Path.GetFileName(x.Key)==x.Key&&!String.IsNullOrWhiteSpace(x.Key),"DELIVERY_ASSET_FILENAME");Need(Hash(Path.Combine(Path.GetDirectoryName(m.target),x.Key))==x.Value,"DELIVERY_ASSET_BYTES:"+x.Key);}
 }
 static void RestoreDelivery(){
  if(deliveryTarget!=null){deliveryTarget.CloseAndDiscard();deliveryTarget=null;}
  if(deliveryOriginal!=null){App.DocumentManager.MdiActiveDocument=deliveryOriginal;HostApplicationServices.WorkingDatabase=deliveryOriginal.Database;}
  if(deliveryOwnsBusy){deliveryAdapter.GetField("busy",F).SetValue(null,false);deliveryOwnsBusy=false;}
 }
 [CommandMethod("HLCADDELIVERYOPENV2",CommandFlags.Session)] public void DeliveryOpen(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("Read delivered drawing:"){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  DeliveryManifest m=null;try{
   Need(delivery==null,"DELIVERY_VERIFICATION_ALREADY_OPEN");
   m=J.Deserialize<DeliveryManifest>(File.ReadAllText(answer.StringResult.Trim('"')));var p=System.Diagnostics.Process.GetCurrentProcess();
   Need(p.Id==m.host.pid&&p.StartTime.ToUniversalTime().ToFileTimeUtc()==m.host.created&&Eq(p.MainModule.FileName,m.host.image),"HOST_IDENTITY");
   var a=AppDomain.CurrentDomain.GetAssemblies().Select(x=>x.GetType("V736BaseSession",false)).Single(x=>x!=null);CadAdapterContractV1.Check(a);
   Need(Eq(a.Assembly.Location,m.loaded_dll)&&Hash(m.loaded_dll)==m.loaded_dll_sha256&&Eq((string)Get(a,"dir"),m.session_dir),"ADAPTER_IDENTITY");
   Need(!(bool)Get(a,"busy")&&!(bool)Get(a,"blocked")&&!File.Exists(Path.Combine(m.session_dir,"request.json")),"SESSION_BUSY");
   Call(a,"CheckLive",m.saved_path,m.source_sha256);var old=(Document)Get(a,"doc");Need(old==App.DocumentManager.MdiActiveDocument&&Eq(old.Name,m.document),"ORIGINAL_DOCUMENT_IDENTITY");
   foreach(var path in new[]{m.receipt,m.view_receipt,m.close_receipt}){Call(a,"CheckPath",path);Need(!File.Exists(path),"DELIVERY_RECEIPT_EXISTS");}
   Need(new[]{m.receipt,m.view_receipt,m.close_receipt}.Distinct(StringComparer.OrdinalIgnoreCase).Count()==3,"DELIVERY_RECEIPTS_DISTINCT");
   Need(m.width>0&&m.height>0&&!String.IsNullOrWhiteSpace(m.layout),"DELIVERY_VIEW_REQUIRED");DeliveryFiles(m);
   Need(!App.DocumentManager.Cast<Document>().Any(d=>Eq(d.Name,m.target)),"DELIVERY_ALREADY_OPEN");
   DeliveryOpenLifetimeV2.Reserve(m.target);
   delivery=m;deliveryOriginal=old;deliveryAdapter=a;deliveryOriginalMod=App.GetSystemVariable("DBMOD");
   a.GetField("busy",F).SetValue(null,true);deliveryOwnsBusy=true;
   DeliveryPhase(m,"before_native_open");
   deliveryTarget=App.DocumentManager.Open(m.target,true);App.DocumentManager.MdiActiveDocument=deliveryTarget;HostApplicationServices.WorkingDatabase=deliveryTarget.Database;
   DeliveryPhase(m,"native_open_returned");
   Need(Eq(deliveryTarget.Name,m.target),"DELIVERY_OPENED_WRONG_PATH");Need(Convert.ToInt32(App.GetSystemVariable("WRITESTAT"))==0,"DELIVERY_NOT_READ_ONLY");
   var actualLayout=(string)App.GetSystemVariable("CTAB");object refs=Read(deliveryTarget.Database,m.target);DeliveryFiles(m);
   Write(m.receipt,new{status="DELIVERY_OPEN_READ_ONLY",target=m.target,sha256=m.target_sha256,live_document=deliveryTarget.Name,layout=actualLayout,read_only=true,dwg_written=false,original_document=old.Name,original_document_kept_open=true,references=refs});
   Need(actualLayout==m.layout,"DELIVERY_DEFAULT_LAYOUT_DIFFERS");
   deliveryTarget.SendStringToExecute("HLCADDELIVERYVIEWV2\n",true,false,false);
  }catch(System.Exception e){string recovery=null;try{if(m!=null&&Object.ReferenceEquals(delivery,m)){RestoreDelivery();delivery=null;}}catch(System.Exception re){recovery=re.ToString();}
   if(m!=null){var path=!File.Exists(m.receipt)?m.receipt:m.view_receipt;if(!File.Exists(path))Write(path,new{status="DELIVERY_OPEN_FAILED",error=e.ToString(),restore_error=recovery,dwg_written=false});}
  }
 }
 [CommandMethod("HLCADDELIVERYVIEWV2",CommandFlags.Modal)] public void DeliveryView(){
  if(delivery==null)return;var m=delivery;try{
   Need(deliveryTarget==App.DocumentManager.MdiActiveDocument&&Eq(deliveryTarget.Name,m.target),"DELIVERY_VIEW_DOCUMENT");
   Need((string)App.GetSystemVariable("CTAB")==m.layout,"DELIVERY_VIEW_LAYOUT");
   if(m.layout!="Model"&&Convert.ToInt32(App.GetSystemVariable("CVPORT"))!=1)deliveryTarget.Editor.SwitchToPaperSpace();
   using(var v=deliveryTarget.Editor.GetCurrentView()){double h=Math.Max(m.height,m.width/(v.Width/v.Height));deliveryTarget.Editor.Command("_.ZOOM","_C",new Point3d(m.x,m.y,0),h);}
   DeliveryFiles(m);object refs=Read(deliveryTarget.Database,m.target);
   Write(m.view_receipt,new{status="DELIVERY_VIEW_POSITIONED",target=m.target,sha256=m.target_sha256,live_document=deliveryTarget.Name,layout=App.GetSystemVariable("CTAB"),cvport=App.GetSystemVariable("CVPORT"),center=new[]{m.x,m.y},read_only=true,dwg_written=false,references=refs,visual_verified=false});
  }catch(System.Exception e){if(!File.Exists(m.view_receipt))Write(m.view_receipt,new{status="DELIVERY_VIEW_FAILED",error=e.ToString(),dwg_written=false,close_command="HLCADDELIVERYCLOSEV2"});}
 }
 [CommandMethod("HLCADDELIVERYCLOSEV2",CommandFlags.Session)] public void DeliveryClose(){
  var answer=App.DocumentManager.MdiActiveDocument.Editor.GetString(new PromptStringOptions("Close delivered verification:"){AllowSpaces=true});if(answer.Status!=PromptStatus.OK)return;
  if(delivery==null)return;var m=delivery;try{
   var supplied=J.Deserialize<DeliveryManifest>(File.ReadAllText(answer.StringResult.Trim('"')));
   Need(Eq(supplied.target,m.target)&&supplied.target_sha256==m.target_sha256&&Eq(supplied.close_receipt,m.close_receipt),"DELIVERY_CLOSE_IDENTITY");
   Need(deliveryTarget==App.DocumentManager.MdiActiveDocument&&Eq(deliveryTarget.Name,m.target),"DELIVERY_CLOSE_DOCUMENT");DeliveryFiles(m);
   DeliveryPhase(m,"before_native_close");RestoreDelivery();DeliveryPhase(m,"native_close_returned");Call(deliveryAdapter,"CheckLive",m.saved_path,m.source_sha256);DeliveryFiles(m);
   bool sameMod=Equals(deliveryOriginalMod,App.GetSystemVariable("DBMOD"));Call(deliveryAdapter,"State");
   Write(m.close_receipt,new{status="DELIVERY_CLOSED_ORIGINAL_RESTORED",target=m.target,sha256=m.target_sha256,assets_unchanged=true,dwg_written=false,original_document=deliveryOriginal.Name,original_dbmod_before=deliveryOriginalMod,original_dbmod_after=App.GetSystemVariable("DBMOD"),original_dbmod_unchanged=sameMod,session_busy_released=!deliveryOwnsBusy});delivery=null;
  }catch(System.Exception e){if(!File.Exists(m.close_receipt))Write(m.close_receipt,new{status="DELIVERY_CLOSE_FAILED",error=e.ToString(),dwg_written=false});}
 }
}
