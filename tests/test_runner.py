"""Tests for runner.py — scoring, defect extraction, trace executors."""

from recursive_learner.runner import (
    RecordedTraceExecutor,
    make_executor,
    _score_trace,
    _extract_defects,
    _score_variant_against_defects,
    _normalize_args,
    _empty_trace,
)


def test_empty_trace():
    t = _empty_trace()
    assert t["tool_calls"] == []
    assert t["retries"] == 0
    assert t["completed"] is False


def test_normalize_args():
    assert _normalize_args(None) == ""
    assert _normalize_args({"b": 2, "a": 1}) == _normalize_args({"a": 1, "b": 2})
    assert _normalize_args({"x": 1}) != _normalize_args({"x": 2})


def test_score_trace_perfect():
    trace = {
        "tool_calls": [
            {"tool": "read_file", "args_hash": "a", "success": True},
        ],
        "retries": 0,
        "completed": True,
        "final_output_chars": 500,
    }
    score, reasons = _score_trace(trace)
    assert score == 1.0
    assert "completed" in reasons


def test_score_trace_failures():
    trace = {
        "tool_calls": [
            {"tool": "terminal", "args_hash": "a", "success": False},
            {"tool": "terminal", "args_hash": "a", "success": False},
        ],
        "retries": 2,
        "completed": False,
        "final_output_chars": 0,
    }
    score, reasons = _score_trace(trace)
    assert score == 0.0
    assert "incomplete" in reasons
    assert any("tool errors" in r for r in reasons)


def test_score_trace_partial():
    # completed but has errors
    trace = {
        "tool_calls": [
            {"tool": "x", "args_hash": "a", "success": True},
            {"tool": "x", "args_hash": "b", "success": False},
        ],
        "retries": 0,
        "completed": True,
        "final_output_chars": 200,
    }
    score, reasons = _score_trace(trace)
    assert 0.0 < score < 1.0


def test_extract_defects_clean():
    assert _extract_defects(_empty_trace()) == []


def test_extract_defects_dirty():
    trace = {
        "tool_calls": [
            {"tool": "download", "args_hash": "dp", "success": False},
        ],
        "retries": 1,
        "completed": True,
        "final_output_chars": 100,
    }
    defects = _extract_defects(trace)
    assert any("tool_error_rate" in d for d in defects)
    assert any("retries=1" in d for d in defects)


def test_score_variant_no_defects():
    score, reasons = _score_variant_against_defects("anything", [])
    assert score == 1.0
    assert "no defects" in reasons[0]


def test_score_variant_addresses_defect():
    variant = "Validate each step. Read the error text. Use terminal and execute_code."
    defects = ["tool_error_rate=50% (2/4)", "repeated_terminal_errors=2"]
    score, reasons = _score_variant_against_defects(variant, defects)
    assert score > 0.0
    assert reasons


def test_recorded_trace_executor(sample_trace):
    executor = RecordedTraceExecutor(sample_trace)
    result = executor.run("variant text with validate and tool", "task")
    assert result["mode"] == "signal"
    assert "score" in result
    assert "defects_observed" in result
    assert len(result["defects_observed"]) > 0


def test_recorded_trace_executor_clean(clean_trace):
    executor = RecordedTraceExecutor(clean_trace)
    result = executor.run("variant", "task")
    assert result["score"] == 1.0
    assert result["defects_observed"] == []


def test_make_executor_signal(sample_trace):
    ex = make_executor("signal", trace=sample_trace)
    assert isinstance(ex, RecordedTraceExecutor)


def test_make_executor_unknown():
    try:
        make_executor("nope")
        assert False, "should raise"
    except ValueError:
        pass