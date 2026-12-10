"""Run the real native admission helper in a CLR process; no CAD is started."""
import subprocess,tempfile,unittest
from pathlib import Path
from cad_runtime.machine import discover

ROOT=Path(__file__).resolve().parent
class DeliveryLifetimeTests(unittest.TestCase):
 def test_second_attempt_rejected_and_new_process_independent(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);source=p/'Main.cs';binary=p/'Main.exe'
   source.write_text('''using System;
class MainClass { static int Main(){
 DeliveryOpenLifetimeV2.Reserve("first.dwg");
 try { DeliveryOpenLifetimeV2.Reserve("second.dwg"); return 2; }
 catch(InvalidOperationException e){
  if(e.Message!="DELIVERY_HOST_ALREADY_USED_REQUIRE_FRESH_HOST")return 3;
 }
 try { DeliveryOpenLifetimeV2.Reserve("first.dwg"); return 4; }
 catch(InvalidOperationException){ }
 Console.WriteLine("FIRST_ALLOWED_SECOND_REJECTED");return 0;
} }''',encoding='utf-8')
   built=subprocess.run([discover(ROOT, 2021)['compiler'],'/nologo','/target:exe','/out:'+str(binary),str(ROOT/'DeliveryOpenLifetimeV2.cs'),str(source)],capture_output=True,timeout=30)
   self.assertEqual(built.returncode,0,built.stdout+built.stderr)
   for _ in range(2):
    result=subprocess.run([str(binary)],capture_output=True,timeout=10)
    self.assertEqual(result.returncode,0,result.stdout+result.stderr)
    self.assertIn(b'FIRST_ALLOWED_SECOND_REJECTED',result.stdout)

if __name__=='__main__':unittest.main()
