import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify

ROOT = Path(__file__).resolve().parents[1]
CODE = "a = 1\nb = 2\nc = 3\n"


class VerificationTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.log = self.root / 'AGENT_LOG.md'
        self.source = self.root / 'src.py'
        self.source.write_text(CODE)
        self.task()

    def task(self, marker='~', description='Build feature', metadata=''):
        (self.root / 'TASKS.md').write_text(
            f'- [{marker}] 1.1 {description} `src.py:1-3`\n{metadata}')

    def event(self, status, refs=(), tid='1.1'):
        with self.log.open('a') as f:
            f.write(f'\n---\n## 2026-01-01T00:00:00Z | agent | Task {tid}\n'
                    f'**Status**: {status}\n')
            for ref in refs:
                f.write(f'- {ref}\n')

    def cli(self, *args, expected=0):
        run = subprocess.run([sys.executable, str(ROOT / 'verify.py'), *args],
                             cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
        return run.stdout

    def complete(self):
        self.cli('1.1')
        self.task('x')
        self.event('COMPLETED')

    def test_restart_requires_new_claim(self):
        self.event('CLAIM', ['src.py:1-3'])
        self.cli('1.1')
        self.event('STARTED')
        self.cli('1.1', expected=1)
        self.assertIn('**Status**: FAILED', self.log.read_text().split('---')[-1])

    def test_empty_claim_cannot_borrow_previous_files(self):
        self.event('CLAIM', ['src.py:1-3'])
        self.event('CLAIM')
        self.cli('1.1', expected=1)

    def test_new_claim_supersedes_deleted_file(self):
        self.event('CLAIM', ['gone.py:1-3'])
        self.event('CLAIM', ['src.py:1-3'])
        self.cli('1.1')

    def test_claim_cannot_replace_declared_target(self):
        (self.root / 'old.py').write_text(CODE)
        self.source.write_text('def f():\n    pass\n# end\n')
        self.event('CLAIM', ['old.py:1-3'])
        self.cli('1.1', expected=1)

    def test_all_files_in_current_claim_are_checked(self):
        self.event('CLAIM', ['src.py:1-3', 'missing.py:1-3'])
        self.cli('1.1', expected=1)

    def test_completed_audit_is_read_only_and_task_scoped(self):
        self.complete()
        self.event('STARTED', tid='2')
        (self.root / 'unrelated.py').write_text(CODE)
        before = self.log.read_bytes()
        self.assertIn('1.1', self.cli('--all'))
        self.assertEqual(before, self.log.read_bytes())

    def test_same_size_edit_invalidates_until_reverified(self):
        self.complete()
        self.source.write_text(CODE.replace('1', '9'))
        self.cli('--all', expected=1)
        self.cli('1.1', '--no-log')
        self.cli('--all', expected=1)
        self.cli('1.1')
        self.cli('--all')

    def test_missing_source_invalidates(self):
        self.complete()
        self.source.unlink()
        self.cli('--all', expected=1)

    def test_changed_task_invalidates(self):
        self.complete()
        self.task('x', description='Different feature')
        self.cli('--all', expected=1)

    def test_new_claim_invalidates_even_with_same_refs(self):
        self.event('CLAIM', ['src.py:1-3'])
        self.complete()
        self.event('CLAIM', ['src.py:1-3'])
        self.cli('--all', expected=1)

    def test_failure_invalidates_even_after_revert(self):
        self.complete()
        self.source.write_text('pass\n')
        self.cli('1.1', expected=1)
        self.source.write_text(CODE)
        self.cli('--all', expected=1)

    def test_legacy_pass_needs_fresh_verification(self):
        self.log.write_text('---\n## t | verify.py | Task 1.1\n**Status**: VERIFIED\n')
        self.task('x')
        self.cli('--all', expected=1)

    def test_explicitly_unverified_completion_needs_no_evidence(self):
        self.task('x', metadata='  - verify: none\n')
        self.cli('--all')
        self.assertFalse(self.log.exists())

    def test_completed_task_without_log_fails(self):
        self.task('x')
        self.cli('--all', expected=1)
        self.assertFalse(self.log.exists())

    def test_changed_test_file_invalidates(self):
        metadata = '  - verify: tests\n  - tests: test_src.py\n'
        self.task(metadata=metadata)
        tests = self.root / 'test_src.py'
        tests.write_text('def test_sum(): assert 1 + 1 == 2\n')
        with patch('verify.check_tests', return_value=(True, 'tests: PASS')):
            ok, results = verify.verify('1.1')
            self.assertTrue(ok, results)
            verify.log_result('1.1', ok, results)
        self.task('x', metadata=metadata)
        self.cli('--all')
        tests.write_text('def test_sum(): assert 1 + 1 == 3\n')
        self.cli('--all', expected=1)

    def test_changes_during_verification_cannot_pass(self):
        def change_source(*args):
            self.source.write_text(CODE.replace('1', '9'))
            return True, 'not-stub: PASS'

        with patch('verify.check_stub', side_effect=change_source):
            ok, results = verify.verify('1.1')
        self.assertFalse(ok)
        self.assertIn('changed during verification', results[-1])

    def test_restart_with_new_claim_can_pass(self):
        self.event('CLAIM', ['gone.py:1-3'])
        self.event('STARTED')
        self.event('CLAIM', ['src.py:1-3'])
        self.complete()
        self.cli('--all')

    def test_installer_ships_same_verifier(self):
        (self.root / "install").mkdir()
        subprocess.run(['bash', str(ROOT / 'install.sh')], cwd=self.root / 'install',
                       check=True, capture_output=True)
        self.assertEqual((self.root / 'install/verify.py').read_bytes(),
                         (ROOT / 'verify.py').read_bytes())
