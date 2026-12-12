"""Probe orchestrator: Propose → Probe → Compose for one task.

This is the core loop. Given a task and the recorded trace from its execution,
it:
1. Proposes variants (baseline + mutations addressing observed defects)
2. Probes each variant with the configured executor
3. Composes: writes the winner to approach.md, appends a lesson
"""

from __future__ import annotations

from typing import Any
from recursive_learner.store import load_approach, load_lessons, save_approach, append_lesson
from recursive_learner.propose import propose
from recursive_learner.runner import make_executor, Executor


def run_probe(
    task: str,
    trace: dict[str, Any] | None,
    *,
    max_variants: int = 3,
    executor: Executor | None = None,
    mode: str = "signal",
    **executor_kwargs,
) -> dict[str, Any]:
    """Run one Propose→Probe→Compose cycle.

    Args:
        task: The task description (used for variant generation context).
        trace: The recorded execution trace from the real run. In signal mode
               this is required; in judge mode it's optional context.
        max_variants: How many variants to test.
        executor: Pre-configured Executor instance. If None, created from mode.
        mode: "signal" (replay recorded trace) or "judge" (real re-execution).
        **executor_kwargs: Passed to make_executor if no executor given.

    Returns:
        Dict with: task, variants_tested, best_score, composed (bool),
        best_variant_index, scores (list of per-variant scores), trace.
    """
    if executor is None:
        executor = make_executor(mode, trace=trace, **executor_kwargs)

    baseline = load_approach()
    lessons = load_lessons(limit=10)

    variants = propose(
        task,
        baseline=baseline,
        lessons=lessons,
        trace=trace,
        max_variants=max_variants,
    )

    print(f"[RL] Proposed {len(variants)} variants for: {task}")

    scored: list[tuple[float, int, str, dict[str, Any]]] = []
    for i, variant in enumerate(variants):
        print(f"[RL]  Probe {i}/{len(variants)-1}...")
        result = executor.run(variant, task)
        score = float(result.get("score", 0.0))
        scored.append((score, i, variant, result))
        print(f"[RL]    score: {score:.3f}  reasons: {result.get('reasons', [])}")

    if not scored:
        return {
            "task": task,
            "variants_tested": 0,
            "best_score": None,
            "composed": False,
            "best_variant_index": None,
            "scores": [],
        }

    # Best = highest score; ties broken by variant index (prefers baseline on tie)
    best_score, best_idx, best_variant, best_result = max(scored, key=lambda t: (t[0], -t[1]))
    composed = best_score > 0.0  # only adopt if it actually beats zero

    if composed:
        save_approach(best_variant)
        lesson = {
            "task": task,
            "variant_used": best_variant[:800],
            "score": best_score,
            "mode": mode,
            "defects": trace.get("defects_observed", []) if trace else [],
            "reasons": best_result.get("reasons", []),
            "variant_index": best_idx,
        }
        append_lesson(lesson)
        print(f"[RL] Composed best variant (idx={best_idx}, score={best_score:.3f})")
    else:
        print(f"[RL] No variant scored > 0; keeping current approach")

    return {
        "task": task,
        "variants_tested": len(scored),
        "best_score": best_score,
        "composed": composed,
        "best_variant_index": best_idx,
        "scores": [s for s, _, _, _ in scored],
        "trace": best_result,
    }


# Backwards compat for skill's loop.py
def run_loop(task: str, *, trace: dict[str, Any] | None = None, **kwargs) -> dict[str, Any]:
    """Compat wrapper used by the old skill's loop.py."""
    return run_probe(task, trace=trace, **kwargs)


if __name__ == "__main__":
    import sys
    import json

    task = " ".join(sys.argv[1:]) or "unspecified task"
    # For CLI demo, use signal mode with no trace (scores against empty defects)
    result = run_probe(task, trace=None, mode="signal")
    print(json.dumps(result, indent=2))