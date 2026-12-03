-- Enforce append-only knowledge and decision history, including direct SQL writes.
CREATE TRIGGER revision_no_update BEFORE UPDATE ON entity_revisions BEGIN SELECT RAISE(ABORT,'revisions are append-only'); END;
CREATE TRIGGER revision_no_delete BEFORE DELETE ON entity_revisions BEGIN SELECT RAISE(ABORT,'revisions are append-only'); END;
CREATE TRIGGER confirmation_no_update BEFORE UPDATE ON confirmations BEGIN SELECT RAISE(ABORT,'confirmations are append-only'); END;
CREATE TRIGGER confirmation_no_delete BEFORE DELETE ON confirmations BEGIN SELECT RAISE(ABORT,'confirmations are append-only'); END;
CREATE TRIGGER snapshot_no_update BEFORE UPDATE ON snapshots BEGIN SELECT RAISE(ABORT,'snapshots are immutable'); END;
CREATE TRIGGER snapshot_no_delete BEFORE DELETE ON snapshots BEGIN SELECT RAISE(ABORT,'snapshots are immutable'); END;
