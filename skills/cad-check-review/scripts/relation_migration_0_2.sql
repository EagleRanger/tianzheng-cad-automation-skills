CREATE TABLE relation_schema_migrations (
  version TEXT PRIMARY KEY CHECK(version = '0.2'),
  source_version TEXT NOT NULL CHECK(source_version = '0.1'),
  source_file_sha256 TEXT NOT NULL CHECK(length(source_file_sha256) = 64),
  source_rows_sha256 TEXT NOT NULL CHECK(length(source_rows_sha256) = 64),
  migration_sql_sha256 TEXT NOT NULL CHECK(length(migration_sql_sha256) = 64)
);

CREATE INDEX relation_nodes_object_scope
  ON nodes(project_id, revision_id, object_id) WHERE object_id IS NOT NULL;
CREATE INDEX relation_quantities_measure ON quantities(node_id, name, unit);
CREATE INDEX relation_edges_display ON edges(source_node, predicate, target_node)
  WHERE predicate IN ('projection_candidate', 'located_in', 'printed_window');

CREATE VIEW relation_object_observations AS
  SELECT n.project_id, n.revision_id, n.node_id, n.handle, n.object_id,
         o.object_type, o.identity_status, o.physical_count_eligible
  FROM nodes n JOIN engineering_objects o ON o.object_id = n.object_id
  WHERE o.project_id = n.project_id;

CREATE VIEW relation_display_occurrences AS
  SELECT DISTINCT n.project_id, n.revision_id, n.object_id,
         e.predicate, t.node_id AS display_node_id
  FROM relation_object_observations n
  JOIN edges e ON e.source_node = n.node_id
  JOIN nodes t ON t.node_id = e.target_node
  WHERE n.project_id = t.project_id AND n.revision_id = t.revision_id
    AND ((e.predicate = 'projection_candidate' AND t.kind = 'AcDbViewport')
      OR (e.predicate IN ('located_in', 'printed_window') AND t.kind = 'sheet'));
