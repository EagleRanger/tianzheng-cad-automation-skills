using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.ApplicationServices.Core;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;

public partial class ReferenceStyleWriter
{
    private const string CloneApp = "CADREF_CONTROL_V1";

    public class CloneJob
    {
        public int schema { get; set; }
        public string input_sha256 { get; set; }
        public CloneRow[] rows { get; set; }
    }

    public class CloneRow
    {
        public string role { get; set; }
        public string target { get; set; }
        public string view { get; set; }
        public string reference_key { get; set; }
        public double? source_paper_scale { get; set; }
        public double? target_paper_scale { get; set; }
        public Dictionary<string, object> expected_parameters { get; set; }
        public Handles source { get; set; }
        public CloneDestination dest { get; set; }
    }

    public class CloneDestination
    {
        public string owner { get; set; }
        public string viewport { get; set; }
        public string text { get; set; }
        public double[] anchor { get; set; }
    }

    public class ClonePrior
    {
        public string status { get; set; }
        public string job_sha256 { get; set; }
        public ClonePriorRow[] rows { get; set; }
    }

    public class ClonePriorRow
    {
        public string group_id { get; set; }
        public Handles output_handles { get; set; }
    }

    private sealed class ClonePlan
    {
        public CloneRow Row;
        public Group Mother;
        public BlockTableRecord Owner;
        public string Layout;
        public Point3d Anchor;
        public double[] Clearance;
    }

    [CommandMethod("CADREFCLONE")]
    public void CloneControlPoints() { RunControlClone(false); }

    [CommandMethod("CADREFCLONECHECK")]
    public void CheckClonedControlPoints() { RunControlClone(true); }

    private static void RunControlClone(bool check)
    {
        Database db = Application.DocumentManager.MdiActiveDocument.Database;
        string directory = Path.GetDirectoryName(db.Filename);
        string output = Path.Combine(directory, "candidate.dwg");
        string savedReceipt = Path.Combine(directory, "reference-result.json");
        string receipt = check ? Path.Combine(directory, "reference-check.json") : savedReceipt;
        string temporary = null;
        if (File.Exists(receipt))
            return;
        var watch = System.Diagnostics.Stopwatch.StartNew();
        var serializer = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
        string inputs = null;
        string target = null;
        bool published = false;
        try
        {
            string jobFile = Path.Combine(directory, "reference-job.json");
            string jobHash;
            using (var sha = SHA256.Create())
            using (var file = File.OpenRead(jobFile))
                jobHash = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
            var job = serializer.Deserialize<CloneJob>(File.ReadAllText(jobFile));
            Require(job != null && job.schema == 1 && job.rows != null && job.rows.Length > 0
                && job.input_sha256 != null && job.input_sha256.Length == 64
                && job.input_sha256.All(Uri.IsHexDigit), "Expected a version-bound nonempty schema 1 clone job");
            inputs = job.input_sha256;

            ClonePrior prior = null;
            if (check)
            {
                prior = serializer.Deserialize<ClonePrior>(File.ReadAllText(savedReceipt));
                Require(prior != null && prior.status == "saved" && prior.job_sha256 == jobHash
                    && prior.rows != null && prior.rows.Length == job.rows.Length,
                    "The saved group receipt does not correspond to this clone job");
            }
            else
                Require(!File.Exists(output) && !String.Equals(Path.GetFullPath(db.Filename), Path.GetFullPath(output),
                    StringComparison.OrdinalIgnoreCase), "A clone job requires its isolated input and an unused output path");

            var results = new List<object>();
            using (Transaction tx = db.TransactionManager.StartTransaction())
            {
                var plans = new List<ClonePlan>();
                var targets = new HashSet<string>(StringComparer.Ordinal);
                foreach (CloneRow row in job.rows)
                {
                    target = row == null ? null : row.target;
                    ClonePlan plan = ReadClonePlan(db, tx, row);
                    Require(targets.Add(plan.Owner.Handle + ":" + row.target), "Duplicate target in the same paper layout");
                    Require(!plans.Any(p => p.Owner.ObjectId == plan.Owner.ObjectId
                        && p.Anchor.DistanceTo(plan.Anchor) <= PaperEpsilon), "Duplicate control-point anchor in this batch");
                    plans.Add(plan);
                }
                if (!check)
                {
                    RejectRegisteredControlPoints(tx, plans);
                    RegisterCloneApp(db, tx);
                }
                var checkedGroups = new HashSet<string>(StringComparer.Ordinal);
                for (int i = 0; i < plans.Count; i++)
                {
                    ClonePlan plan = plans[i];
                    target = plan.Row.target;
                    using (var text = (DBText)plan.Mother.Text.Clone())
                    using (var leader = (Polyline)plan.Mother.Leader.Clone())
                    using (var marker = (Entity)plan.Mother.Marker.Clone())
                    {
                        PlaceClone(db, tx, plan, text, leader, marker);
                        string groupId = check ? prior.rows[i].group_id : Guid.NewGuid().ToString("N");
                        Guid parsed;
                        Require(Guid.TryParseExact(groupId, "N", out parsed) && checkedGroups.Add(groupId),
                            "Invalid or repeated native group ID in the saved receipt");
                        Handles outputHandles;
                        if (check)
                            outputHandles = prior.rows[i].output_handles;
                        else
                        {
                            plan.Owner.UpgradeOpen();
                            AppendClone(tx, plan.Owner, text, groupId, "text");
                            AppendClone(tx, plan.Owner, leader, groupId, "leader");
                            AppendClone(tx, plan.Owner, marker, groupId, "marker");
                            outputHandles = new Handles {
                                text = text.Handle.ToString(), leader = leader.Handle.ToString(), marker = marker.Handle.ToString()
                            };
                        }
                        Group actual = ReadGroup(db, tx, outputHandles, "control_point", false, true);
                        CheckControlClone(plan, actual, text, leader, marker, groupId);
                        results.Add(new {
                            role = plan.Row.role, target, view = plan.Row.view, layout = plan.Layout, reference_key = plan.Row.reference_key,
                            expected_parameters = plan.Row.expected_parameters,
                            status = check ? "verified" : "applied", group_id = groupId,
                            style_action = "inherit_reference",
                            owner = plan.Owner.Handle.ToString(), output_handles = outputHandles,
                            source = Snapshot(plan.Mother), dest = Snapshot(actual), after = Snapshot(actual),
                            clearance_paper = AxisClearance(actual, actual.Text)
                        });
                    }
                }
                if (!check)
                    tx.Commit();
            }
            if (!check)
            {
                temporary = Path.Combine(directory, "reference-clone-" + Guid.NewGuid().ToString("N") + ".dwg");
                db.SaveAs(temporary, db.OriginalFileVersion);
                File.Move(temporary, output);
                published = true;
            }
            File.WriteAllText(receipt, serializer.Serialize(new {
                schema = 1, status = check ? "verified" : "saved", input_sha256 = inputs, job_sha256 = jobHash,
                output = published ? output : null, changed_count = check ? 0 : results.Count,
                elapsed_ms = watch.Elapsed.TotalMilliseconds, rows = results
            }));
        }
        catch (System.Exception error)
        {
            if (published && File.Exists(output))
                File.Delete(output);
            File.WriteAllText(receipt, serializer.Serialize(new {
                schema = 1, status = "error", input_sha256 = inputs, target, error = error.Message,
                elapsed_ms = watch.Elapsed.TotalMilliseconds
            }));
        }
        finally
        {
            if (temporary != null && File.Exists(temporary))
                File.Delete(temporary);
        }
    }

    private static ClonePlan ReadClonePlan(Database db, Transaction tx, CloneRow row)
    {
        Require(row != null && row.role == "create_control_point" && !String.IsNullOrWhiteSpace(row.target)
            && row.dest != null && !String.IsNullOrWhiteSpace(row.dest.text)
            && row.dest.text.IndexOfAny(new[] { '\r', '\n', '\0' }) == -1
            && row.dest.anchor != null && row.dest.anchor.Length == 3
            && row.dest.anchor.All(value => !Double.IsNaN(value) && !Double.IsInfinity(value)),
            "Expected one named control point, one line of text and a finite paper anchor");
        long handle;
        Require(Int64.TryParse(row.dest.owner, NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out handle)
            && handle > 0, "Expected a destination layout block table record handle");
        var owner = tx.GetObject(db.GetObjectId(false, new Handle(handle), 0), OpenMode.ForRead) as BlockTableRecord;
        Require(owner != null && owner.IsLayout && !owner.IsFromExternalReference
            && owner.ObjectId != SymbolUtilityServices.GetBlockModelSpaceId(db), "The destination must be direct paper space");
        string layout = ((Layout)tx.GetObject(owner.LayoutId, OpenMode.ForRead)).LayoutName;
        var anchor = new Point3d(row.dest.anchor);
        Require(Math.Abs(anchor.Z) <= PaperEpsilon, "The destination anchor is outside the paper drawing plane");
        if (!String.IsNullOrWhiteSpace(row.dest.viewport))
        {
            Viewport view = Read<Viewport>(db, tx, row.dest.viewport);
            CheckUnclippedCloneView(view);
            Require(view.OwnerId == owner.ObjectId && view.Number > 1, "The destination viewport belongs to a different layout");
        }
        Group mother = ReadGroup(db, tx, row.source, "control_point", true, true);
        CheckPreparedParameters(new Row {
            role = "control_point", expected_parameters = row.expected_parameters,
            source_paper_scale = row.source_paper_scale, target_paper_scale = row.target_paper_scale
        }, mother, new Group());
        Require(Math.Abs(mother.Text.Thickness) <= VectorEpsilon
            && Math.Abs(((Polyline)mother.Leader).Thickness) <= VectorEpsilon,
            "The mother must consist of planar drawing primitives");
        Require(mother.Text.OwnerId != owner.ObjectId || mother.Anchor.DistanceTo(anchor) > PaperEpsilon,
            "The proposed anchor already has the selected mother in this layout; use an existing-group correction");
        if (mother.View != null)
        {
            CheckUnclippedCloneView(mother.View);
            foreach (Entity member in Members(mother))
                CheckCloneMemberVisible(mother.View, member);
        }
        double[] clearance = AxisClearance(mother, mother.Text);
        Require(clearance.All(gap => gap >= -mother.Text.Height * mother.Scale - PaperEpsilon),
            "The mother text extends too far past its own finite shoulder");
        return new ClonePlan { Row = row, Mother = mother, Owner = owner, Layout = layout,
            Anchor = anchor, Clearance = clearance.Select(gap => Math.Max(0, gap)).ToArray() };
    }

    private static void CheckUnclippedCloneView(Viewport view)
    {
        Require(!view.PerspectiveOn && !view.FrontClipOn && !view.BackClipOn && !view.NonRectClipOn
            && view.ViewDirection.GetNormal().IsEqualTo(Vector3d.ZAxis, new Tolerance(VectorEpsilon, VectorEpsilon)),
            "Clipped, perspective and oblique viewports are unsupported for control-point cloning");
    }

    private static void CheckCloneMemberVisible(Viewport view, Entity member)
    {
        Extents3d bounds = member.GeometricExtents;
        var toDisplay = Matrix3d.Rotation(view.TwistAngle, Vector3d.ZAxis, view.ViewTarget);
        foreach (double x in new[] { bounds.MinPoint.X, bounds.MaxPoint.X })
        foreach (double y in new[] { bounds.MinPoint.Y, bounds.MaxPoint.Y })
        {
            Vector3d p = new Point3d(x, y, view.ViewTarget.Z).TransformBy(toDisplay) - view.ViewTarget;
            Require(Math.Abs((p.X - view.ViewCenter.X) * view.CustomScale) <= view.Width / 2 + PaperEpsilon
                && Math.Abs((p.Y - view.ViewCenter.Y) * view.CustomScale) <= view.Height / 2 + PaperEpsilon,
                "The mother cannot be established as fully visible inside the assigned viewport");
        }
    }

    private static void PlaceClone(Database db, Transaction tx, ClonePlan plan, DBText text, Polyline leader, Entity marker)
    {
        Group mother = plan.Mother;
        var transform = Matrix3d.Displacement(plan.Anchor - Point3d.Origin)
            * Matrix3d.Rotation(mother.View == null ? 0 : mother.View.TwistAngle, Vector3d.ZAxis, Point3d.Origin)
            * Matrix3d.Scaling(mother.Scale, Point3d.Origin)
            * Matrix3d.Displacement(Point3d.Origin - mother.Anchor);
        text.TransformBy(transform);
        leader.TransformBy(transform);
        marker.TransformBy(transform);
        CloneColor(tx, text, mother.TextColor);
        CloneColor(tx, leader, mother.LeaderColor);
        CloneColor(tx, marker, mother.MarkerColor);

        text.TextString = plan.Row.dest.text;
        if (!text.IsDefaultAlignment)
            text.AdjustAlignment(db);
        var guess = new Group { Text = text, Anchor = leader.GetPoint3dAt(0),
            Shoulder = leader.GetPoint3dAt(1), End = leader.GetPoint3dAt(2) };
        Vector3d unit = (guess.End - guess.Shoulder.Value).GetNormal();
        double[] current = AxisClearance(guess, text);
        double shift = plan.Clearance[0] - current[0];
        double extension = shift + plan.Clearance[1] - current[1];
        text.TransformBy(Matrix3d.Displacement(unit * shift));
        Point3d end = guess.End + unit * extension;
        Require((end - guess.Shoulder.Value).DotProduct(unit) > PaperEpsilon, "The new text would reverse or erase its shoulder");
        leader.SetPointAt(2, new Point2d(end.X, end.Y));
    }

    private static void CloneColor(Transaction tx, Entity clone, Color effective)
    {
        var layer = (LayerTableRecord)tx.GetObject(clone.LayerId, OpenMode.ForRead);
        if (!clone.Color.IsByLayer || !SameColor(layer.Color, effective))
            clone.Color = effective;
    }

    private static void RejectRegisteredControlPoints(Transaction tx, List<ClonePlan> plans)
    {
        foreach (var layout in plans.GroupBy(plan => plan.Owner.ObjectId))
        {
            foreach (ObjectId id in layout.First().Owner)
            {
                var existing = tx.GetObject(id, OpenMode.ForRead) as Polyline;
                if (existing == null || existing.NumberOfVertices == 0 || CloneTag(existing, "leader") == null)
                    continue;
                Require(!layout.Any(plan => existing.GetPoint3dAt(0).DistanceTo(plan.Anchor) <= PaperEpsilon),
                    "A registered control point already has this paper anchor; use an existing-group correction");
            }
        }
    }

    private static void RegisterCloneApp(Database db, Transaction tx)
    {
        var table = (RegAppTable)tx.GetObject(db.RegAppTableId, OpenMode.ForRead);
        if (table.Has(CloneApp))
            return;
        table.UpgradeOpen();
        using (var record = new RegAppTableRecord { Name = CloneApp })
        {
            table.Add(record);
            tx.AddNewlyCreatedDBObject(record, true);
        }
    }

    private static void AppendClone(Transaction tx, BlockTableRecord owner, Entity entity, string groupId, string part)
    {
        owner.AppendEntity(entity);
        tx.AddNewlyCreatedDBObject(entity, true);
        using (var tag = new ResultBuffer(new TypedValue(1001, CloneApp), new TypedValue(1000, groupId),
            new TypedValue(1000, part)))
            entity.XData = tag;
    }

    private static string CloneTag(Entity entity, string part)
    {
        using (var data = entity.GetXDataForApplication(CloneApp))
        {
            if (data == null)
                return null;
            TypedValue[] values = data.AsArray();
            return values.Length == 3 && (string)values[2].Value == part ? (string)values[1].Value : null;
        }
    }

    private static void CheckControlClone(ClonePlan plan, Group actual, DBText text, Polyline leader,
        Entity marker, string groupId)
    {
        Group mother = plan.Mother;
        Require(Members(actual).All(e => e.OwnerId == plan.Owner.ObjectId)
            && CloneTag(actual.Text, "text") == groupId && CloneTag(actual.Leader, "leader") == groupId
            && CloneTag(actual.Marker, "marker") == groupId, "The actual members do not belong to the registered paper group");
        Require(actual.Anchor.DistanceTo(plan.Anchor) <= PaperEpsilon
            && actual.Center.Value.DistanceTo(plan.Anchor) <= PaperEpsilon
            && ClosePaper(actual.Radius, mother.Radius * mother.Scale, 1)
            && actual.Marker.GetType() == marker.GetType(), "The control marker radius, topology or true anchor changed");
        Require(actual.Text.TextString == plan.Row.dest.text && actual.Text.TextStyleId == mother.Text.TextStyleId
            && actual.Text.HorizontalMode == text.HorizontalMode && actual.Text.VerticalMode == text.VerticalMode
            && ClosePaper(actual.Text.Height, mother.Text.Height * mother.Scale, 1)
            && ClosePaper(actual.Text.WidthFactor, text.WidthFactor, 1) && ClosePaper(actual.Text.Oblique, text.Oblique, 1)
            && Math.Abs(Math.Sin(actual.Text.Rotation - text.Rotation)) <= VectorEpsilon
            && Math.Cos(actual.Text.Rotation - text.Rotation) > 0
            && actual.TextBase.DistanceTo(text.IsDefaultAlignment ? text.Position : text.AlignmentPoint) <= PaperEpsilon,
            "The actual text content, baseline, orientation or native style differs from the planned clone");
        for (int i = 0; i < leader.NumberOfVertices; i++)
            Require(((Polyline)actual.Leader).GetPoint3dAt(i).DistanceTo(leader.GetPoint3dAt(i)) <= PaperEpsilon,
                "The actual fold or finite shoulder has changed");
        Require(actual.Widths.Zip(mother.Widths, (written, original) => ClosePaper(written, original * mother.Scale, 1)).All(value => value),
            "The native fold widths have changed");
        var markerLine = marker as Polyline;
        if (markerLine != null)
        {
            var actualLine = (Polyline)actual.Marker;
            for (int i = 0; i < markerLine.NumberOfVertices; i++)
                Require(actualLine.GetPoint3dAt(i).DistanceTo(markerLine.GetPoint3dAt(i)) <= PaperEpsilon
                    && ClosePaper(actualLine.GetBulgeAt(i), markerLine.GetBulgeAt(i), 1)
                    && ClosePaper(actualLine.GetStartWidthAt(i), markerLine.GetStartWidthAt(i), 1)
                    && ClosePaper(actualLine.GetEndWidthAt(i), markerLine.GetEndWidthAt(i), 1),
                    "The actual closed semicircle geometry differs from the transformed marker");
        }
        Require(SameColor(actual.TextColor, mother.TextColor) && SameColor(actual.LeaderColor, mother.LeaderColor)
            && SameColor(actual.MarkerColor, mother.MarkerColor) && actual.Text.LayerId == mother.Text.LayerId
            && actual.Leader.LayerId == mother.Leader.LayerId && actual.Marker.LayerId == mother.Marker.LayerId,
            "The actual layers or effective colors differ from the mother");
        double[] gap = AxisClearance(actual, actual.Text);
        Require(gap.Zip(plan.Clearance, (a, b) => ClosePaper(a, b, 1)).All(value => value),
            "The printed text projection does not keep both clearances of its finite support");
    }
}
