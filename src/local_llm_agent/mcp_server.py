# @dependency-start
# responsibility Exposes the standalone LocalLLM MCP stdio and one-shot CLI entrypoint.
# upstream design ../../README.md documents the LocalLLM container and CLI boundary.
# upstream environment ../../Dockerfile runs this module inside the MCP/LLM container.
# upstream environment models.toml provides model profile metadata.
# downstream implementation ../../tests/test_mcp_server.py validates offline MCP behavior.
# @dependency-end
# pyright: reportMissingImports=false, reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
"""Standalone MCP harness for a LocalLLM container or host endpoint."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from importlib import resources
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]


DEFAULT_PROFILE = "qwen3-4b-instruct-2507-llama-cpp"
DEFAULT_MODEL = "qwen3-4b-instruct-2507"
DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
DEFAULT_CONTAINER_RUNTIME = "Dockerfile"
CHAT_TEMPERATURE = 0.2
CHAT_TIMEOUT_SECONDS = 120
SSH_TIMEOUT_SECONDS = 300

TOOLS = (
    {
        "name": "local_llm.health",
        "description": "Report the configured repo-local LocalLLM container state.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "local_llm.model_info",
        "description": "Return the selected LocalLLM model profile from models.toml.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "local_llm.chat",
        "description": "Send a chat prompt to the container-local llama.cpp HTTP endpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
        },
    },
    {
        "name": "local_llm.ssh_exec",
        "description": "Dry-run or execute an exact allowlisted SSH command.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "dry_run": {"type": "boolean", "default": True},
            },
            "required": ["command"],
        },
    },
)


def submodule_root() -> Path:
    """Return the package checkout root when running from source."""
    return Path(__file__).resolve().parents[2]


def default_catalog_path() -> Path:
    """Resolve models.toml without depending on the parent repository layout."""
    configured = os.environ.get("LOCAL_LLM_CATALOG_PATH")
    if configured:
        return Path(configured)
    candidates = (
        Path.cwd() / "src" / "local_llm_agent" / "models.toml",
        Path.cwd() / "models.toml",
        submodule_root() / "models.toml",
        Path.cwd() / "vendor" / "local-llm-server" / "models.toml",
    )
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return candidate
    return submodule_root() / "models.toml"


def catalog_text() -> str | None:
    """Read catalog text from an explicit path, source checkout, or package data."""
    catalog_path = default_catalog_path()
    if catalog_path.exists():
        return catalog_path.read_text(encoding="utf-8")
    if os.environ.get("LOCAL_LLM_CATALOG_PATH"):
        return None
    packaged = resources.files("local_llm_agent").joinpath("models.toml")
    if packaged.is_file():
        return packaged.read_text(encoding="utf-8")
    return None


def selected_runtime() -> tuple[str, str, str]:
    """Return selected profile, model, and base URL from process environment."""
    return (
        os.environ.get("LOCAL_LLM_PROFILE", DEFAULT_PROFILE),
        os.environ.get("LOCAL_LLM_MODEL", DEFAULT_MODEL),
        os.environ.get("LOCAL_LLM_BASE_URL", DEFAULT_BASE_URL),
    )


def text_content(payload: object) -> dict[str, Any]:
    """Wrap a JSON-serializable payload in MCP text content."""
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


def health_payload() -> dict[str, Any]:
    """Return configured LocalLLM runtime metadata."""
    selected_profile, selected_model, base_url = selected_runtime()
    return {
        "status": "ok",
        "local_only": True,
        "container_runtime": os.environ.get(
            "LOCAL_LLM_CONTAINER_RUNTIME", DEFAULT_CONTAINER_RUNTIME
        ),
        "profile": selected_profile,
        "model": selected_model,
        "base_url": base_url,
    }


def model_info_payload() -> dict[str, Any]:
    """Return the selected profile entry from the model catalog."""
    selected_profile, _selected_model, _base_url = selected_runtime()
    payload: dict[str, Any] = {"id": selected_profile, "catalog_found": False}
    text = catalog_text()
    if text is not None:
        payload = {
            "id": selected_profile,
            "catalog_found": True,
            "profile_found": False,
        }
        catalog = tomllib.loads(text)
        for profile in catalog.get("models", []):
            if profile.get("id") == selected_profile:
                payload = dict(profile) | {"catalog_found": True, "profile_found": True}
                break
    return payload


def chat_payload(tool_args: dict[str, object]) -> dict[str, Any]:
    """Call the configured OpenAI-compatible chat endpoint."""
    _selected_profile, selected_model, base_url = selected_runtime()
    body = json.dumps(
        {
            "model": selected_model,
            "messages": [{"role": "user", "content": str(tool_args.get("prompt", ""))}],
            "temperature": CHAT_TEMPERATURE,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=CHAT_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        payload = {"status": "error", "error": str(exc)}
    if isinstance(payload, dict):
        return payload
    return {"status": "error", "error": "chat endpoint returned non-object JSON"}


def allowed_ssh_commands(raw_allowed: str) -> set[str]:
    """Parse exact allowlisted SSH commands."""
    return {
        item.strip()
        for line in raw_allowed.splitlines()
        for item in line.split(";")
        if item.strip()
    }


def ssh_exec_payload(tool_args: dict[str, object]) -> dict[str, Any]:
    """Dry-run or execute an exact allowlisted SSH command."""
    command = str(tool_args.get("command", ""))
    allowed_commands = allowed_ssh_commands(os.environ.get("LOCAL_LLM_SSH_ALLOWED_COMMANDS", ""))
    target_host = os.environ.get("LOCAL_LLM_SSH_HOST", "")
    target_user = os.environ.get("LOCAL_LLM_SSH_USER", "")
    target = f"{target_user}@{target_host}" if target_user else target_host
    dry_run = bool(tool_args.get("dry_run", True))
    if dry_run or command not in allowed_commands:
        return {
            "dry_run": True,
            "allowed": command in allowed_commands,
            "target": target,
            "command": command,
        }
    completed = subprocess.run(
        [
            "ssh",
            "-p",
            os.environ.get("LOCAL_LLM_SSH_PORT", "22"),
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            target,
            command,
        ],
        check=False,
        text=True,
        capture_output=True,
        timeout=SSH_TIMEOUT_SECONDS,
    )
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def call_tool(tool_name: str, tool_args: dict[str, object]) -> dict[str, Any]:
    """Dispatch one MCP tool call."""
    if tool_name == "local_llm.health":
        return text_content(health_payload())
    if tool_name == "local_llm.model_info":
        return text_content(model_info_payload())
    if tool_name == "local_llm.chat":
        return text_content(chat_payload(tool_args))
    if tool_name == "local_llm.ssh_exec":
        return text_content(ssh_exec_payload(tool_args))
    raise ValueError(f"unknown tool: {tool_name}")


def stdio_messages() -> Iterator[dict[str, Any]]:
    """Yield JSON-RPC messages from stdin."""
    for line in sys.stdin:
        yield json.loads(line)


def pending_messages(args: argparse.Namespace) -> Iterable[dict[str, Any]]:
    """Build the message stream for CLI one-shot or stdio mode."""
    if args.call:
        return (
            {
                "id": "cli",
                "method": "tools/call",
                "params": {"name": args.call, "arguments": json.loads(args.args)},
            },
        )
    return stdio_messages()


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC style message."""
    method = message.get("method")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "local-llm-mcp", "version": "0.1.0"},
        }
    if method == "tools/list":
        return {"tools": list(TOOLS)}
    if method == "tools/call":
        params = message.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("tools/call params must be an object")
        tool_args = params.get("arguments", {})
        if not isinstance(tool_args, dict):
            raise ValueError("tools/call arguments must be an object")
        return call_tool(str(params.get("name")), tool_args)
    raise ValueError(f"unsupported method: {method}")


def build_parser() -> argparse.ArgumentParser:
    """Build the MCP command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--list-tools", action="store_true")
    parser.add_argument("--call")
    parser.add_argument("--args", default="{}")
    return parser


def main() -> int:
    """Run the MCP command line."""
    parser = build_parser()
    args = parser.parse_args()
    if not args.stdio and not args.list_tools and not args.call:
        parser.error("choose --stdio, --list-tools, or --call")

    if args.list_tools:
        print(json.dumps({"tools": list(TOOLS)}, ensure_ascii=False))
        return 0

    for message in pending_messages(args):
        result = handle_message(message)
        if result is None:
            continue
        if args.call:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(
                json.dumps({"jsonrpc": "2.0", "id": message.get("id"), "result": result}),
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
