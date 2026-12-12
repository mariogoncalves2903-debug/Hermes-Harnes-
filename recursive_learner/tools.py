"""Tool handlers exposed to the model: rl_status, rl_lessons, rl_improve."""

from __future__ import annotations

from typing import Any
from recursive_learner.store import (
    load_approach,
    load_lessons,
    count_lessons,
    recent_scores,
    save_approach,
    clear_lessons,
    approach_path,
    lessons_path,
    DEFAULT_APPROACH,
)
from recursive_learner.probe import run_probe
from recursive_learner.telemetry import get_trace, stats as telemetry_stats
from recursive_learner.runner import make_executor


async def rl_status(
    *,
    reset: bool = False,
) -> dict[str, Any]:
    """Current status of the recursive learner.

    Args:
        reset: If true, resets approach.md to the default and clears lessons
               (admin use only; not meant for routine calls).
    """
    if reset:
        save_approach(DEFAULT_APPROACH)
        clear_lessons()
        return {"status": "reset", "approach": DEFAULT_APPROACH[:200], "lessons": 0}

    approach = load_approach()
    lessons = count_lessons()
    scores = recent_scores(5)
    tele = telemetry_stats()

    return {
        "enabled": True,
        "approach_chars": len(approach),
        "approach_preview": approach[:300],
        "lessons_count": lessons,
        "recent_scores": scores,
        "data_dir": str(approach_path().parent),
        "approach_file": str(approach_path()),
        "lessons_file": str(lessons_path()),
        "telemetry": tele,
    }


async def rl_lessons(
    *,
    limit: int = 10,
) -> dict[str, Any]:
    """Read the lesson library.

    Args:
        limit: Maximum number of recent lessons to return (newest last).
    """
    lessons = load_lessons(limit=limit)
    return {
        "count": len(lessons),
        "lessons": lessons,
    }


async def rl_improve(
    *,
    task: str,
    mode: str = "signal",
    max_variants: int = 3,
    max_turns: int = 12,
    toolsets: str = "terminal,browser,web_search,code",
    judge_model: str = "",
    timeout_s: int = 300,
    session_id: str = "",
) -> dict[str, Any]:
    """Run a Propose→Probe→Compose cycle on demand.

    Args:
        task: The task description to improve.
        mode: "signal" (free, scores against last recorded trace) or
              "judge" (costs tokens, re-executes via hermes subprocess).
        max_variants: How many variants to test.
        max_turns: Max turns for judge-mode re-runs.
        toolsets: Toolsets available during judge runs.
        judge_model: Model string for judge (optional).
        timeout_s: Per-run timeout in seconds.
        session_id: Session to pull trace from (signal mode). If empty, uses
                    the most recently completed session.
    """
    trace = get_trace(session_id, pop=False) if session_id else get_trace("", pop=False)
    if trace is None and session_id:
        # Try without session_id as fallback
        trace = get_trace("", pop=False)
    if mode == "signal" and trace is None:
        return {
            "error": "signal mode requires a recorded trace. Run a task first, or use mode='judge'.",
            "trace_available": False,
        }

    executor = make_executor(
        mode,
        trace=trace,
        max_turns=max_turns,
        toolsets=toolsets,
        model=judge_model or None,
        timeout_s=timeout_s,
    )

    result = run_probe(
        task,
        trace=trace,
        max_variants=max_variants,
        executor=executor,
        mode=mode,
    )

    # If composed, the approach was updated; fetch it
    if result.get("composed"):
        result["new_approach_preview"] = load_approach()[:400]

    return result