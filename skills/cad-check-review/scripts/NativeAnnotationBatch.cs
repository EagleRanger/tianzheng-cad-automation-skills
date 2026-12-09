using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Diagnostics;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.EditorInput;
using App = Autodesk.AutoCAD.ApplicationServices.Core.Application;

// Data-driven extension of the tested V3822 / V3837 / V3306 grip recipes.
// Scope: simple single-source leaders only. Other topologies are PENDING.
public class NativeAnnotationBatch
{
    const string Version = "20261127.1";
    static string S(Dictionary<string, object> a, string k) { return a.ContainsKey(k) ? Convert.ToString(a[k]) : ""; }
    static double D(Dictionary<string, object> a, string k) { double n = Convert.ToDouble(a[k]); if (double.IsNaN(n) || double.IsInfinity(n)) throw new System.Exception("NONFINITE_INPUT"); return n; }
    static Dictionary<string, object> Dict(object v) { return (Dictionary<string, object>)v; }
    static ObjectId Id(Database db, string h) { return db.GetObjectId(false, new Handle(Convert.ToInt64(h, 16)), 0); }
    static double[] P(Point3d p) { return new[] { p.X, p.Y, p.Z }; }
    static Point3d Point(object v) { var a = (object[])v; var p = new Point3d(Convert.ToDouble(a[0]), Convert.ToDouble(a[1]), a.Length > 2 ? Convert.ToDouble(a[2]) : 0); foreach (double n in P(p)) if (double.IsNaN(n) || double.IsInfinity(n)) throw new System.Exception("NONFINITE_POINT"); return p; }
    static void GuardViewport(Viewport v)
    {
        if (v.CustomScale <= 0 || v.PerspectiveOn || (v.ViewDirection.GetNormal() - Vector3d.ZAxis).Length > 1e-8)
            throw new System.Exception("PENDING_NONPLAN_VIEWPORT");
    }
    static Point3d[] Grips(Entity e) { var g = new Point3dCollection(); e.GetGripPoints(g, new IntegerCollection(), new IntegerCollection()); return g.Cast<Point3d>().ToArray(); }
    static object Get(Entity e, string n) { var o = e.AcadObject; return o.GetType().InvokeMember(n, BindingFlags.GetProperty, null, o, null); }
    static void Set(Entity e, string n, object value) { var o = e.AcadObject; o.GetType().InvokeMember(n, BindingFlags.SetProperty, null, o, new[] { value }); }
    static Point3d Map(Viewport v, Point3d p)
    {
        double x = p.X - v.ViewTarget.X, y = p.Y - v.ViewTarget.Y, c = Math.Cos(v.TwistAngle), s = Math.Sin(v.TwistAngle);
        return new Point3d(v.CenterPoint.X + v.CustomScale * (c * x - s * y - v.ViewCenter.X), v.CenterPoint.Y + v.CustomScale * (s * x + c * y - v.ViewCenter.Y), 0);
    }
    static Point3d Unmap(Viewport v, Point3d p)
    {
        double x = (p.X - v.CenterPoint.X) / v.CustomScale + v.ViewCenter.X, y = (p.Y - v.CenterPoint.Y) / v.CustomScale + v.ViewCenter.Y;
        double c = Math.Cos(v.TwistAngle), s = Math.Sin(v.TwistAngle);
        return new Point3d(v.ViewTarget.X + c * x + s * y, v.ViewTarget.Y - s * x + c * y, 0);
    }
    static Dictionary<string, object> Props(Entity e)
    {
        var r = new Dictionary<string, object>();
        foreach (string n in new[] { "UpText", "DownText", "DrawingLabel", "IndexLabel", "XValue", "YValue", "Height", "LayoutRotation", "AlignType" })
            try { r[n] = Get(e, n); } catch { }
        if(e.GetRXClass().Name=="TDbSymbElevation") foreach(var n in new[]{"Text","Scale","HasBaseLine"})
            try {r[n]=Get(e,n);} catch {}
        return r;
    }
    class Geometry
    {
        public List<Point3d[]> lines = new List<Point3d[]>();
        public List<object> texts = new List<object>();
        public List<double[]> boxes = new List<double[]>();
        public List<double[]> circles = new List<double[]>();
        public List<double[][]> textPolygons = new List<double[][]>();
        public List<Point3d[]> outlines = new List<Point3d[]>();
        public List<Point3d[][]> solidLoops = new List<Point3d[][]>();
        public List<string> labels = new List<string>();
        public List<string> readErrors = new List<string>();
        public List<double> textRotations = new List<double>();
        public bool complete = true, textComplete = true;
        public double tessellationError = 0;
        public List<Point3d[]> triangles=new List<Point3d[]>();
    }
    static void Expand(Entity e, Geometry result, int depth, Matrix3d? display = null, bool footprints=false)
    {
        if(!e.Visible) return;
        if(footprints && display.HasValue && e is Dimension && e.ObjectId.IsNull)
        {
            ExpandDetachedDimension((Dimension)e,result,depth,display.Value);
            return;
        }
        var line = e as Line;
        if (line != null) { result.lines.Add(new[] { line.StartPoint, line.EndPoint }); return; }
        var text = e as DBText;
        if (text != null && display.HasValue && text.Visible) {
            using (var copy=(DBText)text.Clone()) {
                copy.TransformBy(display.Value);
                var box=copy.GeometricExtents;
                result.boxes.Add(new[]{box.MinPoint.X,box.MinPoint.Y,box.MaxPoint.X,box.MaxPoint.Y});
                result.labels.Add(text.TextString);
                if (footprints) {
                    var rotation=copy.Rotation;
                    copy.TransformBy(Matrix3d.Rotation(-rotation,Vector3d.ZAxis,Point3d.Origin));
                    var local=copy.GeometricExtents;
                    var lo=local.MinPoint;var hi=local.MaxPoint;
                    var back=Matrix3d.Rotation(rotation,Vector3d.ZAxis,Point3d.Origin);
                    result.textPolygons.Add(new[]{lo,new Point3d(hi.X,lo.Y,lo.Z),hi,new Point3d(lo.X,hi.Y,lo.Z)}
                        .Select(pt=>P(pt.TransformBy(back))).ToArray());
                }
            }
        }
        if (text != null) { result.texts.Add(new { text = text.TextString, position = P(text.Position), height = text.Height, rotation = text.Rotation }); result.textRotations.Add(text.Rotation); return; }
        var poly = e as Polyline;
        if (poly != null)
        {
            int n = poly.NumberOfVertices;
            int first=result.lines.Count;
            if(poly.Closed && n==2 && Math.Abs(Math.Abs(poly.GetBulgeAt(0))-1)<1e-10 &&
               Math.Abs(poly.GetBulgeAt(0)-poly.GetBulgeAt(1))<1e-10 &&
               Enumerable.Range(0,2).All(i=>poly.GetStartWidthAt(i)==0 && poly.GetEndWidthAt(i)==0))
            {
                if(display.HasValue)
                {
                    var a=poly.GetPoint3dAt(0).TransformBy(display.Value);
                    var b=poly.GetPoint3dAt(1).TransformBy(display.Value);
                    var center=a+(b-a)*.5;
                    result.circles.Add(new[]{center.X,center.Y,a.DistanceTo(b)*.5});
                }
                return;
            }
            if(poly.Closed && n==3 && Enumerable.Range(0,3).All(i=>Math.Abs(poly.GetBulgeAt(i))<1e-10))
                result.triangles.Add(Enumerable.Range(0,3).Select(poly.GetPoint3dAt).ToArray());
            for (int i = 0; i < (poly.Closed ? n : n - 1); i++)
                if (Math.Abs(poly.GetBulgeAt(i)) < 1e-10) result.lines.Add(new[] { poly.GetPoint3dAt(i), poly.GetPoint3dAt((i + 1) % n) });
                else if (display.HasValue && footprints) {
                    var piece=poly.GetArcSegmentAt(i);
                    AddArc(poly,i,i+1,4*Math.Atan(poly.GetBulgeAt(i)),piece.Radius,display.Value,result);
                }
                else result.complete = false;
            if(footprints && poly.Closed && result.lines.Count-first>=3)
                result.outlines.Add(result.lines.Skip(first).Select(segment=>segment[0]).ToArray());
            return;
        }
        var solid=e as Solid;
        if(solid!=null) {
            var pts=Enumerable.Range(0,4).Select(i=>solid.GetPointAt((short)i)).Distinct().ToArray();
            if(pts.Length==3)result.triangles.Add(pts);
            return;
        }
        var hatch=e as Hatch;
        if (footprints && hatch!=null && hatch.PatternName=="SOLID" && hatch.NumberOfLoops==1)
        {
            var loop=hatch.GetLoopAt(0);
            var plane=Matrix3d.PlaneToWorld(hatch.Normal);
            Point3d[] vertices=null;
            if(loop.IsPolyline)
            {
                var knots=loop.Polyline.Cast<BulgeVertex>().ToArray();
                if(knots.All(p=>Math.Abs(p.Bulge)<1e-10))
                    vertices=knots.Select(p=>new Point3d(p.Vertex.X,p.Vertex.Y,hatch.Elevation).TransformBy(plane)).Distinct().ToArray();
            }
            else if(loop.Curves.Cast<Curve2d>().All(p=>p is LineSegment2d))
                vertices=loop.Curves.Cast<Curve2d>().Select(p=>new Point3d(p.StartPoint.X,p.StartPoint.Y,hatch.Elevation).TransformBy(plane)).Distinct().ToArray();
            if (vertices!=null && vertices.Length==3)
            {
                result.triangles.Add(vertices);
                return;
            }
        }
        if(footprints && display.HasValue && hatch!=null && hatch.PatternName=="SOLID" && hatch.HatchStyle==HatchStyle.Normal)
        {
            var loops=new List<Point3d[]>();
            for(int i=0;i<hatch.NumberOfLoops;i++) {
                var loop=SolidLoop(hatch,i,display.Value);
                if(loop==null) {
                    result.complete=false;
                    result.readErrors.Add("AcDbHatch:UnsupportedSolidLoop");
                    return;
                }
                loops.Add(loop);
            }
            if(loops.Count==0) {
                result.complete=false;
                result.readErrors.Add("AcDbHatch:NoSolidLoop");
                return;
            }
            result.solidLoops.Add(loops.ToArray());
            return;
        }
        var circle = e as Circle;
        if (circle != null)
        {
            if (display.HasValue) using (var copy = (Circle)circle.Clone())
            {
                copy.TransformBy(display.Value);
                result.circles.Add(new[]{copy.Center.X, copy.Center.Y, copy.Radius});
            }
            return;
        }
        var arc=e as Arc;
        if (arc!=null) {
            if (display.HasValue && footprints)
                AddArc(arc,arc.StartParam,arc.EndParam,arc.TotalAngle,arc.Radius,display.Value,result);
            return;
        }
        if (depth >= 5) { result.textComplete=false; result.complete = false; return; }
        var children = new DBObjectCollection();
        try { e.Explode(children); foreach (DBObject o in children) { var child = o as Entity; if (child != null) Expand(child, result, depth + 1, display,footprints); } }
        catch (System.Exception error) {
            result.readErrors.Add(e.GetRXClass().Name+":"+error.Message);
            result.textComplete=false;
            result.complete = false;
        }
        finally { foreach (DBObject o in children) o.Dispose(); }
    }

    static Point3d[] SolidLoop(Hatch hatch,int index,Matrix3d view)
    {
        var loop=hatch.GetLoopAt(index);
        var steps=new List<Tuple<Point2d,Point2d,double>>();
        if(loop.IsPolyline)
        {
            var knots=loop.Polyline.Cast<BulgeVertex>().ToArray();
            for(int i=0;i<knots.Length;i++) {
                var p=knots[i];
                var q=knots[(i+1)%knots.Length];
                if(p.Vertex.GetDistanceTo(q.Vertex)>1e-10)
                    steps.Add(Tuple.Create(p.Vertex,q.Vertex,p.Bulge));
            }
        }
        else foreach(Curve2d edge in loop.Curves)
        {
            var arc=edge as CircularArc2d;
            if(arc==null && !(edge is LineSegment2d))return null;
            var a=edge.StartPoint;var b=edge.EndPoint;
            double bulge=0;
            if(arc!=null)
            {
                var u=a-arc.Center;var w=b-arc.Center;
                double sweep=Math.Atan2(u.X*w.Y-u.Y*w.X,u.DotProduct(w));
                if(arc.IsClockWise && sweep>=0)sweep-=2*Math.PI;
                if(!arc.IsClockWise && sweep<=0)sweep+=2*Math.PI;
                if(Math.Abs(sweep)>=2*Math.PI-1e-8)
                {
                    var mid=arc.Center-u;
                    double half=arc.IsClockWise?-1:1;
                    steps.Add(Tuple.Create(a,mid,half));
                    steps.Add(Tuple.Create(mid,a,half));
                    continue;
                }
                bulge=Math.Tan(sweep/4);
            }
            if(a.GetDistanceTo(b)>1e-10)steps.Add(Tuple.Create(a,b,bulge));
        }
        if(steps.Count<2)return null;
        var plane=Matrix3d.PlaneToWorld(hatch.Normal);
        double scale=Vector3d.XAxis.TransformBy(view).Length;
        var points=new List<Point3d>();
        for(int i=0;i<steps.Count;i++)
        {
            var a=steps[i].Item1;var b=steps[i].Item2;double bulge=steps[i].Item3;
            if(b.GetDistanceTo(steps[(i+1)%steps.Count].Item1)>1e-5)return null;
            Func<Point2d,Point3d> world=q=>new Point3d(q.X,q.Y,hatch.Elevation).TransformBy(plane);
            if(Math.Abs(bulge)<1e-10) {points.Add(world(a));continue;}
            var segment=b-a;
            var center=a+segment*.5+new Vector2d(-segment.Y,segment.X)*((1-bulge*bulge)/(4*bulge));
            var radial=a-center;
            double sweep=4*Math.Atan(bulge);
            int count=(int)Math.Ceiling(Math.Abs(sweep)/
                Math.Min(Math.PI/4,Math.Sqrt(8*.02/(radial.Length*scale))));
            if(count<1 || count>512)return null;
            for(int j=0;j<count;j++)points.Add(world(center+radial.RotateBy(sweep*j/count)));
        }
        return points.Count>=3?points.ToArray():null;
    }

    static void ExpandDetachedDimension(Dimension source,Geometry result,int depth,Matrix3d view)
    {
        var db=HostApplicationServices.WorkingDatabase;
        using(var tx=db.TransactionManager.StartTransaction())
        {
            try
            {
                var table=(BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForWrite);
                var scratch=new BlockTableRecord{Name="CX_COLLISION_"+Guid.NewGuid().ToString("N")};
                table.Add(scratch);
                tx.AddNewlyCreatedDBObject(scratch,true);
                var dimension=(Dimension)source.Clone();
                scratch.AppendEntity(dimension);
                tx.AddNewlyCreatedDBObject(dimension,true);
                dimension.RecomputeDimensionBlock(true);
                Expand(dimension,result,depth+1,view,true);
            }
            catch(System.Exception error) {
                result.readErrors.Add("DimensionRender:"+error.Message);
                result.complete=false;
                result.textComplete=false;
            }
            // Detached native dimensions only get a temporary block for real display generation.
            // The transaction is deliberately not committed.
        }
    }

    static void AddArc(Curve curve,double start,double end,double sweep,double radius,Matrix3d view,Geometry result)
    {
        const double paperTolerance=.02;
        double scaledRadius=Vector3d.XAxis.TransformBy(view).Length*radius;
        if (double.IsNaN(scaledRadius) || double.IsInfinity(scaledRadius) || scaledRadius<=0) { result.complete=false;return; }
        double step=Math.Min(Math.PI/4,Math.Sqrt(8*paperTolerance/scaledRadius));
        int count=(int)Math.Ceiling(Math.Abs(sweep)/step);
        if(count<1 || count>512) { result.complete=false;return; }
        var prior=curve.GetPointAtParameter(start);
        for(int i=1;i<=count;i++) {
            var next=curve.GetPointAtParameter(start+(end-start)*i/count);
            result.lines.Add(new[]{prior,next});
            prior=next;
        }
        result.tessellationError=paperTolerance;
    }
    static string Profile(Entity e, Point3d[] g, Viewport v)
    {
        string rx = e.GetRXClass().Name;
        if (rx == "TDbSymbCoord" && g.Length == 3 && e.OwnerId == SymbolUtilityServices.GetBlockModelSpaceId(e.Database)) return "coord3-model";
        if (rx == "TDbSymbMultiLeader" && g.Length == 4 && e.OwnerId == SymbolUtilityServices.GetBlockModelSpaceId(e.Database)) return "leader4-model";
        if (rx == "TDbSymbMultiLeader" && g.Length == 4 && e.OwnerId == v.OwnerId) return "leader4-paper";
        if (rx == "TDbSymbIndexPointer" && (g.Length == 5 || g.Length == 6 || g.Length == 7) && e.OwnerId == v.OwnerId) return "index-paper";
        throw new System.Exception("PENDING_UNSUPPORTED_TOPOLOGY");
    }
    static int[] Roles(string profile) { return profile == "coord3-model" ? new[] { 0, 1, 2 } : profile.StartsWith("leader4-") ? new[] { 2, 0, 1 } : new[] { 2, 1, 0 }; }
    // Grips alone are not proof. Match both rays to actual exploded native segments.
    static object Joint(Entity e, Point3d[] g, string profile, Viewport v, bool requirePass)
    {
        var roles = Roles(profile); var p = g[roles[0]]; var elbow = g[roles[1]]; var bearing = g[roles[2]];
        var geom = new Geometry(); Expand(e, geom, 0);
        var rays = new List<Point3d>();
        foreach (var segment in geom.lines)
        {
            if (segment[0].DistanceTo(elbow) < 1e-5 && segment[1].DistanceTo(elbow) > 1e-5) rays.Add(segment[1]);
            else if (segment[1].DistanceTo(elbow) < 1e-5 && segment[0].DistanceTo(elbow) > 1e-5) rays.Add(segment[0]);
        }
        Func<Point3d, Point3d, bool> sameRay = (a, b) => {
            var x = a - elbow; var y = b - elbow;
            return x.Length > 1e-8 && y.Length > 1e-8 && x.DotProduct(y) > 0 && x.CrossProduct(y).Length / (x.Length * y.Length) < 1e-7;
        };
        var leaders = rays.Where(x => sameRay(x, p)).ToArray();
        var bars = rays.Where(x => sameRay(x, bearing)).ToArray();
        if (!geom.complete || leaders.Length == 0 || bars.Length == 0 || rays.Any(x => !sameRay(x, p) && !sameRay(x, bearing)))
            throw new System.Exception("PENDING_NATIVE_JOINT_ROLE_OR_EXTRA_BRANCH");
        // Extra branches at this joint are not covered by the simple-source adapter.
        if (profile == "index-paper" && g.Length == 7)
        {
            int bends = geom.lines.Count(x => x.Any(z => z.DistanceTo(elbow) < 1e-5));
            if (bends > 2) throw new System.Exception("PENDING_MULTIBRANCH_INDEX");
        }
        double angle = LeaderJointMath.Angle(P(leaders[0]), P(elbow), P(bars[0]));
        var pe = profile.EndsWith("-model") ? Map(v, elbow) : elbow;
        var pb = profile.EndsWith("-model") ? Map(v, bearing) : bearing;
        bool horizontal = Math.Abs(pe.Y - pb.Y) < 1e-5;
        bool textDirection = profile != "coord3-model" || geom.textRotations.Count >= 2 && geom.textRotations.All(r => Math.Abs(Math.Atan2(Math.Sin(r + v.TwistAngle), Math.Cos(r + v.TwistAngle))) < 1e-6);
        bool pass = LeaderJointMath.Accept(angle) && horizontal && textDirection;
        if (requirePass && !pass) throw new System.Exception("POST_REAL_JOINT_" + angle.ToString("F6"));
        return new { status = pass ? "PASS" : "FAIL", angle_degrees = angle, horizontal, text_direction = textDirection, native_segments_verified = true, anchor = P(p), elbow = P(elbow), bearing = P(bearing), profile };
    }
    static void Move(Entity e, int i, Point3d target) { var g = Grips(e); e.MoveGripPointsAt(new IntegerCollection(new[] { i }), target - g[i]); }
    static string StableProps(Dictionary<string, object> a)
    {
        return new JavaScriptSerializer().Serialize(a.Where(x => x.Key != "LayoutRotation").OrderBy(x => x.Key).ToDictionary(x => x.Key, x => x.Value));
    }
    static void GuardExpected(Entity e, Dictionary<string, object> action, Point3d[] grips)
    {
        if (e.GetRXClass().Name != S(action, "rxclass") || e.Layer != S(action, "layer")) throw new System.Exception("BASELINE_CLASS_LAYER_CHANGED");
        var expected = (object[])action["expected_grips"];
        if (expected.Length != grips.Length) throw new System.Exception("BASELINE_GRIPS_CHANGED");
        for (int i = 0; i < grips.Length; i++) if (grips[i].DistanceTo(Point(expected[i])) > 1e-5) throw new System.Exception("BASELINE_GEOMETRY_CHANGED");
        var props = Dict(action["expected_properties"]);
        foreach (var item in props) if (Convert.ToString(Get(e, item.Key), System.Globalization.CultureInfo.InvariantCulture) != Convert.ToString(item.Value, System.Globalization.CultureInfo.InvariantCulture)) throw new System.Exception("BASELINE_PROPERTY_" + item.Key);
    }
    static Point3d QualifiedTarget(Entity e, Viewport v, Point3d oldWorld, Dictionary<string, object> action, Transaction tr)
    {
        var source = Dict(action["source"]);
        if (S(source, "state") != "active" || S(source, "feature_id") == "" || S(source, "evidence") == "") throw new System.Exception("PENDING_SOURCE_NOT_QUALIFIED");
        var c = tr.GetObject(Id(e.Database, S(source, "handle")), OpenMode.ForRead) as Curve;
        if (c == null || c.Layer != S(source, "layer") || c.OwnerId != SymbolUtilityServices.GetBlockModelSpaceId(e.Database)) throw new System.Exception("PENDING_SOURCE_CLASS_LAYER_OWNER");
        var target = action.ContainsKey("target_world") ? Point(action["target_world"]) : oldWorld;
        double tolerance = D(source, "tolerance");
        if (tolerance < 0 || tolerance > .1) throw new System.Exception("SOURCE_TOLERANCE");
        if (c.GetClosestPointTo(target, false).DistanceTo(target) > tolerance) throw new System.Exception("PENDING_TARGET_NOT_ON_SAME_FEATURE");
        if (target.DistanceTo(oldWorld) > D(action, "max_anchor_move") + 1e-6) throw new System.Exception("ANCHOR_MOVE_LIMIT");
        if (target.DistanceTo(oldWorld) > 1e-6 && S(source, "policy") != "relocate_same_feature") throw new System.Exception("ANCHOR_MOVE_NOT_AUTHORIZED");
        return target;
    }
    static Geometry Display(Entity e, Viewport v, bool footprints=false)
    {
        bool model=e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(e.Database);
        if(!model && e.OwnerId!=v.OwnerId) throw new System.Exception("PENDING_WRONG_PAPER_OWNER");
        var m=DisplayTransform(v,model);
        var geo=new Geometry(); Expand(e,geo,0,m,footprints);
        return geo;
    }

    static Matrix3d DisplayTransform(Viewport v,bool model)
    {
        return model ? Matrix3d.Displacement(Map(v,Point3d.Origin)-Point3d.Origin)
                          *Matrix3d.Scaling(v.CustomScale,Point3d.Origin)
                          *Matrix3d.Rotation(v.TwistAngle,Vector3d.ZAxis,Point3d.Origin) : Matrix3d.Identity;
    }

    static object CollisionDisplay(Entity e, Viewport v, Geometry display)
    {
        var map=DisplayTransform(v,e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(e.Database));
        return new {
            complete=display.complete && display.textComplete,
            text=display.textPolygons, circles=display.circles,
            segments=display.lines.Select(line=>line.Select(pt=>P(pt.TransformBy(map))).ToArray()).ToArray(),
            triangles=display.triangles.Select(triangle=>triangle.Select(pt=>P(pt.TransformBy(map))).ToArray()).ToArray(),
            closed_outlines=display.outlines.Select(ring=>ring.Select(pt=>P(pt.TransformBy(map))).ToArray()).ToArray(),
            solid_hatch_loops=display.solidLoops.Select(hatch=>hatch.Select(ring=>ring.Select(pt=>P(pt.TransformBy(map))).ToArray()).ToArray()).ToArray(),
            stroke_error=display.tessellationError, errors=display.readErrors
        };
    }

    static string VisibleState(Entity e,Viewport v,Transaction tx)
    {
        if(!e.Visible)return "HIDDEN_ENTITY";
        var layer=(LayerTableRecord)tx.GetObject(e.LayerId,OpenMode.ForRead);
        if(layer.IsOff || layer.IsFrozen)return "HIDDEN_LAYER";
        bool model=e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(e.Database);
        if(model && v.GetFrozenLayers().Contains(e.LayerId))return "HIDDEN_IN_VIEWPORT";
        if(!model)
        {
            if(e.OwnerId!=v.OwnerId)return "OTHER_PAPER_LAYOUT";
            var b=(BlockTableRecord)tx.GetObject(v.OwnerId,OpenMode.ForRead);
            var members=b.Cast<ObjectId>().Where(id=>id.ObjectClass.Name=="AcDbViewport")
                .Select(id=>(Viewport)tx.GetObject(id,OpenMode.ForRead)).ToArray();
            var system=members.Where(view=>view.Number==1).ToArray();
            if(system.Length==0)system=members.Where(view=>view.Layer=="0" && view.ObjectId!=v.ObjectId).ToArray();
            if(system.Length!=1)return "PENDING_PAPER_VIEWPORT";
            if(system[0].GetFrozenLayers().Contains(e.LayerId))return "HIDDEN_IN_PAPER_SPACE";
        }
        if(v.NonRectClipOn)return "PENDING_NONRECTANGULAR_CLIP";
        var annotative=e.GetType().GetProperty("Annotative");
        if(annotative!=null && Convert.ToString(annotative.GetValue(e,null))=="True")
            return "PENDING_ANNOTATION_SCALE";
        return "VISIBLE_LAYER";
    }

    static double[] ViewBounds(Viewport v)
    {
        var p=v.CenterPoint;
        return new[]{p.X-v.Width/2,p.Y-v.Height/2,p.X+v.Width/2,p.Y+v.Height/2};
    }

    static bool InView(Entity e,Viewport v,double[] bounds)
    {
        try
        {
            var box=e.GeometricExtents;
            bool model=e.OwnerId==SymbolUtilityServices.GetBlockModelSpaceId(e.Database);
            var canvas=DisplayTransform(v,model);
            var a=box.MinPoint;
            var b=box.MaxPoint;
            var points=new[]{a,b,new Point3d(a.X,b.Y,0),new Point3d(b.X,a.Y,0)}
                .Select(p=>p.TransformBy(canvas)).ToArray();
            return points.Min(p=>p.X)<=bounds[2] && points.Max(p=>p.X)>=bounds[0] &&
                   points.Min(p=>p.Y)<=bounds[3] && points.Max(p=>p.Y)>=bounds[1];
        }
        catch(Autodesk.AutoCAD.Runtime.Exception)
        {
            return true;
        }
    }

    static bool InventoryClass(Entity e,HashSet<string> extra)
    {
        string rx=e.GetRXClass().Name;
        return e is DBText || e is MText || e is Dimension || e is MLeader || rx.StartsWith("TDbSymb") ||
            rx=="TDbText" || rx=="TDbMText" || rx=="TDbDimension2" ||
            extra.Contains(H(e));
    }

    static string H(DBObject e){return e.Handle.ToString();}

    static object VisibleInventory(Database db,Viewport v,Dictionary<string,object> request,Transaction tr)
    {
        GuardViewport(v);
        var bounds=ViewBounds(v);
        if(request.ContainsKey("paper_window"))
        {
            var w=((object[])request["paper_window"]).Select(Convert.ToDouble).ToArray();
            if(w.Length!=4 || w.Any(n=>Double.IsNaN(n)||Double.IsInfinity(n)))throw new System.Exception("INVALID_VIEW_WINDOW");
            bounds=new[]{Math.Max(bounds[0],w[0]),Math.Max(bounds[1],w[1]),Math.Min(bounds[2],w[2]),Math.Min(bounds[3],w[3])};
            if(bounds[0]>=bounds[2] || bounds[1]>=bounds[3])throw new System.Exception("EMPTY_VIEW_WINDOW");
        }
        var extra=new HashSet<string>(request.ContainsKey("additional_handles")?
            ((object[])request["additional_handles"]).Select(x=>Convert.ToString(x).ToUpperInvariant()):new string[0]);
        var admitted=new List<object>();
        var excluded=new List<object>();
        foreach(var owner in new[]{SymbolUtilityServices.GetBlockModelSpaceId(db),v.OwnerId})
        {
            var space=(BlockTableRecord)tr.GetObject(owner,OpenMode.ForRead);
            foreach(ObjectId id in space)
            {
                var entity=tr.GetObject(id,OpenMode.ForRead) as Entity;
                if(entity==null || !InventoryClass(entity,extra))continue;
                if(!InView(entity,v,bounds))continue;
                string state=VisibleState(entity,v,tr);
                if(state!="VISIBLE_LAYER")
                {
                    excluded.Add(new{handle=H(entity),state});
                    continue;
                }
                var display=Display(entity,v,true);
                admitted.Add(new{handle=H(entity),layer=entity.Layer,rxclass=entity.GetRXClass().Name,
                    space=owner==v.OwnerId?"paper":"model",paper_collision=CollisionDisplay(entity,v,display)});
            }
        }
        return new{handle=H(v),bounds,admitted,excluded};
    }

    static bool SameFootprint(object a,object b)
    {
        var x=a as Dictionary<string,object>;
        var y=b as Dictionary<string,object>;
        if(x!=null && y!=null)
            return x.Count==y.Count && x.All(kv=>y.ContainsKey(kv.Key) && SameFootprint(kv.Value,y[kv.Key]));
        var p=a as object[];
        var q=b as object[];
        if(p!=null && q!=null)
            return p.Length==q.Length && p.Zip(q,SameFootprint).All(same=>same);
        var fa=a as IConvertible;
        var fb=b as IConvertible;
        if(fa!=null && fb!=null && (a is double || b is double || a is decimal || b is decimal))
            return Math.Abs(Convert.ToDouble(a)-Convert.ToDouble(b))<1e-6;
        return Object.Equals(a,b);
    }
    static bool NeedsFit(Entity e, Dictionary<string,object> a)
    {
        if(e.GetRXClass().Name=="TDbSymbMultiLeader"){try{if(Convert.ToString(Get(e,"AlignType"))=="末端对齐")return true;}catch{}}
        return e.GetRXClass().Name=="TDbSymbCoord" || a.ContainsKey("text_rows") || S(a,"text_alignment")=="flush";
    }
    static bool HasPaperConstraints(Dictionary<string,object> a)
    {
        return a.ContainsKey("hard_segments") || a.ContainsKey("hard_boxes") || a.ContainsKey("allowed_sheet_box");
    }

    static void CheckPaperClearance(Entity e, Geometry geo, Dictionary<string,object> a)
    {
        bool hasSegments = a.ContainsKey("hard_segments");
        if (HasPaperConstraints(a) && (!geo.textComplete || (hasSegments && (geo.boxes.Count == 0
                || e.GetRXClass().Name == "TDbSymbIndexPointer" && geo.circles.Count == 0))))
            throw new System.Exception("PENDING_INCOMPLETE_DISPLAY_PARTS");
        if (a.ContainsKey("hard_boxes")) foreach (var raw in (object[])a["hard_boxes"])
        {
            var box = ((object[])raw).Select(Convert.ToDouble).ToArray();
            if (geo.boxes.Any(glyph => !(glyph[2] < box[0] || box[2] < glyph[0] || glyph[3] < box[1] || box[3] < glyph[1]))
                || geo.circles.Any(circle => {
                    double dx = circle[0] - Math.Min(Math.Max(circle[0], box[0]), box[2]);
                    double dy = circle[1] - Math.Min(Math.Max(circle[1], box[1]), box[3]);
                    return dx*dx + dy*dy <= circle[2]*circle[2];
                }))
                throw new System.Exception("POST_PROJECT_HARD_OBSTACLE");
        }
        if (hasSegments) foreach (var raw in (object[])a["hard_segments"])
        {
            var segment = ((object[])raw).Select(p => ((object[])p).Select(Convert.ToDouble).ToArray()).ToArray();
            if (geo.boxes.Any(box => LeaderJointMath.SegmentHitsBox(segment[0], segment[1], box))
                || geo.circles.Any(circle => LeaderJointMath.SegmentHitsCircle(segment[0], segment[1], circle)))
                throw new System.Exception("POST_PROJECT_BOUNDARY_CONTACT");
        }
        if (a.ContainsKey("allowed_sheet_box"))
        {
            var box = ((object[])a["allowed_sheet_box"]).Select(Convert.ToDouble).ToArray();
            if (geo.boxes.Any(glyph => glyph[0] < box[0] || glyph[1] < box[1] || glyph[2] > box[2] || glyph[3] > box[3])
                || geo.circles.Any(circle => circle[0]-circle[2] < box[0] || circle[1]-circle[2] < box[1]
                    || circle[0]+circle[2] > box[2] || circle[1]+circle[2] > box[3]))
                throw new System.Exception("POST_PROJECT_SHEET_CLIP");
        }
    }

    static Dictionary<string,object> Fit(Entity e, Viewport v, Dictionary<string,object> a, Geometry measured = null)
    {
        var g=Grips(e); var profile=Profile(e,g,v); var rr=Roles(profile);
        var E=g[rr[1]]; var T=g[rr[2]];
        if(profile.EndsWith("-model")){E=Map(v,E);T=Map(v,T);}
        var geo=measured ?? Display(e,v);
        if(!geo.textComplete) throw new System.Exception("PENDING_INCOMPLETE_DISPLAY_PARTS");
        int[][] groups;
        if(a.ContainsKey("text_rows")) {
            groups=((object[])a["text_rows"]).Select(row=>((object[])row).Select(Convert.ToInt32).ToArray()).ToArray();
            var labels=((object[])a["text_labels"]).Select(Convert.ToString);
            if(!geo.labels.SequenceEqual(labels)) throw new System.Exception("PENDING_TEXT_PART_IDENTITY_CHANGED");
        } else if(e.GetRXClass().Name=="TDbSymbMultiLeader" && geo.labels.Count>0 &&
                  String.IsNullOrWhiteSpace(Convert.ToString(Get(e,"DownText"))) &&
                  !Convert.ToString(Get(e,"UpText")).Any(ch=>ch=='\n'||ch=='\r') &&
                  String.Concat(geo.labels).Replace(" ","")==Convert.ToString(Get(e,"UpText")).Replace("^U","").Replace(" ","")
                  && geo.boxes.Min(b=>b[3])>=geo.boxes.Max(b=>b[1])){
            groups=new[]{Enumerable.Range(0,geo.labels.Count).ToArray()};
        } else if(S(a,"text_alignment")=="flush" && geo.labels.Count==1){
            groups=new[]{new[]{0}};
        } else if(profile=="coord3-model" && geo.labels.Count==2
                  && geo.labels.Any(x=>x.TrimStart().StartsWith("X=",StringComparison.OrdinalIgnoreCase))
                  && geo.labels.Any(x=>x.TrimStart().StartsWith("Y=",StringComparison.OrdinalIgnoreCase))) {
            groups=new[]{new[]{0},new[]{1}};
        } else throw new System.Exception("PENDING_VERIFY_TEXT_ROW_GROUPS");
        const double tol=1e-5;
        var rows=LeaderJointMath.TextRows(P(E),P(T),geo.boxes.ToArray(),groups,tol);
        CheckPaperClearance(e, geo, a);
        return new Dictionary<string,object>{{"pass",rows.All(b=>b[0]>=-tol && Math.Abs(b[2])<=tol)},
            {"rows",rows},{"labels",geo.labels},{"widest",rows.Max(b=>b[1]-b[0])},
            {"tolerance",tol},{"groups",groups},{"paper_boxes",geo.boxes}};
    }
    static Point3d ElevationTip(Entity e,int index)
    {
        if(e.GetRXClass().Name!="TDbSymbElevation")throw new System.Exception("PENDING_ELEVATION_CLASS");
        var grips=Grips(e);
        if(index<0 || index>=grips.Length)throw new System.Exception("PENDING_ELEVATION_TIP_ROLE");
        return grips[index];
    }
    static double[] Attachment(Entity e, Viewport v, int tipIndex)
    {
        var tip=ElevationTip(e,tipIndex); var geo=Display(e,v);
        if(!geo.textComplete || geo.boxes.Count==0 || !geo.triangles.Any(tri=>tri.Any(pt=>pt.DistanceTo(tip)<1e-6)))
            throw new System.Exception("PENDING_RENDERED_TRIANGLE_OR_TEXT");
        var q=e.OwnerId==v.OwnerId?tip:Map(v,tip);
        if(String.Concat(geo.labels).Trim()!=Convert.ToString(Get(e,"Text")).Trim())
            throw new System.Exception("PENDING_DISPLAYED_ELEVATION_VALUE");
        return LeaderJointMath.ElevationOffset(P(q),geo.boxes.ToArray());
    }
    static Entity ElevationDonor(Entity e, Dictionary<string,object> a, Transaction tr)
    {
        var donor=(Entity)tr.GetObject(Id(e.Database,S(a,"donor_handle")),OpenMode.ForRead);
        if(donor.ObjectId==e.ObjectId || donor.OwnerId!=e.OwnerId || S(a,"donor_evidence")=="")
            throw new System.Exception("PENDING_SAME_SPACE_APPROVED_DONOR");
        GuardExpected(donor,Dict(a["expected_donor"]),Grips(donor));
        return donor;
    }
    static object CheckElevation(Entity e, Entity donor, Viewport v, Dictionary<string,object> a, int tipIndex)
    {
        var tip=ElevationTip(e,tipIndex); var wanted=Point(a["expected_tip"]);
        if(tip.DistanceTo(wanted)>1e-6 || Convert.ToString(Get(e,"Text"))!=S(a,"expected_value"))
            throw new System.Exception("POST_ELEVATION_TIP_OR_VALUE");
        var props=Dict(a["expected_properties"]);
        if(e.Layer!=S(a,"layer") || Convert.ToDouble(Get(e,"Scale"))!=Convert.ToDouble(props["Scale"])
           || Convert.ToString(Get(e,"HasBaseLine"))!=Convert.ToString(Get(donor,"HasBaseLine")))
            throw new System.Exception("POST_ELEVATION_SCALE_LAYER_OR_SYMBOL_STYLE");
        var refVec=Attachment(donor,v,Convert.ToInt32(a["donor_tip_index"]));
        var vec=Attachment(e,v,tipIndex);
        double delta=Math.Sqrt(Math.Pow(vec[0]-refVec[0],2)+Math.Pow(vec[1]-refVec[1],2));
        double limit=D(a,"max_attachment_error_h");
        if(limit<0 || delta>limit) throw new System.Exception("ELEVATION_DISPLAY_DETACHED");
        return new{actual=vec,reference=refVec,error_h=delta,value=S(a,"expected_value"),tip=P(tip)};
    }
    static Entity RestoreElevation(Entity old, Entity donor, Viewport v, Dictionary<string,object> a, Transaction tr)
    {
        var tip=ElevationTip(old,Convert.ToInt32(a["tip_index"]));
        if(tip.DistanceTo(Point(a["expected_tip"]))>1e-6 || Convert.ToString(Get(old,"Text"))!=S(a,"expected_value"))
            throw new System.Exception("PENDING_ELEVATION_SOURCE_CHANGED");
        var owner=(BlockTableRecord)tr.GetObject(old.OwnerId,OpenMode.ForWrite);
        var e=(Entity)donor.Clone(); owner.AppendEntity(e); tr.AddNewlyCreatedDBObject(e,true);
        e.LayerId=old.LayerId;
        Set(e,"Scale",Get(old,"Scale")); Set(e,"Text",Get(old,"Text"));
        int tipIndex=Convert.ToInt32(a["donor_tip_index"]);
        e.TransformBy(Matrix3d.Displacement(tip-ElevationTip(e,tipIndex)));
        e.RecordGraphicsModified(true);
        CheckElevation(e,donor,v,a,tipIndex);
        old.UpgradeOpen();old.Erase();
        return e;
    }
    static object Inspect(Entity e, Viewport v, Dictionary<string,object> a)
    {
        var g = Grips(e); var geom = new Geometry(); Expand(e, geom, 0);
        string profile = "unknown"; object joint = null;
        try { profile = Profile(e, g, v); joint = Joint(e, g, profile, v, false); }
        catch (System.Exception ex) { joint = new { status = "PENDING", reason = ex.Message }; }
        object elevation=null, paperText=null;
        if(e.GetRXClass().Name=="TDbSymbElevation" && a.ContainsKey("tip_index")) try {
            elevation=new { vector_h=Attachment(e,v,Convert.ToInt32(a["tip_index"])),tip_index=Convert.ToInt32(a["tip_index"]) };
        } catch(System.Exception ex) { elevation=new { reason=ex.Message }; }
        object fit=null, paperDisplay=null, collision=null;
        bool needsFit=NeedsFit(e,a);
        bool wantCollision=a.ContainsKey("collision_inspect") && Convert.ToBoolean(a["collision_inspect"]);
        if (profile!="unknown" || needsFit || wantCollision) try
        {
            var display=Display(e,v,wantCollision);
            paperDisplay=new{boxes=display.boxes,circles=display.circles,complete=display.textComplete};
            if(wantCollision) {
                var tx=e.Database.TransactionManager.TopTransaction;
                string state=VisibleState(e,v,tx);
                collision=state!="VISIBLE_LAYER"
                    ? (object)new { complete=false, reason=state }
                    : !InView(e,v,ViewBounds(v))
                    ? (object)new { complete=false, reason="OUTSIDE_VIEWPORT" }
                    : CollisionDisplay(e,v,display);
            }
            if (needsFit) try { fit=Fit(e,v,a,display); }
            catch (System.Exception ex) {
                fit=new{reason=ex.Message};
                paperText=new{labels=display.labels,boxes=display.boxes,complete=display.textComplete};
            }
        }
        catch (System.Exception ex) { if (needsFit) fit=new{reason=ex.Message}; }
        return new { elevation_attachment=elevation, paper_text=paperText,paper_display=paperDisplay,paper_collision=collision,text_fit=fit, handle = e.Handle.ToString(), rxclass = e.GetRXClass().Name, layer = e.Layer, owner = e.OwnerId.Handle.ToString(), grips = g.Select(P).ToArray(), properties = Props(e), profile, joint, lines = geom.lines.Select(x => x.Select(P).ToArray()).ToArray(), texts = geom.texts, expanded_complete = geom.complete,
            viewport = new { handle = v.Handle.ToString(), center = P(v.CenterPoint), target = P(v.ViewTarget), view_center = new[] { v.ViewCenter.X, v.ViewCenter.Y }, scale = v.CustomScale, twist = v.TwistAngle, owner = v.OwnerId.Handle.ToString() } };
    }
    [CommandMethod("CXANNOTATIONBATCH", CommandFlags.Session)]
    public void Run()
    {
        var doc=App.DocumentManager.MdiActiveDocument;
        var option=new PromptStringOptions("\nJob JSON path: "){AllowSpaces=true};
        var request=doc.Editor.GetString(option);
        if(request.Status==PromptStatus.OK)
            RunFile(request.StringResult.Trim().Trim('"'));
    }

    public void RunFile(string input)
    {
        var timer = Stopwatch.StartNew(); var js = new JavaScriptSerializer { MaxJsonLength = 16000000 };
        string output = null, jobId = null; bool receiptOwned = false;
        try
        {
            var doc = App.DocumentManager.MdiActiveDocument;
            var job = Dict(js.DeserializeObject(File.ReadAllText(input)));
            jobId = S(job, "job_id");
            if (jobId.Length == 0 || jobId.Length > 50 || jobId.Any(c => !char.IsLetterOrDigit(c) && c != '_')) throw new System.Exception("JOB_ID");
            output = Path.Combine(Path.GetDirectoryName(input), jobId + ".result.json");
            if (File.Exists(output) || File.Exists(output + ".started")) { doc.Editor.WriteMessage("\nDUPLICATE_JOB_NO_REPLAY"); return; }
            using (var marker = new FileStream(output + ".started", FileMode.CreateNew)) { }
            receiptOwned = true;
            if (!string.Equals(doc.Name, S(job, "document"), StringComparison.OrdinalIgnoreCase) || Process.GetCurrentProcess().Id != Convert.ToInt32(job["host_pid"])) throw new System.Exception("EXACT_HOST_DOCUMENT");
            string mode = S(job, "mode");
            string requiredVersion = S(job, "required_module_version");
            if (requiredVersion != "" && requiredVersion != Version)
                throw new System.Exception("EXACT_MODULE_VERSION_REQUIRED");
            if (mode != "audit_saved" && mode != "inspect" && mode != "inspect_visible" && mode != "probe" && mode != "apply") throw new System.Exception("MODE");
            bool jointApply=mode=="apply" && job.ContainsKey("collision_scope");
            if(jointApply && S(job,"joint_probe_id")=="")
                throw new System.Exception("JOINT_NATIVE_PROBE_REQUIRED");
            var rows = new List<object>(); int failed = 0, pending = 0, passed = 0, changed = 0;
            using (doc.LockDocument())
            {
                if(mode=="audit_saved"){
                    if((Convert.ToInt32(App.GetSystemVariable("DBMOD"))&1)!=0)throw new System.Exception("UNSAVED_DATABASE_CHANGES");
                    using(var stream=new FileStream(doc.Name,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
                    using(var sha=System.Security.Cryptography.SHA256.Create())
                        if(!String.Equals(BitConverter.ToString(sha.ComputeHash(stream)).Replace("-",""),S(job,"saved_sha256"),StringComparison.OrdinalIgnoreCase))throw new System.Exception("SAVED_VERSION_CHANGED");
                }
                using (var atomic=jointApply?doc.Database.TransactionManager.StartTransaction():null)
                {
                foreach (object raw in (object[])job["actions"])
                {
                    var a = Dict(raw); string handle = S(a, "handle"); var tick = Stopwatch.StartNew();
                    Point3d[] rollbackGrips = null; Dictionary<string, object> rollbackProps = null; ObjectId entityId = ObjectId.Null;
                    try
                    {
                        using (var tr = doc.Database.TransactionManager.StartTransaction())
                        {
                            if (mode=="inspect_visible")
                            {
                                var actual=(Viewport)tr.GetObject(Id(doc.Database, S(a,"viewport")),OpenMode.ForRead);
                                rows.Add(new{status="INSPECTED_VISIBLE",handle=H(actual),inventory=VisibleInventory(doc.Database,actual,a,tr)});
                                passed++;
                                continue;
                            }
                            entityId = Id(doc.Database, handle);
                            var e = (Entity)tr.GetObject(entityId, OpenMode.ForRead);
                            var v = (Viewport)tr.GetObject(Id(doc.Database, S(a, "viewport")), OpenMode.ForRead);
                            GuardViewport(v);
                            if (mode == "inspect") { rows.Add(new { status = "INSPECTED", handle, native = Inspect(e, v, a), elapsed_ms = tick.Elapsed.TotalMilliseconds }); passed++; continue; }
                            if(mode=="audit_saved"){
                                object measure;
                                if(S(a,"operation")=="restore_elevation")
                                    measure=CheckElevation(e,ElevationDonor(e,a,tr),v,a,Convert.ToInt32(a["donor_tip_index"]));
                                else{
                                    var ag=Grips(e);int[] roles=Roles(Profile(e,ag,v));
                                    if(ag[roles[0]].DistanceTo(Point(a["protected_anchor"]))>1e-6)throw new System.Exception("SAVED_ANCHOR_CHANGED");
                                    if(a.ContainsKey("protected_properties")){
                                        foreach(var item in Dict(a["protected_properties"]))
                                            if(Convert.ToString(Get(e,item.Key))!=Convert.ToString(item.Value))throw new System.Exception("SAVED_CONTENT_CHANGED");
                                    }
                                    Joint(e,ag,Profile(e,ag,v),v,true);
                                    var display=Display(e,v);
                                    if (NeedsFit(e,a))
                                    {
                                        var fit=Fit(e,v,a,display);
                                        if (!(bool)fit["pass"]) throw new System.Exception("SAVED_TEXT_ROW_OUTSIDE_BEARING");
                                        measure=fit;
                                    }
                                    else
                                    {
                                        CheckPaperClearance(e,display,a);
                                        measure=new{paper_clearance="PASS",boxes=display.boxes,circles=display.circles};
                                    }
                                }
                                var collision=a.ContainsKey("collision_inspect")?Inspect(e,v,a):null;
                                rows.Add(new{status="SAVED_DISPLAY_CHECK_PASS",handle,measure,native=collision});passed++;continue;
                            }
                            var g = Grips(e); GuardExpected(e, a, g);
                            rollbackGrips = g; rollbackProps = Props(e);
                            var source = Dict(a["source"]);
                            if (S(source, "state") != "active" && S(source, "state") != "cancelled") throw new System.Exception("PENDING_SOURCE_NOT_QUALIFIED");
                            if(S(a,"operation")=="restore_elevation"){
                                if(S(source,"state")!="active" || S(source,"evidence")=="" || S(source,"feature_id")=="")throw new System.Exception("PENDING_ELEVATION_SOURCE");
                                var donor=ElevationDonor(e,a,tr);
                                var replacement=RestoreElevation(e,donor,v,a,tr);
                                string newHandle=replacement.Handle.ToString();
                                if(mode=="apply"){tr.Commit();changed++;}
                                rows.Add(new{status=mode=="apply"?"APPLIED":"PROBE_PASS_ROLLED_BACK",handle,replacement_handle=newHandle});passed++;
                            }
                            else if (S(source, "state") == "cancelled")
                            {
                                if (S(a, "operation") != "delete_cancelled" || S(source, "evidence") == "" || S(source, "feature_id") == "") throw new System.Exception("PENDING_CANCELLED_DELETE_INSTRUCTION");
                                e.UpgradeOpen(); e.Erase();
                                if (mode == "apply") { tr.Commit(); changed++; }
                                rows.Add(new { status = mode == "probe" ? "PROBE_PASS_DELETE_ROLLED_BACK" : "DELETED", handle, source = source, elapsed_ms = tick.Elapsed.TotalMilliseconds }); passed++;
                            }
                            else
                            {
                                string profile = Profile(e, g, v);
                                if(profile=="leader4-model" && S(a,"operation")!="extend_bearing")throw new System.Exception("PENDING_VERIFIED_EXTENSION_ONLY");
                                if (profile != S(a, "profile")) throw new System.Exception("PENDING_PROFILE_MISMATCH");
                                // Before geometry can be acute; native role/branch coverage must still be known.
                                Joint(e, g, profile, v, false);
                                var roles = Roles(profile);
                                var oldWorld = profile.EndsWith("-model") ? g[roles[0]] : Unmap(v, g[roles[0]]);
                                var target = QualifiedTarget(e, v, oldWorld, a, tr);
                                if (profile == "coord3-model" && target.DistanceTo(oldWorld) > 1e-6) throw new System.Exception("PENDING_COORDINATE_VALUE_CHANGE_SEPARATE_RECIPE");
                                var tip = Map(v, target); var elbow = Point(a["elbow_paper"]); var bearing = Point(a["bearing_paper"]);
                                double wanted = LeaderJointMath.Angle(P(tip), P(elbow), P(bearing));
                                if (!LeaderJointMath.Accept(wanted) || Math.Abs(bearing.Y - elbow.Y) > 1e-6) throw new System.Exception("PLANNED_ACUTE_DEGENERATE_OR_NONHORIZONTAL");
                                if (elbow.DistanceTo(tip) > D(a, "max_leader_paper") || Math.Abs(bearing.X - elbow.X) > D(a, "max_bearing_paper")) throw new System.Exception("PLAN_DISPLACEMENT_LIMIT");
                                e.UpgradeOpen();
                                if (S(a,"operation")=="extend_bearing") {
                                    if(elbow.DistanceTo(profile.EndsWith("-model")?Map(v,g[roles[1]]):g[roles[1]])>1e-6
                                       || target.DistanceTo(oldWorld)>1e-6) throw new System.Exception("PENDING_EXTENSION_CHANGED_ANCHOR");
                                    var oldBar=profile.EndsWith("-model")?Map(v,g[roles[2]]):g[roles[2]];
                                    if((oldBar.X-elbow.X)*(bearing.X-elbow.X)<=0 || bearing.DistanceTo(elbow)+1e-6<oldBar.DistanceTo(elbow))
                                        throw new System.Exception("PENDING_EXTENSION_DIRECTION");
                                    Move(e,roles[2],profile.EndsWith("-model")?Unmap(v,bearing):bearing);
                                }
                                else if (profile == "coord3-model")
                                {
                                    double rotation = (-v.TwistAngle * 180 / Math.PI) % 360; if (rotation < 0) rotation += 360;
                                    Set(e, "LayoutRotation", rotation); Move(e, roles[1], Unmap(v, elbow)); Move(e, roles[2], Unmap(v, bearing));
                                }
                                else
                                {
                                    e.TransformBy(Matrix3d.Displacement(elbow - g[roles[1]]));
                                    Move(e, roles[0], tip); Move(e, roles[2], bearing);
                                }
                                var after = Grips(e);
                                var nativeTip = profile.EndsWith("-model") ? target : tip;
                                var nativeElbow = profile.EndsWith("-model") ? Unmap(v, elbow) : elbow;
                                var nativeBearing = profile.EndsWith("-model") ? Unmap(v, bearing) : bearing;
                                if (after.Length != g.Length || after[roles[0]].DistanceTo(nativeTip) > 1e-5 || after[roles[1]].DistanceTo(nativeElbow) > 1e-5 || after[roles[2]].DistanceTo(nativeBearing) > 1e-5 || StableProps(Props(e)) != StableProps(rollbackProps)) throw new System.Exception("POST_NATIVE_GEOMETRY_OR_CONTENT");
                                var joint = Joint(e, after, profile, v, true); e.RecordGraphicsModified(true);
                                if (NeedsFit(e,a))
                                {
                                    if (!(bool)Fit(e,v,a)["pass"]) throw new System.Exception("POST_TEXT_ROW_OUTSIDE_BEARING");
                                }
                                else if (HasPaperConstraints(a)) CheckPaperClearance(e,Display(e,v),a);
                                var collision=a.ContainsKey("collision_inspect")?Inspect(e,v,a):null;
                                if(jointApply)
                                {
                                    if(collision==null || !a.ContainsKey("expected_collision"))
                                        throw new System.Exception("JOINT_NATIVE_FOOTPRINT_REQUIRED");
                                    var measured=Dict(js.DeserializeObject(js.Serialize(collision)))["paper_collision"];
                                    if(!SameFootprint(measured,a["expected_collision"]))
                                        throw new System.Exception("JOINT_NATIVE_FOOTPRINT_CHANGED_AFTER_PROBE");
                                }
                                if (mode == "apply") { tr.Commit(); changed++; }
                                rows.Add(new { status = mode == "probe" ? "PROBE_PASS_ROLLED_BACK" : "APPLIED", handle, source = source, before = g.Select(P).ToArray(), after = after.Select(P).ToArray(), joint, native=collision, elapsed_ms = tick.Elapsed.TotalMilliseconds }); passed++;
                            }
                        }
                    }
                    catch (System.Exception ex)
                    {
                        bool isPending = ex.Message.StartsWith("PENDING_"); if (isPending) pending++; else failed++;
                        rows.Add(new { status = isPending ? "PENDING" : "FAILED", handle, reason = ex.Message, elapsed_ms = tick.Elapsed.TotalMilliseconds });
                    }
                    if (mode == "probe" && rollbackGrips != null)
                    {
                        using (var tr = doc.Database.TransactionManager.StartTransaction())
                        {
                            var e = (Entity)tr.GetObject(entityId, OpenMode.ForRead); var actual = Grips(e);
                            if (actual.Length != rollbackGrips.Length || actual.Where((p, i) => p.DistanceTo(rollbackGrips[i]) > 1e-6).Any() || js.Serialize(Props(e)) != js.Serialize(rollbackProps)) throw new System.Exception("PROBE_ROLLBACK_MISMATCH");
                        }
                    }
                }
                if(atomic!=null)
                {
                    if(failed!=0 || pending!=0)
                        throw new System.Exception("JOINT_NATIVE_BATCH_ROLLED_BACK");
                    atomic.Commit();
                }
                }
                if (changed > 0) doc.Editor.Regen();
            }
            string status = failed > 0 || pending > 0 ? "PARTIAL" : mode == "probe" ? "PROBE_PASS" : mode == "inspect" ? "INSPECTED" : mode=="audit_saved"?"SAVED_DISPLAY_CHECK_PASS":"PASS";
            File.WriteAllText(output, js.Serialize(new { status, job_id = jobId, module_version = Version, document = doc.Name, host_pid = Process.GetCurrentProcess().Id, mode, passed, failed, pending, changed, rows, elapsed_ms = timer.Elapsed.TotalMilliseconds, finished_utc = DateTime.UtcNow.ToString("o") }), new System.Text.UTF8Encoding(false));
        }
        catch (System.Exception ex)
        {
            if (receiptOwned && output != null) File.WriteAllText(output, js.Serialize(new { status = "FAIL", job_id = jobId, module_version = Version, error = ex.ToString(), elapsed_ms = timer.Elapsed.TotalMilliseconds }), new System.Text.UTF8Encoding(false));
            else App.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n" + ex.Message);
        }
    }
}
