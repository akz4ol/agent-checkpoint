#!/usr/bin/env python3
"""Agent Checkpoint Verification - Catches stub/mock code"""
import re, sys, subprocess, argparse, hashlib, json
from pathlib import Path
from datetime import datetime, timezone

STUB_PATTERNS = [
    r'\bTODO\b', r'\bFIXME\b', r'\bXXX\b', r'NotImplementedError',
    r'raise\s+NotImplementedError', r'throw\s+new\s+Error\s*\(\s*["\']Not\s+implemented',
    r'pass\s*#', r'pass\s*$', r'\.\.\.(?:\s*#.*)?$', r'//\s*stub', r'//\s*todo',
    r'/\*\s*mock\s*\*/', r'#\s*placeholder', r'#\s*stub',
]

def parse_tasks():
    if not Path("TASKS.md").exists(): return {}
    content = Path("TASKS.md").read_text()
    tasks = {}
    for m in re.finditer(r'^-\s*\[([~x?! ])\]\s*(\d+(?:\.\d+)?)\s+(.+?)(?:\s*`([^`]+)`)?$', content, re.M):
        status, tid, desc, fref = m.groups()
        block = content[m.end():re.search(r'^-\s*\[', content[m.end():], re.M).start()+m.end() if re.search(r'^-\s*\[', content[m.end():], re.M) else len(content)]
        meta = dict(re.findall(r'^\s+-\s*(verify|tests|depends):\s*(.+)$', block, re.M))
        tasks[tid] = {'status': status, 'desc': desc, 'file': fref, 'verify': meta.get('verify', 'auto'), 'tests': meta.get('tests'), 'depends': meta.get('depends')}
    return tasks

def parse_log():
    if not Path("AGENT_LOG.md").exists(): return []
    content = Path("AGENT_LOG.md").read_text()
    entries = []
    for m in re.finditer(r'^---\s*\n##\s*(\S+)\s*\|\s*(\S+)\s*\|\s*Task\s+(\S+)', content, re.M):
        ts, agent, tid = m.groups()
        block = content[m.end():re.search(r'^---', content[m.end():], re.M).start()+m.end() if re.search(r'^---', content[m.end():], re.M) else len(content)]
        status = re.search(r'\*\*Status\*\*:\s*(\w+)', block)
        files = re.findall(r'-\s*(\S+:\d+(?:-\d+)?)', block)
        evidence = re.search(r'^- evidence-sha256: ([a-f0-9]{64})$', block, re.M)
        entries.append({'ts': ts, 'agent': agent, 'tid': tid, 'status': status.group(1) if status else None, 'files': files,
                        'evidence': evidence.group(1) if evidence else None})
    return entries

def parse_ref(ref):
    if ':' not in ref: return ref, None, None
    path, loc = ref.rsplit(':', 1)
    if m := re.match(r'(\d+)-(\d+)', loc): return path, int(m[1]), int(m[2])
    if m := re.match(r'(\d+)', loc): return path, int(m[1]), int(m[1])
    return path, None, None

def check_file(path):
    exists = Path(path).exists()
    return exists, f"file-exists: {'PASS' if exists else 'FAIL'} - {path}"

def check_stub(path, start, end):
    if not Path(path).exists(): return False, f"not-stub: FAIL - file not found"
    lines = Path(path).read_text().splitlines()
    if start < 1 or end < start or end > len(lines): return False, f"not-stub: FAIL - lines out of range"
    code = '\n'.join(lines[start-1:end])
    for p in STUB_PATTERNS:
        if re.search(p, code, re.I|re.M): return False, f"not-stub: FAIL - stub pattern '{p}'"
    meaningful = [l for l in lines[start-1:end] if l.strip() and not re.match(r'^\s*(#|//|/\*|\*)', l)]
    if len(meaningful) < 3: return False, f"not-stub: FAIL - only {len(meaningful)} lines"
    return True, f"not-stub: PASS - {len(meaningful)} meaningful lines"

def check_tests(test_file):
    if not Path(test_file).exists(): return False, f"tests: FAIL - {test_file} not found"
    ext = Path(test_file).suffix
    cmd = [sys.executable, '-m', 'pytest', test_file, '-v'] if ext == '.py' else ['npx', 'jest', test_file]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return r.returncode == 0, f"tests: {'PASS' if r.returncode == 0 else 'FAIL'}"
    except: return False, "tests: FAIL - runner error"

def inputs(tid):
    task = parse_tasks().get(tid)
    if not task:
        raise ValueError(f"Task {tid} not found")
    history = [e for e in parse_log() if e['tid'] == tid]
    attempts = [e for e in history if e['status'] in ('STARTED', 'CLAIM')]
    refs = []
    if attempts:
        latest = attempts[-1]
        if latest['status'] != 'CLAIM' or not latest['files']:
            raise ValueError("Current attempt needs a CLAIM with file:line references")
        refs.extend(latest['files'])
    if task['file'] and task['file'] not in refs:
        refs.append(task['file'])
    if not refs:
        raise ValueError("No claim or task file found")
    return task, refs, history, len(attempts)


def fingerprint(tid, task, refs, attempt):
    # Marking a task complete and appending unrelated log entries are normal.
    definition = {k: v for k, v in task.items() if k != 'status'}
    paths = {parse_ref(ref)[0] for ref in refs}
    if task['verify'] in ('tests', 'human') and task['tests']:
        paths.add(task['tests'])
    files = {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths}
    data = json.dumps([tid, definition, refs, attempt, files], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def verify(tid, audit=False):
    try:
        task, refs, history, attempt = inputs(tid)
        before = fingerprint(tid, task, refs, attempt)
        if audit:
            last = next((e for e in reversed(history) if e['status'] != 'COMPLETED'), None)
            if (last and last['agent'] == 'verify.py' and last['status'] == 'VERIFIED'
                    and last['evidence'] == before):
                return True, ["Verification evidence is current"]
            return False, [f"Missing or stale evidence. Run verify.py {tid} again."]

        results, passed = [], True
        for ref in refs:
            path, start, end = parse_ref(ref)
            ok, msg = check_file(path); results.append(msg); passed &= ok
            if start is not None and task['verify'] in ('auto', 'tests', 'human'):
                ok, msg = check_stub(path, start, end); results.append(msg); passed &= ok
        if task['verify'] in ('tests', 'human') and task['tests']:
            ok, msg = check_tests(task['tests']); results.append(msg); passed &= ok
        if passed:
            current, refs, _, attempt = inputs(tid)
            if before != fingerprint(tid, current, refs, attempt):
                return False, results + ["Inputs changed during verification. Retry."]
            results.append(f"evidence-sha256: {before}")
        return passed, results
    except (OSError, ValueError) as error:
        return False, [f"Cannot verify task {tid}: {error}"]


def log_result(tid, passed, results):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = f"\n---\n## {ts} | verify.py | Task {tid}\n\n**Status**: {'VERIFIED' if passed else 'FAILED'}\n"
    for r in results: entry += f"- {r}\n"
    with open("AGENT_LOG.md", "a") as f: f.write(entry)

def main():
    p = argparse.ArgumentParser(description="Agent Checkpoint Verification")
    p.add_argument('task_id', nargs='?', help='Task ID (e.g., 1.1)')
    p.add_argument('--all', action='store_true', help='Verify in-progress tasks and audit completed tasks')
    p.add_argument('--check', help='Quick check file:line')
    p.add_argument('--no-log', action='store_true')
    args = p.parse_args()

    if args.check:
        path, s, e = parse_ref(args.check)
        ok1, m1 = check_file(path); print(f"  {'[PASS]' if ok1 else '[FAIL]'} {m1}")
        if s and e: ok2, m2 = check_stub(path, s, e); print(f"  {'[PASS]' if ok2 else '[FAIL]'} {m2}")
        sys.exit(0 if ok1 and (not s or ok2) else 1)

    if args.all:
        tasks = parse_tasks()
        selected = [tid for tid, t in tasks.items()
                    if t['status'] == '~' or (t['status'] == 'x' and t['verify'] != 'none')]
        if not selected: print("No tasks to verify or audit."); sys.exit(0)
        all_ok = True
        for tid in selected:
            audit = tasks[tid]['status'] == 'x'
            ok, res = verify(tid, audit=audit)
            print(f"\n{'='*50}\nTask {tid}: {'PASS' if ok else 'FAIL'}\n{'='*50}")
            for r in res: print(f"  {r}")
            if not audit and not args.no_log: log_result(tid, ok, res)
            all_ok &= ok
        sys.exit(0 if all_ok else 1)

    if args.task_id:
        ok, res = verify(args.task_id)
        print(f"\n{'='*50}\nTask {args.task_id}: {'PASS' if ok else 'FAIL'}\n{'='*50}")
        for r in res: print(f"  {r}")
        if not args.no_log: log_result(args.task_id, ok, res)
        sys.exit(0 if ok else 1)

    p.print_help()

if __name__ == '__main__': main()
