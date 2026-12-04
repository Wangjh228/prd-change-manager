"""Explicitly authorized append/read/delete test. Never run implicitly."""
import argparse
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', required=True, type=Path)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--doc', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--authorized-append-and-delete', action='store_true', required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    cli = args.cli.resolve()
    audit = {'started_at': datetime.now(timezone.utc).isoformat(), 'doc': args.doc,
             'profile': args.profile, 'status': 'started', 'test_block_id': None}

    def save_audit():
        (args.output / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')

    def call(stage, *command):
        process = subprocess.run([str(cli), '--profile', args.profile, *command],
                                 capture_output=True, encoding='utf-8', timeout=90)
        (args.output / (stage + '.stdout.json')).write_text(process.stdout, encoding='utf-8')
        (args.output / (stage + '.stderr.txt')).write_text(process.stderr, encoding='utf-8')
        if process.returncode != 0:
            raise RuntimeError(f'{stage} failed (exit {process.returncode}); see saved response')
        result = json.loads(process.stdout)
        if result.get('ok') is not True:
            raise RuntimeError(f'{stage} did not return ok=true')
        return result

    def fetch(stage):
        result = call(stage, 'docs', '+fetch', '--doc', args.doc, '--as', 'user', '--detail', 'with-ids')
        return result['data']['document']

    def write(stage, revision, *operation):
        result = call(stage, 'docs', '+update', '--doc', args.doc, '--as', 'user',
                      '--revision-id', str(revision), *operation)
        data = result.get('data', {})
        if data.get('result') != 'success' or data.get('warnings'):
            raise RuntimeError(f'{stage}: non-success or warnings; inspect response before continuing')
        return data

    try:
        before = fetch('01_before')
        content = before['content']
        if 'API 写入测试' in content:
            raise RuntimeError('Test text already exists; no write attempted')
        audit['before_revision'] = before['revision_id']
        save_audit()
        write('02_append', before['revision_id'], '--command', 'append', '--content', '<p>API 写入测试</p>')
        audit['status'] = 'appended_unverified'
        save_audit()
        after = fetch('03_verify_append')
        matches = list(re.finditer(r'<p\b[^>]*\bid="([^"]+)"[^>]*>API 写入测试</p>', after['content']))
        if len(matches) != 1:
            raise RuntimeError('Cannot uniquely identify inserted test block; automatic deletion stopped')
        match = matches[0]
        audit['test_block_id'] = match.group(1)
        audit['append_revision'] = after['revision_id']
        audit['append_preserved_original'] = (after['content'][:match.start()] + after['content'][match.end():]) == content
        audit['status'] = 'append_verified'
        save_audit()
        # The only deletable block is freshly observed and exactly matches the authorized text.
        write('04_delete', after['revision_id'], '--command', 'block_delete', '--block-id', match.group(1))
        audit['status'] = 'deleted_unverified'
        save_audit()
        final = fetch('05_verify_delete')
        audit['final_revision'] = final['revision_id']
        audit['test_text_removed'] = 'API 写入测试' not in final['content']
        audit['original_content_restored'] = final['content'] == content
        audit['status'] = 'verified' if (audit['test_text_removed'] and audit['original_content_restored']
                                         and audit['append_preserved_original']) else 'verification_mismatch'
        save_audit()
        print(json.dumps(audit, ensure_ascii=False))
        if audit['status'] != 'verified':
            raise RuntimeError('Final content differs; inspect evidence, do not overwrite the document')
    except BaseException as exc:
        audit['error'] = str(exc)
        save_audit()
        raise


if __name__ == '__main__':
    main()
