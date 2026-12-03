"""User-stated memory and revision-aware writeback records.

No AI calls, document parsing, network operations or implicit approvals occur here.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


class MemoryManager:
    def __init__(self, database):
        self.db = sqlite3.connect(str(database), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA busy_timeout=5000')
        try:
            self.migrate()
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def migrate(self):
        """Apply numbered SQL files atomically; never reset an existing database."""
        files = sorted((Path(__file__).resolve().parents[1] / 'schemas').glob('[0-9]*.sql'))
        with self.transaction():
            self.db.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
            versions = {r[0] for r in self.db.execute('SELECT version FROM schema_migrations')}
            known = {int(f.name.split('_')[0]) for f in files}
            if versions - known:
                raise ValueError('Database contains unsupported migrations')
            for file in files:
                version = int(file.name.split('_')[0])
                if version in versions:
                    continue
                statement = ''
                for line in file.read_text(encoding='utf-8').splitlines(True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        self.db.execute(statement)
                        statement = ''
                if statement.strip():
                    raise ValueError(f'Incomplete migration: {file.name}')
                self.db.execute('INSERT INTO schema_migrations VALUES (?,?)', (version, now()))

    def _insert(self, table, **values):
        # Table/column names are internal constants, values are always bound.
        self.db.execute(f'INSERT INTO {table} ({",".join(values)}) VALUES ({",".join("?" for _ in values)})', tuple(values.values()))
        return values.get('id')

    def _get(self, table, identifier):
        row = self.db.execute(f'SELECT * FROM {table} WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError(f'Unknown {table}: {identifier}')
        return dict(row)

    def add_user(self, user_id, name):
        return self._insert('users', id=user_id, name=name)

    def add_project(self, project_id, user_id, name):
        return self._insert('projects', id=project_id, user_id=user_id, name=name)

    def add_document(self, document_id, project_id, title, external_id=None):
        return self._insert('documents', id=document_id, project_id=project_id, title=title, external_id=external_id)

    def _scope(self, user_id, project_id, document_id):
        self._get('users', user_id)
        if project_id and self._get('projects', project_id)['user_id'] != user_id:
            raise ValueError('Project belongs to a different user')
        if document_id and (not project_id or self._get('documents', document_id)['project_id'] != project_id):
            raise ValueError('Document belongs to a different project')

    def remember(self, user_id, key, payload, *, statement, project_id=None, document_id=None,
                 evidence=None, kind='memory', expected_version=None):
        """Save an explicit user rule/decision directly; no confirmation stage."""
        if not isinstance(statement, str) or not statement.strip():
            raise ValueError('An explicit user statement is required')
        if kind not in ('memory', 'requirement'):
            raise ValueError('Invalid kind; use add_relation for relations')
        if not key or (kind == 'requirement' and not document_id):
            raise ValueError('A key and requirement document scope are required')
        with self.transaction():
            self._scope(user_id, project_id, document_id)
            row = self.db.execute('SELECT id FROM entities WHERE kind=? AND user_id=? AND project_id IS ? AND document_id IS ? AND memory_key=?',
                                  (kind, user_id, project_id, document_id, key)).fetchone()
            eid = row[0] if row else uuid4().hex
            previous = self.history(eid) if row else []
            version = previous[-1]['version'] if previous else 0
            if expected_version is not None and expected_version != version:
                raise ValueError('Stale memory update')
            if not row:
                self._insert('entities', id=eid, kind=kind, user_id=user_id, project_id=project_id, document_id=document_id, memory_key=key)
            self._append(eid, payload, evidence, user_id, statement)
            return eid

    def _append(self, eid, payload, evidence, actor, statement):
        version = self.db.execute('SELECT COALESCE(MAX(version),0)+1 FROM memory_revisions WHERE entity_id=?', (eid,)).fetchone()[0]
        self._insert('memory_revisions', entity_id=eid, version=version, payload=encode(payload),
                     evidence=encode(evidence), actor=actor, statement=statement, created_at=now())
        return self.db.execute('SELECT last_insert_rowid()').fetchone()[0]

    def history(self, entity_id):
        self._get('entities', entity_id)
        rows = [dict(r) for r in self.db.execute('SELECT * FROM memory_revisions WHERE entity_id=? ORDER BY version', (entity_id,))]
        for row in rows:
            row['payload'] = json.loads(row['payload'])
            row['evidence'] = json.loads(row['evidence'])
        return rows

    def recall(self, user_id, *, project_id=None, document_id=None):
        """Exact scope lookup; no implicit cross-project or parent-scope merging."""
        self._scope(user_id, project_id, document_id)
        result = []
        for row in self.db.execute('SELECT * FROM entities WHERE user_id=? AND project_id IS ? AND document_id IS ?', (user_id, project_id, document_id)):
            history = self.history(row['id'])
            if history:
                result.append({**dict(row), 'latest': history[-1]})
        return result

    def _actor(self, entity_id, actor, statement):
        if not isinstance(statement, str) or not statement.strip() or self._get('entities', entity_id)['user_id'] != actor:
            raise ValueError('Explicit statement from owning user required')

    def correct(self, entity_id, payload, actor, statement, expected_version):
        with self.transaction():
            self._actor(entity_id, actor, statement)
            history = self.history(entity_id)
            if not history:
                raise ValueError('No user-stated memory exists for this entity')
            old = history[-1]
            if old['version'] != expected_version:
                raise ValueError('Stale correction')
            self._append(entity_id, payload, {'revises': old['id']}, actor, statement)

    def add_relation(self, source_id, target_id, relation_type, evidence, *, actor, statement):
        with self.transaction():
            a, b = self._get('entities', source_id), self._get('entities', target_id)
            if a['kind'] != 'requirement' or b['kind'] != 'requirement' or a['project_id'] != b['project_id']:
                raise ValueError('Relations require requirements in the same project')
            self._actor(source_id, actor, statement)
            self._actor(target_id, actor, statement)
            eid = uuid4().hex
            self._insert('entities', id=eid, kind='relation', user_id=a['user_id'], project_id=a['project_id'], document_id=None, memory_key=eid)
            self._insert('requirement_relations', entity_id=eid, source_id=source_id, target_id=target_id, relation_type=relation_type)
            self._append(eid, {'description': relation_type}, evidence, actor, statement)
            return eid

    def save_snapshot(self, document_id, revision, content, *, history_version_id=None, business_version=None, metadata=None):
        with self.transaction():
            sid = self._insert('snapshots', id=uuid4().hex, document_id=document_id, revision=revision, history_version_id=history_version_id,
                               business_version=business_version, content=content, metadata=encode(metadata), created_at=now())
            self.db.execute('UPDATE documents SET current_revision=? WHERE id=?', (revision, document_id))
            return sid

    def start_review(self, document_id, base_revision, target_revision):
        return self._insert('reviews', id=uuid4().hex, document_id=document_id, base_revision=base_revision,
                            target_revision=target_revision, report='', analysis_status='pending', created_at=now())

    def finish_analysis(self, review_id, report, *, failed=False):
        with self.transaction():
            if self._get('reviews', review_id)['analysis_status'] != 'pending':
                raise ValueError('Completed analyses are immutable; start a new review')
            self.db.execute('UPDATE reviews SET report=?,analysis_status=? WHERE id=?', (report, 'failed' if failed else 'analyzed', review_id))

    def _requirement_in_review(self, review_id, requirement_id):
        review = self._get('reviews', review_id)
        doc = self._get('documents', review['document_id'])
        req = self._get('entities', requirement_id)
        if req['kind'] != 'requirement' or req['project_id'] != doc['project_id']:
            raise ValueError('Requirement outside review project')

    def record_change(self, review_id, requirement_id, change_type, priority, before, after, evidence, proposed_operation,
                      *, resource_key='document', target_revision=None):
        with self.transaction():
            review = self._get('reviews', review_id)
            if review['analysis_status'] != 'pending':
                raise ValueError('Cannot alter completed analysis')
            if not resource_key or not resource_key.strip():
                raise ValueError('A revision resource key is required')
            if resource_key == 'document':
                if target_revision is not None and str(target_revision) != review['target_revision']:
                    raise ValueError('Document baseline must match review target')
                target_revision = review['target_revision']
            elif target_revision is None or not str(target_revision).strip():
                raise ValueError('Non-document resources require their own baseline revision')
            target_revision = str(target_revision)
            existing = self.db.execute('SELECT target_revision FROM changes WHERE review_id=? AND resource_key=? LIMIT 1',
                                       (review_id, resource_key)).fetchone()
            if existing and existing[0] != target_revision:
                raise ValueError('Inconsistent baseline for the same resource')
            if requirement_id:
                self._requirement_in_review(review_id, requirement_id)
                if self._get('entities', requirement_id)['document_id'] != self._get('reviews', review_id)['document_id']:
                    raise ValueError('Changed requirement must belong to the reviewed document')
            return self._insert('changes', id=uuid4().hex, review_id=review_id, requirement_id=requirement_id,
                                change_type=change_type, priority=priority, before_json=encode(before), after_json=encode(after),
                                evidence=encode(evidence), proposed_operation=encode(proposed_operation),
                                resource_key=resource_key, target_revision=target_revision)

    def record_impact(self, change_id, requirement_id, conclusion, reasoning, evidence):
        with self.transaction():
            change = self._get('changes', change_id)
            self._requirement_in_review(change['review_id'], requirement_id)
            if self._get('reviews', change['review_id'])['analysis_status'] != 'pending':
                raise ValueError('Cannot alter completed analysis')
            return self._insert('impact_analyses', id=uuid4().hex, change_id=change_id, requirement_id=requirement_id,
                                conclusion=conclusion, reasoning=reasoning, evidence=encode(evidence), created_at=now())

    def decide(self, target_id, purpose, actor, statement, *, approved=True):
        if purpose not in ('review', 'writeback') or not statement.strip():
            raise ValueError('Explicit review/writeback decision required')
        with self.transaction():
            review = self._get('reviews', target_id if purpose == 'review' else self._get('changes', target_id)['review_id'])
            doc = self._get('documents', review['document_id'])
            if self._get('projects', doc['project_id'])['user_id'] != actor or review['analysis_status'] != 'analyzed':
                raise ValueError('Analyzed report and owning user required')
            cid = self._insert('confirmations', id=uuid4().hex, **{('review_id' if purpose == 'review' else 'change_id'): target_id},
                               purpose=purpose, decision='approved' if approved else 'rejected', actor=actor, statement=statement, created_at=now())
            if purpose == 'review' and approved:
                self.db.execute('UPDATE documents SET reviewed_revision=? WHERE id=?', (review['target_revision'], doc['id']))
            return cid

    def _decision(self, column, target_id, purpose):
        row = self.db.execute(f'SELECT * FROM confirmations WHERE {column}=? AND purpose=? ORDER BY rowid DESC LIMIT 1', (target_id, purpose)).fetchone()
        return dict(row) if row else None

    def start_writeback(self, change_id, observed_revision):
        """Record an external attempt only; this method never edits a document."""
        with self.transaction():
            change = self._get('changes', change_id)
            review = self._get('reviews', change['review_id'])
            approval = self._decision('change_id', change_id, 'writeback')
            if not approval or approval['decision'] != 'approved':
                raise ValueError('Explicit operation-specific writeback approval required')
            if self.db.execute("SELECT 1 FROM writeback_attempts WHERE change_id=? AND status IN ('pending','applied')", (change_id,)).fetchone():
                raise ValueError('Writeback already pending or applied')
            resource = change['resource_key']
            pending = self.db.execute('''SELECT 1 FROM writeback_attempts w
                JOIN changes c ON c.id=w.change_id JOIN reviews r ON r.id=c.review_id
                WHERE w.resource_key=? AND w.status='pending'
                AND (? <> 'document' OR r.document_id=?) ''',
                (resource, resource, review['document_id'])).fetchone()
            if pending:
                raise ValueError('Another writeback on this resource is pending')
            steps = [dict(row) for row in self.db.execute('''SELECT w.* FROM writeback_attempts w
                JOIN changes c ON c.id=w.change_id WHERE c.review_id=? AND w.resource_key=? ORDER BY w.rowid''',
                (review['id'], resource))]
            applied = [step for step in steps if step['status'] == 'applied']
            previous = applied[-1] if applied else None
            expected = previous['result_revision'] if previous else change['target_revision']
            # Failed requests may have applied remotely. An explicit readback proving
            # no write occurred is required before any retry or remaining step.
            for step in steps:
                if step['status'] == 'failed':
                    proof = json.loads(step['verification'] or 'null')
                    if not isinstance(proof, dict) or proof.get('not_applied') is not True or not proof.get('readback'):
                        raise ValueError('Uncertain failed writeback; inspect remote result before continuing')
            observed_revision = str(observed_revision)
            if observed_revision != expected:
                raise ValueError('Revision conflict; observed revision differs from the last verified step')
            return self._insert('writeback_attempts', id=uuid4().hex, change_id=change_id, confirmation_id=approval['id'],
                                expected_revision=expected, observed_revision=observed_revision, status='pending', created_at=now(),
                                resource_key=resource, predecessor_id=previous['id'] if previous else None)

    def finish_writeback(self, attempt_id, *, verified=False, result_revision=None, verification=None, error=None, business_version=None):
        with self.transaction():
            attempt = self._get('writeback_attempts', attempt_id)
            if attempt['status'] != 'pending':
                raise ValueError('Attempt already finalized')
            if verified and (not result_revision or not verification or error):
                raise ValueError('Successful writeback requires revision and verification evidence')
            if verified:
                result_revision = str(result_revision)
            self.db.execute('UPDATE writeback_attempts SET status=?,result_revision=?,verification=?,error=?,business_version=? WHERE id=?',
                            ('applied' if verified else 'failed', result_revision, encode(verification), error, business_version, attempt_id))
            if verified:
                review = self._get('reviews', self._get('changes', attempt['change_id'])['review_id'])
                if attempt['resource_key'] == 'document':
                    self.db.execute('UPDATE documents SET current_revision=?,business_version=COALESCE(?,business_version) WHERE id=?',
                                    (result_revision, business_version, review['document_id']))
                elif business_version is not None:
                    self.db.execute('UPDATE documents SET business_version=? WHERE id=?', (business_version, review['document_id']))

    def review_state(self, review_id):
        review = self._get('reviews', review_id)
        decision = self._decision('review_id', review_id, 'review')
        return {'analysis': review['analysis_status'], 'confirmation': decision['decision'] if decision else 'pending',
                'writebacks': [dict(r) for r in self.db.execute('SELECT w.* FROM writeback_attempts w JOIN changes c ON c.id=w.change_id WHERE c.review_id=? ORDER BY w.rowid', (review_id,))]}


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Initialize or migrate a local PRD memory database')
    parser.add_argument('database', type=Path, help='Database file; parent directory must exist')
    args = parser.parse_args()
    with MemoryManager(args.database) as manager:
        print('SQLite memory ready; schema version:', manager.db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0])
