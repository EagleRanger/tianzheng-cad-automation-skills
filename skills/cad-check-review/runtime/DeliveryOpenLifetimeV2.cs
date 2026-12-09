using System;
// Containment for two observed native heap-corruption exits on the second open.
// This is not a diagnosis or a repair of the native heap defect.
public static class DeliveryOpenLifetimeV2 {
 const string Key="Fuqing.DeliveryVerify.NativeOpenAttempt.V2";
 public static void Reserve(string target){
  var domain=AppDomain.CurrentDomain;
  lock(domain){
   if(domain.GetData(Key)!=null)throw new InvalidOperationException("DELIVERY_HOST_ALREADY_USED_REQUIRE_FRESH_HOST");
   domain.SetData(Key,target);
  }
 }
}
