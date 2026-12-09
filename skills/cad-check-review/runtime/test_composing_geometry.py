"""Run the actual C# recognizer without opening CAD; synthetic grip and bulge examples."""
import json,os,subprocess,tempfile,time,unittest
from pathlib import Path

class ComposingGeometryTests(unittest.TestCase):
 def test_actual_bearing_coupling_accepts_reorder_but_rejects_lost_or_moved_anchors(self):
  root=Path(__file__).resolve().parent;compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
  if not compiler.exists():self.skipTest('Windows C# compiler not available')
  source=(root/'NativeComposingTextV1.cs').read_text(encoding='utf-8-sig');helper=source[source.index('public static class ComposingAnchorGeometryV1'):source.index('public class NativeComposingTextV1')]
  program=r'''
class Regression {
 static int checks;static void Need(bool v){checks++;if(!v)throw new Exception("bearing case "+checks);}
 static double[][] Copy(double[][] p){return p.Select(a=>a.ToArray()).ToArray();}
 static int Main(){
 var b=new[]{new[]{0.0,0,0},new[]{0.0,20,0},new[]{55.0,20,0},new[]{4.0,33,0},new[]{45.0,33,0},new[]{0.0,12,0},new[]{0.0,8,0},new[]{0.0,4,0}};
 var d=new[]{0.0,40-b[1][1],0};var a=Copy(b);for(int i=1;i<=4;i++)for(int k=0;k<3;k++)a[i][k]+=d[k];a[5]=b[7].ToArray();a[7]=b[5].ToArray();
 Need(ComposingAnchorGeometryV1.BearingMoveValid(b,a,d));Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,b,d));
 var bad=Copy(a);bad[5][1]+=.01;Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,bad,d));
 bad=Copy(a);bad[5]=bad[6];Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,bad,d));
 Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,a.Take(7).ToArray(),d));
 bad=Copy(a);bad[3][1]+=1;Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,bad,d));
 bad=Copy(a);bad[0][1]+=1;Need(!ComposingAnchorGeometryV1.BearingMoveValid(b,bad,d));
 Console.WriteLine("PASS:"+checks);return checks==7?0:2;
 }
}
'''
  with tempfile.TemporaryDirectory() as tmp:
   folder=Path(tmp);cs=folder/'Fixture.cs';exe=folder/'Fixture.exe';cs.write_text('using System;using System.Linq;\n'+helper+'\n'+program,encoding='utf-8')
   result=subprocess.run([str(compiler),'/nologo','/target:exe','/out:'+str(exe),str(cs)],capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
   result=subprocess.run([str(exe)],capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertEqual(result.stdout.strip(),'PASS:7')
 def test_real_four_bulge_circles_and_negative_shapes(self):
  root=Path(__file__).resolve().parent
  compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
  if not compiler.exists():self.skipTest('Windows C# compiler not available')
  source=(root/'NativeComposingTextV1.cs').read_text(encoding='utf-8-sig')
  helper=source[source.index('public static class ComposingAnchorGeometryV1'):source.index('public class NativeComposingTextV1')]
  program=r'''
using System;using System.Linq;
class Regression {
 static int checks;static void Need(bool v){checks++;if(!v)throw new Exception("geometry case "+checks);}
 static double[] Center(bool closed,double[][] p,double[] b,double[][] w){return ComposingAnchorGeometryV1.CircleCenter(closed,p,b,w);}
 static void Main(){double x=15.5;double[] ys={8.25,20.75,17.25,11.75};var b=new[]{1.0,1.0};var w=new[]{new[]{4.0,4.0},new[]{4.0,4.0}};
 foreach(var y in ys){var p=new[]{new[]{x,y-2,0},new[]{x,y+2,0}};var c=Center(true,p,b,w);Need(c!=null&&Math.Abs(c[0]-x)<1e-9&&Math.Abs(c[1]-y)<1e-9&&c[2]==0&&Math.Abs(c[3]-2)<1e-9);}
 var q=new[]{new[]{x,ys[0]-2,0},new[]{x,ys[0]+2,0}};
 Need(Center(false,q,b,w)==null);Need(Center(true,q,new[]{1.0,-1.0},w)==null);Need(Center(true,q,new[]{.5,.5},w)==null);
 Need(Center(true,new[]{q[0],q[0]},b,w)==null);Need(Center(true,q,b,new[]{new[]{4.0,3.0},w[1]})==null);
 Need(Center(true,q,new[]{double.NaN,1.0},w)==null);Need(Center(true,q,new[]{-1.0,-1.0},w)!=null);
 var shifted=q.Select(p=>new[]{p[0]+5,p[1],p[2]}).ToArray();Need(Math.Abs(Center(true,shifted,b,w)[0]-Center(true,q,b,w)[0]-5)<1e-9);
 Console.WriteLine("PASS:"+checks);
 }
}
'''
  with tempfile.TemporaryDirectory() as tmp:
   folder=Path(tmp);cs=folder/'geometry.cs';exe=folder/'geometry.exe'
   cs.write_text('using System;using System.Linq;\n'+helper+'\n'+program.replace('using System;using System.Linq;',''),encoding='utf-8')
   compiled=subprocess.run([str(compiler),'/nologo','/target:exe','/out:'+str(exe),str(cs)],capture_output=True,text=True)
   self.assertEqual(compiled.returncode,0,compiled.stdout+compiled.stderr)
   result=subprocess.run([str(exe)],capture_output=True,text=True)
   self.assertEqual(result.returncode,0,result.stdout+result.stderr)
   self.assertEqual(result.stdout.strip(),'PASS:12')
   # A finished CLR exe may remain briefly held by Windows scanning.
   for attempt in range(20):
    try:exe.unlink();break
    except PermissionError:
     if attempt==19:raise
     time.sleep(.1)

if __name__=='__main__':unittest.main()
