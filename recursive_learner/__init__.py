"""Hermes Recursive Learner plugin entry point.

Registers:
- pre_llm_call hook: injects current best approach + relevant lessons
- post_tool_call hook: records execution telemetry
- on_session_end / on_session_finalize: runs Propose→Probe→Compose (signal mode)
- Tools: rl_status, rl_lessons, rl_improve
"""

from __future__ import annotations

import logging
import os
from typing import Any

from recursive_learner.store import load_approach, load_lessons
from recursive_learner.telemetry import (
    record_tool_call,
    set_task,
    mark_completed,
    get_trace,
)
from recursive_learner.probe import run_probe
from recursive_learner.runner import make_executor
from recursive_learner.tools import rl_status, rl_lessons, rl_improve

logger = logging.getLogger(__name__)

# Config (populated at register time from ctx.get_config)
_CONFIG: dict[str, Any] = {}


def _enabled() -> bool:
    val = _CONFIG.get("enabled", True)
    return True if val is None else bool(val)


def _max_variants() -> int:
    val = _CONFIG.get("max_variants", 3)
    try:
        return int(val) if val is not None else 3
    except (TypeError, ValueError):
        return 3


def _runner_mode() -> str:
    val = _CONFIG.get("runner_mode", "signal")
    return str(val) if val else "signal"


def _max_turns() -> int:
    val = _CONFIG.get("max_turns", 12)
    try:
        return int(val) if val is not None else 12
    except (TypeError, ValueError):
        return 12


def _toolsets() -> str:
    val = _CONFIG.get("toolsets", "terminal,browser,web_search,code")
    return str(val) if val else "terminal,browser,web_search,code"


def _judge_model() -> str:
    val = _CONFIG.get("judge_model", "")
    return str(val) if val else ""


def _timeout_s() -> int:
    val = _CONFIG.get("timeout_s", 300)
    try:
        return int(val) if val is not None else 300
    except (TypeError, ValueError):
        return 300


# ── pre_llm_call: inject approach + lessons into context ──────────────────


async def _pre_llm_call(
    session_id: str,
    user_message: str,
    **kwargs: Any,
) -> dict[str, Any] | None:
    if not _enabled():
        return None

    try:
        approach = load_approach()
        lessons = load_lessons(limit=5)

        parts = ["## Recursive Learner: Current Best Approach", approach]

        if lessons:
            parts.append("\n## Relevant Lessons (most recent)")
            for i, lesson in enumerate(lessons[-5:]):
                task = lesson.get("task", "?")
                score = lesson.get("score")
                notes = lesson.get("notes", "")
                parts.append(f"{i + 1}. **{task}** — score={score:.2f} — {notes[:120]}")

        context_block = "\n".join(parts)
        return {"context": context_block}
    except Exception:
        logger.debug("recursive-learner: pre_llm_call failed", exc_info=True)
        return None


# ── post_tool_call: record telemetry ──────────────────────────────────────


async def _post_tool_call(
    session_id: str,
    tool: str,
    args: Any,
    result: Any,
    **kwargs: Any,
) -> None:
    if not _enabled():
        return
    try:
        success = True
        error = None
        if isinstance(result, dict) and not result.get("success", True):
            success = False
            error = result.get("error") or result.get("text")
        duration = 0.0
        if isinstance(result, dict):
            duration = float(result.get("duration_ms", 0.0))
        record_tool_call(
            session_id=session_id,
            tool=tool,
            args=args,
            success=success,
            error=error,
            duration_ms=duration,
        )
    except Exception:
        logger.debug("recursive-learner: post_tool_call failed", exc_info=True)


# ── on_session_end / on_session_finalize: run the learning loop ───────────


async def _on_session_end(
    session_id: str,
    turn_id: str | None = None,
    **kwargs: Any,
) -> None:
    # Only run at the *true* session end (no turn_id), not per-turn
    if turn_id:
        return
    if not _enabled():
        return
    trace = get_trace(session_id, pop=True)
    if not trace or not trace.get("tool_calls"):
        return  # nothing to learn from
    task = trace.get("task") or "unspecified task"
    logger.info("recursive-learner: running signal-mode loop for task=%s", task)
    try:
        run_probe(
            task=task,
            trace=trace,
            max_variants=_max_variants(),
            mode="signal",
        )
    except Exception:
        logger.warning("recursive-learner: on_session_end loop failed", exc_info=True)


async def _on_session_finalize(
    session_id: str,
    **kwargs: Any,
) -> None:
    # Redundant safety: some paths may only call finalize
    await _on_session_end(session_id, turn_id=None)


# ── register ───────────────────────────────────────────────────────────────


def register(ctx: Any) -> None:
    global _CONFIG
    try:
        # Load config snapshot at register time
        get_config = getattr(ctx, "get_config", None)
        if callable(get_config):
            for key in (
                "enabled",
                "max_variants",
                "runner_mode",
                "max_turns",
                "toolsets",
                "judge_model",
                "timeout_s",
            ):
                try:
                    value = get_config(f"hermes-recursive-learner.{key}")
                except Exception:
                    continue
                if value is not None:
                    _CONFIG[key] = value
    except Exception:
        pass

    logger.info(
        "recursive-learner registered (enabled=%s, mode=%s, max_variants=%d)",
        _enabled(),
        _runner_mode(),
        _max_variants(),
    )

    # Hooks
    try:
        ctx.register_hook("pre_llm_call", _pre_llm_call)
        ctx.register_hook("post_tool_call", _post_tool_call)
        ctx.register_hook("on_session_end", _on_session_end)
        ctx.register_hook("on_session_finalize", _on_session_finalize)
    except Exception:
        logger.warning("recursive-learner: hook registration failed", exc_info=True)

    # Tools
    try:
        ctx.register_tool(
            name="rl_status",
            toolset="recursive_learner",
            schema={
                "name": "rl_status",
                "description": "Show recursive-learner status: approach, lesson count, recent scores.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reset": {
                            "type": "boolean",
                            "description": "Admin: reset approach and lessons to defaults",
                            "default": False,
                        },
                    },
                    "required": [],
                },
            },
            handler=rl_status,
        )
        ctx.register_tool(
            name="rl_lessons",
            toolset="recursive_learner",
            schema={
                "name": "rl_lessons",
                "description": "Read the recursive-learner lesson library.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": "Max lessons to return (newest last)",
                            "default": 10,
                        },
                    },
                    "required": [],
                },
            },
            handler=rl_lessons,
        )
        ctx.register_tool(
            name="rl_improve",
            toolset="recursive_learner",
            schema={
                "name": "rl_improve",
                "description": "Run a Propose→Probe→Compose cycle on demand.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "description": "The task description to improve",
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["signal", "judge"],
                            "default": "signal",
                            "description": "Scoring backend",
                        },
                        "max_variants": {
                            "type": "integer",
                            "default": 3,
                            "description": "How many variants to test",
                        },
                        "max_turns": {
                            "type": "integer",
                            "default": 12,
                            "description": "Max turns for judge re-runs",
                        },
                        "toolsets": {
                            "type": "string",
                            "default": "terminal,browser,web_search,code",
                            "description": "Toolsets for judge mode",
                        },
                        "judge_model": {
                            "type": "string",
                            "default": "",
                            "description": "Model for LLM judge (optional)",
                        },
                        "timeout_s": {
                            "type": "integer",
                            "default": 300,
                            "description": "Per-run timeout seconds",
                        },
                    },
                    "required": ["task"],
                },
            },
            handler=rl_improve,
        )
        logger.info("recursive-learner: tools registered (rl_status, rl_lessons, rl_improve)")
    except Exception:
        logger.warning("recursive-learner: tool registration failed", exc_info=True)