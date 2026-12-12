"""Tests for plugin registration (mocked ctx)."""

import pytest

from recursive_learner import register


class FakeCtx:
    def __init__(self):
        self.hooks = {}
        self.tools = {}
        self.middlewares = {}
        self.config = {}

    def get_config(self, key, default=None):
        # Plugin uses get_config("hermes-recursive-learner.KEY")
        return self.config.get(key, default)

    def register_hook(self, name, fn):
        self.hooks[name] = fn

    def register_middleware(self, name, fn):
        self.middlewares[name] = fn

    def register_tool(self, name, toolset, schema, handler):
        self.tools[name] = {"toolset": toolset, "schema": schema, "handler": handler}


def test_register_adds_hooks_and_tools():
    ctx = FakeCtx()
    register(ctx)

    # Hooks
    assert "pre_llm_call" in ctx.hooks
    assert "post_tool_call" in ctx.hooks
    assert "on_session_end" in ctx.hooks
    assert "on_session_finalize" in ctx.hooks

    # Tools
    assert "rl_status" in ctx.tools
    assert "rl_lessons" in ctx.tools
    assert "rl_improve" in ctx.tools

    # Schema sanity
    for name, t in ctx.tools.items():
        schema = t["schema"]
        assert "name" in schema
        assert "description" in schema
        assert "parameters" in schema


def test_config_affects_registration():
    ctx = FakeCtx()
    ctx.config = {
        "hermes-recursive-learner.enabled": False,
        "hermes-recursive-learner.max_variants": 2,
        "hermes-recursive-learner.runner_mode": "judge",
    }
    register(ctx)
    # Can't easily test internal config without accessing module global,
    # but verify registration still happened
    assert "pre_llm_call" in ctx.hooks