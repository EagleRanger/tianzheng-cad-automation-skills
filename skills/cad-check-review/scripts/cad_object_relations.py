"""Resolve native objects within one read-only project and drawing revision."""
from collections import defaultdict
from contextlib import closing, contextmanager, nullcontext
import importlib.util
import json
from pathlib import Path
import re
import sqlite3


SEGMENT_KINDS = {"source_curve_segment","finite_native_curve_span"}



def graph_home(library_root):
    from resolve_cad_method import library_root as resolve_library
    if library_root is None:
        index=Path(__file__).resolve().parents[1]/"references/cad-method-index.json"
        library_root=resolve_library(json.loads(index.read_bytes()))
    elif str(library_root).replace("\\","/").startswith("@skills/"):
        library_root=resolve_library({"library_root":str(library_root).replace("\\","/")})
    return Path(library_root)/"reports/standard_library_object_relations/initial_graph_v0_1"


def graph_inputs(library_root=None):
    home=graph_home(library_root)
    return (Path(__file__).resolve(),home/"schema.sql",home/"graph_model.py")


def create_graph(db,library_root):
    """Initialise a *new* graph. Existing project databases are not migrated."""
    import hashlib
    paths=graph_inputs(library_root)
    sources=[p.read_bytes() for p in paths]
    db.executescript(sources[1].decode("utf-8-sig"))
    values={"schema_version":"0.1","schema_sha256":hashlib.sha256(sources[1]).hexdigest(),
            "graph_model_sha256":hashlib.sha256(sources[2]).hexdigest(),
            "query_sha256":hashlib.sha256(sources[0]).hexdigest()}
    db.executemany("INSERT INTO metadata(key,value) VALUES (?,?)",values.items())
    return values


def graph_info(db):
    # Older read-only samples predate the metadata table. Do not backfill them.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata'").fetchone():
        return {}
    return dict(db.execute("SELECT key,value FROM metadata WHERE key IN (?,?,?,?,?)",
                           ("schema_version","schema_sha256","graph_model_sha256","query_sha256","scope")))


class RevisionNodes:
    def __init__(self, db, project, revision):
        self.db=db
        self.project=project
        self.revision=revision
        self.rows={r["node_id"]:r for r in db.execute(
            "SELECT node_id,kind,label,handle,object_id,evidence_source,json_pointer,attributes_json "
            "FROM nodes WHERE project_id=? AND revision_id=?",(project,revision))}
        self.handles=defaultdict(set)
        self.segments=defaultdict(set)
        self.components=defaultdict(set)
        self.owners={}
        self.parts={}
        self.vertices=None
        for n,row in self.rows.items():
            handle=row["handle"]
            if handle:
                self.handles[handle.upper()].add(n)
            attrs=json.loads(row["attributes_json"]) if not handle or row["kind"] in SEGMENT_KINDS else {}
            handle=handle or attrs.get("native_handle") or attrs.get("source_handle")
            if row["kind"] in SEGMENT_KINDS:
                source=attrs.get("source_handle",attrs.get("native_handle"))
                index=attrs.get("native_segment_zero_based",attrs.get("index"))
                self.parts[n]={"segment":index}
                if source:
                    self.segments[(str(source).upper(),index)].add(n)
                    handle=handle or source
                    self.components[str(handle).upper()].add(n)
            self.owners[n]=str(handle).upper() if handle else None

    def load_vertices(self):
        if self.vertices is not None:return
        self.vertices=defaultdict(set)
        parents=defaultdict(set)
        for src,dst in self.db.execute(
                "SELECT e.source_node,e.target_node FROM edges e JOIN nodes n ON n.node_id=e.target_node "
                "WHERE n.project_id=? AND n.revision_id=? AND e.predicate='defines_world_control_vertex'",
                (self.project,self.revision)):
            if src not in self.rows:continue
            index=json.loads(self.rows[dst]["attributes_json"]).get("index")
            self.vertices[src,index].add(dst)
            if self.owners[src]:parents[dst].add(self.owners[src])
        for n,row in self.rows.items():
            if row["kind"]!="wcs_vertex":continue
            self.parts[n]={"vertex":json.loads(row["attributes_json"]).get("index")}
            if not self.owners[n] and len(parents[n])==1:
                self.owners[n]=next(iter(parents[n]))
            if self.owners[n]:self.components[self.owners[n]].add(n)

    def resolve(self, selectors):
        if not isinstance(selectors,list) or not selectors:
            raise ValueError("至少需要一个同版对象或局部几何定位")
        roots=set()
        for sel in selectors:
            if set(sel)=={"node_id"}:
                matches={sel["node_id"]} & self.rows.keys()
            elif set(sel) in ({"handle"},{"handle","vertex"},{"handle","segment"}):
                handle=str(sel["handle"]).upper()
                matches=self.handles.get(handle,())
                if len(matches)!=1: raise ValueError("句柄未能唯一定位，请核对同版原生对象")
                if len(sel)>1:
                    key="vertex" if "vertex" in sel else "segment"
                    index=sel[key]
                    if type(index) is not int or index<0:raise ValueError("顶点或原生段序号须为非负整数")
                    if key=="vertex":
                        self.load_vertices()
                        matches=self.vertices.get((next(iter(matches)),index),())
                    else:
                        matches=self.segments.get((handle,index),())
            else:raise ValueError("定位应给 node_id 或 handle（可附 vertex 或 segment）")
            if not matches:raise ValueError("该版本没有这处明确绑定，请先核源")
            roots.update(matches)
        return roots

    def footprint(self, roots):
        result=set(roots)
        for n in roots:
            if self.rows[n]["handle"]:
                result.update(self.components.get(self.owners[n],()))
        return result

    def describe_parts(self, nodes):
        return [dict(id=n,kind=self.rows[n]["kind"],label=self.rows[n]["label"],handle=self.owners[n],**self.parts.get(n,{}))
                for n in sorted(nodes)]


@contextmanager
def relation_revision(request, library_root, connection=None):
    path=Path(request["db"])
    project=request["project_id"]
    version=request["drawing_sha256"].lower()
    if not path.is_absolute() or not path.is_file() or not project or not re.fullmatch("[0-9a-f]{64}",version):
        raise ValueError("需要已有关系库的完整路径、工程 ID 及保存版本 SHA-256")
    code=graph_home(library_root)/"graph_model.py"
    spec=importlib.util.spec_from_file_location("_cad_shared_graph",code)
    graph=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(graph)
    with (nullcontext(connection) if connection is not None else closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True))) as db:
        if connection is None:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        db.row_factory=sqlite3.Row
        revs=[r[0] for r in db.execute("SELECT revision_id FROM revisions WHERE project_id=? AND lower(document_sha256)=?",(project,version))]
        if "revision_id" in request:revs=[r for r in revs if r==request["revision_id"]]
        if len(revs)!=1:raise ValueError("图纸版本未绑定或存在多个副本，请核对工程、版本及 revision_id")
        yield graph,RevisionNodes(db,project,revs[0])


def object_change(request, library_root, *, _connection=None):
    change=request["change"]
    reverse=change in ("annotation_text","table_value")
    with relation_revision(request,library_root,_connection) as (graph,nodes):
        if not reverse and change not in graph.IMPACT_CHANGES:raise ValueError("未知的对象变更类型")
        roots=nodes.resolve(request["selectors"])
        query=graph.upstream_review if reverse else graph.impact
        found=query(nodes.db,sorted(roots),change,within=nodes.rows)
        fields=("node_id","kind","label","handle","object_id","evidence_source","json_pointer")
        def describe(n):return {k:nodes.rows[n][k] for k in fields}
        return {"project_id":nodes.project,"drawing_sha256":request["drawing_sha256"].lower(),"revision_id":nodes.revision,"change":change,
                "direction":"核对上游" if reverse else "检查下游","roots":[describe(n) for n in sorted(roots)],
                "related":[describe(n) for n in found["nodes"] if n not in roots],"edge_ids":found["edges"],
                "source":"registered_relations","execution":found["execution"],"graph_metadata":graph_info(nodes.db)}
