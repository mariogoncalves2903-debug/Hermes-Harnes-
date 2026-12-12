"""Variant proposer: produce mutated approaches for the Probe to score.

A *variant* is a complete approach.md text. The baseline is the current stored
approach. Mutations are deterministic transforms informed by:

- The baseline itself (always included as variant 0)
- Recent lessons (what worked / didn't)
- Defects extracted from the latest execution trace (tool errors, retries, etc.)

The goal is a small set (default 3) of meaningfully different candidates so the
Probe can honestly pick a winner.
"""

from __future__ import annotations

from typing import Any
from recursive_learner.store import load_approach, load_lessons, DEFAULT_APPROACH


# ── defect extraction helpers ──────────────────────────────────────────────


def _defects_from_trace(trace: dict[str, Any] | None) -> list[str]:
    """Extract human-readable defect strings from a session trace."""
    if not trace:
        return []
    defects: list[str] = []
    calls = trace.get("tool_calls") or []
    if not calls:
        return defects
    # Tool error rate
    errors = [c for c in calls if c.get("error")]
    if errors:
        rate = len(errors) / max(1, len(calls))
        defects.append(f"tool_error_rate={rate:.0%} ({len(errors)}/{len(calls)})")
        # Group by tool
        from collections import Counter

        by_tool = Counter(c.get("tool", "?") for c in errors)
        for tool, cnt in by_tool.most_common(3):
            defects.append(f"repeated_{tool}_errors={cnt}")
    # Redundant identical calls (same tool, same args)
    from collections import defaultdict

    seen = defaultdict(int)
    for c in calls:
        key = (c.get("tool"), c.get("args_hash"))
        seen[key] += 1
    redundant = sum(cnt - 1 for cnt in seen.values() if cnt > 1)
    if redundant:
        defects.append(f"redundant_calls={redundant}")
    # Retries (same tool, similar args, close in time)
    retries = trace.get("retries", 0)
    if retries:
        defects.append(f"retries={retries}")
    # Completion
    if not trace.get("completed", True):
        defects.append("incomplete_output")
    return defects


def _lesson_hints(lessons: list[dict[str, Any]]) -> list[str]:
    """Turn recent lessons into concise guidance strings."""
    hints: list[str] = []
    for lesson in lessons[-5:]:
        notes = lesson.get("notes", "")
        if notes:
            hints.append(notes[:160])
    return hints


# ── variant generation ─────────────────────────────────────────────────────


def _base_variant(baseline: str) -> str:
    """Variant 0: the current baseline, unmodified."""
    return baseline


def _systematic_variant(baseline: str, defects: list[str], hints: list[str]) -> str:
    """Variant 1: more structured, addresses the top defects explicitly."""
    parts = [baseline]
    if defects:
        parts.append("\n## Addressed Defects (from last run)")
        for d in defects[:5]:
            parts.append(f"- {d}")
    if hints:
        parts.append("\n## Learned Guidance")
        for h in hints[:3]:
            parts.append(f"- {h}")
    # Inject systematic discipline block
    discipline = (
        "\n## Systematic Discipline\n"
        "- Write a one-line intent before every tool call.\n"
        "- Validate output immediately; do not assume success.\n"
        "- On error: read error text, change ONE thing, retry once.\n"
        "- If the same tool errors twice, switch strategy or ask."
    )
    parts.append(discipline)
    return "\n".join(parts)


def _tool_first_variant(baseline: str, defects: list[str], hints: list[str]) -> str:
    """Variant 2: tool-first bias, fewer manual reasoning steps."""
    parts = [baseline]
    if defects:
        parts.append("\n## Addressed Defects (from last run)")
        for d in defects[:5]:
            parts.append(f"- {d}")
    tool_bias = (
        "\n## Tool-First Bias\n"
        "- Default to `terminal`/`browser`/`web_search`/`execute_code` over "
        "manual reasoning.\n"
        "- If a step takes >2 sentences to describe, write a script instead.\n"
        "- Batch independent reads/writes into one tool call.\n"
        "- Prefer `search_files` over `grep` and `read_file` over `cat`."
    )
    parts.append(tool_bias)
    return "\n".join(parts)


def propose(
    task: str,
    *,
    baseline: str | None = None,
    lessons: list[dict[str, Any]] | None = None,
    trace: dict[str, Any] | None = None,
    max_variants: int = 3,
) -> list[str]:
    """Generate up to ``max_variants`` full approach texts.

    Returns a list where variant 0 is always the unmodified baseline (so the
    Probe can always keep the status quo if nothing beats it).
    """
    base = baseline or load_approach()
    lessons = lessons or load_lessons(limit=10)
    defects = _defects_from_trace(trace)
    hints = _lesson_hints(lessons)

    variants: list[str] = []
    variants.append(_base_variant(base))
    if max_variants > 1:
        variants.append(_systematic_variant(base, defects, hints))
    if max_variants > 2:
        variants.append(_tool_first_variant(base, defects, hints))
    return variants[:max_variants]


# For backwards compat with the old skill's scripts/propose.py interface
def load_approach_local() -> str:
    return load_approach()


def load_lessons_local(limit: int = 5) -> list[dict[str, Any]]:
    return load_lessons(limit=limit)


def propose_variants(task: str, approach: str, lessons: list[dict[str, Any]]) -> list[str]:
    """Old interface used by the skill's loop.py (no trace argument)."""
    return propose(task, baseline=approach, lessons=lessons, trace=None)


if __name__ == "__main__":
    import sys
    import json

    task = sys.argv[1] if len(sys.argv) > 1 else "unspecified task"
    baseline = sys.argv[2] if len(sys.argv) > 2 else None
    lessons = load_lessons()
    for i, v in enumerate(propose(task, baseline=baseline, lessons=lessons)):
        print(f"=== VARIANT {i} ===")
        print(v)
        print()