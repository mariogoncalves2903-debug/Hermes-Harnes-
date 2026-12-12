"""Executor protocol and implementations.

An *Executor* runs a (variant, task) pair and returns a trace dictionary that
can be scored deterministically. Two backends:

* ``RecordedTraceExecutor`` — replays the *already observed* trace from the
  just-completed session. Free, instant, uses real execution data. This is the
  ``signal`` mode backend.
* ``HermesSubprocessExecutor`` — spawns ``hermes chat --oneshot`` with the
  variant injected into the system prompt. Costs tokens + time. This is the
  ``judge`` mode backend (ground-truth re-execution).
"""

from __future__ import annotations

import abc
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Protocol


# ── trace schema ────────────────────────────────────────────────────────────


def _empty_trace() -> dict[str, Any]:
    return {
        "tool_calls": [],
        "retries": 0,
        "completed": False,
        "final_output_chars": 0,
        "duration_s": 0.0,
    }


def _normalize_args(args: dict[str, Any] | None) -> str:
    """Stable string for deduping identical calls."""
    if not args:
        return ""
    return json.dumps(args, sort_keys=True, ensure_ascii=False)


# ── executor protocol ───────────────────────────────────────────────────────


class Executor(Protocol):
    def run(self, variant: str, task: str) -> dict[str, Any]:
        """Execute the task with this variant as the guiding approach.

        Returns a trace dict with keys:
        - tool_calls: list of {"tool", "args_hash", "success", "duration_ms", "error"}
        - retries: int
        - completed: bool
        - final_output_chars: int
        - duration_s: float
        """
        ...


# ── recorded-trace executor (signal mode) ───────────────────────────────────


class RecordedTraceExecutor:
    """Scores variants against the *already recorded* trace of the real run.

    This does NOT re-execute. It measures how well a variant's declared habits
    match the defects actually observed. Deterministic, free, honest about
    being a proxy.
    """

    def __init__(self, trace: dict[str, Any] | None = None):
        self._trace = trace or _empty_trace()

    def run(self, variant: str, task: str) -> dict[str, Any]:
        defects = _extract_defects(self._trace)
        score, reasons = _score_variant_against_defects(variant, defects)
        return {
            "tool_calls": [],  # not a new execution
            "retries": 0,
            "completed": True,
            "final_output_chars": len(variant),
            "duration_s": 0.0,
            "score": score,
            "reasons": reasons,
            "mode": "signal",
            "defects_observed": defects,
        }


# ── hermes subprocess executor (judge mode) ─────────────────────────────────


HERMES_CLI = os.environ.get(
    "HERMES_CLI",
    r"C:\Program Files\WindowsApps\NousResearchInc.HermesAgent_2026.8261.190.0_x64__sznbd6dv1j3v4\app\resources\agent-payload\bin\hermes.exe",
)


def _hermes_cli_path() -> Path:
    p = Path(HERMES_CLI)
    if p.exists():
        return p
    # Try common fallbacks
    for candidate in (
        Path(r"C:\Program Files\Hermes\hermes.exe"),
        Path.home() / ".local" / "bin" / "hermes",
        Path("/usr/local/bin/hermes"),
        Path("/opt/homebrew/bin/hermes"),
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        "hermes CLI not found. Set HERMES_CLI env var or install hermes."
    )


class HermesSubprocessExecutor:
    """Real re-execution via ``hermes chat --oneshot``.

    Writes a temp file with: system prompt = variant, user prompt = task.
    Runs hermes with ``--oneshot -Q --format stream-json``.
    Parses the stream-json events into the standard trace schema.
    """

    def __init__(
        self,
        *,
        max_turns: int = 12,
        toolsets: str = "terminal,browser,web_search,code",
        model: str | None = None,
        timeout_s: int = 300,
        workdir: Path | None = None,
    ):
        self.max_turns = max_turns
        self.toolsets = toolsets
        self.model = model
        self.timeout_s = timeout_s
        self.workdir = workdir or Path(tempfile.gettempdir()) / "rl-runs"
        self.workdir.mkdir(parents=True, exist_ok=True)

    def run(self, variant: str, task: str) -> dict[str, Any]:
        # Build the prompt
        system = f"{variant.strip()}\n\n---\nYour task: {task}"
        user = task

        # Write to temp file for --query-file (avoids shell quoting hell)
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as f:
            f.write(user)
            query_file = Path(f.name)

        try:
            return self._execute(query_file, system)
        finally:
            try:
                query_file.unlink()
            except OSError:
                pass

    def _execute(self, query_file: Path, system: str) -> dict[str, Any]:
        hermes = _hermes_cli_path()
        cmd = [
            str(hermes),
            "chat",
            "--query-file",
            str(query_file),
            "--oneshot",
            "-Q",
            "--format",
            "stream-json",
            "--max-turns",
            str(self.max_turns),
            "-t",
            self.toolsets,
        ]
        if self.model:
            cmd.extend(["-m", self.model])

        # Inject system prompt via env (hermes respects HERMES_SYSTEM_PROMPT)
        env = os.environ.copy()
        env["HERMES_SYSTEM_PROMPT"] = system

        start = time.time()
        tool_calls: list[dict[str, Any]] = []
        retries = 0
        final_output = ""
        completed = False

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                env=env,
                cwd=self.workdir,
            )
            duration = time.time() - start

            # Parse stream-json output
            stdout = proc.stdout
            if stdout:
                tool_calls, final_output, completed, retries = self._parse_stream_json(
                    stdout
                )
        except subprocess.TimeoutExpired as exc:
            duration = self.timeout_s
            tool_calls = []
            final_output = f"[timeout after {self.timeout_s}s]"
            completed = False
            if exc.stdout:
                tool_calls, final_output, completed, retries = self._parse_stream_json(
                    exc.stdout
                )
        except subprocess.CalledProcessError as exc:
            duration = time.time() - start
            tool_calls = []
            final_output = exc.stderr or exc.stdout or "[process error]"
            completed = False

        # Deterministic score from trace
        trace = {
            "tool_calls": tool_calls,
            "retries": retries,
            "completed": completed,
            "final_output_chars": len(final_output),
            "duration_s": duration,
        }
        score, reasons = _score_trace(trace)

        trace.update(
            {
                "score": score,
                "reasons": reasons,
                "mode": "judge",
                "final_output": final_output[:5000],
            }
        )
        return trace

    def _parse_stream_json(self, stdout: str) -> tuple[list, str, bool, int]:
        """Parse hermes --format stream-json stdout.

        Returns (tool_calls, final_output, completed, retries).
        """
        tool_calls: list[dict[str, Any]] = []
        final_parts: list[str] = []
        retries = 0
        call_keys: dict[str, int] = {}

        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = event.get("type")
            if etype == "tool_call":
                tool = event.get("tool", "?")
                args = event.get("args", {})
                args_hash = _normalize_args(args)
                key = f"{tool}:{args_hash}"
                call_keys[key] = call_keys.get(key, 0) + 1
                if call_keys[key] > 1:
                    retries += 1
                tool_calls.append(
                    {
                        "tool": tool,
                        "args_hash": args_hash,
                        "success": True,  # don't know yet
                        "duration_ms": 0,
                        "error": None,
                    }
                )
            elif etype == "tool_result":
                tool = event.get("tool", "?")
                success = event.get("success", True)
                error = event.get("error")
                duration = event.get("duration_ms", 0)
                # Update the most recent matching tool_call
                for tc in reversed(tool_calls):
                    if tc["tool"] == tool:
                        tc["success"] = success
                        tc["duration_ms"] = duration
                        tc["error"] = error
                        break
            elif etype in ("assistant", "text", "final"):
                text = event.get("text") or event.get("content") or ""
                if text:
                    final_parts.append(text)

        final_output = "".join(final_parts)
        completed = bool(final_output.strip())
        return tool_calls, final_output, completed, retries


# ── scoring helpers ─────────────────────────────────────────────────────────


def _extract_defects(trace: dict[str, Any]) -> list[str]:
    """Same defect extraction as propose._defects_from_trace (kept here for DRY)."""
    defects: list[str] = []
    calls = trace.get("tool_calls") or []
    if not calls:
        return defects
    errors = [c for c in calls if not c.get("success", True)]
    if errors:
        rate = len(errors) / max(1, len(calls))
        defects.append(f"tool_error_rate={rate:.0%} ({len(errors)}/{len(calls)})")
        from collections import Counter

        by_tool = Counter(c.get("tool", "?") for c in errors)
        for tool, cnt in by_tool.most_common(3):
            defects.append(f"repeated_{tool}_errors={cnt}")
    from collections import defaultdict

    seen = defaultdict(int)
    for c in calls:
        key = (c.get("tool"), c.get("args_hash"))
        seen[key] += 1
    redundant = sum(cnt - 1 for cnt in seen.values() if cnt > 1)
    if redundant:
        defects.append(f"redundant_calls={redundant}")
    retries = trace.get("retries", 0)
    if retries:
        defects.append(f"retries={retries}")
    if not trace.get("completed", True):
        defects.append("incomplete_output")
    return defects


_POSITIVE_PATTERNS = [
    r"\bvalidate\b",
    r"\bverify\b",
    r"\bcheck\b",
    r"\btest\b",
    r"\btool\b",
    r"\bterminal\b",
    r"\bbrowser\b",
    r"\bexecute_code\b",
    r"\bweb_search\b",
    r"\bweb_extract\b",
    r"\bsearch_files\b",
    r"\bread_file\b",
    r"\bwrite_file\b",
    r"\bimmediate\b",
    r"\bbefore.*next\b",
    r"\bdon[']?t.*assume\b",
]


def _score_variant_against_defects(
    variant: str, defects: list[str]
) -> tuple[float, list[str]]:
    """Score how well a variant addresses the observed defects.

    Deterministic heuristic: each positive pattern in the variant that maps
    to a defect category gives +0.1. Clamped to [0, 1].
    """
    if not defects:
        return 1.0, ["no defects observed; baseline adequate"]
    reasons: list[str] = []
    variant_lower = variant.lower()
    score = 0.0

    # Map defect categories to keywords that mitigate them
    mitigations = {
        "tool_error_rate": ["tool", "terminal", "browser", "execute_code", "validate", "verify", "check"],
        "repeated_errors": ["validate", "verify", "read.*error", "change.*one", "retry.*once", "switch.*strategy"],
        "redundant_calls": ["batch", "one.*command", "dedup", "cache", "before.*next"],
        "retries": ["read.*error", "change.*one", "retry.*once", "switch.*strategy"],
        "incomplete_output": ["verify", "validate", "complete", "output", "report"],
    }

    for defect in defects:
        matched = False
        for category, keywords in mitigations.items():
            if category in defect:
                for kw in keywords:
                    if re.search(kw, variant_lower):
                        score += 0.1
                        reasons.append(f"addresses {defect} via '{kw}'")
                        matched = True
                        break
                if matched:
                    break

    # Base score from positive patterns in the variant
    for pat in _POSITIVE_PATTERNS:
        if re.search(pat, variant_lower):
            score += 0.02

    score = min(1.0, score)
    if not reasons:
        reasons.append("no explicit defect mitigations found")
    return score, reasons


def _score_trace(trace: dict[str, Any]) -> tuple[float, list[str]]:
    """Score a *real execution trace* deterministically.

    Higher is better. Components:
    - completed: +0.3
    - zero tool errors: +0.3
    - zero redundant calls: +0.2
    - zero retries: +0.1
    - output length > 100: +0.1
    """
    score = 0.0
    reasons: list[str] = []
    calls = trace.get("tool_calls") or []

    if trace.get("completed"):
        score += 0.3
        reasons.append("completed")
    else:
        reasons.append("incomplete")

    errors = [c for c in calls if not c.get("success", True)]
    if not errors:
        score += 0.3
        reasons.append("zero tool errors")
    else:
        reasons.append(f"{len(errors)} tool errors")

    from collections import defaultdict

    seen = defaultdict(int)
    for c in calls:
        seen[(c.get("tool"), c.get("args_hash"))] += 1
    redundant = sum(cnt - 1 for cnt in seen.values() if cnt > 1)
    if redundant == 0:
        score += 0.2
        reasons.append("no redundant calls")
    else:
        reasons.append(f"{redundant} redundant calls")

    retries = trace.get("retries", 0)
    if retries == 0:
        score += 0.1
        reasons.append("no retries")
    else:
        reasons.append(f"{retries} retries")

    if trace.get("final_output_chars", 0) > 100:
        score += 0.1
        reasons.append("substantial output")

    return min(1.0, score), reasons


# ── factory ─────────────────────────────────────────────────────────────────


def make_executor(
    mode: str,
    trace: dict[str, Any] | None = None,
    **kwargs,
) -> Executor:
    if mode == "signal":
        return RecordedTraceExecutor(trace)
    if mode == "judge":
        return HermesSubprocessExecutor(**kwargs)
    raise ValueError(f"unknown executor mode: {mode}")