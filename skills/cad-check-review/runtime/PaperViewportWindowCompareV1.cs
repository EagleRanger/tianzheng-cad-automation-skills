// Save normalization only: tolerate finite viewport Width/Height by 1e-9.
// All identities, strings, camera fields, frozen layers and other paper data stay exact.
using System;using System.Collections;using System.Collections.Generic;using System.Web.Script.Serialization;
public static class PaperViewportWindowCompareV1 {
 static readonly JavaScriptSerializer J=new JavaScriptSerializer{MaxJsonLength=200000000,RecursionLimit=100};
 static bool Number(object a){return a is byte||a is short||a is int||a is long||a is float||a is double||a is decimal;}
 public static bool Equivalent(string a,string b){
  var x=J.DeserializeObject(a) as IList;var y=J.DeserializeObject(b) as IList;
  if(x==null||y==null||x.Count!=y.Count)return false;
  for(int i=0;i<x.Count;i++){
   var p=x[i] as IDictionary<string,object>;var q=y[i] as IDictionary<string,object>;
   if(p==null||q==null)return false;
   object av,bv;var pa=p.TryGetValue("data",out av)?av as IDictionary<string,object>:null;var pb=q.TryGetValue("data",out bv)?bv as IDictionary<string,object>:null;
   if(p.ContainsKey("type")&&q.ContainsKey("type")&&Equals(p["type"],"AcDbViewport")&&Equals(q["type"],"AcDbViewport")&&pa!=null&&pb!=null&&pa.ContainsKey("width")&&pa.ContainsKey("height")&&pb.ContainsKey("width")&&pb.ContainsKey("height")){
    foreach(string key in new[]{"width","height"}){if(!Number(pa[key])||!Number(pb[key]))return false;double u=Convert.ToDouble(pa[key]),v=Convert.ToDouble(pb[key]);if(Double.IsNaN(u)||Double.IsNaN(v)||Double.IsInfinity(u)||Double.IsInfinity(v)||Math.Abs(u-v)>1e-9)return false;pa.Remove(key);pb.Remove(key);}
   }
   if(J.Serialize(p)!=J.Serialize(q))return false;
  }return true;
 }
}
