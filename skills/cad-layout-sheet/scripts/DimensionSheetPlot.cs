using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.PlottingServices;
using Autodesk.AutoCAD.Runtime;
using Cad = Autodesk.AutoCAD.ApplicationServices.Application;

public static class DimensionSheetPlot
{
    public sealed class Job { public string input, sha256, receipt; public Sheet[] sheets; }
    public sealed class Sheet { public string code, layout, ctb; }
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    [CommandMethod("HLCADYTXDIMENSIONSHEETPLOTV2", CommandFlags.Session)]
    public static void Run()
    {
        var doc = Cad.DocumentManager.MdiActiveDocument;
        var prompt = doc.Editor.GetString(new PromptStringOptions("Job:") { AllowSpaces = true });
        if (prompt.Status != PromptStatus.OK) return;
        var job = Json.Deserialize<Job>(File.ReadAllText(prompt.StringResult.Trim('"')));
        var completed = new List<object>();
        try
        {
            if (!String.Equals(Path.GetFullPath(doc.Name), Path.GetFullPath(job.input), StringComparison.OrdinalIgnoreCase))
                throw new System.Exception("Unexpected source document.");
            using (var stream = new FileStream(job.input, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var sha = SHA256.Create())
                if (BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant() != job.sha256)
                    throw new System.Exception("Unexpected source version.");
            if (PlotFactory.ProcessPlotState != ProcessPlotState.NotPlotting)
                throw new System.Exception("Plot engine busy.");
            var setting = Cad.GetSystemVariable("BACKGROUNDPLOT");
            var layouts = LayoutManager.Current;
            string originalLayout = layouts.CurrentLayout;
            var dir = Path.ChangeExtension(job.receipt, ".pages");
            Directory.CreateDirectory(dir);
            try
            {
                Cad.SetSystemVariable("BACKGROUNDPLOT", 0);
                using (doc.LockDocument())
                {
                    foreach (var sheet in job.sheets)
                    {
                        string output = Path.Combine(dir, sheet.code + ".pdf");
                        if (File.Exists(output)) throw new System.Exception("Existing plot: " + output);
                        layouts.CurrentLayout = sheet.layout;
                        doc.Editor.SwitchToPaperSpace();
                        using (var tx = doc.Database.TransactionManager.StartTransaction())
                        {
                            var dict = (DBDictionary)tx.GetObject(doc.Database.PlotSettingsDictionaryId, OpenMode.ForRead);
                            var setup = (PlotSettings)tx.GetObject(dict.GetAt(sheet.code), OpenMode.ForRead);
                            var window = setup.PlotWindowArea;
                            if (Math.Abs(window.MaxPoint.X - window.MinPoint.X - 420) > .01 ||
                                Math.Abs(window.MaxPoint.Y - window.MinPoint.Y - 297) > .01)
                                throw new System.Exception("Unexpected A3 plot window on " + sheet.code);
                            Print(setup, layouts.GetLayoutId(sheet.layout), doc.Name, output, sheet.ctb);
                            completed.Add(new { sheet.code, sheet.layout, output, setup.PlotConfigurationName });
                        }
                    }
                }
            }
            finally
            {
                Cad.SetSystemVariable("BACKGROUNDPLOT", setting);
                using (doc.LockDocument())
                    if (layouts.CurrentLayout != originalLayout)
                        layouts.CurrentLayout = originalLayout;
            }
            File.WriteAllText(job.receipt, Json.Serialize(new { status = "PLOTTED", job.sha256, completed }));
        }
        catch (System.Exception error)
        {
            File.WriteAllText(job.receipt, Json.Serialize(new { status = "FAILED", error = error.ToString(), completed }));
        }
    }

    // Both the original command and the batch command print through the same engine.
    public static void Print(PlotSettings source, ObjectId layout, string input, string output, string ctb)
    {
        // Plot the DWG-resident named setup. A transient CopyFrom can validate as
        // A3 yet print the paper origin instead of the named off-origin window.
        // Both callers open an uncommitted read transaction around this operation.
        var settings = source;
        {
            var validator = PlotSettingsValidator.Current;
            if (!String.IsNullOrEmpty(ctb))
            {
                if (!settings.IsWriteEnabled) settings.UpgradeOpen();
                using (var deviceList = new PlotSettings(false))
                {
                    deviceList.CopyFrom(settings);
                    validator.RefreshLists(deviceList);
                }
                validator.SetCurrentStyleSheet(settings, ctb);
                settings.PlotPlotStyles = true;
                if (!String.Equals(settings.CurrentStyleSheet, ctb, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Print style was substituted: " + ctb);
            }
            using (var info = new PlotInfo { Layout = layout, OverrideSettings = settings })
            {
                new PlotInfoValidator { MediaMatchingPolicy = MatchingPolicy.MatchEnabled }.Validate(info);
                using (var engine = PlotFactory.CreatePublishEngine())
                using (var page = new PlotPageInfo())
                {
                    engine.BeginPlot(null, null);
                    engine.BeginDocument(info, input, null, 1, true, output);
                    engine.BeginPage(page, info, true, null);
                    engine.BeginGenerateGraphics(null);
                    engine.EndGenerateGraphics(null);
                    engine.EndPage(null);
                    engine.EndDocument(null);
                    engine.EndPlot(null);
                }
            }
        }
    }
}
