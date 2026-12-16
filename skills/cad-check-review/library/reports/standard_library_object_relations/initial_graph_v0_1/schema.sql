PRAGMA foreign_keys = ON;
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE projects (project_id TEXT PRIMARY KEY, name TEXT NOT NULL, scope TEXT NOT NULL);
CREATE TABLE sources (
  source_id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, sha256 TEXT NOT NULL,
  format TEXT NOT NULL, role TEXT NOT NULL, limitations TEXT NOT NULL
);
CREATE TABLE revisions (
  revision_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
  document_path TEXT, canonical_path TEXT NOT NULL,
  binding_kind TEXT NOT NULL, document_sha256 TEXT,
  current_dwg_verified INTEGER NOT NULL DEFAULT 0 CHECK(current_dwg_verified IN (0,1)),
  evidence_source TEXT NOT NULL REFERENCES sources,
  UNIQUE(project_id, canonical_path, binding_kind, document_sha256, evidence_source)
);
CREATE TABLE engineering_objects (
  object_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
  object_type TEXT NOT NULL, identity_status TEXT NOT NULL,
  physical_count_eligible INTEGER NOT NULL DEFAULT 0 CHECK(physical_count_eligible IN (0,1)),
  identity_evidence TEXT NOT NULL REFERENCES sources, attributes_json TEXT NOT NULL
);
CREATE TABLE nodes (
  node_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
  revision_id TEXT NOT NULL REFERENCES revisions, kind TEXT NOT NULL,
  handle TEXT, label TEXT NOT NULL,
  object_id TEXT REFERENCES engineering_objects,
  evidence_source TEXT NOT NULL REFERENCES sources, json_pointer TEXT NOT NULL,
  attributes_json TEXT NOT NULL
);
CREATE INDEX locator_idx ON nodes(project_id, revision_id, handle);
CREATE TABLE edges (
  edge_id TEXT PRIMARY KEY, source_node TEXT NOT NULL REFERENCES nodes,
  target_node TEXT NOT NULL REFERENCES nodes, predicate TEXT NOT NULL,
  evidence_status TEXT NOT NULL, impact_changes TEXT NOT NULL,
  evidence_source TEXT NOT NULL REFERENCES sources, json_pointer TEXT NOT NULL,
  attributes_json TEXT NOT NULL
);
CREATE TABLE quantities (
  quantity_id TEXT PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes,
  name TEXT NOT NULL, value REAL, unit TEXT NOT NULL, value_kind TEXT NOT NULL,
  engineering_total_eligible INTEGER NOT NULL DEFAULT 0 CHECK(engineering_total_eligible IN (0,1)),
  evidence_source TEXT NOT NULL REFERENCES sources, json_pointer TEXT NOT NULL,
  limitations TEXT NOT NULL
);
CREATE TABLE style_observations (
  observation_id TEXT PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes,
  profile_status TEXT NOT NULL, attributes_json TEXT NOT NULL,
  evidence_source TEXT NOT NULL REFERENCES sources, json_pointer TEXT NOT NULL
);
CREATE TABLE counterexamples (
  case_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
  status TEXT NOT NULL, incorrect_assertion TEXT NOT NULL,
  correct_handling TEXT NOT NULL, root_cause_verified INTEGER NOT NULL,
  evidence_json TEXT NOT NULL
);
