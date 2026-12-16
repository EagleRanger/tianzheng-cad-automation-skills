"""Inspect, migrate and query CAD evidence graphs without changing the source."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

from cad_object_relations import graph_home, graph_info, object_change, relation_revision


MIGRATION = Path(__file__).with_name("relation_migration_0_2.sql")
LEGACY_TABLES = ("metadata", "projects", "sources", "revisions", "engineering_objects",
                 "nodes", "edges", "quantities", "style_observations", "counterexamples")
DISPLAY_PREDICATES = ("projection_candidate", "located_in", "printed_window")
ACTIONS = ("migrate", "inspect", "quantities", "impact")


def bytes_sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def valid_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("expected a SHA-256 fingerprint")
    return value.lower()


def required_text(data, field):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing {field}")
    return value


def read_receipt(path, fingerprint):
    if bool(path) != bool(fingerprint):
        raise ValueError("supply both the receipt and its independently retained SHA-256")
    if not path:
        return None
    raw = Path(path).read_bytes()
    if bytes_sha(raw) != valid_sha(fingerprint):
        raise ValueError("receipt fingerprint mismatch")
    def no_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate receipt field {key}")
            result[key] = value
        return result
    result = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=no_duplicates)
    if not isinstance(result, dict):
        raise ValueError("receipt must be an object")
    return result


@contextmanager
def readonly(path, *, immutable=False):
    path = Path(path).resolve(strict=True)
    options = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    with closing(sqlite3.connect(path.as_uri() + options, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


@contextmanager
def model_schema(library_root):
    with closing(sqlite3.connect(":memory:")) as expected:
        expected.executescript((graph_home(library_root) / "schema.sql").read_text(encoding="utf-8-sig"))
        expected.executescript(MIGRATION.read_text(encoding="utf-8-sig"))
        yield expected


def schema_objects(db):
    return {(r[0], r[1]): r[2] for r in db.execute(
        "SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def table_contract(db, table):
    return [tuple(r) for r in db.execute(f'PRAGMA table_info("{table}")')], sorted(
        tuple(r)[2:] for r in db.execute(f'PRAGMA foreign_key_list("{table}")'))


def snapshot_rows(db):
    """Hash each immutable legacy table in primary-key order using its SQLite scalar values."""
    schema = schema_objects(db)
    fingerprint = hashlib.sha256()
    counts = {}
    for table in LEGACY_TABLES:
        if ("table", table) not in schema:
            continue
        fingerprint.update(table.encode("ascii") + b"\0")
        counts[table] = 0
        for row in db.execute(f'SELECT * FROM "{table}" ORDER BY 1'):
            fingerprint.update(json.dumps(tuple(row), ensure_ascii=False, allow_nan=False,
                                          separators=(",", ":")).encode("utf-8") + b"\n")
            counts[table] += 1
    return counts, fingerprint.hexdigest()


def verify(db, library_root):
    schema = schema_objects(db)
    with model_schema(library_root) as expected:
        reference = schema_objects(expected)
        for table in LEGACY_TABLES:
            if table == "metadata" and ("table", table) not in schema:
                continue
            if table_contract(db, table) != table_contract(expected, table):
                raise ValueError(f"unrecognized legacy CAD table: {table}")
        additions = {key for key in reference if key[1].startswith("relation_")}
        actual = additions & schema.keys()
        ledger = None
        if actual:
            if actual != additions or any(schema[key] != reference[key] for key in additions):
                raise ValueError("invalid or incomplete CAD relation 0.2 schema")
            rows = db.execute("SELECT * FROM relation_schema_migrations").fetchall()
            if len(rows) != 1 or rows[0]["migration_sql_sha256"] != file_sha(MIGRATION):
                raise ValueError("unrecognized CAD relation migration provenance")
            ledger = dict(rows[0])
            if ledger["version"] != "0.2" or ledger["source_version"] != "0.1":
                raise ValueError("unknown CAD relation migration version")
            valid_sha(ledger["source_file_sha256"])
            valid_sha(ledger["source_rows_sha256"])
    old_meta = graph_info(db)
    if old_meta.get("schema_version", "0.1") != "0.1":
        raise ValueError("unsupported legacy schema version")
    checks = [row[0] for row in db.execute("PRAGMA integrity_check")]
    if checks != ["ok"] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("CAD graph integrity or foreign keys failed")
    bad = db.execute(
        "SELECT n.node_id FROM nodes n JOIN revisions r USING(revision_id) "
        "LEFT JOIN engineering_objects o USING(object_id) "
        "WHERE n.project_id<>r.project_id OR (o.object_id IS NOT NULL AND n.project_id<>o.project_id) "
        "LIMIT 1").fetchone()
    if bad:
        raise ValueError("CAD node, revision or object assigned to the wrong project")
    return {"schema_version": "0.2" if ledger else "0.1", "legacy_metadata": old_meta,
            "migration": ledger, "integrity": "ok", "foreign_keys": "ok"}


def migrate(source, output, library_root=None):
    source = Path(source).resolve(strict=True)
    output = Path(output).resolve()
    if output == source or (output.exists() and os.path.samefile(output, source)):
        raise ValueError("migration requires a separate output database")
    journals = [source.with_name(source.name + suffix) for suffix in ("-wal", "-journal")]

    def journal_present():
        return any(path.exists() and path.stat().st_size for path in journals)

    if journal_present():
        raise ValueError("active transaction journal: take a consistent offline SQLite backup before upgrading")
    before_sha = file_sha(source)
    with readonly(source, immutable=True) as src:
        before = verify(src, library_root)
        counts, rows_sha = snapshot_rows(src)
        ledger = before["migration"] or {
            "version": "0.2", "source_version": "0.1", "source_file_sha256": before_sha,
            "source_rows_sha256": rows_sha, "migration_sql_sha256": file_sha(MIGRATION)}
        result = {"source": str(source), "output": str(output), "source_sha256": before_sha,
                  "schema_version": "0.2", "legacy_rows": counts, "legacy_rows_sha256": rows_sha,
                  "legacy_rows_preserved": True, "integrity": "ok", "foreign_keys": "ok"}
        if output.exists():
            with readonly(output) as checked:
                if verify(checked, library_root)["migration"] != ledger or snapshot_rows(checked) != (counts, rows_sha):
                    raise FileExistsError(f"existing output differs; use a new path: {output}")
            result["status"] = "ALREADY_MIGRATED"
        else:
            with tempfile.TemporaryDirectory(dir=output.parent) as temp:
                stage = Path(temp) / "stage.sqlite"
                with closing(sqlite3.connect(stage)) as dst:
                    src.backup(dst)
                    if before["migration"] is None:
                        dst.executescript(MIGRATION.read_text(encoding="utf-8-sig"))
                        with dst:
                            dst.execute(
                                "INSERT INTO relation_schema_migrations VALUES "
                                "(:version,:source_version,:source_file_sha256,:source_rows_sha256,:migration_sql_sha256)", ledger)
                with readonly(stage) as checked:
                    verify(checked, library_root)
                    if snapshot_rows(checked) != (counts, rows_sha):
                        raise ValueError("migration changed legacy data")
                if journal_present() or file_sha(source) != before_sha:
                    raise ValueError("source changed while migrating")
                os.link(stage, output)
            result["status"] = "MIGRATED"
    if journal_present() or file_sha(source) != before_sha:
        raise ValueError("source changed while reading")
    return result


def bound_revision(db, project_id, drawing_sha, revision_id=None):
    sha = valid_sha(drawing_sha)
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project ID required")
    rows = [r for r in db.execute(
        "SELECT * FROM revisions WHERE project_id=? AND lower(document_sha256)=?", (project_id, sha))
        if revision_id is None or r["revision_id"] == revision_id]
    if len(rows) != 1:
        raise ValueError("project and drawing SHA-256 must resolve one revision; specify revision ID when ambiguous")
    return dict(rows[0])


def observations(db, revision):
    return db.execute(
        "SELECT n.node_id, n.handle, o.object_id, o.physical_count_eligible "
        "FROM nodes n JOIN engineering_objects o USING(object_id) "
        "WHERE n.project_id=? AND n.revision_id=? AND o.project_id=n.project_id",
        (revision["project_id"], revision["revision_id"])).fetchall()


def occurrences(db, revision, *, modern):
    params = (revision["project_id"], revision["revision_id"])
    if modern:
        sql = ("SELECT object_id,predicate,display_node_id FROM relation_display_occurrences "
               "WHERE project_id=? AND revision_id=?")
    else:
        sql = ("SELECT DISTINCT n.object_id,e.predicate,t.node_id AS display_node_id "
               "FROM nodes n JOIN engineering_objects o USING(object_id) "
               "JOIN edges e ON e.source_node=n.node_id JOIN nodes t ON t.node_id=e.target_node "
               "WHERE n.project_id=? AND n.revision_id=? AND o.project_id=n.project_id "
               "AND t.project_id=n.project_id AND t.revision_id=n.revision_id "
               "AND ((e.predicate='projection_candidate' AND t.kind='AcDbViewport') "
               "OR (e.predicate IN ('located_in','printed_window') AND t.kind='sheet'))")
    return db.execute(sql, params).fetchall()


def quantity_rows(db, revision):
    return db.execute(
        "SELECT q.*,n.object_id,n.handle FROM quantities q JOIN nodes n USING(node_id) "
        "WHERE n.project_id=? AND n.revision_id=? ORDER BY quantity_id",
        (revision["project_id"], revision["revision_id"])).fetchall()


def summarize_revision(db, revision, *, modern, details=False):
    objects = observations(db, revision)
    display = occurrences(db, revision, modern=modern)
    quantities = quantity_rows(db, revision)
    eligible = {r["object_id"] for r in objects if r["physical_count_eligible"]}
    object_rows = sorted((dict(r) for r in objects), key=lambda r: r["node_id"])
    basis = {"project_id": revision["project_id"], "revision_id": revision["revision_id"],
             "drawing_sha256": revision["document_sha256"], "objects": object_rows,
             "quantities": [dict(r) for r in quantities]}
    basis_hash = bytes_sha(json.dumps(basis, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode("utf-8"))
    categories = {}
    for predicate in DISPLAY_PREDICATES:
        records = [r for r in display if r["predicate"] == predicate]
        distinct = {r["object_id"] for r in records}
        categories[predicate] = {"occurrences": len(records), "distinct_associated_objects": len(distinct),
                                 "repeat_object_occurrences": len(records) - len(distinct)}
    report = {
        "revision": revision, "object_observations": len(objects),
        "distinct_graph_objects": len({r["object_id"] for r in objects}),
        "eligible_physical_objects": len(eligible),
        "display_evidence": categories,
        "quantity_rows": len(quantities), "quantity_basis_sha256": basis_hash,
        "eligible_quantity_rows": sum(r["engineering_total_eligible"] for r in quantities),
    }
    if details:
        report["object_rows"] = object_rows
        report["display_occurrences"] = sorted((dict(r) for r in display),
                                               key=lambda r: (r["object_id"], r["predicate"], r["display_node_id"]))
    return report


def inspect_database(path, project=None, drawing_sha=None, revision_id=None, library_root=None, details=False):
    if (project is None) != (drawing_sha is None) or (revision_id is not None and project is None):
        raise ValueError("provide both project and drawing SHA-256 before specifying one revision")
    with readonly(path) as db:
        result = verify(db, library_root)
        counts, rows_sha = snapshot_rows(db)
        result.update(status="VALID_STRUCTURE", legacy_rows=counts, legacy_rows_sha256=rows_sha,
                      engineering_totals="not_evaluated", scope="local_evidence_only")
        if project is None:
            result["revisions"] = [dict(r) for r in db.execute(
                "SELECT project_id,revision_id,document_sha256,binding_kind,current_dwg_verified "
                "FROM revisions ORDER BY project_id,revision_id")]
        else:
            revision = bound_revision(db, project, drawing_sha, revision_id)
            result.update(summarize_revision(db, revision, modern=result["schema_version"] == "0.2", details=details))
        return result


def engineering_quantities(path, project, drawing_sha, revision_id=None, *,
                           approval=None, approval_sha=None, library_root=None):
    receipt = read_receipt(approval, approval_sha)
    with readonly(path) as db:
        info = verify(db, library_root)
        revision = bound_revision(db, project, drawing_sha, revision_id)
        result = summarize_revision(db, revision, modern=info["schema_version"] == "0.2")
        result.update(status="NOT_READY", totals=None)
        if receipt is None:
            result["reason"] = "complete independent quantity approval absent"
            return result
        if (receipt.get("schema") != "cad-engineering-quantity-approval-v1"
                or receipt.get("project_id") != project
                or valid_sha(receipt.get("drawing_sha256")) != valid_sha(drawing_sha)
                or receipt.get("revision_id") != revision["revision_id"]):
            raise ValueError("approval is for another schema, project or drawing revision")
        if valid_sha(receipt.get("quantity_basis_sha256")) != result["quantity_basis_sha256"]:
            raise ValueError("authority is bound to different object or measurement evidence")
        result.update(approval_id=required_text(receipt, "approval_id"),
                      approval_reference=required_text(receipt, "approval_reference"),
                      approved_by=required_text(receipt, "approved_by"), approval_sha256=valid_sha(approval_sha))
        if (receipt.get("scope_complete") is not True or not revision["current_dwg_verified"]
                or revision["binding_kind"] != "saved_native"):
            result["reason"] = "approval scope incomplete or no saved-native verified revision"
            return result
        scopes = receipt.get("measurements")
        if not isinstance(scopes, list) or not scopes:
            raise ValueError("approval must enumerate its complete measurement scopes")
        objects = observations(db, revision)
        physical = {r["object_id"] for r in objects if r["physical_count_eligible"]}
        handles = defaultdict(set)
        for obj in objects:
            if obj["handle"]:
                handles[obj["handle"].upper()].add(obj["object_id"])
        ambiguous = {obj for aliases in handles.values() if len(aliases) > 1 for obj in aliases}
        quantities = defaultdict(list)
        for r in quantity_rows(db, revision):
            quantities[r["object_id"], r["name"]].append(r)
        totals, exceptions, seen = [], [], set()
        for scope in scopes:
            if not isinstance(scope, dict):
                raise ValueError("invalid measurement scope")
            name, unit = required_text(scope, "name"), required_text(scope, "unit")
            object_ids = scope.get("object_ids")
            if name in seen or not isinstance(object_ids, list) or not object_ids:
                raise ValueError("measurement names must be unique and have an explicit physical object scope")
            if not all(isinstance(obj, str) and obj.strip() for obj in object_ids) or len(set(object_ids)) != len(object_ids):
                raise ValueError("duplicate or invalid object in approved scope")
            seen.add(name)
            items = []
            for obj in sorted(object_ids):
                rows = quantities[obj, name]
                values = {Decimal(str(r["value"])) for r in rows
                          if type(r["value"]) in (float, int) and math.isfinite(r["value"]) and r["value"] >= 0}
                problem = None
                if obj in ambiguous:
                    problem = "physical_identity_conflict"
                elif obj not in physical:
                    problem = "physical_identity_not_eligible"
                elif not rows or not any(r["engineering_total_eligible"] for r in rows):
                    problem = "measurement_not_eligible"
                elif any(type(r["value"]) not in (float, int) or not math.isfinite(r["value"])
                         or r["value"] < 0 or r["unit"] != unit for r in rows) or len(values) != 1:
                    problem = "measurement_conflict_or_invalid_value"
                if problem:
                    exceptions.append({"name": name, "object_id": obj, "reason": problem,
                                       "quantity_ids": [r["quantity_id"] for r in rows]})
                    continue
                items.append({"object_id": obj, "value": str(values.pop()),
                              "quantity_ids": [r["quantity_id"] for r in rows],
                              "eligible_quantity_ids": [r["quantity_id"] for r in rows if r["engineering_total_eligible"]]})
            totals.append({"name": name, "unit": unit, "value": str(sum((Decimal(i["value"]) for i in items), Decimal(0))),
                           "physical_objects": len(items), "items": items})
        if exceptions:
            result["status"] = "CONFLICT" if any("conflict" in e["reason"] for e in exceptions) else "NOT_READY"
            result["exceptions"] = exceptions
        else:
            result.update(status="APPROVED_SCOPE_TOTALS", totals=totals)
        return result


def audited_impact(request, library_root=None, *, identity=None, identity_sha=None):
    receipt = read_receipt(identity, identity_sha)
    request = dict(request, db=str(Path(request["db"]).resolve(strict=True)))
    with readonly(request["db"]) as db:
        verify(db, library_root)
        origin = object_change(request, library_root, _connection=db)
        origin["cross_version"] = []
        origin["cross_version_policy"] = "explicit_reviewed_identity_only"
        if receipt is None:
            return origin
        if receipt.get("schema") != "cad-object-identity-review-v1" or receipt.get("project_id") != origin["project_id"]:
            raise ValueError("identity review is for a different project or schema")
        origin["identity_review"] = {
            "review_id": required_text(receipt, "review_id"), "reviewed_by": required_text(receipt, "reviewed_by"),
            "approval_reference": required_text(receipt, "approval_reference"), "sha256": valid_sha(identity_sha)}
        links = receipt.get("links")
        if not isinstance(links, list) or not links:
            raise ValueError("identity review must contain explicit links")
        roots = {r["node_id"] for r in origin["roots"]}
        project = origin["project_id"]
        one_to_one = {}
        edges = set()
        for link in links:
            if not isinstance(link, dict) or link.get("decision") != "same_physical_object":
                raise ValueError("only explicit same physical object decisions are supported")
            evidence = required_text(link, "evidence_reference")
            evidence_path = Path(required_text(link, "evidence_path"))
            if not evidence_path.is_absolute():
                evidence_path = Path(identity).resolve().parent / evidence_path
            evidence_sha = valid_sha(link.get("evidence_sha256"))
            if file_sha(evidence_path) != evidence_sha:
                raise ValueError("identity evidence fingerprint mismatch")
            endpoints = []
            for side in ("from", "to"):
                endpoint = link.get(side)
                if not isinstance(endpoint, dict):
                    raise ValueError("missing identity endpoint")
                sha = valid_sha(endpoint.get("drawing_sha256"))
                rev = required_text(endpoint, "revision_id")
                binding = bound_revision(db, project, sha, rev)
                if not binding["current_dwg_verified"] or binding["binding_kind"] != "saved_native":
                    raise ValueError("identity endpoints require verified saved-native revisions")
                selector = endpoint.get("selector")
                if not isinstance(selector, dict):
                    raise ValueError("identity endpoints need native object selectors")
                target = dict(db=request["db"], project_id=project, revision_id=rev, drawing_sha256=sha,
                              selectors=[selector], change=request["change"])
                with relation_revision(target, library_root, db) as (_, nodes):
                    matches = nodes.resolve([selector])
                    if len(matches) != 1:
                        raise ValueError("identity endpoint is ambiguous")
                    row = nodes.rows[next(iter(matches))]
                    if not row["object_id"]:
                        raise ValueError("identity endpoint is not bound to a physical graph object")
                    target["selectors"] = [{"node_id": row["node_id"]}]
                    endpoints.append((row["node_id"], row["kind"], target))
            (a, kind_a, at), (b, kind_b, bt) = endpoints
            if at["drawing_sha256"] == bt["drawing_sha256"] or kind_a != kind_b:
                raise ValueError("reviewed identity needs distinct saved versions and matching entity roles")
            pair = frozenset((a, b))
            if pair in edges:
                raise ValueError("duplicate identity link")
            edges.add(pair)
            for node, other, target in ((a, b, bt), (b, a, at)):
                key = (node, target["revision_id"])
                if key in one_to_one and one_to_one[key] != other:
                    raise ValueError("conflicting identity link for the same target revision")
                one_to_one[key] = other
            for key, target in ((a, bt), (b, at)):
                if key in roots:
                    origin["cross_version"].append({"source_node_id": key, "evidence_reference": evidence,
                                                    "evidence_sha256": evidence_sha, "impact": object_change(target, library_root, _connection=db)})
        return origin


def inspect_source_map(db_file, path_map):
    """Check relocation of recorded local files without replacing paths in historical evidence."""
    pairs=json.loads(Path(path_map).read_bytes())
    if not isinstance(pairs,dict) or not pairs:
        raise ValueError("supply exact source and destination roots")
    roots=[]
    for old,new in pairs.items():
        if not (isinstance(new,str) and isinstance(old,str) and Path(old).is_absolute()
                and Path(new).is_absolute() and Path(new).is_dir()):
            raise ValueError("use local absolute roots with an existing destination")
        roots.append((Path(old),Path(new).resolve(strict=True)))
    with readonly(db_file) as db:
        source_rows=db.execute('SELECT source_id,path,sha256 FROM sources ORDER BY source_id').fetchall()
    report=[]
    for ident,raw,want in source_rows:
        p=Path(raw)
        mappings=[(r,p.relative_to(l)) for l,r in roots if p.is_relative_to(l)]
        item={"source":ident,"old":raw,"status":"NO_MAPPING"}
        if len(mappings)>1:
            item["status"]="AMBIGUOUS"
        elif mappings:
            root,rel=mappings[0]
            candidate=(root/rel).resolve()
            if not candidate.is_relative_to(root):
                item["status"]="OUTSIDE_ROOT"
            elif not candidate.is_file():
                item["status"]="MISSING"
            else:
                observed=file_sha(candidate)
                item.update(status="MATCH" if observed==want else "CHANGED",resolved=str(candidate),
                            recorded_sha256=want,actual_sha256=observed)
        report.append(item)
    matched=sum(r["status"]=="MATCH" for r in report)
    return {"files":report,"matched":matched,"total":len(report),"changed_paths_in_original":False}


def main(argv=None, library_root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    migration = commands.add_parser("migrate", help="Copy and upgrade an offline relation database")
    migration.add_argument("--source", required=True)
    migration.add_argument("--out", required=True)
    for action in ("inspect", "quantities"):
        command = commands.add_parser(action)
        command.add_argument("--db", required=True)
        command.add_argument("--project", required=action == "quantities")
        command.add_argument("--drawing-sha256", required=action == "quantities")
        command.add_argument("--revision-id")
        if action == "inspect":
            command.add_argument("--details", action="store_true")
            command.add_argument("--source-map", help="只读核验旧目录到现目录的文件指纹，不改历史库")
        else:
            command.add_argument("--approval")
            command.add_argument("--approval-sha256")
    impact = commands.add_parser("impact", help="Reuse the existing object-change traversal")
    impact.add_argument("--input", required=True)
    impact.add_argument("--identity")
    impact.add_argument("--identity-sha256")
    args = parser.parse_args(argv)
    try:
        if args.action == "migrate":
            result = migrate(args.source, args.out, library_root)
        elif args.action == "inspect":
            result = inspect_database(args.db, args.project, args.drawing_sha256,
                                      args.revision_id, library_root, args.details)
            if args.source_map:
                result["relocation"]=inspect_source_map(args.db,args.source_map)
                if result["relocation"]["matched"]!=result["relocation"]["total"]:
                    result["status"]="RELOCATION_PARTIAL"
        elif args.action == "quantities":
            result = engineering_quantities(args.db, args.project, args.drawing_sha256, args.revision_id,
                                            approval=args.approval, approval_sha=args.approval_sha256,
                                            library_root=library_root)
        else:
            request = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
            if not isinstance(request, dict):
                raise ValueError("object-change input must be a JSON object")
            result = audited_impact(request, library_root, identity=args.identity, identity_sha=args.identity_sha256)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as err:
        print(json.dumps({"status": "INVALID_INPUT", "error": str(err)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 3 if result.get("status") in ("NOT_READY", "CONFLICT","RELOCATION_PARTIAL") else 0


if __name__ == "__main__":
    raise SystemExit(main())
