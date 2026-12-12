"""Tests for telemetry.py"""

from recursive_learner.telemetry import (
    record_tool_call,
    get_trace,
    set_task,
    mark_completed,
    clear,
    stats,
)


def setup_function():
    clear()


def test_record_and_get():
    record_tool_call(
        session_id="s1",
        tool="terminal",
        args={"cmd": "ls"},
        success=True,
        duration_ms=5,
    )
    trace = get_trace("s1")
    assert trace is not None
    assert len(trace["tool_calls"]) == 1
    assert trace["tool_calls"][0]["tool"] == "terminal"
    assert trace["tool_calls"][0]["success"] is True


def test_retry_detection():
    record_tool_call(session_id="s1", tool="terminal", args={"cmd": "ls"})
    record_tool_call(session_id="s1", tool="terminal", args={"cmd": "ls"})
    trace = get_trace("s1")
    assert trace["retries"] == 1


def test_error_recorded():
    record_tool_call(
        session_id="s1",
        tool="terminal",
        args={"cmd": "ls"},
        success=False,
        error="exit code 1",
    )
    trace = get_trace("s1")
    assert trace["tool_calls"][0]["success"] is False
    assert "exit code 1" in trace["tool_calls"][0]["error"]


def test_set_task_and_complete():
    set_task(session_id="s2", task="fix thing")
    mark_completed(session_id="s2", final_output_chars=300)
    trace = get_trace("s2")
    assert trace["task"] == "fix thing"
    assert trace["completed"] is True
    assert trace["final_output_chars"] == 300


def test_pop_trace():
    record_tool_call(session_id="s3", tool="x", args={})
    assert get_trace("s3") is not None
    assert get_trace("s3", pop=True) is not None
    assert get_trace("s3") is None


def test_clear_all():
    record_tool_call(session_id="a", tool="x", args={})
    record_tool_call(session_id="b", tool="y", args={})
    assert get_trace("a") is not None
    clear()
    assert get_trace("a") is None
    assert get_trace("b") is None


def test_stats():
    record_tool_call(session_id="a", tool="x", args={})
    s = stats()
    assert s["sessions_tracked"] >= 1
    assert "a" in s["session_ids"]


def test_no_session_id_uses_anonymous():
    record_tool_call(session_id=None, tool="z", args={})
    assert get_trace(None) is not None