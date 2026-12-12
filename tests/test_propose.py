"""Tests for propose.py"""

from recursive_learner.propose import propose, _defects_from_trace, _lesson_hints


def test_propose_returns_list():
    variants = propose("dummy task")
    assert isinstance(variants, list)
    assert len(variants) == 3
    assert all(isinstance(v, str) and v.strip() for v in variants)


def test_propose_variant_0_is_baseline():
    baseline = load_approach = "BASELINE\n\n1. step\n"
    variants = propose("task", baseline=baseline)
    assert variants[0] == baseline


def test_propose_with_lessons_and_trace():
    baseline = "BASELINE\n\n1. step\n"
    lessons = [
        {"task": "old", "score": 0.9, "notes": "validate early"},
        {"task": "older", "score": 0.5, "notes": "batch calls"},
    ]
    trace = {
        "tool_calls": [
            {"tool": "terminal", "args_hash": "a", "success": False, "error": "exit 1"},
            {"tool": "terminal", "args_hash": "a", "success": False, "error": "exit 1"},
        ],
        "retries": 1,
        "completed": False,
    }
    variants = propose(
        "new task",
        baseline=baseline,
        lessons=lessons,
        trace=trace,
        max_variants=3,
    )
    assert len(variants) == 3
    # variant 1 should mention defects
    assert "tool_error_rate" in variants[1] or "repeated" in variants[1].lower()
    # variant 2 should have tool-first bias
    assert "Tool-First Bias" in variants[2] or "tool-first" in variants[2].lower()


def test_defect_extraction_empty():
    assert _defects_from_trace(None) == []
    assert _defects_from_trace({}) == []
    assert _defects_from_trace({"tool_calls": []}) == []


def test_defect_extraction_errors():
    trace = {
        "tool_calls": [
            {"tool": "terminal", "args_hash": "a", "success": True, "error": None},
            {"tool": "terminal", "args_hash": "a", "success": False, "error": "oops"},
            {"tool": "browser", "args_hash": "b", "success": False, "error": "timeout"},
            {"tool": "terminal", "args_hash": "a", "success": False, "error": "oops"},
        ],
        "retries": 2,
        "completed": False,
    }
    defects = _defects_from_trace(trace)
    assert any("tool_error_rate" in d for d in defects)
    assert any("repeated_terminal_errors" in d for d in defects)
    assert any("redundant_calls" in d for d in defects)
    assert any("retries=2" in d for d in defects)
    assert any("incomplete_output" in d for d in defects)


def test_lesson_hints():
    lessons = [
        {"notes": "always validate"},
        {"notes": ""},
        {"notes": "batch your calls together"},
    ]
    hints = _lesson_hints(lessons)
    assert "always validate" in hints
    assert any("batch your calls" in h for h in hints)
    assert "" not in hints