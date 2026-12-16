// Receiver-side named-page output. No project names, embedded plot styles or drawing edits.
using System;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using System.Security.Cryptography;
using System.Collections.Generic;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.PlottingServices;
using Autodesk.AutoCAD.Runtime;
using Cad = Autodesk.AutoCAD.ApplicationServices.Core.Application;

public class SheetProof
{
    public class Settings {
        public Dictionary<string,string> plot_layouts;
    }
    public class Window { public string code,layout; }
    public class Survey { public string sha256,status; public Window[] plots; }
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
    static string Hash(string file) {
        using(var input = File.OpenRead(file))
        using(var h = SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(input)).Replace("-","").ToLowerInvariant();
    }
    static void Require(bool ok,string note) {
        if(!ok) throw new InvalidOperationException(note);
    }
    static void Receipt(string path,object data) {
        File.WriteAllText(path+".tmp",Json.Serialize(data));
        File.Move(path+".tmp",path);
    }

    [CommandMethod("CADSKILLPLOT",CommandFlags.Session)]
    public static void PrintSelected() {
        var root=Environment.GetEnvironmentVariable("CAD_GRID_RUN");
        if(String.IsNullOrEmpty(root)) return;
        var receipt=Path.Combine(root,"proof.json");
        var dir=Path.Combine(root,"proof_pdf");
        var pages=new List<object>();
        try {
            var doc=Cad.DocumentManager.MdiActiveDocument;
            var db=doc.Database;
            var ver=Environment.GetEnvironmentVariable("CAD_GRID_SHA");
            Require(Path.GetFullPath(doc.Name).Equals(Path.GetFullPath(Path.Combine(root,"input.dwg")),
                    StringComparison.OrdinalIgnoreCase)&&Hash(doc.Name)==ver,"Wrong isolated drawing");
            var config=Path.Combine(Path.GetDirectoryName(typeof(SheetProof).Assembly.Location),"host.json");
            var cfg=Json.Deserialize<Settings>(File.ReadAllText(config));
            var survey=Json.Deserialize<Survey>(File.ReadAllText(Path.Combine(root,"native.json")));
            Require(survey.status=="READ"&&survey.sha256==ver,"Stale or missing native read");
            var codes=File.ReadAllLines(Path.Combine(root,"proof-select.txt"));
            Require(codes.Length>0&&codes.Distinct().Count()==codes.Length&&
                    codes.SequenceEqual(survey.plots.Select(z=>z.code)),"Selection and native sheets differ");
            Directory.CreateDirectory(dir);
            using(doc.LockDocument())
            using(var tx=db.TransactionManager.StartOpenCloseTransaction()){
                var manager=LayoutManager.Current;
                var names=(DBDictionary)tx.GetObject(db.PlotSettingsDictionaryId,OpenMode.ForRead);
                foreach(var slot in survey.plots){
                    string code=slot.code,layout=slot.layout,mapped;
                    Require(!String.IsNullOrWhiteSpace(code)&&code.IndexOfAny(Path.GetInvalidFileNameChars())<0&&
                        names.Contains(code),"Missing named plot or invalid code: "+code);
                    if(cfg.plot_layouts!=null&&cfg.plot_layouts.TryGetValue(code,out mapped)){
                        Require(String.IsNullOrEmpty(layout)||layout==mapped,"Conflicting layout: "+code);
                        layout=mapped;
                    }
                    Require(!String.IsNullOrWhiteSpace(layout),"Supply plot_layouts for "+code);
                    var id=manager.GetLayoutId(layout);
                    Require(!((Layout)tx.GetObject(id,OpenMode.ForRead)).ModelType,"Paper space required");
                    manager.CurrentLayout=layout;
                    doc.Editor.SwitchToPaperSpace();
                    var original=(PlotSettings)tx.GetObject(names.GetAt(code),OpenMode.ForRead);
                    using(var settings=new PlotSettings(false))
                    using(var info=new PlotInfo { Layout=id }){
                        settings.CopyFrom(original);
                        Require(!settings.ModelType && settings.PlotType==Autodesk.AutoCAD.DatabaseServices.PlotType.Window &&
                                settings.PlotConfigurationName.IndexOf("PDF",StringComparison.OrdinalIgnoreCase)>=0,
                                "A named PDF window is required: "+code);
                        string ctb=settings.CurrentStyleSheet;
                        var validator=PlotSettingsValidator.Current;
                        validator.RefreshLists(settings);
                        Require(settings.PlotPlotStyles && !String.IsNullOrWhiteSpace(ctb) &&
                                validator.GetPlotStyleSheetList().Cast<string>().Contains(ctb,StringComparer.OrdinalIgnoreCase),
                                "Project print style unavailable: "+code);
                        info.OverrideSettings=settings;
                        new PlotInfoValidator {MediaMatchingPolicy=MatchingPolicy.MatchDisabled}.Validate(info);
                        var filename=Path.Combine(dir,code+".pdf");
                        Require(!File.Exists(filename),"Proof output already exists");
                        using(var engine=PlotFactory.CreatePublishEngine()){
                            engine.BeginPlot(null,null);
                            engine.BeginDocument(info,db.Filename,null,1,true,filename);
                            using(var page=new PlotPageInfo()){
                                engine.BeginPage(page,info,true,null);
                                engine.BeginGenerateGraphics(null);
                                engine.EndGenerateGraphics(null);
                                engine.EndPage(null);
                            }
                            engine.EndDocument(null);
                            engine.EndPlot(null);
                        }
                        var result=new FileInfo(filename);
                        Require(result.Exists && result.Length>1000,"No usable PDF "+code);
                        pages.Add(new {code,layout,file=filename,bytes=result.Length,ctb,
                            useStyles=settings.PlotPlotStyles,window=settings.PlotWindowArea.ToString(),
                            device=settings.PlotConfigurationName,media=settings.CanonicalMediaName,
                            type=settings.PlotType.ToString(),origin=settings.PlotOrigin.ToString(),
                            ratio=settings.CustomPrintScale.Numerator/settings.CustomPrintScale.Denominator,
                            units=settings.PlotPaperUnits.ToString()});
                    }
                }
            }
            Receipt(receipt,new {status="PLOTTED_1",sha256=ver,pages});
        } catch(System.Exception e){
            if(!File.Exists(receipt))Receipt(receipt,new {status="FAILED",error=e.Message,pages});
        }
    }
}
