CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE projects (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), name TEXT NOT NULL);
CREATE TABLE documents (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), external_id TEXT,
 title TEXT NOT NULL, current_revision TEXT, business_version TEXT, reviewed_revision TEXT,
 UNIQUE(project_id, external_id)
);
CREATE TABLE snapshots (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), revision TEXT NOT NULL,
 history_version_id TEXT, business_version TEXT, content TEXT NOT NULL, metadata TEXT NOT NULL,
 created_at TEXT NOT NULL, UNIQUE(document_id, revision)
);
-- Entity identity is stable; all knowledge changes append a revision.
CREATE TABLE entities (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('memory','requirement','relation')),
 user_id TEXT NOT NULL REFERENCES users(id), project_id TEXT REFERENCES projects(id),
 document_id TEXT REFERENCES documents(id), memory_key TEXT NOT NULL,
 CHECK(document_id IS NULL OR project_id IS NOT NULL)
);
CREATE UNIQUE INDEX entity_scope_key ON entities(kind,user_id,COALESCE(project_id,''),COALESCE(document_id,''),memory_key);
CREATE TABLE entity_revisions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL REFERENCES entities(id),
 version INTEGER NOT NULL CHECK(version>0), payload TEXT NOT NULL,
 origin TEXT NOT NULL CHECK(origin IN ('ai','document','user')),
 trust TEXT NOT NULL CHECK(trust IN ('inferred','unverified','confirmed')),
 evidence TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL,
 created_at TEXT NOT NULL, UNIQUE(entity_id,version)
);
CREATE TABLE requirement_relations (
 entity_id TEXT PRIMARY KEY REFERENCES entities(id),
 source_id TEXT NOT NULL REFERENCES entities(id), target_id TEXT NOT NULL REFERENCES entities(id),
 relation_type TEXT NOT NULL CHECK(relation_type IN ('depends_on','constrains','triggers','uses_data_from','conflicts_with','references')),
 CHECK(source_id<>target_id)
);
CREATE TABLE reviews (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 base_revision TEXT NOT NULL, target_revision TEXT NOT NULL, report TEXT NOT NULL,
 analysis_status TEXT NOT NULL CHECK(analysis_status IN ('pending','analyzed','failed')),
 created_at TEXT NOT NULL
);
CREATE TABLE changes (
 id TEXT PRIMARY KEY, review_id TEXT NOT NULL REFERENCES reviews(id),
 requirement_id TEXT REFERENCES entities(id), change_type TEXT NOT NULL,
 priority TEXT NOT NULL CHECK(priority IN ('P0','P1')), before_json TEXT NOT NULL,
 after_json TEXT NOT NULL, evidence TEXT NOT NULL, proposed_operation TEXT NOT NULL
);
CREATE TABLE impact_analyses (
 id TEXT PRIMARY KEY, change_id TEXT NOT NULL REFERENCES changes(id),
 requirement_id TEXT NOT NULL REFERENCES entities(id), conclusion TEXT NOT NULL
 CHECK(conclusion IN ('confirmed_impact','potential','none','insufficient')),
 reasoning TEXT NOT NULL, evidence TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE confirmations (
 id TEXT PRIMARY KEY, review_id TEXT REFERENCES reviews(id), change_id TEXT REFERENCES changes(id),
 entity_revision_id INTEGER REFERENCES entity_revisions(id),
 purpose TEXT NOT NULL CHECK(purpose IN ('knowledge','review','writeback')),
 decision TEXT NOT NULL CHECK(decision IN ('approved','rejected')), actor TEXT NOT NULL,
 statement TEXT NOT NULL, created_at TEXT NOT NULL,
 CHECK((purpose='knowledge' AND entity_revision_id IS NOT NULL AND review_id IS NULL AND change_id IS NULL)
 OR (purpose='review' AND review_id IS NOT NULL AND change_id IS NULL AND entity_revision_id IS NULL)
 OR (purpose='writeback' AND change_id IS NOT NULL AND review_id IS NULL AND entity_revision_id IS NULL))
);
CREATE TABLE writeback_attempts (
 id TEXT PRIMARY KEY, change_id TEXT NOT NULL REFERENCES changes(id),
 confirmation_id TEXT NOT NULL REFERENCES confirmations(id), expected_revision TEXT NOT NULL,
 observed_revision TEXT NOT NULL, result_revision TEXT, business_version TEXT,
 status TEXT NOT NULL CHECK(status IN ('pending','applied','failed')),
 verification TEXT, error TEXT, created_at TEXT NOT NULL
);
CREATE INDEX revision_lookup ON entity_revisions(entity_id,version DESC);
CREATE INDEX review_document ON reviews(document_id,created_at);
CREATE INDEX changes_review ON changes(review_id);
