"""Persistence for the recursive learner: approach template + lesson library.

Two files, both append-mostly:

    approach.md     current best approach template (rewritten on Compose)
    lessons.jsonl   one JSON object per completed loop, one per line

Location resolves in this order:
    1. ``RL_DATA_DIR`` environment variable (tests, custom installs)
    2. ``$HERMES_PLUGIN_DATA/hermes-recursive-learner`` if Hermes sets it
    3. ``~/.hermes/plugin-data/hermes-recursive-learner``
    4. ``<plugin dir>/data`` (last resort, writable in dev checkouts)

Nothing here raises on a missing or corrupt file: a broken lessons line is
skipped, an absent approach returns the shipped default.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Iterable

_PLUGIN_NAME = "hermes-recursive-learner"
_LOCK = threading.RLock()

DEFAULT_APPROACH = """# Current Best Approach

## Method
1. Read the whole request before acting.
2. Break it into the smallest steps that can each be verified.
3. Use a dedicated tool per step instead of reasoning about state:
   terminal for shell/file work, browser for JS pages and logins,
   web_search/web_extract for facts, execute_code for data processing.
4. Verify each step's output before the next one depends on it.
5. Report what actually happened, including anything that failed.

## Habits that pay off
- One command per intent; do not chain unrelated work into one shell line.
- Re-read a file after writing it when the next step depends on its content.
- Prefer an existing skill over improvising a procedure.
- When a tool errors, read the error text before retrying; never retry the
  identical call that just failed.
"""


def _candidate_dirs() -> Iterable[Path]:
    env = os.environ.get("RL_DATA_DIR")
    if env:
        yield Path(env)
    plugin_env = os.environ.get("HERMES_PLUGIN_DATA")
    if plugin_env:
        yield Path(plugin_env) / _PLUGIN_NAME
    home = os.environ.get("HOME") or os.path.expanduser("~")
    yield Path(home) / ".hermes" / "plugin-data" / _PLUGIN_NAME
    yield Path(__file__).resolve().parent.parent / "data"


def data_dir() -> Path:
    """Return the first writable data directory, creating it if needed."""
    last_error: Exception | None = None
    for candidate in _candidate_dirs():
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-probe"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError as exc:  # read-only home, locked dir, etc.
            last_error = exc
            continue
    raise OSError(f"no writable data directory for {_PLUGIN_NAME}: {last_error}")


def approach_path() -> Path:
    return data_dir() / "approach.md"


def lessons_path() -> Path:
    return data_dir() / "lessons.jsonl"


# ── approach ────────────────────────────────────────────────────────────────


def load_approach() -> str:
    """Current approach text, or the shipped default when none is stored."""
    path = approach_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return DEFAULT_APPROACH
    return text if text.strip() else DEFAULT_APPROACH


def save_approach(text: str) -> Path:
    """Replace the stored approach. Returns the path written."""
    if not str(text).strip():
        raise ValueError("refusing to store an empty approach")
    path = approach_path()
    with _LOCK:
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(str(text).rstrip() + "\n", encoding="utf-8")
        tmp.replace(path)
    return path


def reset_approach() -> Path:
    """Restore the shipped default."""
    return save_approach(DEFAULT_APPROACH)


# ── lessons ─────────────────────────────────────────────────────────────────


def load_lessons(limit: int | None = None) -> list[dict[str, Any]]:
    """Newest-last list of lessons. Unparseable lines are skipped."""
    path = lessons_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    lessons: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            lessons.append(entry)
    if limit is not None and limit >= 0:
        return lessons[-limit:] if limit else []
    return lessons


def append_lesson(lesson: dict[str, Any]) -> Path:
    """Append one lesson line, creating the file if needed."""
    path = lessons_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(lesson, ensure_ascii=False, sort_keys=True)
    with _LOCK:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    return path


def count_lessons() -> int:
    return len(load_lessons())


def recent_scores(limit: int = 3) -> list[float]:
    """Scores of the most recent loops, oldest first."""
    out: list[float] = []
    for entry in load_lessons(limit):
        score = entry.get("score")
        if isinstance(score, (int, float)):
            out.append(float(score))
    return out


def clear_lessons() -> None:
    """Delete the lesson library. Used by tests and ``rl_status --reset``."""
    with _LOCK:
        try:
            lessons_path().unlink()
        except OSError:
            pass
