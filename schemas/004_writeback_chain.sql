-- Each revision stream has its own starting revision and execution chain.
ALTER TABLE changes ADD COLUMN resource_key TEXT NOT NULL DEFAULT 'document';
ALTER TABLE changes ADD COLUMN target_revision TEXT;
UPDATE changes SET target_revision=(SELECT target_revision FROM reviews WHERE reviews.id=changes.review_id);
ALTER TABLE writeback_attempts ADD COLUMN resource_key TEXT NOT NULL DEFAULT 'document';
ALTER TABLE writeback_attempts ADD COLUMN predecessor_id TEXT REFERENCES writeback_attempts(id);
CREATE INDEX change_resource ON changes(review_id,resource_key);
CREATE INDEX writeback_resource ON writeback_attempts(resource_key,status);
