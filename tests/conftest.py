"""Shared test fixtures: isolate RL_DATA_DIR per test session."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

# Make the plugin root importable
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own RL_DATA_DIR so no test touches real data."""
    monkeypatch.setenv("RL_DATA_DIR", str(tmp_path / "rl-data"))
    yield


@pytest.fixture
def sample_trace():
    """A trace with one error, one redundant call, and a retry."""
    return {
        "task": "fix login bug",
        "tool_calls": [
            {"tool": "terminal", "args_hash": "aaa", "success": True, "error": None, "duration_ms": 10},
            {"tool": "terminal", "args_hash": "aaa", "success": False, "error": "exit 1", "duration_ms": 20},
            {"tool": "read_file", "args_hash": "bbb", "success": True, "error": None, "duration_ms": 5},
            {"tool": "terminal", "args_hash": "aaa", "success": False, "error": "exit 1", "duration_ms": 20},
        ],
        "retries": 2,
        "completed": True,
        "final_output_chars": 200,
        "duration_s": 12.5,
    }


@pytest.fixture
def clean_trace():
    """A trace with no defects."""
    return {
        "task": "read a file",
        "tool_calls": [
            {"tool": "read_file", "args_hash": "xyz", "success": True, "error": None, "duration_ms": 3},
        ],
        "retries": 0,
        "completed": True,
        "final_output_chars": 500,
        "duration_s": 1.0,
    }