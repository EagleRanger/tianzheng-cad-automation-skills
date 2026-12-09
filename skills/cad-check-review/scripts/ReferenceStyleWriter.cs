using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.ApplicationServices.Core;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;

public partial class ReferenceStyleWriter
{
    public class Job
    {
        public int schema { get; set; }
        public string input_sha256 { get; set; }
        public Row[] rows { get; set; }
    }

    public class Row
    {
        public string role { get; set; }
        public string target { get; set; }
        public string expected_text { get; set; }
        public string reference_key { get; set; }
        public double? source_paper_scale { get; set; }
        public double? target_paper_scale { get; set; }
        public Dictionary<string, object> expected_parameters { get; set; }
        public string[] authorized_style_fields { get; set; }
        public Handles source { get; set; }
        public Handles dest { get; set; }
    }

    public class Handles
    {
        public string text { get; set; }
        public string leader { get; set; }
        public string marker { get; set; }
        public string viewport { get; set; }
    }

    private sealed class Group
    {
        public DBText Text;
        public Entity Leader;
        public Entity Marker;
        public Viewport View;
        public string Layout;
        public double Scale = 1;
        public Point3d Anchor;
        public Point3d? Shoulder;
        public Point3d End;
        public Point3d TextBase;
        public Point3d? Center;
        public double Radius;
        public double Tail;
        public bool StationReadsOutward;
        public double[] StationTextProjection;
        public double[] Widths;
        public double[] AxisClearance;
        public Color TextColor;
        public Color LeaderColor;
        public Color MarkerColor;
        public TextStyleTableRecord TextStyle;
        public string ResolvedMainFont;
        public string ResolvedBigFont;
    }

    private sealed class Change
    {
        public readonly List<string> Fields = new List<string>();
        public double Height;
        public double Radius;
        public double Tail;
        public double[] Widths;
        public Point3d? AxisInner;
        public Point3d? AxisOuter;
        public double[] AxisClearance;
    }

    // Geometry tolerances are only for roundoff in native coordinates and comparisons.
    private const double VectorEpsilon = 1e-7;
    private const double PaperEpsilon = 1e-5;

    [CommandMethod("CADREFAPPLY")]
    public void Apply() { Run(false); }

    [CommandMethod("CADREFCHECK")]
    public void Check() { Run(true); }

    private static void Run(bool check)
    {
        Database db = Application.DocumentManager.MdiActiveDocument.Database;
        string directory = Path.GetDirectoryName(db.Filename);
        string output = Path.Combine(directory, "candidate.dwg");
        string receipt = Path.Combine(directory, check ? "reference-check.json" : "reference-result.json");
        string temporary = Path.Combine(directory, "reference-save-" + Guid.NewGuid().ToString("N") + ".dwg");
        var serializer = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
        var results = new List<object>();
        var watch = System.Diagnostics.Stopwatch.StartNew();
        Job job = null;
        string target = null;
        bool published = false;
        try
        {
            job = serializer.Deserialize<Job>(File.ReadAllText(Path.Combine(directory, "reference-job.json")));
            Require(job != null && job.schema == 1 && job.rows != null && job.rows.Length > 0,
                "Expected a nonempty schema 1 reference job");
            Require(job.input_sha256 != null && job.input_sha256.Length == 64
                && job.input_sha256.All(Uri.IsHexDigit), "Expected input_sha256");
            if (!check)
            {
                Require(!File.Exists(output), "candidate.dwg already exists");
                Require(!String.Equals(Path.GetFullPath(db.Filename), Path.GetFullPath(output),
                    StringComparison.OrdinalIgnoreCase), "The write input must be the isolated input drawing");
            }

            int changed = 0;
            using (Transaction tx = db.TransactionManager.StartTransaction())
            {
                var sources = new List<Group>();
                var destinations = new List<Group>();
                var plans = new List<Change>();
                var sourceIds = new HashSet<ObjectId>();
                var destIds = new HashSet<ObjectId>();
                foreach (Row row in job.rows)
                {
                    target = row == null ? null : row.target;
                    Require(row != null && !String.IsNullOrWhiteSpace(row.target), "Expected a named reference target");
                    Require(row.role == "control_point" || row.role == "axis_leader" || row.role == "station_support",
                        "Unsupported reference role");
                    Group source = ReadGroup(db, tx, row.source, row.role, true, row.role == "control_point");
                    Group dest = ReadGroup(db, tx, row.dest, row.role, false, row.role == "control_point");
                    CheckPreparedParameters(row, source, dest);
                    Require(row.expected_text == null || row.expected_text == dest.Text.TextString,
                        "Destination native text does not match expected_text");
                    foreach (Entity entity in Members(source))
                        sourceIds.Add(entity.ObjectId);
                    foreach (Entity entity in Members(dest))
                        Require(destIds.Add(entity.ObjectId), "A destination entity appears in multiple rows or members");
                    sources.Add(source);
                    destinations.Add(dest);
                    plans.Add(Plan(source, dest, row));
                }
                Require(!destIds.Overlaps(sourceIds), "An entity is both a mother and a destination");

                for (int i = 0; i < job.rows.Length; i++)
                {
                    Row row = job.rows[i];
                    target = row.target;
                    Group source = sources[i];
                    Group dest = destinations[i];
                    Change change = plans[i];
                    object before = Snapshot(dest);
                    string beforeText = dest.Text.TextString;
                    TextHorizontalMode beforeHorizontal = dest.Text.HorizontalMode;
                    TextVerticalMode beforeVertical = dest.Text.VerticalMode;
                    Vector3d beforeReading = TextDirection(dest);
                    Group after = dest;
                    if (change.Fields.Count != 0)
                    {
                        changed++;
                        if (!check)
                        {
                            Write(dest, source, change, row.role);
                            after = ReadGroup(db, tx, row.dest, row.role, false, row.role == "control_point");
                            Require(Plan(source, after, row).Fields.Count == 0,
                                "Native readback did not match the mother");
                            Require(after.TextBase.DistanceTo(dest.TextBase) * dest.Scale <= PaperEpsilon
                                && after.Anchor.DistanceTo(dest.Anchor) * dest.Scale <= PaperEpsilon
                                && after.Text.TextString == beforeText, "Target text, text base or true anchor changed");
                            Require(after.Text.HorizontalMode == beforeHorizontal
                                && after.Text.VerticalMode == beforeVertical
                                && TextDirection(after).DotProduct(beforeReading) > 1 - VectorEpsilon,
                                "Existing group changed its native alignment or text orientation");
                            if (row.role == "control_point")
                                Require(after.End.DistanceTo(dest.End) * dest.Scale <= PaperEpsilon,
                                    "Target shoulder end moved");
                            if (row.role == "control_point" && dest.Shoulder.HasValue)
                                Require(after.Shoulder.Value.DistanceTo(dest.Shoulder.Value) * dest.Scale <= PaperEpsilon,
                                    "Target fold moved");
                        }
                    }
                    results.Add(new {
                        role = row.role, target = row.target, expected_text = row.expected_text, reference_key = row.reference_key,
                        expected_parameters = row.expected_parameters,
                        source = Snapshot(source), dest = Snapshot(after), before, after = Snapshot(after),
                        expected = new { height_paper = change.Height * dest.Scale,
                            marker_diameter_paper = row.role == "control_point" ? (double?)(2 * change.Radius * dest.Scale) : null,
                            support_tail_paper = row.role == "station_support" ? (double?)(change.Tail * dest.Scale) : null,
                            axis_end_clearance_paper = change.AxisClearance },
                        changes = change.Fields,
                        style_action = change.Fields.Count == 0 ? "preserve" : "refine_reference",
                        authorized_style_fields = row.authorized_style_fields,
                        status = change.Fields.Count == 0 ? "unchanged" : check ? "mismatch" : "applied"
                    });
                }
                if (!check && changed != 0)
                    tx.Commit();
            }
            if (!check && changed != 0)
            {
                try
                {
                    db.SaveAs(temporary, db.OriginalFileVersion);
                    File.Move(temporary, output);
                    published = true;
                }
                finally
                {
                    if (File.Exists(temporary))
                        File.Delete(temporary);
                }
            }
            string status = check ? (changed == 0 ? "verified" : "mismatch") : (published ? "saved" : "unchanged");
            File.WriteAllText(receipt, serializer.Serialize(new {
                schema = 1, status, input_sha256 = job.input_sha256, output = published ? output : null,
                changed_count = changed, elapsed_ms = watch.Elapsed.TotalMilliseconds, rows = results
            }));
        }
        catch (System.Exception error)
        {
            if (published && File.Exists(output))
                File.Delete(output);
            File.WriteAllText(receipt, serializer.Serialize(new {
                schema = 1, status = "error", input_sha256 = job == null ? null : job.input_sha256,
                target, error = error.Message, elapsed_ms = watch.Elapsed.TotalMilliseconds
            }));
        }
    }

    private static Group ReadGroup(Database db, Transaction tx, Handles spec, string role, bool source, bool allowRight = false)
    {
        Require(spec != null, "Missing source or destination handles");
        var group = new Group {
            Text = Read<DBText>(db, tx, spec.text),
            Leader = Read<Entity>(db, tx, spec.leader)
        };
        if (role == "control_point")
        {
            group.Marker = Read<Entity>(db, tx, spec.marker);
            var controlLeader = group.Leader as Polyline;
            Require(controlLeader != null && !controlLeader.Closed && controlLeader.NumberOfVertices == 3,
                "A control point must have one native folded leader, rather than a separate T crossbar");
        }
        else
            Require(String.IsNullOrWhiteSpace(spec.marker), "This role has no separate marker");

        ObjectId ownerId = group.Text.OwnerId;
        var owner = (BlockTableRecord)tx.GetObject(ownerId, OpenMode.ForRead);
        Require(owner.IsLayout && !owner.IsFromExternalReference && Members(group).All(e => e.OwnerId == ownerId),
            "Text, leader and marker must share a direct drawing-space owner");
        ObjectId model = SymbolUtilityServices.GetBlockModelSpaceId(db);
        if (!String.IsNullOrWhiteSpace(spec.viewport))
        {
            Viewport view = Read<Viewport>(db, tx, spec.viewport);
            var viewOwner = (BlockTableRecord)tx.GetObject(view.OwnerId, OpenMode.ForRead);
            Require(ownerId == model && viewOwner.IsLayout && viewOwner.ObjectId != model
                && view.Number > 1 && !view.PerspectiveOn
                && view.ViewDirection.GetNormal().IsEqualTo(Vector3d.ZAxis, new Tolerance(VectorEpsilon, VectorEpsilon)),
                "Expected a paper-layout plan viewport for model-space entities");
            Require(view.CustomScale > 0 && !Double.IsInfinity(view.CustomScale), "Invalid model viewport scale");
            group.View = view;
            group.Scale = view.CustomScale;
            owner = viewOwner;
        }
        else
            Require(ownerId != model, "Model-space entities require their actual paper viewport handle");
        group.Layout = ((Layout)tx.GetObject(owner.LayoutId, OpenMode.ForRead)).LayoutName;

        Require(group.Text.GetType() == typeof(DBText) && !String.IsNullOrWhiteSpace(group.Text.TextString)
            && group.Text.Annotative != AnnotativeStates.True
            && (group.Text.HorizontalMode == TextHorizontalMode.TextLeft
                || (allowRight && group.Text.HorizontalMode == TextHorizontalMode.TextRight))
            && IsPlanNormal(group.Text.Normal), "Expected a native nonannotative left-aligned plan DBText");
        group.TextBase = group.Text.IsDefaultAlignment ? group.Text.Position : group.Text.AlignmentPoint;
        group.TextStyle = (TextStyleTableRecord)tx.GetObject(group.Text.TextStyleId, OpenMode.ForRead);
        if (role == "axis_leader" || role == "station_support")
        {
            group.ResolvedMainFont = ResolveFont(db, group.TextStyle.FileName, group.Text.Handle);
            if (!String.IsNullOrWhiteSpace(group.TextStyle.BigFontFileName))
                group.ResolvedBigFont = ResolveFont(db, group.TextStyle.BigFontFileName, group.Text.Handle);
        }
        group.TextColor = EffectiveColor(tx, group.Text, group.View);
        group.LeaderColor = EffectiveColor(tx, group.Leader, group.View);
        if (group.Marker != null)
            group.MarkerColor = EffectiveColor(tx, group.Marker, group.View);
        if (role == "station_support")
            ReadStation(group, source);
        else
            ReadShoulder(group, role);
        if (group.View != null)
            CheckViewportAnchor(group);
        return group;
    }

    private static string ResolveFont(Database db, string name, Handle text)
    {
        Require(!String.IsNullOrWhiteSpace(name), "No named font to certify native text bounds at " + text);
        string extension = Path.GetExtension(name);
        bool trueType = String.Equals(extension, ".ttf", StringComparison.OrdinalIgnoreCase)
            || String.Equals(extension, ".otf", StringComparison.OrdinalIgnoreCase)
            || String.Equals(extension, ".ttc", StringComparison.OrdinalIgnoreCase);
        string resolved;
        try
        {
            resolved = HostApplicationServices.Current.FindFile(name, db,
                trueType ? FindFileHint.TrueTypeFontFile : FindFileHint.FontFile);
        }
        catch (Autodesk.AutoCAD.Runtime.Exception error)
        {
            throw new InvalidOperationException("Host could not resolve " + name + " for native text at " + text, error);
        }
        Require(File.Exists(resolved)
            && String.Equals(Path.GetFileName(resolved), Path.GetFileName(name), StringComparison.OrdinalIgnoreCase),
            "Host did not resolve the named font " + name + " for native text at " + text);
        return resolved;
    }

    private static void CheckPreparedParameters(Row row, Group source, Group dest)
    {
        CheckNumber("source_paper_scale", row.source_paper_scale, source.Scale);
        CheckNumber("target_paper_scale", row.target_paper_scale, dest.Scale);
        Dictionary<string, object> fields = row.expected_parameters;
        if (fields == null)
            return;
        CheckNumber("text_height_mm", Number(fields, "text_height_mm"), source.Text.Height * source.Scale);
        CheckNumber("text_width_factor", Number(fields, "text_width_factor"), source.Text.WidthFactor);
        if (source.Marker != null)
        {
            CheckNumber("marker_diameter_mm", Number(fields, "marker_diameter_mm"), 2 * source.Radius * source.Scale);
            CheckAci("marker_color", Number(fields, "marker_color"), source.MarkerColor);
        }
        if (row.role == "station_support")
            CheckNumber("support_tail_mm", Number(fields, "support_tail_mm"), source.Tail * source.Scale);
        object value;
        if (fields.TryGetValue("color", out value))
        {
            var colors = value as Dictionary<string, object>;
            Require(colors != null, "Prepared color must identify its native text and leader roles");
            CheckAci("color.text_aci", Number(colors, "text_aci"), source.TextColor);
            CheckAci("color.leader_aci", Number(colors, "leader_aci"), source.LeaderColor);
        }
        if (fields.TryGetValue("font", out value))
        {
            string expected = value as string;
            string actual = Path.GetFileName(source.TextStyle.FileName);
            if (!String.IsNullOrWhiteSpace(source.TextStyle.BigFontFileName))
                actual += " + " + Path.GetFileName(source.TextStyle.BigFontFileName);
            Require(expected != null && String.Equals(expected.Trim(), actual, StringComparison.OrdinalIgnoreCase),
                "Prepared font differs from the actual mother: " + actual);
        }
    }

    private static double? Number(Dictionary<string, object> fields, string key)
    {
        object value;
        if (!fields.TryGetValue(key, out value))
            return null;
        Require(value is int || value is long || value is decimal || value is double,
            "Prepared " + key + " must be a finite number");
        double actual = Convert.ToDouble(value, CultureInfo.InvariantCulture);
        Require(!Double.IsNaN(actual) && !Double.IsInfinity(actual), "Prepared " + key + " must be a finite number");
        return actual;
    }

    private static void CheckNumber(string key, double? expected, double actual)
    {
        Require(!expected.HasValue || ClosePaper(expected.Value, actual, 1),
            "Prepared " + key + " differs from the native value: " + actual.ToString("R", CultureInfo.InvariantCulture));
    }

    private static void CheckAci(string key, double? expected, Color actual)
    {
        Require(!expected.HasValue || actual.IsByAci && expected.Value == actual.ColorIndex,
            "Prepared " + key + " differs from the native effective color");
    }

    private static void ReadStation(Group group, bool source)
    {
        var line = group.Leader as Line;
        Require(line != null && line.Length * group.Scale > PaperEpsilon, "Expected a finite native station line");
        group.Anchor = line.StartPoint;
        group.End = line.EndPoint;
        // DBText.Position is the geometric station insertion point, including TextBottom.
        group.TextBase = group.Text.Position;
        Vector3d unit = (group.End - group.Anchor).GetNormal();
        double projection = (group.TextBase - group.Anchor).DotProduct(unit);
        Point3d onLine = group.Anchor + unit * projection;
        Vector3d reading = TextDirection(group);
        double direction = reading.DotProduct(unit);
        double[] limits = TextLimits(group.Text, group.TextBase);
        double drift = Math.Max(Math.Abs(limits[0]), Math.Abs(limits[1])) * Math.Abs(reading.CrossProduct(unit).Z);
        Require(Math.Abs(unit.Z) <= VectorEpsilon && projection * group.Scale >= -PaperEpsilon
            && projection <= line.Length + PaperEpsilon / group.Scale
            && group.TextBase.DistanceTo(onLine) + drift <= group.Text.Height / 2 + PaperEpsilon / group.Scale,
            "Station text base or printed reading direction misses the finite support");
        double p = projection + limits[0] * direction;
        double q = projection + limits[1] * direction;
        group.StationReadsOutward = direction > 0;
        group.StationTextProjection = new[] { Math.Min(p, q) * group.Scale, Math.Max(p, q) * group.Scale };
        if (!group.StationReadsOutward)
        {
            double length = line.Length * group.Scale;
            double[] ink = group.StationTextProjection;
            double overlap = Math.Min(ink[1], length) - Math.Max(ink[0], 0);
            Require(overlap > (ink[1] - ink[0]) / 2,
                "Inward station text does not mainly read back over the actual support");
        }
        group.Tail = line.Length - projection;
        Require(!source || group.StationReadsOutward && group.Tail * group.Scale > PaperEpsilon,
            "The source station must have positive outward support past its text base");
    }

    private static void ReadShoulder(Group group, string role)
    {
        var leader = group.Leader as Polyline;
        Require(leader != null && !leader.Closed && IsPlanNormal(leader.Normal)
            && (leader.NumberOfVertices == 3 || role == "axis_leader" && leader.NumberOfVertices == 2),
            "Expected a finite open shoulder polyline for this role");
        int n = leader.NumberOfVertices;
        group.Widths = new double[(n - 1) * 2];
        for (int i = 0; i < n - 1; i++)
        {
            Require(Math.Abs(leader.GetBulgeAt(i)) <= VectorEpsilon
                && leader.GetPoint3dAt(i).DistanceTo(leader.GetPoint3dAt(i + 1)) * group.Scale > PaperEpsilon,
                "The shoulder must use finite, nondegenerate straight segments");
            group.Widths[2 * i] = leader.GetStartWidthAt(i);
            group.Widths[2 * i + 1] = leader.GetEndWidthAt(i);
        }
        group.Anchor = leader.GetPoint3dAt(0);
        group.End = leader.GetPoint3dAt(n - 1);
        if (n == 3)
            group.Shoulder = leader.GetPoint3dAt(1);
        Point3d inner = group.Shoulder ?? group.Anchor;
        Vector3d support = (group.End - inner).GetNormal();
        Vector3d reading = TextDirection(group);
        Require(Math.Abs(support.DotProduct(reading)) >= 1 - VectorEpsilon,
            "Text is not aligned with its actual finite shoulder");
        double projection = (group.TextBase - inner).DotProduct(support);
        double length = group.End.DistanceTo(inner);
        Vector3d offset = group.TextBase - (inner + support * projection);
        // Baselines may start just past the fold on left-going shoulders. The DBText insertion
        // and the finite support must still be within one character height of one another.
        Require(Math.Abs(offset.Z) * group.Scale <= PaperEpsilon
            && offset.Length <= group.Text.Height + PaperEpsilon / group.Scale
            && projection >= -group.Text.Height && projection <= length + group.Text.Height,
            "The text must belong to the actual finite shoulder");
        if (n == 3)
        {
            Vector3d leg = (inner - group.Anchor).GetNormal();
            double along = leg.DotProduct(support);
            Require(Math.Abs(along) > VectorEpsilon && Math.Abs(along) < 1 - VectorEpsilon,
                "Expected one oblique fold and one support side; vertical T or straight folds are unsupported");
            if (role == "control_point")
            {
                double twist = group.View == null ? 0 : group.View.TwistAngle;
                Require(Math.Abs(support.X * Math.Sin(twist) + support.Y * Math.Cos(twist)) <= VectorEpsilon,
                    "Control-point shoulder must be horizontal on its assigned paper view");
            }
        }
        if (role == "axis_leader")
            group.AxisClearance = AxisClearance(group, group.Text);
        if (group.Marker != null)
        {
            ReadMarker(group);
            Require(group.Center.Value.DistanceTo(group.Anchor) * group.Scale <= PaperEpsilon,
                "Control-point circle does not match its true leader anchor");
        }
    }

    private static void ReadMarker(Group group)
    {
        var circle = group.Marker as Circle;
        if (circle != null)
        {
            Require(IsPlanNormal(circle.Normal), "The control marker circle must be planar");
            group.Center = circle.Center;
            group.Radius = circle.Radius;
        }
        else
        {
            var ring = group.Marker as Polyline;
            Require(ring != null && ring.Closed && ring.NumberOfVertices == 2 && IsPlanNormal(ring.Normal)
                && Math.Abs(Math.Abs(ring.GetBulgeAt(0)) - 1) <= VectorEpsilon
                && Math.Abs(ring.GetBulgeAt(0) - ring.GetBulgeAt(1)) <= VectorEpsilon,
                "The control marker must be a native circle or two matching closed semicircles");
            Point3d a = ring.GetPoint3dAt(0);
            Point3d b = ring.GetPoint3dAt(1);
            group.Center = a + (b - a) * 0.5;
            group.Radius = a.DistanceTo(b) * 0.5;
        }
        Require(group.Radius * group.Scale > PaperEpsilon, "Control marker radius is degenerate");
    }

    private static void CheckViewportAnchor(Group group)
    {
        Viewport view = group.View;
        double c = Math.Cos(view.TwistAngle);
        double s = Math.Sin(view.TwistAngle);
        Vector3d p = group.Anchor - view.ViewTarget;
        double x = (c * p.X - s * p.Y - view.ViewCenter.X) * group.Scale;
        double y = (s * p.X + c * p.Y - view.ViewCenter.Y) * group.Scale;
        Require(Math.Abs(x) <= view.Width / 2 + PaperEpsilon && Math.Abs(y) <= view.Height / 2 + PaperEpsilon,
            "True anchor is outside the assigned viewport bounds");
    }

    private static Color EffectiveColor(Transaction tx, Entity entity, Viewport view)
    {
        var layer = (LayerTableRecord)tx.GetObject(entity.LayerId, OpenMode.ForRead);
        Require(entity.Visible && !layer.IsOff && !layer.IsFrozen && layer.IsPlottable
            && (view == null || !view.IsLayerFrozenInViewport(entity.LayerId)),
            "Reference member is hidden on its assigned view");
        if (view != null && layer.HasViewportOverrides(view.ObjectId))
            throw new InvalidOperationException("Layer viewport overrides require an explicit viewport-specific style pathway");
        Color color = entity.Color;
        if (color.IsByLayer)
            color = layer.Color;
        Require(color.IsByAci || color.IsByColor, "Effective native color is unresolved (ByBlock or unsupported color mode)");
        return color;
    }

    private static bool Allowed(Row row, string field)
    {
        return row.authorized_style_fields == null || row.authorized_style_fields.Contains(field);
    }

    private static Change Plan(Group source, Group dest, Row row)
    {
        string role = row.role;
        if (row.authorized_style_fields != null)
        {
            var allowed = new HashSet<string> { "text_style", "text_height", "text_width_factor", "text_color",
                "leader_color" };
            if (role == "station_support") allowed.Add("support_tail");
            else allowed.Add("leader_widths");
            if (role == "axis_leader") allowed.Add("axis_shoulder");
            if (role == "control_point") { allowed.Add("marker_radius"); allowed.Add("marker_color"); }
            Require(row.authorized_style_fields.Length == row.authorized_style_fields.Distinct().Count()
                && row.authorized_style_fields.All(allowed.Contains), "Unsupported authorized style field for this role");
        }
        double ratio = source.Scale / dest.Scale;
        var change = new Change { Height = source.Text.Height * ratio,
            Radius = source.Radius * ratio, Tail = source.Tail * ratio };
        if (Allowed(row, "text_style") && source.Text.TextStyleId != dest.Text.TextStyleId)
            change.Fields.Add("text_style");
        if (Allowed(row, "text_height") && !ClosePaper(change.Height, dest.Text.Height, dest.Scale))
            change.Fields.Add("text_height");
        if (Allowed(row, "text_width_factor") && Math.Abs(source.Text.WidthFactor - dest.Text.WidthFactor) > VectorEpsilon)
            change.Fields.Add("text_width_factor");
        if (Allowed(row, "text_color") && !SameColor(source.TextColor, dest.TextColor))
            change.Fields.Add("text_color");
        if (Allowed(row, "leader_color") && !SameColor(source.LeaderColor, dest.LeaderColor))
            change.Fields.Add("leader_color");
        if (role == "control_point")
        {
            if (Allowed(row, "marker_radius") && !ClosePaper(change.Radius, dest.Radius, dest.Scale))
                change.Fields.Add("marker_radius");
            if (Allowed(row, "marker_color") && !SameColor(source.MarkerColor, dest.MarkerColor))
                change.Fields.Add("marker_color");
        }
        if (role == "station_support")
        {
            if (!dest.StationReadsOutward || !Allowed(row, "support_tail"))
                change.Tail = dest.Tail;
            if (row.authorized_style_fields != null && dest.StationReadsOutward
                && (Allowed(row, "support_tail") || ChangesTextExtent(change)))
            {
                using (var predicted = (DBText)dest.Text.Clone())
                {
                    WriteTextExtent(predicted, source, change);
                    double[] limits = TextLimits(predicted, dest.TextBase);
                    Vector3d unit = (dest.End - dest.Anchor).GetNormal();
                    double permittedOverhang = Math.Max(0, source.StationTextProjection[1]
                        - source.End.DistanceTo(source.Anchor) * source.Scale);
                    change.Tail = Math.Max(change.Tail, limits[1] * TextDirection(dest).DotProduct(unit)
                        - permittedOverhang / dest.Scale);
                }
            }
            if (!ClosePaper(change.Tail, dest.Tail, dest.Scale))
                change.Fields.Add("support_tail");
        }
        if (role == "axis_leader" && (Allowed(row, "axis_shoulder") || ChangesTextExtent(change)))
            PlanAxis(source, dest, change);
        if (Allowed(row, "leader_widths") && source.Widths != null && dest.Widths != null)
        {
            if (source.Widths.Length == dest.Widths.Length)
                change.Widths = source.Widths.Select(width => width * ratio).ToArray();
            else
            {
                Require(source.Widths.All(width => ClosePaper(width, source.Widths[0], source.Scale)),
                    "Nonuniform leader widths cannot transfer across different axis-leader shapes");
                change.Widths = dest.Widths.Select(width => source.Widths[0] * ratio).ToArray();
            }
            if (change.Widths.Where((width, i) => !ClosePaper(width, dest.Widths[i], dest.Scale)).Any())
                change.Fields.Add("leader_widths");
        }
        return change;
    }

    private static bool ChangesTextExtent(Change change)
    {
        return change.Fields.Contains("text_style") || change.Fields.Contains("text_height")
            || change.Fields.Contains("text_width_factor");
    }

    private static void WriteTextExtent(DBText text, Group source, Change change)
    {
        double height = text.Height;
        double width = text.WidthFactor;
        if (change.Fields.Contains("text_style"))
            text.TextStyleId = source.Text.TextStyleId;
        text.Height = change.Fields.Contains("text_height") ? change.Height : height;
        text.WidthFactor = change.Fields.Contains("text_width_factor") ? source.Text.WidthFactor : width;
    }

    private static void PlanAxis(Group source, Group dest, Change change)
    {
        double[] targetClearance = dest.AxisClearance;
        if (ChangesTextExtent(change))
        {
            using (var predicted = (DBText)dest.Text.Clone())
            {
                WriteTextExtent(predicted, source, change);
                targetClearance = AxisClearance(dest, predicted);
            }
        }
        // A sound endpoint keeps its existing margin. The mother supplies the fallback
        // clearance only at an end where the actual text extends beyond the support.
        change.AxisClearance = targetClearance.Select((clearance, i) => clearance < -PaperEpsilon
            ? Math.Max(0, source.AxisClearance[i]) : clearance).ToArray();
        double extendInner = (change.AxisClearance[0] - targetClearance[0]) / dest.Scale;
        double extendOuter = (change.AxisClearance[1] - targetClearance[1]) / dest.Scale;
        Point3d inner = dest.Shoulder ?? dest.Anchor;
        Vector3d unit = (dest.End - inner).GetNormal();
        if (extendInner * dest.Scale > PaperEpsilon)
        {
            Require(dest.Shoulder.HasValue, "The finite axis support misses the text on its fixed anchor side");
            Point3d next = inner - unit * extendInner;
            Vector3d oldLeg = (inner - dest.Anchor).GetNormal();
            Vector3d newLeg = (next - dest.Anchor).GetNormal();
            Require(Math.Abs(newLeg.DotProduct(unit)) > VectorEpsilon
                && newLeg.DotProduct(unit) * oldLeg.DotProduct(unit) > 0,
                "The required axis shoulder would reverse or straighten the anchor leg");
            change.AxisInner = next;
            change.Fields.Add("axis_shoulder_inner");
        }
        if (extendOuter * dest.Scale > PaperEpsilon)
        {
            change.AxisOuter = dest.End + unit * extendOuter;
            change.Fields.Add("axis_shoulder_outer");
        }
    }

    private static double[] AxisClearance(Group group, DBText text)
    {
        Point3d inner = group.Shoulder ?? group.Anchor;
        Vector3d support = (group.End - inner).GetNormal();
        Point3d textBase = text.IsDefaultAlignment ? text.Position : text.AlignmentPoint;
        double projection = (textBase - inner).DotProduct(support);
        double[] limits = TextLimits(text, textBase);
        Require(limits[1] - limits[0] > PaperEpsilon / group.Scale, "Could not read finite axis text extents");
        bool sameWay = TextDirection(group).DotProduct(support) > 0;
        double first = projection + (sameWay ? limits[0] : -limits[1]);
        double last = projection + (sameWay ? limits[1] : -limits[0]);
        return new[] { first * group.Scale, (group.End.DistanceTo(inner) - last) * group.Scale };
    }

    private static double[] TextLimits(DBText text, Point3d textBase)
    {
        using (var normalized = (DBText)text.Clone())
        {
            normalized.TransformBy(Matrix3d.Rotation(-text.Rotation, Vector3d.ZAxis, textBase));
            Extents3d bounds = normalized.GeometricExtents;
            return new[] { bounds.MinPoint.X - textBase.X, bounds.MaxPoint.X - textBase.X };
        }
    }

    private static void Write(Group dest, Group source, Change change, string role)
    {
        if (change.Fields.Any(field => field.StartsWith("text_", StringComparison.Ordinal)))
        {
            dest.Text.UpgradeOpen();
            if (ChangesTextExtent(change))
                WriteTextExtent(dest.Text, source, change);
            if (change.Fields.Contains("text_color")) dest.Text.Color = source.TextColor;
        }
        if (change.Fields.Contains("leader_color") || change.Fields.Contains("leader_widths")
            || change.Fields.Contains("support_tail") || change.AxisInner.HasValue || change.AxisOuter.HasValue)
        {
            dest.Leader.UpgradeOpen();
            if (change.Fields.Contains("leader_color")) dest.Leader.Color = source.LeaderColor;
            if (change.Fields.Contains("leader_widths"))
            {
                var leader = (Polyline)dest.Leader;
                for (int i = 0; i < change.Widths.Length / 2; i++)
                {
                    leader.SetStartWidthAt(i, change.Widths[2 * i]);
                    leader.SetEndWidthAt(i, change.Widths[2 * i + 1]);
                }
            }
            if (role == "station_support" && change.Fields.Contains("support_tail"))
            {
                Vector3d unit = (dest.End - dest.Anchor).GetNormal();
                ((Line)dest.Leader).EndPoint = dest.End + unit * (change.Tail - dest.Tail);
            }
            if (change.AxisInner.HasValue || change.AxisOuter.HasValue)
            {
                var leader = (Polyline)dest.Leader;
                if (change.AxisInner.HasValue)
                    leader.SetPointAt(1, new Point2d(change.AxisInner.Value.X, change.AxisInner.Value.Y));
                if (change.AxisOuter.HasValue)
                    leader.SetPointAt(leader.NumberOfVertices - 1,
                        new Point2d(change.AxisOuter.Value.X, change.AxisOuter.Value.Y));
            }
        }
        if (change.Fields.Contains("marker_color") || change.Fields.Contains("marker_radius"))
        {
            dest.Marker.UpgradeOpen();
            if (change.Fields.Contains("marker_color"))
                dest.Marker.Color = source.MarkerColor;
            if (change.Fields.Contains("marker_radius"))
            {
                var circle = dest.Marker as Circle;
                if (circle != null)
                    circle.Radius = change.Radius;
                else
                {
                    var ring = (Polyline)dest.Marker;
                    Point2d a = ring.GetPoint2dAt(0);
                    Point2d b = ring.GetPoint2dAt(1);
                    Point2d center = a + (b - a) * 0.5;
                    var direction = (b - a).GetNormal();
                    ring.SetPointAt(0, center - direction * change.Radius);
                    ring.SetPointAt(1, center + direction * change.Radius);
                }
            }
        }
    }

    private static object Snapshot(Group g)
    {
        return new {
            text = g.Text.Handle.ToString(), leader = g.Leader.Handle.ToString(),
            marker = g.Marker == null ? null : g.Marker.Handle.ToString(),
            viewport = g.View == null ? null : g.View.Handle.ToString(), layout = g.Layout,
            scale = g.Scale, text_value = g.Text.TextString, text_position = Point(g.TextBase),
            text_rotation = g.Text.Rotation, text_horizontal = g.Text.HorizontalMode.ToString(),
            text_vertical = g.Text.VerticalMode.ToString(), text_style = g.TextStyle.Name,
            text_style_handle = g.TextStyle.Handle.ToString(), font = g.TextStyle.FileName,
            big_font = g.TextStyle.BigFontFileName,
            resolved_font_file = g.ResolvedMainFont, resolved_big_font_file = g.ResolvedBigFont,
            extent_basis = g.ResolvedMainFont == null ? null : "native_dbtext_with_host_resolved_font_files",
            height_paper = g.Text.Height * g.Scale, text_width_factor = g.Text.WidthFactor,
            text_color = ColorFact(g.TextColor), leader_color = ColorFact(g.LeaderColor),
            marker_color = g.Marker == null ? null : ColorFact(g.MarkerColor),
            anchor = Point(g.Anchor), shoulder = g.Shoulder.HasValue ? Point(g.Shoulder.Value) : null,
            end = Point(g.End), leader_type = g.Leader.GetType().Name,
            widths_paper = g.Widths == null ? null : g.Widths.Select(width => width * g.Scale).ToArray(),
            marker_type = g.Marker == null ? null : g.Marker.GetType().Name,
            center = g.Center.HasValue ? Point(g.Center.Value) : null,
            diameter_paper = g.Center.HasValue ? (double?)(2 * g.Radius * g.Scale) : null,
            support_tail_paper = g.Leader is Line ? (double?)(g.Tail * g.Scale) : null,
            station_reads_outward = g.Leader is Line ? (bool?)g.StationReadsOutward : null,
            station_text_projection_paper = g.StationTextProjection,
            axis_end_clearance_paper = g.AxisClearance
        };
    }

    private static object ColorFact(Color color)
    {
        if (color.IsByAci)
            return new { mode = "ACI", aci = (int)color.ColorIndex };
        return new { mode = "RGB", rgb = new[] { (int)color.Red, (int)color.Green, (int)color.Blue } };
    }

    private static bool SameColor(Color a, Color b)
    {
        return a.ColorMethod == b.ColorMethod && (a.IsByAci ? a.ColorIndex == b.ColorIndex
            : a.Red == b.Red && a.Green == b.Green && a.Blue == b.Blue);
    }

    private static IEnumerable<Entity> Members(Group group)
    {
        yield return group.Text;
        yield return group.Leader;
        if (group.Marker != null)
            yield return group.Marker;
    }

    private static T Read<T>(Database db, Transaction tx, string handle) where T : Entity
    {
        long value;
        if (!Int64.TryParse(handle, NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out value) || value <= 0)
            throw new InvalidOperationException("Invalid entity handle: " + handle);
        var entity = tx.GetObject(db.GetObjectId(false, new Handle(value), 0), OpenMode.ForRead) as T;
        Require(entity != null, "Unexpected native entity type at " + handle + "; expected " + typeof(T).Name);
        return entity;
    }

    private static double[] Point(Point3d p) { return new[] { p.X, p.Y, p.Z }; }
    private static bool ClosePaper(double a, double b, double scale) { return Math.Abs(a - b) * scale <= PaperEpsilon; }
    private static bool IsPlanNormal(Vector3d normal)
    {
        return normal.IsEqualTo(Vector3d.ZAxis, new Tolerance(VectorEpsilon, VectorEpsilon));
    }
    private static Vector3d TextDirection(Group g)
    {
        return new Vector3d(Math.Cos(g.Text.Rotation), Math.Sin(g.Text.Rotation), 0);
    }
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
