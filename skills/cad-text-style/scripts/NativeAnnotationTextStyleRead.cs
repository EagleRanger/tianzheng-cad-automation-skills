using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Runtime;

public class NativeAnnotationTextStyleRead {
    public class Source {
        public string path;
        public string sha256;
    }
    public class Job {
        public Source active;
        public Source[] references;
        public string receipt;
    }
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 64000000 };
    static string Hash(string path) {
        using (var stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        using (var hash = SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }
    static Dictionary<string, string> NativeProperties(Entity e) {
        var fields = new Dictionary<string, string>();
        object com;
        try { com = e.AcadObject; } catch { return fields; }
        foreach (var name in new[]{"FontStyle","TextStyle","TextStyleName","StyleName","FontName","BigFontName","TextHeight","Height","Scale","WidthFactor","UpText","DownText","Text"}) {
            try {
                object item = com.GetType().InvokeMember(name, BindingFlags.GetProperty, null, com, null);
                if (item != null) fields[name] = Convert.ToString(item);
            } catch (System.Exception) { }
        }
        return fields;
    }
    static object Style(Transaction tr, ObjectId id) {
        if (id.IsNull) return null;
        var r = tr.GetObject(id, OpenMode.ForRead) as TextStyleTableRecord;
        if (r == null) return null;
        return new {handle=r.Handle.ToString(), name=r.Name, font=r.FileName, bigfont=r.BigFontFileName,
                    table_width=r.XScale, fixed_height=r.TextSize, oblique_radians=r.ObliquingAngle};
    }
    static void WalkText(Entity e, Transaction tr, List<string> chain, List<object> texts,
                         List<object> layers, List<string> unavailable, int depth) {
        string kind = e.GetRXClass().Name;
        var path = new List<string>(chain) {kind};
        try {
            var txt = e as DBText;
            if (txt != null && kind == "AcDbText") {
                texts.Add(new {chain=path, text=txt.TextString, style=Style(tr,txt.TextStyleId),
                    object_width=txt.WidthFactor, effective_height=txt.Height, oblique_radians=txt.Oblique,
                    rotation_radians=txt.Rotation, mirror_x=txt.IsMirroredInX, mirror_y=txt.IsMirroredInY});
                return;
            }
            var mt = e as MText;
            bool mightContainText = depth == 0 || kind.StartsWith("TDb",StringComparison.OrdinalIgnoreCase)
                                      || mt != null || e is BlockReference;
            if (!mightContainText) return;
            if (mt != null) layers.Add(new {chain=path, style=Style(tr,mt.TextStyleId), contents=mt.Contents});
            if (depth > 0 && (kind == "TDbText" || kind == "TDbMText")) {
                var internalText = NativeProperties(e);
                layers.Add(new {chain=path, properties=internalText, properties_readable=internalText.Count!=0});
            }
            if (depth >= 6) {unavailable.Add(String.Join("/", path)+":depth"); return;}
            var pieces = new DBObjectCollection();
            try {
                e.Explode(pieces);
                foreach (DBObject child in pieces) {
                    var entity = child as Entity;
                    if (entity != null) WalkText(entity,tr,path,texts,layers,unavailable,depth+1);
                }
            } finally { foreach (DBObject child in pieces) child.Dispose(); }
        } catch (System.Exception err) { unavailable.Add(String.Join("/",path)+":"+err.Message); }
    }
    static object Read(Database db, Source source) {
        if (Hash(source.path) != source.sha256) throw new InvalidDataException("Input changed before read");
        var rows = new List<object>();
        using (var tr=db.TransactionManager.StartTransaction()) {
            var bt=(BlockTable)tr.GetObject(db.BlockTableId,OpenMode.ForRead);
            var done=new HashSet<ObjectId>();
            var todo=new Queue<ObjectId>();
            foreach(ObjectId id in bt) {
                var b=(BlockTableRecord)tr.GetObject(id,OpenMode.ForRead);
                if (b.IsLayout) todo.Enqueue(id);
            }
            while(todo.Count!=0) {
                ObjectId bid=todo.Dequeue(); if(!done.Add(bid))continue;
                var b=(BlockTableRecord)tr.GetObject(bid,OpenMode.ForRead);
                if(b.IsFromExternalReference || b.IsFromOverlayReference)continue;
                foreach(ObjectId id in b) {
                    string kind=id.ObjectClass.Name;
                    if(kind=="AcDbBlockReference") {
                        var br=(BlockReference)tr.GetObject(id,OpenMode.ForRead);
                        todo.Enqueue(br.BlockTableRecord);continue;
                    }
                    if(kind!="TDbSymbElevation" && kind!="TDbSymbMultiLeader")continue;
                    var e=(Entity)tr.GetObject(id,OpenMode.ForRead);
                    var texts=new List<object>();var layers=new List<object>();var problems=new List<string>();
                    var properties=NativeProperties(e);
                    WalkText(e,tr,new List<string>(),texts,layers,problems,0);
                    rows.Add(new {handle=e.Handle.ToString(),type=kind,layer=e.Layer,owner=b.Name,
                                  properties=properties,texts=texts,intermediate=layers,unavailable=problems});
                }
            }
            tr.Commit();
        }
        if (Hash(source.path)!=source.sha256)throw new InvalidDataException("Input changed during read");
        return new {source=source.path,source_sha256=source.sha256, roots=rows};
    }
    [CommandMethod("CXTZREADANNOTATIONTEXT", CommandFlags.Session)]
    public void Run() {
        var job=Json.Deserialize<Job>(File.ReadAllText(Environment.GetEnvironmentVariable("CAD_TEXT_STYLE_READ_JOB")));
        var doc=Application.DocumentManager.MdiActiveDocument;
        var results=new List<object>(); object receipt;
        try {
            if(!String.Equals(Path.GetFullPath(doc.Name),Path.GetFullPath(job.active.path),StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Wrong active document");
            using(doc.LockDocument())results.Add(Read(doc.Database,job.active));
            foreach(var source in job.references ?? new Source[0]) {
                var previous=HostApplicationServices.WorkingDatabase;
                using(var db=new Database(false,true)) {
                    try {
                        db.ReadDwgFile(source.path,FileOpenMode.OpenForReadAndAllShare,true,null);
                        db.CloseInput(true);HostApplicationServices.WorkingDatabase=db;
                        results.Add(Read(db,source));
                    } finally {HostApplicationServices.WorkingDatabase=previous;}
                }
            }
            receipt=new {status="READ_ONLY",samples=results};
        } catch(System.Exception ex) {receipt=new {status="FAILED",error=ex.ToString(),samples=results};}
        using(var fs=new FileStream(job.receipt,FileMode.CreateNew))
        using(var writer=new StreamWriter(fs,new System.Text.UTF8Encoding(false)))writer.Write(Json.Serialize(receipt));
    }
}
