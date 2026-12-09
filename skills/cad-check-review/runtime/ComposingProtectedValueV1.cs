// Compare native marker geometry by spatial identity, not incidental grip/serialization order.
using System;using System.Linq;using System.Collections;using System.Collections.Generic;using System.Web.Script.Serialization;
public static class ComposingProtectedValueV1 {
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=50000000};
 static double[] Point(object x){var a=x as IList;if(a==null||a.Count!=3)return null;try{var p=a.Cast<object>().Select(Convert.ToDouble).ToArray();return p.All(v=>!Double.IsNaN(v)&&!Double.IsInfinity(v))?p:null;}catch{return null;}}
 static double[] Center(object x){var a=x as IDictionary<string,object>;if(a==null)return null;object p;if(a.TryGetValue("center",out p))return Point(p);object g;if(!a.TryGetValue("geometry",out g))return null;var d=g as IDictionary<string,object>;return d!=null&&d.TryGetValue("center",out p)?Point(p):null;}
 static bool Near(object a,object b){var x=Center(a);var y=Center(b);return x!=null&&y!=null&&Math.Sqrt(Enumerable.Range(0,3).Sum(i=>Math.Pow(x[i]-y[i],2)))<=1e-6;}
 static bool Geometry(object a,object b,bool coordinate){
  var da=a as IDictionary<string,object>;var db=b as IDictionary<string,object>;if(da!=null||db!=null){if(da==null||db==null||da.Count!=db.Count)return false;foreach(var p in da){object v;if(!db.TryGetValue(p.Key,out v)||!Geometry(p.Value,v,coordinate||p.Key=="center"||p.Key=="wcs"||p.Key=="ocs"))return false;}return true;}
  var aa=a as IList;var ab=b as IList;if(aa!=null||ab!=null){if(aa==null||ab==null||aa.Count!=ab.Count)return false;for(int i=0;i<aa.Count;i++)if(!Geometry(aa[i],ab[i],coordinate))return false;return true;}
  if(coordinate&&a is IConvertible&&b is IConvertible){try{double x=Convert.ToDouble(a),y=Convert.ToDouble(b);return !Double.IsNaN(x)&&!Double.IsNaN(y)&&!Double.IsInfinity(x)&&!Double.IsInfinity(y)&&Math.Abs(x-y)<=1e-6;}catch{return false;}}
  return CadValueCompareV1.Equivalent(a,b);
 }
 public static bool Equivalent(string before,string after){
  var a=J.Deserialize<Dictionary<string,object>>(before);var b=J.Deserialize<Dictionary<string,object>>(after);object av,bv;if(!a.TryGetValue("anchors",out av)||!b.TryGetValue("anchors",out bv))return false;var aa=av as IList;var bb=bv as IList;if(aa==null||bb==null||aa.Count!=4||bb.Count!=4)return false;
  var used=new HashSet<int>();foreach(object marker in aa){var matches=Enumerable.Range(0,bb.Count).Where(i=>Near(marker,bb[i])).ToArray();if(matches.Length!=1||!used.Add(matches[0])||!Geometry(marker,bb[matches[0]],false))return false;}a.Remove("anchors");b.Remove("anchors");return CadValueCompareV1.Equivalent(a,b);
 }
 public static bool SnapshotsEqual(string before,string after){
  var a=J.Deserialize<Dictionary<string,object>>(before);var b=J.Deserialize<Dictionary<string,object>>(after);if(!CadValueCompareV1.Equivalent(a["text"],b["text"]))return false;
  var ga=((IList)a["grips"]).Cast<object>().Select(Point).ToArray();var gb=((IList)b["grips"]).Cast<object>().Select(Point).ToArray();return ComposingAnchorGeometryV1.BearingMoveValid(ga,gb,new double[3])&&Equivalent(J.Serialize(a["protected_state"]),J.Serialize(b["protected_state"]));
 }
}
