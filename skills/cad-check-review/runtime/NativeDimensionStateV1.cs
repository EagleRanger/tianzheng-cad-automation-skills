// Read-only reuse of the hash-bound T20 GetText ABI used by FixedResearchModule V3.
// No recursive Explode: a native dimension need not expose every display child.
using System;using System.Linq;using System.Text;using System.Reflection;using System.Runtime.InteropServices;
using Autodesk.AutoCAD.DatabaseServices;using Autodesk.AutoCAD.Geometry;
public static class NativeDimensionStateV1 {
 static void Need(bool value,string why){if(!value)throw new InvalidOperationException(why);}
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]static extern IntPtr GetModuleHandle(string name);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]static extern uint GetModuleFileName(IntPtr module,StringBuilder path,int size);
 [DllImport("kernel32.dll",CharSet=CharSet.Ansi)]static extern IntPtr GetProcAddress(IntPtr module,string name);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]delegate int SegmentCount(IntPtr self);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]delegate IntPtr GetText(IntPtr self,IntPtr storage,int index,IntPtr flag);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]delegate int StringLength(IntPtr self);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]delegate IntPtr StringWide(IntPtr self);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]delegate void StringDestroy(IntPtr self);
 static T Export<T>(IntPtr module,string name)where T:class{var p=GetProcAddress(module,name);Need(p!=IntPtr.Zero,"DIMENSION_READ_EXPORT:"+name);return Marshal.GetDelegateForFunctionPointer(p,typeof(T))as T;}
 static object Property(Entity e,string name){var c=e.AcadObject;return c.GetType().InvokeMember(name,BindingFlags.GetProperty,null,c,null);}
 public static object Read(Entity e,Vector3d offset){
  Need(e.GetRXClass().Name=="TDbDimension2","NATIVE_DIMENSION_REQUIRED");
  IntPtr module=GetModuleHandle("tch_kernal.arx");var path=new StringBuilder(4096);uint n=GetModuleFileName(module,path,path.Capacity);
  Need(module!=IntPtr.Zero&&n>0&&n<path.Capacity&&NativeGeometryReadV1.Hash(path.ToString()).Equals("d0e8fa6dc5d69f64dcfe3e2bf7827e7e6529f7a9bfc053a516d90036dc9fc28c",StringComparison.OrdinalIgnoreCase),"DIMENSION_READ_KERNEL_HASH");
  var count=Export<SegmentCount>(module,"?GetSegmentNum@TDbDimension2@@QEBAHXZ");var text=Export<GetText>(module,"?GetText@TDbDimension2@@QEBA?AVTWCString@@HPEAH@Z");
  var length=Export<StringLength>(module,"?Length@TWCString@@QEAAHXZ");var wide=Export<StringWide>(module,"??BTWCString@@QEAAPEA_WXZ");var destroy=Export<StringDestroy>(module,"??1TWCString@@QEAA@XZ");
  int segments=count(e.UnmanagedObject);Need(segments>0&&segments<=4096,"NATIVE_SEGMENT_COUNT_INVALID");var grips=new GripDataCollection();e.GetGripPoints(grips,1,5,Vector3d.ZAxis,GetGripPointsFlags.GripPointsOnly);Need(grips.Count>=5,"DIMENSION_GRIPS_UNAVAILABLE");
  var points=grips.Cast<GripData>().Select(g=>{var p=g.GripPoint-offset;return new[]{p.X,p.Y,p.Z};}).ToArray();Need(points.SelectMany(p=>p).All(v=>!Double.IsNaN(v)&&!Double.IsInfinity(v)),"FINITE_DIMENSION_GRIPS_REQUIRED");
  string style=Convert.ToString(Property(e,"DimStyle"));double scale=Convert.ToDouble(Property(e,"Scale"));Need(!String.IsNullOrEmpty(style)&&scale>0&&!Double.IsInfinity(scale),"DIMENSION_STYLE_UNAVAILABLE");
  var texts=new System.Collections.Generic.List<object>();
  for(int index=0;index<segments;index++){
   IntPtr storage=Marshal.AllocHGlobal(8),flag=Marshal.AllocHGlobal(4);bool constructed=false;
   try{Marshal.WriteInt64(storage,0);Marshal.WriteInt32(flag,-1);var returned=text(e.UnmanagedObject,storage,index,flag);constructed=true;Need(returned==storage,"DIMENSION_TEXT_BUFFER");int size=length(storage);Need(size>=0&&size<=4096,"DIMENSION_TEXT_LENGTH");var chars=wide(storage);Need(size==0||chars!=IntPtr.Zero,"DIMENSION_TEXT_POINTER");texts.Add(new{index,text=size==0?"":Marshal.PtrToStringUni(chars,size),default_flag=Marshal.ReadInt32(flag)});}
   finally{if(constructed)destroy(storage);Marshal.FreeHGlobal(flag);Marshal.FreeHGlobal(storage);}
  }
  return new{grips=points,style,scale,segment_count=segments,texts};
 }
}
