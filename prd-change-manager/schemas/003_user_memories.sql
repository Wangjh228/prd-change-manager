-- Active memory contains explicit user statements only, without trust states.
-- Preserve the old tables unchanged as historical evidence.
CREATE TABLE memory_revisions (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 entity_id TEXT NOT NULL REFERENCES entities(id),
 version INTEGER NOT NULL CHECK(version>0),
 payload TEXT NOT NULL,
 evidence TEXT NOT NULL,
 actor TEXT NOT NULL REFERENCES users(id),
 statement TEXT NOT NULL CHECK(length(trim(statement))>0),
 created_at TEXT NOT NULL,
 legacy_revision_id INTEGER UNIQUE REFERENCES entity_revisions(id),
 UNIQUE(entity_id,version)
);
INSERT INTO memory_revisions(entity_id,version,payload,evidence,actor,statement,created_at,legacy_revision_id)
 SELECT r.entity_id,r.version,r.payload,r.evidence,r.actor,r.reason,r.created_at,r.id
 FROM entity_revisions r JOIN entities e ON e.id=r.entity_id
 WHERE r.trust='confirmed' AND r.actor=e.user_id
 AND EXISTS(SELECT 1 FROM confirmations c WHERE c.entity_revision_id=r.id
            AND c.purpose='knowledge' AND c.decision='approved' AND c.actor=e.user_id);
CREATE INDEX memory_revision_lookup ON memory_revisions(entity_id,version DESC);
CREATE TRIGGER memory_no_update BEFORE UPDATE ON memory_revisions BEGIN SELECT RAISE(ABORT,'memory history is append-only'); END;
CREATE TRIGGER memory_no_delete BEFORE DELETE ON memory_revisions BEGIN SELECT RAISE(ABORT,'memory history is append-only'); END;
