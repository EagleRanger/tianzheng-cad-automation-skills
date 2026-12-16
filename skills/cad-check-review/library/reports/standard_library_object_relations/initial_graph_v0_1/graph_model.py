"""Offline evidence graph. This module has no CAD connection or mutation API."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid5

NAMESPACE = UUID('35b1cce2-7054-50ab-98b4-65d5f4bd0517')


def stable_id(kind, *parts):
    return kind + ':' + str(uuid5(NAMESPACE, json.dumps(parts, ensure_ascii=False)))


def canonical_path(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(str(path))))


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pointer(value, path):
    if path in ('', '/'):
        return value
    if not path.startswith('/'):
        raise ValueError('JSON pointer must start with /')
    for token in path[1:].split('/'):
        token = token.replace('~1', '/').replace('~0', '~')
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


class Builder:
    def __init__(self, path):
        self.path = Path(path) if str(path) != ':memory:' else None
        if self.path is not None and self.path.exists():
            raise FileExistsError(f'Candidate output exists; choose a new output: {self.path}')
        self.db = sqlite3.connect(self.path if self.path is not None else ':memory:')
        self.db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
        self.cache = {}
        self.source_rows = {}
        self.db.execute('INSERT INTO metadata VALUES (?,?)', ('scope', 'OFFLINE_HISTORICAL_EVIDENCE_CANDIDATE'))
        self.db.execute('INSERT INTO metadata VALUES (?,?)', ('schema_version', '0.1'))

    def project(self, key, name):
        self.db.execute('INSERT OR IGNORE INTO projects VALUES (?,?,?)',
                        (key, name, 'historical_snapshots_not_current_production'))

    def source(self, path, role='historical_report', expected_hash=None, limitations=None):
        path = str(Path(path).resolve())
        if path not in self.source_rows:
            sha = digest(path)
            sid = stable_id('source', canonical_path(path), sha)
            row = dict(source_id=sid, path=path, sha256=sha,
                       format=Path(path).suffix.lstrip('.'), role=role,
                       limitations=limitations or ['Report observations do not establish current production state.'])
            self.source_rows[path] = row
            self.db.execute('INSERT INTO sources VALUES (?,?,?,?,?,?)',
                            (sid, path, sha, row['format'], role, encoded(row['limitations'])))
        row = self.source_rows[path]
        if expected_hash and row['sha256'].lower() != expected_hash.lower():
            raise ValueError(f'SOURCE_DRIFT: {path}')
        return row['source_id']

    def read(self, path, expected_hash=None):
        sid = self.source(path, expected_hash=expected_hash)
        if sid not in self.cache:
            raw = Path(path).read_bytes()
            recorded_hash = self.source_rows[str(Path(path).resolve())]['sha256']
            if hashlib.sha256(raw).hexdigest() != recorded_hash:
                raise ValueError(f'SOURCE_CHANGED_DURING_READ: {path}')
            self.cache[sid] = json.loads(raw.decode('utf-8-sig'))
        return self.cache[sid], sid

    def revision(self, project, path, evidence, document_hash=None):
        kind = 'reported_dwg_hash' if document_hash else 'evidence_snapshot_only'
        if path is None:
            kind += '_path_unknown'
        # A report-only revision is intentionally not merged across reports.
        token = document_hash.lower() if document_hash else evidence
        path_key = canonical_path(path) if path else f'unknown_document:{project}:{token}'
        rid = stable_id('revision', project, path_key, kind, token)
        self.db.execute('INSERT OR IGNORE INTO revisions VALUES (?,?,?,?,?,?,?,?)',
                        (rid, project, str(path) if path else None, path_key, kind,
                         document_hash.lower() if document_hash else None, 0, evidence))
        return rid

    def node(self, project, revision, kind, label, evidence, loc, attributes,
             handle=None, subkey=None):
        handle = handle.upper() if handle else None
        nid = stable_id('node', project, revision, kind, handle or subkey or loc)
        values = (nid, project, revision, kind, handle, label, None, evidence, loc, encoded(attributes))
        previous = self.db.execute('SELECT attributes_json FROM nodes WHERE node_id=?', (nid,)).fetchone()
        if previous and previous[0] != values[-1]:
            raise ValueError(f'CONFLICTING_OBSERVATION: {nid}; retain separate snapshots')
        self.db.execute('INSERT OR IGNORE INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?)', values)
        return nid

    def edge(self, src, dst, predicate, evidence, loc, changes=(), status='explicit_historical', **attrs):
        eid = stable_id('edge', src, dst, predicate, evidence, loc)
        self.db.execute('INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?,?,?,?)',
                        (eid, src, dst, predicate, status, encoded(list(changes)), evidence, loc, encoded(attrs)))
        return eid

    def object_candidate(self, project, source, revision, source_handle, object_type, attributes):
        oid = stable_id('object_candidate', project, revision, source_handle, object_type)
        self.db.execute('INSERT OR IGNORE INTO engineering_objects VALUES (?,?,?,?,?,?,?)',
                        (oid, project, object_type, 'candidate_from_explicit_source_semantics', 0, source, encoded(attributes)))
        return oid

    def quantity(self, node, name, value, unit, kind, evidence, loc, limitations):
        if value is not None and not math.isfinite(float(value)):
            raise ValueError('Non-finite quantity')
        qid = stable_id('quantity', node, name, evidence, loc)
        self.db.execute('INSERT INTO quantities VALUES (?,?,?,?,?,?,?,?,?,?)',
                        (qid, node, name, value, unit, kind, 0, evidence, loc, encoded(limitations)))
        return qid

    def style(self, node, attrs, evidence, loc):
        oid = stable_id('style', node, evidence, loc)
        self.db.execute('INSERT OR IGNORE INTO style_observations VALUES (?,?,?,?,?,?)',
                        (oid, node, 'observed_only_not_standardized', encoded(attrs), evidence, loc))

    def counterexample(self, project, cid, status, bad, correct, evidence, root=False):
        self.db.execute('INSERT INTO counterexamples VALUES (?,?,?,?,?,?,?)',
                        (cid, project, status, bad, correct, int(root), encoded(evidence)))

    def finish(self):
        fk = self.db.execute('PRAGMA foreign_key_check').fetchall()
        if fk:
            raise ValueError(f'Foreign-key violations: {fk}')
        self.db.commit()

    def export(self):
        self.db.row_factory = sqlite3.Row
        tables = ['metadata', 'projects', 'sources', 'revisions', 'engineering_objects',
                  'nodes', 'edges', 'quantities', 'style_observations', 'counterexamples']
        result = {}
        for table in tables:
            rows = [dict(row) for row in self.db.execute(f'SELECT * FROM {table} ORDER BY 1')]
            for row in rows:
                for key in list(row):
                    if key.endswith('_json') or key in ('impact_changes', 'limitations'):
                        row[key] = json.loads(row[key])
            result[table] = rows
        return result


IMPACT_CHANGES = ('geometry', 'reference', 'style', 'camera')


def impact(db, starts, change='geometry', *, within=None):
    if change not in IMPACT_CHANGES:
        raise ValueError('Unsupported change class')
    visited, pending, used = set(starts), list(starts), []
    while pending:
        src = pending.pop(0)
        for edge in db.execute('SELECT edge_id,target_node,impact_changes FROM edges WHERE source_node=? ORDER BY edge_id', (src,)):
            if (within is not None and edge[1] not in within) or change not in json.loads(edge[2]):
                continue
            used.append(edge[0])
            if edge[1] not in visited:
                visited.add(edge[1])
                pending.append(edge[1])
    return {'nodes': sorted(visited), 'edges': sorted(set(used)), 'change': change,
            'execution': 'offline_plan_only_no_CAD_write'}


def upstream_review(db, starts, change, *, within=None):
    """Find sources that require review without planning backward writes."""
    if change not in ('annotation_text', 'table_value'):
        raise ValueError('Unsupported upstream review class')
    roots = set(starts)
    visited, pending, used = set(roots), list(roots), set()
    while pending:
        destination = pending.pop()
        for edge in db.execute(
            'SELECT edge_id,source_node,attributes_json FROM edges WHERE target_node=? ORDER BY edge_id',
            (destination,),
        ):
            if (within is not None and edge[1] not in within) or change not in json.loads(edge[2]).get('review_upstream_on', ()):
                continue
            used.add(edge[0])
            if edge[1] not in visited:
                visited.add(edge[1])
                pending.append(edge[1])
    return {'nodes': sorted(visited - roots), 'edges': sorted(used), 'change': change,
            'execution': 'review_only_no_upstream_write'}


def engineering_totals(db):
    # This prototype imports no independently approved physical identity or
    # complete measurement scope. Raw geometry and table display never qualify.
    eligible = db.execute('SELECT COUNT(*) FROM quantities WHERE engineering_total_eligible=1').fetchone()[0]
    objects = db.execute('SELECT COUNT(*) FROM engineering_objects WHERE physical_count_eligible=1').fetchone()[0]
    return {'status': 'NOT_READY', 'total': None, 'eligible_quantities': eligible,
            'approved_physical_objects': objects,
            'reason': 'Historical representations do not establish complete physical identity and engineering measurement scope.'}
