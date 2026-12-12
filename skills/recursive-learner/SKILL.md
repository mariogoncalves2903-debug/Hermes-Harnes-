---
name: recursive-learner
description: Self-recursive Hermes learning loop.
version: 0.1.0
author: agent
license: MIT
metadata:
  tags: [learning, automation, self-improvement]
  related_skills: []
---

## When to Use

Wrap every task with `on_task_start` / `on_task_end` so the loop runs automatically.

# Recursive Learner for Hermes

**Concept** (from Harness²): after each task, reflect on what worked/failed -> distill lessons -> apply to next task automatically.

## Components

- **Task executor** - runs your actual task (via terminal, browser, code, etc.)
- **Proposer** - proposes edits to approach (system prompt, tool use, strategy)
- **Probe** - re-runs with proposed changes
- **Composer** - picks best variant
- **Library** - persistent lessons in `references/lessons.jsonl` + `references/approach.md`

## Usage in Hermes workflow

```python
from recursive_learner.probe import run_probe
from recursive_learner.store import load_approach
from recursive_learner.telemetry import get_trace

# 1. At task start
approach = load_approach()
# prepend approach to your system prompt or task context

# 2. Do the task normally (terminal, browser, code, skills...)

# 3. At task end (called automatically by plugin hooks if enabled)
trace = get_trace(session_id, pop=True)
if trace:
    result = run_probe(task=task, trace=trace, max_variants=3, mode="signal")
    # result: {task, variants_tested, best_score, composed}
```

## Files

- `references/approach.md` - current best approach template (updated after each task)
- `references/lessons.jsonl` - accumulated lessons (one JSON line per task)
- `scripts/propose.py` - generates approach variants
- `scripts/probe.py` - runs variant and scores
- `scripts/compose.py` - merges best into approach.md