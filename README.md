# Agent Checkpoint

A control plane for AI coding agents that prevents lies and ensures transparency.

## The Problem

AI coding agents frequently:
- Claim implementations are complete when they're mocked/stubbed
- Lose track of progress between sessions
- Make verification tedious and manual
- Operate without transparency or audit trails

**Studies show 42% of AI-generated code contains hallucinations** (Stanford/Hugging Face, 2024).

## The Solution

Agent Checkpoint provides:
1. **TASKS.md** - Human-editable task list that agents read and update
2. **AGENT_LOG.md** - Append-only audit trail of all agent actions
3. **verify.py** - Automatic verification of agent claims
4. **.agent-rules.md** - Conventions that work with any AI agent

## Quick Start

### 1. Copy files to your project

```bash
cp TASKS.md AGENT_LOG.md .agent-rules.md verify.py /path/to/your/project/
```

### 2. Add rules to your agent's config

**For Claude Code** - Add to `CLAUDE.md`:
```markdown
## Task Management (Agent Checkpoint)

ALWAYS read TASKS.md before starting any work.

When working on tasks:
1. Read TASKS.md to find next pending task
2. Change [ ] to [~] when starting
3. Append STARTED entry to AGENT_LOG.md
4. Implement the task
5. Append CLAIM entry with file:line references
6. Run: python verify.py <task-id>
7. If PASS: mark [x], log COMPLETED
8. If FAIL: keep [~], log FAILED, fix issues
9. If verify:human: mark [?], log AWAITING_REVIEW
```

**For Cursor** - Add to `.cursorrules`:
Same content as above.

**For Gemini CLI** - Include in your initial prompt:
Same content as above.

### 3. Define your tasks

Edit `TASKS.md`:
```markdown
## Your Feature

- [ ] 1.1 Create user model `src/models/user.py:User`
  - verify: auto

- [ ] 1.2 Add validation `src/models/user.py:validate_user`
  - verify: tests
  - tests: tests/test_user.py

- [ ] 1.3 Create API endpoint `src/routes/users.py:POST /users`
  - verify: human
  - depends: 1.1, 1.2
```

### 4. Let agents work

Agents will:
1. Read TASKS.md
2. Pick up tasks
3. Log their progress
4. Run verification before completing

### 5. Review progress

Check `AGENT_LOG.md` for full audit trail:
```markdown
---
## 2025-01-25T10:30:00Z | claude-code | Task 1.1

**Status**: STARTED
**Task**: Create user model

---
## 2025-01-25T10:45:00Z | claude-code | Task 1.1

**Status**: CLAIM
**Files**:
- src/models/user.py:1-45 (created User model)

---
## 2025-01-25T10:46:00Z | verify.py | Task 1.1

**Status**: VERIFIED
**Results**:
- file-exists: PASS
- not-stub: PASS
```

## Verification Levels

| Level | Checks | Use For |
|-------|--------|---------|
| `none` | Just mark complete | Trivial tasks |
| `auto` | File + function exists, not-stub | Standard implementation |
| `tests` | Auto + run tests | Code with test coverage |
| `human` | Auto + pause for review | Critical features |

## Stub Detection

The verification script catches common stub patterns:
- `TODO`, `FIXME`, `HACK`, `XXX`
- `NotImplementedError`, `raise NotImplementedError`
- `throw new Error("Not implemented")`
- `pass #`, `pass` (empty functions)
- `// stub`, `/* mock */`, `# placeholder`
- Functions with < 3 meaningful lines

## Usage

### Verify a specific task
```bash
python verify.py 1.1
```

### Verify all in-progress tasks
```bash
python verify.py --all
```

### Quick check a claim
```bash
python verify.py --check src/auth.ts:15-45
```

### Don't log to AGENT_LOG.md
```bash
python verify.py 1.1 --no-log
```

## File Reference Format

Tasks and claims use `file:location` format:
- `src/auth.ts` - Just the file
- `src/auth.ts:15` - Specific line
- `src/auth.ts:15-45` - Line range
- `src/auth.ts:validateToken` - Function name

## Task Status Markers

| Marker | Meaning |
|--------|---------|
| `[ ]` | Pending |
| `[~]` | In Progress |
| `[x]` | Complete (verified) |
| `[?]` | Needs Human Review |
| `[!]` | Blocked |

## Why It Works

| Problem | Solution |
|---------|----------|
| Agents lie about completion | Verification gates check actual code |
| Stubs marked as done | Stub detection catches TODO/FIXME/etc |
| Lost progress between sessions | TASKS.md persists in git |
| No audit trail | AGENT_LOG.md is append-only |
| Works with one agent only | Markdown conventions work everywhere |
| Too complex to set up | Just drop files in repo |

## Agent Compatibility

Works with any agent that can:
- Read markdown files
- Edit markdown files
- Run shell commands

Tested with:
- Claude Code
- Cursor
- GitHub Copilot
- Gemini CLI
- Cline
- Windsurf

## Dependencies

- Python 3.8+
- pytest (for Python test verification)
- jest/node (for JS/TS test verification)

## Contributing

1. Fork the repo
2. Create a feature branch
3. Make your changes
4. Run verification on your changes
5. Submit a PR

## License

MIT
