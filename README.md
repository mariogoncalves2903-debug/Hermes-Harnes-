# Hermes-Harnes-

A self-recursive learning plugin for Hermes. After each task, it runs a **Propose → Probe → Compose** loop that scores approach variants against real execution traces and adopts improvements.

## What it does

```
┌─────────────────────────────────────────────────────────────┐
│  Task starts                                                 │
│    └─ pre_llm_call hook injects current best approach +     │
│       relevant lessons into the system prompt                │
├─────────────────────────────────────────────────────────────┤
│  Task runs (you use tools: terminal, browser, code...)       │
│    └─ post_tool_call hook records telemetry per turn:       │
│       tool name, success/error, args, duration, retries     │
├─────────────────────────────────────────────────────────────┤
│  Task ends (on_session_end / on_session_finalize)            │
│    └─ Real trace → Propose variants → Probe → Compose       │
└─────────────────────────────────────────────────────────────┘
```

The loop is **recursive**: every Compose updates `approach.md`, and the next task's `pre_llm_call` injects that updated approach. The system improves itself task over task.

## Two scoring backends

| Mode | Cost | What it measures |
|------|------|------------------|
| `signal` (default) | Free | Deterministic score from the **recorded trace** of the just-completed run: tool-error rate, redundant calls, retry count, completion |
| `judge` | Token cost | Re-executes the task via `hermes chat --oneshot` with each variant as system prompt, then scores the fresh trace |

The `signal` backend uses **real data from real executions** — no fake heuristics. The `judge` backend gives ground-truth measured scores by actually re-running.

## Persistence

- `approach.md` — current best approach template (updated after each Compose)
- `lessons.jsonl` — one JSON line per task: `{task, variant_used, score, defects, notes}`
- Stored in `~/.hermes/plugin-data/hermes-recursive-learner/`

## Installation

```bash
# Clone the repo
git clone https://github.com/mariogoncalves2903-debug/Hermes-Harnes-.git

# Symlink into Hermes plugins dir
ln -s /path/to/Hermes-Harnes- ~/.local/share/hermes/plugins/hermes-recursive-learner
```

Then enable in **Hermes → Plugins → hermes-recursive-learner → Configure**.

## Configuration

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | bool | `true` | Master toggle |
| `max_variants` | int | `3` | Variants to propose/probe per task |
| `runner_mode` | `signal\|judge` | `signal` | Scoring backend |
| `max_turns` | int | `12` | Max turns for judge-mode re-runs |
| `judge_model` | str | `""` | Model string for LLM judge (optional) |
| `toolsets` | str | `terminal,browser,web_search,code` | Toolsets available during judge runs |
| `persist_lessons` | bool | `true` | Store lessons in plugin data dir |

## Tools exposed to the model

| Tool | Description |
|------|-------------|
| `rl_status()` | Current approach, lesson count, last 3 scores |
| `rl_lessons(limit=10)` | Read the lesson library |
| `rl_improve(task, mode="signal")` | Run the full loop on demand |

## Usage

```python
from recursive_learner.telemetry import get_trace
from recursive_learner.probe import run_probe

# After a task
trace = get_trace(session_id, pop=True)
if trace:
    result = run_probe(task=task, trace=trace, mode="signal")
    # result.composed == True → approach.md updated, lesson appended
```

Or use the tools directly: `rl_improve(task="refactor auth", mode="signal", session_id="...")`.

## Architecture

```
recursive_learner/
├── store.py       # Persistence: approach.md + lessons.jsonl
├── propose.py     # Variant generation from baseline + lessons + defects
├── runner.py      # Executor protocol + HermesSubprocessExecutor + RecordedTraceExecutor
├── probe.py       # Propose→Probe→Compose orchestrator
├── telemetry.py   # post_tool_call / on_session hooks → session trace
├── tools.py       # rl_status, rl_lessons, rl_improve tool handlers
└── __init__.py    # register(ctx) → hooks + tools
```

## Tests

```bash
pytest -q
```

## License

MIT