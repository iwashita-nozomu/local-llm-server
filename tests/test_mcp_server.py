# @dependency-start
# responsibility Tests the standalone LocalLLM MCP entrypoint behavior.
# upstream implementation ../src/local_llm_agent/mcp_server.py exposes MCP-style tools.
# upstream environment ../src/local_llm_agent/models.toml defines default profile metadata.
# upstream environment ../Dockerfile packages the MCP/LLM runtime.
# downstream implementation ../Makefile release-check runs this test suite.
# @dependency-end
# pyright: reportUnknownArgumentType=false
"""Tests for the standalone LocalLLM MCP entrypoint."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_mcp_core(args: tuple[str, ...], stdin: str, env_updates: dict[str, str]) -> str:
    """Run the MCP module as a subprocess and return stdout."""
    test_env = os.environ.copy()
    test_env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    for key in list(test_env):
        if key.startswith("LOCAL_LLM_"):
            test_env.pop(key)
    if env_updates:
        test_env.update(env_updates)
    cwd = Path(test_env.pop("LOCAL_LLM_TEST_CWD", str(PROJECT_ROOT)))
    completed = subprocess.run(
        [sys.executable, "-m", "local_llm_agent.mcp_server", *args],
        check=True,
        text=True,
        input=stdin,
        capture_output=True,
        env=test_env,
        cwd=cwd,
    )
    return completed.stdout


def run_mcp(*args: str) -> str:
    """Run the MCP module without stdin or extra environment."""
    return run_mcp_core(args, "", {})


def test_list_tools_includes_local_llm_namespace() -> None:
    """Tool descriptors use only the LocalLLM namespace."""
    payload = json.loads(run_mcp("--list-tools"))
    names = {str(tool["name"]) for tool in payload["tools"]}

    assert names == {
        "local_llm.health",
        "local_llm.model_info",
        "local_llm.chat",
        "local_llm.ssh_exec",
    }


def test_health_uses_combined_container_profile() -> None:
    """Health reports the combined MCP/LLM container without a live server."""
    result = json.loads(run_mcp("--call", "local_llm.health"))
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["status"] == "ok"
    assert payload["profile"] == "qwen3-4b-instruct-2507-llama-cpp"
    assert payload["container_runtime"] == "Dockerfile"
    assert payload["local_only"] is True


def test_model_info_reads_default_profile_from_submodule() -> None:
    """Model info reads the submodule-local profile catalog without a live server."""
    result = json.loads(run_mcp("--call", "local_llm.model_info"))
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["id"] == "qwen3-4b-instruct-2507-llama-cpp"
    assert payload["serving"] == "llama.cpp"
    assert payload["catalog_found"] is True
    assert payload["profile_found"] is True


def test_model_info_reads_packaged_catalog_from_foreign_cwd(tmp_path: Path) -> None:
    """Package data keeps model info working outside the source checkout."""
    stdout = run_mcp_core(
        ("--call", "local_llm.model_info"),
        "",
        {"LOCAL_LLM_TEST_CWD": str(tmp_path)},
    )
    content = json.loads(stdout)["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["catalog_found"] is True
    assert payload["profile_found"] is True


def test_model_info_missing_catalog_reports_not_found(tmp_path: Path) -> None:
    """Missing catalog paths return a structured not-found payload."""
    missing = tmp_path / "missing.toml"
    result = json.loads(
        run_mcp_core(
            ("--call", "local_llm.model_info"),
            "",
            {"LOCAL_LLM_CATALOG_PATH": str(missing)},
        )
    )
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["catalog_found"] is False


def test_chat_without_endpoint_reports_error() -> None:
    """Chat path reports endpoint errors without hiding MCP wiring failures."""
    result = json.loads(run_mcp("--call", "local_llm.chat", "--args", '{"prompt":"ping"}'))
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["status"] == "error"


def test_jsonrpc_tools_list_shape() -> None:
    """Minimal JSON-RPC handler exposes MCP tools/list shape."""
    stdout = run_mcp_core(("--stdio",), '{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n', {})
    response = json.loads(stdout)

    assert response["id"] == 1
    result = response["result"]
    assert isinstance(result, dict)
    assert len(result["tools"]) == 4


def test_ssh_exec_defaults_to_dry_run_when_allowlisted() -> None:
    """SSH dispatch is dry-run by default even when command is allowlisted."""
    result = json.loads(
        run_mcp_core(
            ("--call", "local_llm.ssh_exec", "--args", '{"command":"true"}'),
            "",
            {"LOCAL_LLM_SSH_ALLOWED_COMMANDS": "true"},
        )
    )
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["dry_run"] is True
    assert payload["allowed"] is True


def test_ssh_exec_rejects_unlisted_command() -> None:
    """SSH dispatch rejects commands outside the explicit allowlist."""
    result = json.loads(
        run_mcp_core(
            ("--call", "local_llm.ssh_exec", "--args", '{"command":"rm -rf /","dry_run":false}'),
            "",
            {"LOCAL_LLM_SSH_ALLOWED_COMMANDS": "true"},
        )
    )
    content = result["content"]
    assert isinstance(content, list)
    payload = json.loads(str(content[0]["text"]))

    assert payload["dry_run"] is True
    assert payload["allowed"] is False
