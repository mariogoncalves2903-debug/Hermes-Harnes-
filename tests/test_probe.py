"""Tests for probe.py"""

from recursive_learner.probe import run_probe


def test_run_probe_signal(sample_trace):
    result = run_probe("test task", trace=sample_trace, mode="signal", max_variants=3)
    assert result["task"] == "test task"
    assert result["variants_tested"] == 3
    assert result["best_score"] is not None
    assert "composed" in result
    assert "scores" in result
    assert len(result["scores"]) == 3


def test_run_probe_signal_clean(clean_trace):
    result = run_probe("clean task", trace=clean_trace, mode="signal", max_variants=2)
    assert result["variants_tested"] == 2
    assert result["best_score"] == 1.0
    assert result["composed"] is True


def test_run_probe_no_trace():
    result = run_probe("no trace task", trace=None, mode="signal")
    # No defects, should still run and return scores
    assert result["variants_tested"] == 3
    assert result["best_score"] is not None