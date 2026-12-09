// Preserve a known parent role when publishing a new saved path; never admit a new role.
using System;using System.IO;using System.Reflection;using System.Collections.Generic;
public static class CadReferenceRoleV1 {
 public static bool Inherit(Type adapter,string parent,string child){
  var field=adapter.GetField("gardenPaths",BindingFlags.Static|BindingFlags.NonPublic|BindingFlags.Public);
  if(field==null)return false;
  var roles=field.GetValue(null) as HashSet<string>;
  if(roles==null||!roles.Contains(Path.GetFullPath(parent)))return false;
  roles.Add(Path.GetFullPath(child));return true;
 }
}
