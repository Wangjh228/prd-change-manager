import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.memory_manager import MemoryManager


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'memory.db'
        self.m = MemoryManager(self.path)
        self.m.add_user('u', '用户')
        self.m.add_user('other', '其他用户')
        self.m.add_project('p', 'u', '项目')
        self.m.add_project('q', 'u', '其他项目')
        self.m.add_document('d', 'p', 'PRD', 'fake-doc')
        self.m.add_document('e', 'q', '另一 PRD')

    def tearDown(self):
        self.m.close()
        self.tmp.cleanup()

    def req(self, key='R1', doc='d', project='p'):
        return self.m.remember('u', key, {'rule': '365天'}, statement='有效期采用365天', project_id=project, document_id=doc, kind='requirement', evidence={'section': '2.1'})

    def review(self):
        r = self.m.start_review('d', '10', '11')
        c = self.m.record_change(r, self.req(), 'rule_modified', 'P0', '365天', '180天', {'block': 'b1'}, {'replace': '180天'})
        return r, c

    def test_migration_reopen_preserves_data(self):
        eid = self.req()
        self.m.close()
        self.m = MemoryManager(self.path)
        self.assertEqual(len(self.m.history(eid)), 1)
        self.assertEqual(self.m.db.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], 4)
        self.assertEqual(self.m.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_upgrade_from_v1(self):
        path = Path(self.tmp.name) / 'v1.db'
        db = sqlite3.connect(path)
        sql = (Path(__file__).resolve().parents[1] / 'schemas/001_initial.sql').read_text(encoding='utf-8')
        db.executescript(sql)
        db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
        db.execute("INSERT INTO schema_migrations VALUES (1,'old')")
        db.execute("INSERT INTO users VALUES ('legacy','旧用户')")
        db.commit()
        db.close()
        with MemoryManager(path) as upgraded:
            self.assertEqual(upgraded._get('users', 'legacy')['name'], '旧用户')
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], 4)

    def test_future_schema_rejected(self):
        self.m.db.execute("INSERT INTO schema_migrations VALUES (99,'future')")
        with self.assertRaises(ValueError):
            MemoryManager(self.path)

    def test_v2_upgrade_keeps_user_decisions_and_archives_guesses(self):
        path = Path(self.tmp.name) / 'v2.db'
        with sqlite3.connect(path) as db:
            folder = Path(__file__).resolve().parents[1] / 'schemas'
            db.executescript((folder / '001_initial.sql').read_text(encoding='utf-8'))
            db.executescript((folder / '002_audit.sql').read_text(encoding='utf-8'))
            db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
            db.executemany('INSERT INTO schema_migrations VALUES (?,?)', [(1, 'old'), (2, 'old')])
            db.execute("INSERT INTO users VALUES ('u','旧用户')")
            for eid in ('chosen', 'guess'):
                db.execute("INSERT INTO entities VALUES (?,'memory','u',NULL,NULL,?)", (eid, eid))
            for rid, eid, version, payload, origin, trust, actor, reason in [
                (1, 'chosen', 1, '"blue"', 'ai', 'inferred', 'ai', 'guess'),
                (2, 'chosen', 2, '"blue"', 'ai', 'confirmed', 'u', '以后用蓝色'),
                (3, 'chosen', 3, '"red"', 'ai', 'inferred', 'ai', 'another guess'),
                (4, 'guess', 1, '"green"', 'user', 'unverified', 'user', 'ambiguous')]:
                db.execute('INSERT INTO entity_revisions VALUES (?,?,?,?,?,?,?,?,?,?)',
                           (rid, eid, version, payload, origin, trust, '{}', actor, reason, 'old'))
            db.execute("INSERT INTO confirmations(id,entity_revision_id,purpose,decision,actor,statement,created_at) VALUES ('confirm',2,'knowledge','approved','u','以后用蓝色','old')")
        db.close()
        with MemoryManager(path) as m:
            self.assertEqual(m.db.execute('SELECT count(*) FROM entity_revisions').fetchone()[0], 4)
            memories = m.recall('u')
            self.assertEqual(len(memories), 1)
            self.assertEqual(memories[0]['latest']['payload'], 'blue')
            self.assertNotIn('trust', memories[0]['latest'])
            self.assertEqual(m.history('guess'), [])
            self.assertEqual(m.remember('u', 'chosen', 'gray', statement='现在用灰色'), 'chosen')
            self.assertEqual([r['payload'] for r in m.history('chosen')], ['blue', 'gray'])
            self.assertEqual(m.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_user_memories_are_immediately_available_without_states(self):
        a = self.m.remember('u', 'format', '简洁', statement='以后简洁一点')
        b = self.m.remember('u', 'rule', '项目知识', project_id='p', statement='这个项目采用这条规则')
        self.req()
        self.assertEqual(self.m.recall('u')[0]['id'], a)
        self.assertEqual(self.m.recall('u', project_id='p')[0]['id'], b)
        self.assertNotIn('trust', self.m.history(b)[-1])
        self.assertNotIn('origin', self.m.history(b)[-1])
        self.assertEqual(self.m.recall('u', project_id='q'), [])

    def test_user_correction_preserves_history_without_confirmation(self):
        eid = self.req()
        self.m.correct(eid, {'rule': '180天'}, 'u', '纠正为180天', 1)
        rows = self.m.history(eid)
        self.assertEqual([r['version'] for r in rows], [1, 2])
        self.assertEqual(rows[0]['payload']['rule'], '365天')
        self.assertEqual(rows[-1]['evidence']['revises'], rows[-2]['id'])
        self.assertEqual(self.m.recall('u', project_id='p', document_id='d')[0]['latest']['payload']['rule'], '180天')
        self.assertEqual(self.m.db.execute('SELECT count(*) FROM confirmations').fetchone()[0], 0)

    def test_stale_and_unauthorized_correction(self):
        eid = self.req()
        for actor, statement, version in [('other', '确认', 1), ('u', '', 1), ('u', '确认', 9)]:
            with self.assertRaises(ValueError):
                self.m.correct(eid, 'new', actor, statement, version)
        self.assertEqual(len(self.m.history(eid)), 1)

    def test_cross_scope_rejected(self):
        for kwargs in [dict(project_id='p', document_id='e'), dict(project_id='p')]:
            with self.assertRaises(ValueError):
                self.m.remember('other', 'x', 'bad', statement='规则', **kwargs)
        with self.assertRaises(ValueError):
            self.m.remember('u', 'x', 'bad', statement='规则', document_id='d')

    def test_relations_and_rollback(self):
        a, b = self.req(), self.req('R2')
        relation = self.m.add_relation(a, b, 'depends_on', {'section': '3'}, actor='u', statement='R1依赖R2')
        self.assertEqual(self.m.history(relation)[0]['statement'], 'R1依赖R2')
        other = self.req('Q1', 'e', 'q')
        with self.assertRaises(ValueError):
            self.m.add_relation(a, other, 'depends_on', {}, actor='u', statement='依赖')
        count = self.m.db.execute('SELECT count(*) FROM entities').fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.m.add_relation(a, b, 'invalid', {}, actor='u', statement='依赖')
        self.assertEqual(self.m.db.execute('SELECT count(*) FROM entities').fetchone()[0], count)

    def test_snapshot_version_separation_and_immutability(self):
        sid = self.m.save_snapshot('d', '11', '正文', history_version_id='history-77', business_version='V1.0')
        snap = self.m._get('snapshots', sid)
        self.assertEqual(snap['revision'], '11')
        self.assertEqual(snap['history_version_id'], 'history-77')
        self.assertIsNone(self.m._get('documents', 'd')['business_version'])
        with self.assertRaises(sqlite3.IntegrityError):
            self.m.save_snapshot('d', '11', '冲突正文')
        with self.assertRaises(sqlite3.IntegrityError):
            self.m.db.execute('DELETE FROM snapshots')

    def test_analysis_confirmation_writeback_independent(self):
        r, c = self.review()
        self.m.finish_analysis(r, '分析报告')
        self.assertEqual(self.m.review_state(r), {'analysis': 'analyzed', 'confirmation': 'pending', 'writebacks': []})
        self.m.decide(r, 'review', 'u', '确认报告')
        self.assertEqual(self.m.review_state(r)['confirmation'], 'approved')
        self.assertEqual(self.m._get('documents', 'd')['reviewed_revision'], '11')
        with self.assertRaises(ValueError):
            self.m.start_writeback(c, '11')
        self.m.decide(c, 'writeback', 'u', '只授权该操作')
        with self.assertRaises(ValueError):
            self.m.start_writeback(c, '12')
        a = self.m.start_writeback(c, '11')
        with self.assertRaises(ValueError):
            self.m.finish_writeback(a, verified=True)
        self.assertEqual(self.m._get('writeback_attempts', a)['status'], 'pending')
        self.m.finish_writeback(a, verified=True, result_revision='12', verification={'readback': 'matched'}, business_version='V1.1')
        self.assertEqual(self.m._get('documents', 'd')['current_revision'], '12')
        self.assertEqual(self.m.review_state(r)['writebacks'][0]['status'], 'applied')
        with self.assertRaises(ValueError):
            self.m.start_writeback(c, '11')

    def test_rejection_failure_and_retry(self):
        r, c = self.review()
        self.m.finish_analysis(r, '报告')
        self.m.decide(c, 'writeback', 'u', '授权')
        self.m.decide(c, 'writeback', 'u', '撤销', approved=False)
        with self.assertRaises(ValueError):
            self.m.start_writeback(c, '11')
        self.m.decide(c, 'writeback', 'u', '重新授权')
        a = self.m.start_writeback(c, '11')
        self.m.finish_writeback(a, error='外部执行失败', verification={'not_applied': True, 'readback': '原文与修订号均未变化'})
        self.assertIsNone(self.m._get('documents', 'd')['current_revision'])
        self.assertEqual(self.m.review_state(r)['confirmation'], 'pending')
        self.m.start_writeback(c, '11')
        with self.assertRaises(ValueError):
            self.m.start_writeback(c, '11')

    def test_partial_approval(self):
        r, c = self.review()
        c2 = self.m.record_change(r, None, 'version', 'P1', None, 'V1.1', {}, {'version': 'V1.1'})
        self.m.finish_analysis(r, '报告')
        self.m.decide(c, 'writeback', 'u', '只批准第一项')
        with self.assertRaises(ValueError):
            self.m.start_writeback(c2, '11')

    def test_impacts_and_closed_analysis(self):
        r, c = self.review()
        other = self.req('R2')
        self.m.record_impact(c, other, 'potential', '有效期可能影响关闭时间', {'section': '4'})
        with self.assertRaises(ValueError):
            self.m.record_impact(c, self.req('Q', 'e', 'q'), 'potential', 'bad', {})
        self.m.finish_analysis(r, '报告')
        with self.assertRaises(ValueError):
            self.m.record_impact(c, other, 'none', '修改', {})
        with self.assertRaises(ValueError):
            self.m.finish_analysis(r, '覆盖')

    def test_failed_analysis_not_approvable(self):
        r, c = self.review()
        self.m.finish_analysis(r, '失败', failed=True)
        with self.assertRaises(ValueError):
            self.m.decide(r, 'review', 'u', '确认')

    def test_history_append_only_and_foreign_keys(self):
        eid = self.req()
        self.m.correct(eid, 'new', 'u', '改成new', 1)
        r, c = self.review()
        self.m.finish_analysis(r, '报告')
        self.m.decide(c, 'writeback', 'u', '授权该项')
        for table in ['memory_revisions', 'confirmations']:
            with self.assertRaises(sqlite3.IntegrityError):
                self.m.db.execute(f'DELETE FROM {table}')
        with self.assertRaises(sqlite3.IntegrityError):
            self.m.add_document('bad', 'missing', '无项目')

    def test_serialization_error_rolls_back(self):
        with self.assertRaises(TypeError):
            self.m.remember('u', 'invalid', object(), statement='记住这个')
        self.assertEqual(self.m.recall('u'), [])

    def test_missing_user_statement_and_ai_origin_rejected(self):
        for statement in ['', '   ', None]:
            with self.assertRaises(ValueError):
                self.m.remember('u', 'x', 'guess', statement=statement)
        with self.assertRaises(TypeError):
            self.m.remember('u', 'x', 'guess', origin='ai', statement='guess')
        self.assertEqual(self.m.recall('u'), [])

    def test_memory_optimistic_update(self):
        eid = self.req()
        with self.assertRaises(ValueError):
            self.m.remember('u', 'R1', 'bad', statement='改规则', project_id='p', document_id='d',
                            kind='requirement', expected_version=9)
        self.assertEqual(len(self.m.history(eid)), 1)

    def multi_review(self):
        r, first = self.review()
        second = self.m.record_change(r, None, 'body', 'P1', 'old', 'new', {}, {'block': 'second'})
        third = self.m.record_change(r, None, 'log', 'P1', None, 'log', {}, {'append': 'log'})
        self.m.finish_analysis(r, '三项方案')
        for change in (first, second, third):
            self.m.decide(change, 'writeback', 'u', '按三项清单全部执行')
        return r, (first, second, third)

    def apply(self, change, before, after):
        a = self.m.start_writeback(change, before)
        self.m.finish_writeback(a, verified=True, result_revision=after, verification={'readback': 'matched'})
        return a

    def test_three_step_writeback_follows_verified_revision_chain(self):
        review, changes = self.multi_review()
        first = self.apply(changes[0], '11', '12')
        with self.assertRaises(ValueError):
            self.m.start_writeback(changes[1], '11')
        second = self.apply(changes[1], '12', '13')
        third = self.apply(changes[2], '13', '14')
        rows = self.m.review_state(review)['writebacks']
        self.assertEqual([r['expected_revision'] for r in rows], ['11', '12', '13'])
        self.assertEqual([r['predecessor_id'] for r in rows], [None, first, second])
        self.assertEqual(rows[-1]['id'], third)
        self.assertIsNone(self.m._get('documents', 'd')['reviewed_revision'])
        self.assertEqual(self.m.db.execute('SELECT count(*) FROM confirmations').fetchone()[0], 3)

    def test_unknown_external_revision_blocks_remaining_operations(self):
        _, changes = self.multi_review()
        self.apply(changes[0], '11', '12')
        with self.assertRaises(ValueError):
            self.m.start_writeback(changes[1], '99')

    def test_pending_step_blocks_another_connection(self):
        _, changes = self.multi_review()
        self.m.start_writeback(changes[0], '11')
        with MemoryManager(self.path) as other:
            with self.assertRaises(ValueError):
                other.start_writeback(changes[1], '11')

    def test_ambiguous_failure_blocks_retry_and_remaining_steps(self):
        _, changes = self.multi_review()
        a = self.m.start_writeback(changes[0], '11')
        self.m.finish_writeback(a, error='timeout; remote effect unknown')
        for change in changes[:2]:
            with self.assertRaises(ValueError):
                self.m.start_writeback(change, '11')

    def test_revision_streams_for_body_and_workbook_are_separate(self):
        r, docchange = self.review()
        sheet1 = self.m.record_change(r, None, 'table', 'P1', 'a', 'b', {}, {'cell': 'A1'},
                                     resource_key='spreadsheet:example', target_revision='70')
        sheet2 = self.m.record_change(r, None, 'table', 'P1', 'c', 'd', {}, {'cell': 'B1'},
                                     resource_key='spreadsheet:example', target_revision='70')
        self.m.finish_analysis(r, '正文和表格')
        for change in (docchange, sheet1, sheet2):
            self.m.decide(change, 'writeback', 'u', '批准清单')
        self.apply(docchange, '11', '12')
        a = self.apply(sheet1, '70', '71')
        b = self.apply(sheet2, '71', '72')
        self.assertEqual(self.m._get('documents', 'd')['current_revision'], '12')
        self.assertIsNone(self.m._get('writeback_attempts', a)['predecessor_id'])
        self.assertEqual(self.m._get('writeback_attempts', b)['predecessor_id'], a)

    def test_resource_baseline_must_be_explicit_and_consistent(self):
        r, _ = self.review()
        with self.assertRaises(ValueError):
            self.m.record_change(r, None, 'x', 'P1', None, None, {}, {}, resource_key='spreadsheet:x')
        self.m.record_change(r, None, 'x', 'P1', None, None, {}, {}, resource_key='spreadsheet:x', target_revision='7')
        with self.assertRaises(ValueError):
            self.m.record_change(r, None, 'x', 'P1', None, None, {}, {}, resource_key='spreadsheet:x', target_revision='8')

    def test_previous_review_cannot_supply_revision_to_new_review(self):
        _, changes = self.multi_review()
        self.apply(changes[0], '11', '12')
        r = self.m.start_review('d', '10', '11')
        change = self.m.record_change(r, None, 'x', 'P1', None, 'x', {}, {})
        self.m.finish_analysis(r, '另一次旧方案')
        self.m.decide(change, 'writeback', 'u', '批准')
        with self.assertRaises(ValueError):
            self.m.start_writeback(change, '12')

    def test_chain_preserves_partial_approval_and_revocation(self):
        review, changes = self.multi_review()
        self.apply(changes[0], '11', '12')
        self.m.decide(changes[1], 'writeback', 'u', '撤销第二项', approved=False)
        with self.assertRaises(ValueError):
            self.m.start_writeback(changes[1], '12')
        self.apply(changes[2], '12', '13')
        self.assertEqual(len(self.m.review_state(review)['writebacks']), 2)


if __name__ == '__main__':
    unittest.main()
