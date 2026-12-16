using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.PlottingServices;
using Autodesk.AutoCAD.Runtime;
using Cad = Autodesk.AutoCAD.ApplicationServices.Application;

public static class SheetDelivery
{
    public sealed class Edit { public string viewport, layer; public bool from_frozen, to_frozen; }
    public sealed class Sheet { public string code, layout, prior_window; public bool reusable; }
    public sealed class Job
    {
        public string copy, input_sha, saved, work, ctb, request_key;
        public Edit[] edits;
        public Sheet[] sheets;
    }
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static void Need(bool ok, string why) { if (!ok) throw new InvalidOperationException(why); }
    static bool Same(string a, string b) { return String.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase); }
    static void Publish(string path, object data)
    {
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        File.WriteAllText(tmp, Json.Serialize(data));
        File.Move(tmp, path);
    }
    static string Hash(string path)
    {
        using (var f = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(f)).Replace("-", "").ToLowerInvariant();
    }
    static Viewport ReadViewport(Database db, Transaction tx, Edit edit)
    {
        var id = db.GetObjectId(false, new Handle(Convert.ToInt64(edit.viewport, 16)), 0);
        var vp = tx.GetObject(id, OpenMode.ForRead) as Viewport;
        Need(vp != null && vp.Number != 1, "Not a floating viewport: " + edit.viewport);
        return vp;
    }
    static ObjectId Layer(Database db, Transaction tx, Edit edit)
    {
        var layers = (LayerTable)tx.GetObject(db.LayerTableId, OpenMode.ForRead);
        Need(layers.Has(edit.layer), "Layer missing: " + edit.layer);
        return layers[edit.layer];
    }
    static void SaveEdits(Job job)
    {
        var tmp = Path.Combine(job.work, "saving-" + Guid.NewGuid().ToString("N") + ".dwg");
        using (var db = new Database(false, true))
        {
            db.ReadDwgFile(job.copy, FileOpenMode.OpenForReadAndAllShare, true, null);
            db.CloseInput(true);
            using (var tx = db.TransactionManager.StartTransaction())
            {
                foreach (var edit in job.edits)
                {
                    var vp = ReadViewport(db, tx, edit);
                    var id = Layer(db, tx, edit);
                    Need(vp.GetFrozenLayers().Contains(id) == edit.from_frozen, "Original viewport state changed: " + edit.viewport + "/" + edit.layer);
                    if (!vp.IsWriteEnabled) vp.UpgradeOpen();
                    var ids = new ObjectIdCollection(new[] { id }).GetEnumerator();
                    if (edit.to_frozen) vp.FreezeLayersInViewport(ids); else vp.ThawLayersInViewport(ids);
                    Need(vp.GetFrozenLayers().Contains(id) == edit.to_frozen, "Viewport edit did not take effect");
                }
                tx.Commit();
            }
            // The database is an isolated side drawing. Never change a user's open document.
            db.LineWeightDisplay = false;
            db.SaveAs(tmp, db.OriginalFileVersion);
        }
        using (var reopened = new Database(false, true))
        {
            reopened.ReadDwgFile(tmp, FileOpenMode.OpenForReadAndAllShare, true, null);
            reopened.CloseInput(true);
            Need(!reopened.LineWeightDisplay, "Saved drawing has lineweight display enabled");
        }
        Publish(Path.Combine(job.work, "save-commit.json"), new SaveCommit {
            request_key = job.request_key, pending = tmp, sha256 = Hash(tmp) });
    }
    sealed class SaveCommit { public string request_key, pending, sha256; }
    sealed class Bounds { public string layout, handle; public Extents3d ext; }
    static List<Bounds> ReadBack(Database db, Job job, List<object> rows)
    {
        var bounds = new List<Bounds>();
        using (var tx = db.TransactionManager.StartTransaction())
        {
            foreach (var edit in job.edits)
            {
                var vp = ReadViewport(db, tx, edit);
                var frozen = vp.GetFrozenLayers().Contains(Layer(db, tx, edit));
                Need(frozen == edit.to_frozen, "Reopened viewport state differs: " + edit.viewport + "/" + edit.layer);
                var block = (BlockTableRecord)tx.GetObject(vp.OwnerId, OpenMode.ForRead);
                var layout = (Layout)tx.GetObject(block.LayoutId, OpenMode.ForRead);
                Need(!layout.ModelType, "Expected a paper-space viewport");
                bounds.Add(new Bounds { layout = layout.LayoutName, handle = edit.viewport, ext = vp.GeometricExtents });
                rows.Add(new { edit.viewport, edit.layer, edit.from_frozen, reopened_frozen = frozen, layout = layout.LayoutName });
            }
        }
        return bounds;
    }
    static bool Hits(Bounds view, string layout, Extents2d w)
    {
        return String.Equals(view.layout, layout, StringComparison.OrdinalIgnoreCase)
            && view.ext.MaxPoint.X >= w.MinPoint.X && view.ext.MinPoint.X <= w.MaxPoint.X
            && view.ext.MaxPoint.Y >= w.MinPoint.Y && view.ext.MinPoint.Y <= w.MaxPoint.Y;
    }
    static void ProcessSheets(Document doc, Job job, List<Bounds> changed, string version, List<object> pages)
    {
        var manager = LayoutManager.Current;
        var original = manager.CurrentLayout;
        object background = Cad.GetSystemVariable("BACKGROUNDPLOT");
        try
        {
            Need(PlotFactory.ProcessPlotState == ProcessPlotState.NotPlotting, "Plot engine busy");
            Cad.SetSystemVariable("BACKGROUNDPLOT", 0);
            using (doc.LockDocument())
            {
                foreach (var sheet in job.sheets)
                {
                    var marker = Path.Combine(job.work, "pages", sheet.code + ".json");
                    if (File.Exists(marker)) { pages.Add(Json.DeserializeObject(File.ReadAllText(marker))); continue; }
                    manager.CurrentLayout = sheet.layout;
                    doc.Editor.SwitchToPaperSpace();
                    using (var tx = doc.Database.TransactionManager.StartTransaction())
                    {
                        var dict = (DBDictionary)tx.GetObject(doc.Database.PlotSettingsDictionaryId, OpenMode.ForRead);
                        var setup = (PlotSettings)tx.GetObject(dict.GetAt(sheet.code), OpenMode.ForRead);
                        var w = setup.PlotWindowArea;
                        Need(setup.PlotType == Autodesk.AutoCAD.DatabaseServices.PlotType.Window &&
                            Math.Abs(w.MaxPoint.X - w.MinPoint.X - 420) < .01 &&
                            Math.Abs(w.MaxPoint.Y - w.MinPoint.Y - 297) < .01, "Expected A3 landscape paper window: " + sheet.code);
                        var hitViewports = changed.Where(v => Hits(v, sheet.layout, w)).Select(v => v.handle).Distinct().ToArray();
                        bool hit = hitViewports.Length > 0;
                        bool reuse = sheet.reusable && !hit && sheet.prior_window == w.ToString();
                        string file = null, sum = null;
                        if (!reuse)
                        {
                            // A downloaded/partial pre-crash PDF cannot become a completed page.
                            file = Path.Combine(job.work, "pages", sheet.code + "." + Guid.NewGuid().ToString("N") + ".pdf");
                            DimensionSheetPlot.Print(setup, manager.GetLayoutId(sheet.layout), doc.Name, file, job.ctb);
                            Need(File.Exists(file) && new FileInfo(file).Length > 0, "Empty plot: " + sheet.code);
                            sum = Hash(file);
                        }
                        var row = new { sheet.code, sheet.layout, action = reuse ? "reused" : "printed", affected = hit,
                            bound_viewports = hitViewports, output = file, pdf_sha256 = sum, saved_sha256 = version, job.request_key, window = w.ToString() };
                        Publish(marker, row);
                        pages.Add(row);
                    }
                }
            }
        }
        finally
        {
            Cad.SetSystemVariable("BACKGROUNDPLOT", background);
            using (doc.LockDocument()) if (manager.CurrentLayout != original) manager.CurrentLayout = original;
        }
    }
    [CommandMethod("HLCADDELIVERYV1", CommandFlags.Session)]
    public static void Run()
    {
        var job = Json.Deserialize<Job>(File.ReadAllText(Environment.GetEnvironmentVariable("HLCAD_DELIVERY_JOB")));
        var manager = Cad.DocumentManager;
        var original = manager.MdiActiveDocument;
        Document reopened = null;
        var watch = Stopwatch.StartNew();
        string step = "bind";
        var rows = new List<object>();
        var pages = new List<object>();
        var result = Environment.GetEnvironmentVariable("HLCAD_DELIVERY_ATTEMPT");
        using (var lease = new FileStream(Path.Combine(job.work, "native.lock"), FileMode.OpenOrCreate, FileAccess.Write, FileShare.None))
        try
        {
            Need(Same(original.Name, job.copy) && Hash(job.copy) == job.input_sha, "Wrong private source or version");
            bool wrote = false;
            string version = job.input_sha;
            var doc = original;
            if (job.edits.Length > 0)
            {
                step = "save";
                var stamp = Path.Combine(job.work, "save-commit.json");
                if (!File.Exists(stamp))
                {
                    Need(!File.Exists(job.saved), "Unbound output already exists");
                    SaveEdits(job);
                    wrote = true;
                }
                var commit = Json.Deserialize<SaveCommit>(File.ReadAllText(stamp));
                Need(commit.request_key == job.request_key, "Saved checkpoint request differs");
                if (!File.Exists(job.saved))
                {
                    Need(Same(Path.GetDirectoryName(commit.pending), job.work) && Hash(commit.pending) == commit.sha256, "Unverified pending DWG");
                    File.Move(commit.pending, job.saved);
                }
                version = Hash(job.saved);
                Need(version == commit.sha256, "Saved DWG changed after commit");
                step = "reopen";
                reopened = manager.Open(job.saved, true);
                manager.MdiActiveDocument = reopened;
                Need(Same(reopened.Name, job.saved), "Wrong reopened DWG");
                doc = reopened;
            }
            List<Bounds> changed;
            using (doc.LockDocument()) changed = ReadBack(doc.Database, job, rows);
            long verifiedMs = watch.ElapsedMilliseconds;
            step = "plot";
            ProcessSheets(doc, job, changed, version, pages);
            Publish(result, new { status = "COMPLETE", job.request_key, saved_sha256 = version, wrote, rows, pages,
                save_readback_ms = verifiedMs, plot_ms = watch.ElapsedMilliseconds - verifiedMs });
        }
        catch (System.Exception e) { Publish(result, new { status = "FAILED", step, error = e.ToString(), rows, pages }); }
        finally
        {
            if (reopened != null) { manager.MdiActiveDocument = original; reopened.CloseAndDiscard(); }
        }
    }
}
