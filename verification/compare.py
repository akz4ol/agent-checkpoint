"""Replay the existing tests and send observed verdicts to the proof checker."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
import test_verify
import verify

observations = []
smoke_cases = []
Test = test_verify.VerificationTests
cli, direct = Test.cli, verify.verify


def snapshot():
    # Independently assemble the expected refs and evidence payload for the fixtures.
    task = verify.parse_tasks()['1.1']
    events = verify.parse_log()[::-1]
    attempts = [e for e in events if e['tid'] == '1.1' and e['status'] in ('CLAIM', 'STARTED')]
    refs = list(attempts[0]['files']) if attempts and attempts[0]['status'] == 'CLAIM' else []
    if task['file'] and task['file'] not in refs:
        refs.append(task['file'])
    paths = {verify.parse_ref(ref)[0] for ref in refs}
    if task['verify'] in ('tests', 'human') and task['tests']:
        paths.add(task['tests'])
    try:
        contents = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths}
    except OSError:
        return task, events, refs, None
    definition = {k: task[k] for k in ('desc', 'file', 'verify', 'tests', 'depends')}
    payload = ['1.1', definition, refs, len(attempts), contents]
    return task, events, refs, hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def event(e, key):
    if e['tid'] != '1.1':
        return 'other'
    status = e['status']
    if status == 'CLAIM':
        return 'claim' if e['files'] else 'empty'
    if status == 'VERIFIED':
        if e['agent'] != 'verify.py':
            return 'foreign'
        if e['evidence'] is None:
            return 'legacy'
        return '(verified 1)' if e['evidence'] == key else '(verified 2)'
    return {'COMPLETED': 'completed', 'STARTED': 'started', 'FAILED': 'failed'}.get(status, 'unknown')


def bit(b):
    return 'true' if b else 'false'


def record(before, audit, ok, via, passed):
    task, events, refs, key = before
    history = '(' + ' ∷ '.join([*(event(e, key) for e in events), '[]']) + ')'
    inputs = f"{bit(task['file'])} {bit(key is not None)}"
    if audit:
        expr = f'inspect {inputs} 1 {history}'
    else:
        expr = f'check {inputs} {bit(passed)} {bit(key == snapshot()[3])} {history}'
    labels = [event(e, key) for e in events]
    attempt = next((e for e in labels if e in ('started', 'claim', 'empty')), None)
    ready = bit(key is not None and (attempt == 'claim' if attempt else task['file']))
    if audit:
        pairs = [(bit(e not in ('completed', 'other')), bit(e == '(verified 1)')) for e in labels]
        items = ', '.join(f'({a}, {b})' for a, b in pairs)
        call = f'audit({ready}, &[{items}])'
    else:
        call = f'issue({ready}, {bit(passed)}, {bit(key == snapshot()[3])})'
    smoke_cases.append(f'assert_eq!({call}, {bit(ok)});')
    observations.append((active, via, expr, bit(ok)))


def run_cli(self, *args, **kwargs):
    before = snapshot()
    task, _, refs, key = before
    audit = '--all' in args
    if audit and task['verify'] == 'none':
        return cli(self, *args, **kwargs)  # Selection policy, no evidence decision.
    # The issuing CLI fixtures are all auto-mode. The two direct calls mock
    # a successful check and are handled below.
    passed = False
    if not audit and key is not None:
        assert task['verify'] == 'auto'
        passed = all(verify.check_stub(*verify.parse_ref(ref))[0] for ref in refs)
    output = cli(self, *args, **kwargs)
    match = re.search(r'^Task 1\.1: (PASS|FAIL)$', output, re.M)
    if not match:
        raise ValueError(output)
    record(before, audit, match[1] == 'PASS', ' '.join(args), passed)
    return output


def run_direct(tid):
    before = snapshot()
    result = direct(tid)
    record(before, False, result[0], 'mocked check', True)
    return result


def replay():
    global active
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Test)
    report = unittest.TestResult()
    with patch.object(Test, 'cli', run_cli), patch.object(verify, 'verify', run_direct):
        for t in suite:
            active = t._testMethodName
            t.run(report)
    if not report.wasSuccessful() or report.testsRun != 18 or report.skipped:
        raise RuntimeError(report.failures + report.errors + report.skipped)
    assert len({r[0] for r in observations}) == 16
    print(f'{report.testsRun} tests passed, {len(observations)} decisions across 16 tests')


def extra_audits(tmp):
    """Two new entries over an older valid receipt, in every ordered pair."""
    global active
    active = 'additional_audit'
    old_cwd = Path.cwd()
    os.chdir(tmp)
    try:
        Path('TASKS.md').write_text('- [x] 1.1 Build feature `src.py:1-3`\n')
        Path('src.py').write_text(test_verify.CODE)
        log = Path('AGENT_LOG.md')

        def entry(status, agent='agent', tid='1.1', body=''):
            return f'---\n## t | {agent} | Task {tid}\n**Status**: {status}\n{body}'

        def receipt(key, agent='verify.py'):
            return entry('VERIFIED', agent, body=f'- evidence-sha256: {key}\n')

        initial = receipt(snapshot()[3])
        variants = [
            entry('STARTED', tid='2'), entry('COMPLETED'), entry('STARTED'),
            entry('CLAIM'), entry('CLAIM', body='- src.py:1-3\n'),
            entry('FAILED', 'verify.py'), entry('VERIFIED', 'verify.py'),
            entry('OTHER'), 'current', 'stale', 'different-agent',
        ]
        for first in variants:
            for second in variants:
                log.write_text(''.join(e for e in (first, second) if e.startswith('---')))
                key = snapshot()[3]
                replacements = {'current': receipt(key), 'stale': receipt('0' * 64),
                                'different-agent': receipt(key, 'other')}
                log.write_text(initial + replacements.get(first, first) + replacements.get(second, second))
                before = snapshot()
                result, _ = direct('1.1', audit=True)
                record(before, True, result, 'audit', False)
    finally:
        os.chdir(old_cwd)


def smoke(tmp):
    source = (HERE / 'rattle/src/lib.rt').read_text().splitlines()
    lines = [s for s in source if not s.strip().startswith(('#', 'ensures'))]
    lines.append('fn main() {')
    lines.extend(smoke_cases)
    lines.append('}')
    (tmp / 'body.rs').write_text('\n'.join(lines))
    subprocess.run(['rustc', '--edition=2021', 'body.rs'], cwd=tmp, check=True)
    subprocess.run([tmp / 'body'], check=True)
    print(f'{len(smoke_cases)} Rust body comparisons passed')


def prove(tmp):
    config = json.loads((HERE / 'antt-project.json').read_text())
    lib = Path(os.environ.get('RATTLE_SRC', ROOT / 'rattle-src')).resolve() / 'antt/lib'
    config['mounts'] = {'std': str(lib), 'native': str(lib / 'native')}
    (tmp / 'antt-project.json').write_text(json.dumps(config))
    shutil.copytree(HERE / 'src', tmp / 'src')
    with (tmp / 'src/Lib.antt').open('a') as f:
        f.write('pub mod Replay\n')
    with (tmp / 'src/Replay.antt').open('w') as f:
        f.write('''from checkpoint.Policy use check, inspect, other, completed, started, empty, claim, failed, legacy, foreign, unknown, verified
from std.Bool use true, false
from std.Path use refl, ◌≡◌
from std.List use [], ◌∷◌
''')
        for i, (_, _, expr, answer) in enumerate(observations, 1):
            f.write(f'case-{i} : {expr} ≡ {answer}\ncase-{i} = refl\n')
    run = subprocess.run([os.environ.get('ANTT', 'antt'), 'check', '--no-cache', 'src'],
                         cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(run.stdout)
    run.check_returncode()
    if (re.search(r'[1-9]\d* with holes', run.stdout) or
            f'Replay.antt: {len(observations)} declaration(s) admitted, 0 rejected' not in run.stdout):
        raise RuntimeError('Incomplete proof')


if __name__ == '__main__':
    replay()
    with tempfile.TemporaryDirectory() as tmp:
        regression_rows = observations.copy()
        extra_audits(Path(tmp))
        prove(Path(tmp))
        smoke(Path(tmp))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['test', 'invocation', 'model_input', 'observed_success'])
    writer.writerows(regression_rows)
    if (HERE / 'comparison.csv').read_text() != out.getvalue():
        raise RuntimeError('Regression observations differ from comparison.csv')
    if len(observations) - len(regression_rows) != 121:
        raise RuntimeError('Expected all 121 additional audit cases')
