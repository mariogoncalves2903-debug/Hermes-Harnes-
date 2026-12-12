"""Telemetry: record real tool-call traces per session.

The ``post_tool_call`` hook feeds this module. On session end the accumulated
trace is handed to the Propose→Probe→Compose loop (signal mode) or kept as
context (judge mode).

Design constraints:
- Bounded memory: one session at most ``MAX_SESSIONS`` entries, each with at
  most ``MAX_CALLS_PER_SESSION`` tool calls.
- No prompt text is stored — only tool name, a hash of args, success/error
  class, and timing.
- Fails soft: any error is logged and swallowed so it never breaks a turn.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)

MAX_SESSIONS = 64
MAX_CALLS_PER_SESSION = 500

_LOCK = threading.RLock()
_SESSIONS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def _session_key(session_id: str | None) -> str:
    return str(session_id or "__anonymous__")


def _args_hash(args: Any) -> str:
    """Stable short hash of tool args. Never stores the raw arguments."""
    try:
        raw = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        raw = repr(args)
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:12]


def _new_session(task: str | None = None) -> dict[str, Any]:
    return {
        "task": task or "",
        "tool_calls": [],
        "retries": 0,
        "completed": False,
        "started_at": time.time(),
        "final_output_chars": 0,
        "seen_calls": {},  # key -> count, for retry detection
    }


def record_tool_call(
    *,
    session_id: str | None = None,
    tool: str = "",
    args: Any = None,
    success: bool = True,
    error: str | None = None,
    duration_ms: float = 0.0,
    **kwargs: Any,
) -> None:
    """post_tool_call hook entry point."""
    try:
        sid = _session_key(session_id)
        with _LOCK:
            sess = _SESSIONS.get(sid)
            if sess is None:
                sess = _new_session()
                _SESSIONS[sid] = sess
            _SESSIONS.move_to_end(sid)

            if len(sess["tool_calls"]) >= MAX_CALLS_PER_SESSION:
                return  # bound reached; stop recording

            key = f"{tool}|{_args_hash(args)}"
            count = sess["seen_calls"].get(key, 0)
            sess["seen_calls"][key] = count + 1
            if count > 0:
                sess["retries"] += 1

            sess["tool_calls"].append(
                {
                    "tool": str(tool),
                    "args_hash": _args_hash(args),
                    "success": bool(success),
                    "error": (str(error)[:200] if error else None),
                    "duration_ms": float(duration_ms or 0.0),
                    "at": time.time(),
                }
            )

            while len(_SESSIONS) > MAX_SESSIONS:
                _SESSIONS.popitem(last=False)
    except Exception:
        logger.debug("recursive-learner telemetry: record failed", exc_info=True)


def set_task(session_id: str | None = None, task: str = "") -> None:
    """Associate a task description with a session (called from pre_llm_call)."""
    try:
        sid = _session_key(session_id)
        with _LOCK:
            sess = _SESSIONS.get(sid)
            if sess is None:
                sess = _new_session()
                _SESSIONS[sid] = sess
            if task:
                sess["task"] = str(task)[:2000]
            sess["completed"] = True  # at least one turn started
    except Exception:
        logger.debug("recursive-learner telemetry: set_task failed", exc_info=True)


def mark_completed(session_id: str | None = None, final_output_chars: int = 0) -> None:
    try:
        sid = _session_key(session_id)
        with _LOCK:
            sess = _SESSIONS.get(sid)
            if sess is not None:
                sess["completed"] = True
                if final_output_chars:
                    sess["final_output_chars"] = int(final_output_chars)
    except Exception:
        logger.debug("recursive-learner telemetry: mark_completed failed", exc_info=True)


def get_trace(session_id: str | None = None, *, pop: bool = False) -> dict[str, Any] | None:
    """Return a snapshot of the session trace (or None if never recorded)."""
    sid = _session_key(session_id)
    with _LOCK:
        sess = _SESSIONS.get(sid)
        if sess is None:
            return None
        trace = {
            "tool_calls": list(sess["tool_calls"]),
            "retries": sess["retries"],
            "completed": sess["completed"],
            "final_output_chars": sess["final_output_chars"],
            "duration_s": max(0.0, time.time() - sess["started_at"]),
            "task": sess["task"],
        }
        if pop:
            _SESSIONS.pop(sid, None)
        return trace


def clear(session_id: str | None = None) -> None:
    """Forget one session's trace (or all when session_id is None)."""
    with _LOCK:
        if session_id is None:
            _SESSIONS.clear()
        else:
            _SESSIONS.pop(_session_key(session_id), None)


def stats() -> dict[str, Any]:
    """Diagnostics for rl_status."""
    with _LOCK:
        return {
            "sessions_tracked": len(_SESSIONS),
            "session_ids": list(_SESSIONS.keys()),
            "max_sessions": MAX_SESSIONS,
            "max_calls_per_session": MAX_CALLS_PER_SESSION,
        }