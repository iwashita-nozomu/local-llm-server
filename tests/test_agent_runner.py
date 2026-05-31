# @dependency-start
# responsibility Tests the standalone Pydantic AI LocalLLM agent runner.
# upstream implementation ../src/local_llm_agent/agent_runner.py builds the local agent.
# upstream implementation ../src/local_llm_agent/mcp_server.py provides the MCP tool provider.
# upstream environment ../src/local_llm_agent/models.toml defines default profile metadata.
# downstream implementation ../Makefile release-check runs this test suite.
# @dependency-end
"""Tests for the standalone Pydantic AI agent runner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_LLM_ENV_PREFIXES = ("LOCAL_LLM_",)


def run_agent_cli(*args: str, env_updates: dict[str, str] | None = None) -> dict[str, object]:
    """Run the agent module as a subprocess and decode its JSON payload."""
    test_env = {
        key: value
        for key, value in os.environ.items()
        if not any(key.startswith(prefix) for prefix in LOCAL_LLM_ENV_PREFIXES)
    }
    test_env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    if env_updates:
        test_env.update(env_updates)
    completed = subprocess.run(
        [sys.executable, "-m", "local_llm_agent.agent_runner", *args],
        check=True,
        text=True,
        capture_output=True,
        env=test_env,
        cwd=PROJECT_ROOT,
    )
    payload = json.loads(completed.stdout)
    assert isinstance(payload, dict)
    return cast(dict[str, object], payload)


def test_agent_runner_reads_environment_settings() -> None:
    """Settings are resolved from the process environment instead of a custom parser."""
    payload = run_agent_cli(
        env_updates={
            "LOCAL_LLM_BASE_URL": "http://127.0.0.1:9999/v1",
            "LOCAL_LLM_MODEL": "unit-model",
            "LOCAL_LLM_PROFILE": "unit-profile",
            "LOCAL_LLM_AGENT_MAX_TOKENS": "33",
            "LOCAL_LLM_AGENT_TIMEOUT_SECONDS": "9.5",
            "LOCAL_LLM_AGENT_REQUEST_LIMIT": "3",
            "LOCAL_LLM_AGENT_TOOL_CALLS_LIMIT": "5",
            "LOCAL_LLM_AGENT_OFFLINE": "true",
        }
    )

    assert payload["base_url"] == "http://127.0.0.1:9999/v1"
    assert payload["model"] == "unit-model"
    assert payload["profile"] == "unit-profile"
    assert payload["offline"] is True
    assert payload["output"] == "offline local agent ready"


def test_cli_args_override_environment() -> None:
    """Explicit CLI values win over process environment defaults."""
    payload = run_agent_cli(
        "--model",
        "cli-model",
        "--base-url",
        "http://cli/v1",
        "--offline",
        env_updates={
            "LOCAL_LLM_MODEL": "env-model",
            "LOCAL_LLM_BASE_URL": "http://env/v1",
        },
    )

    assert payload["model"] == "cli-model"
    assert payload["base_url"] == "http://cli/v1"
    assert payload["offline"] is True


def test_offline_agent_uses_pydantic_ai_mcp_toolset() -> None:
    """Offline smoke exercises Pydantic AI MCP toolset wiring without a live server."""
    payload = run_agent_cli("--offline", "--prompt", "Use the available local tools.")
    usage = payload["usage"]

    assert payload["agent_package"] == "pydantic-ai-slim[mcp,openai]"
    assert payload["output"] == "offline local agent ready"
    assert payload["offline"] is True
    assert isinstance(usage, dict)
    assert usage["tool_calls"] == 2
    assert payload["mcp_tools"] == ["local_llm.health", "local_llm.model_info"]


def test_agent_can_expose_all_mcp_tools_when_requested() -> None:
    """The runner delegates tool discovery/filtering to Pydantic AI MCP toolsets."""
    payload = run_agent_cli("--offline", "--allowed-mcp-tools", "*")
    usage = payload["usage"]

    assert isinstance(usage, dict)
    assert usage["tool_calls"] == 4
    assert payload["mcp_tools"] == ["*"]
