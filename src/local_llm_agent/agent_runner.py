# @dependency-start
# responsibility Provides a Pydantic AI CLI runner for standalone LocalLLM endpoints.
# upstream design ../../README.md local LLM runtime guidance.
# upstream implementation mcp_server.py exposes the MCP tool provider used by Pydantic AI.
# upstream environment ../../pyproject.toml declares pydantic-ai runtime dependency.
# downstream implementation ../../tests/test_agent_runner.py validates offline agent behavior.
# @dependency-end
# pyright: reportMissingImports=false, reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
"""Pydantic AI CLI runner for a standalone LocalLLM endpoint."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path
from typing import Any

from fastmcp.client.transports import StdioTransport
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits

from local_llm_agent.mcp_server import DEFAULT_BASE_URL, DEFAULT_MODEL, DEFAULT_PROFILE

AGENT_PACKAGE = "pydantic-ai-slim[mcp,openai]"
DEFAULT_API_KEY = "local-llm"
DEFAULT_SYSTEM_PROMPT = (
    "You are a local-only agent running through this repository's LocalLLM endpoint. "
    "Use available MCP tools for local runtime metadata when useful."
)
DEFAULT_ALLOWED_MCP_TOOLS = "local_llm.health,local_llm.model_info"


def source_path() -> str:
    """Return the source path needed by subprocess module execution."""
    return str(Path(__file__).resolve().parents[1])


def subprocess_environment() -> dict[str, str]:
    """Return environment for the MCP stdio subprocess."""
    tool_env = os.environ.copy()
    existing = tool_env.get("PYTHONPATH", "")
    local_source = source_path()
    if existing:
        tool_env["PYTHONPATH"] = f"{local_source}{os.pathsep}{existing}"
    else:
        tool_env["PYTHONPATH"] = local_source
    return tool_env


def build_parser() -> argparse.ArgumentParser:
    """Build the agent command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", default="Report local LLM agent readiness.")
    parser.add_argument("--base-url", default=os.environ.get("LOCAL_LLM_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--model", default=os.environ.get("LOCAL_LLM_MODEL", DEFAULT_MODEL))
    parser.add_argument("--api-key", default=os.environ.get("LOCAL_LLM_API_KEY", DEFAULT_API_KEY))
    parser.add_argument("--profile", default=os.environ.get("LOCAL_LLM_PROFILE", DEFAULT_PROFILE))
    parser.add_argument(
        "--system-prompt",
        default=os.environ.get("LOCAL_LLM_AGENT_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT),
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=float(
            os.environ.get(
                "LOCAL_LLM_AGENT_TEMPERATURE",
                os.environ.get("LOCAL_LLM_TEMPERATURE", "0.2"),
            )
        ),
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=int(
            os.environ.get("LOCAL_LLM_AGENT_MAX_TOKENS", os.environ.get("LOCAL_LLM_MAX_TOKENS", "256"))
        ),
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(
            os.environ.get(
                "LOCAL_LLM_AGENT_TIMEOUT_SECONDS",
                os.environ.get("LOCAL_LLM_TIMEOUT_SECONDS", "120"),
            )
        ),
    )
    parser.add_argument(
        "--request-limit",
        type=int,
        default=int(os.environ.get("LOCAL_LLM_AGENT_REQUEST_LIMIT", "4")),
    )
    parser.add_argument(
        "--tool-calls-limit",
        type=int,
        default=int(os.environ.get("LOCAL_LLM_AGENT_TOOL_CALLS_LIMIT", "8")),
    )
    parser.add_argument(
        "--allowed-mcp-tools",
        default=os.environ.get("LOCAL_LLM_AGENT_MCP_TOOLS", DEFAULT_ALLOWED_MCP_TOOLS),
        help="Comma-separated MCP tool names exposed to the agent; use '*' for all tools.",
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--text", action="store_true", help="Print only the agent output text.")
    return parser


def select_model(args: argparse.Namespace, model_settings: ModelSettings) -> tuple[Model, bool]:
    """Build either the offline test model or the live OpenAI-compatible model."""
    if bool(args.offline) or os.environ.get("LOCAL_LLM_AGENT_OFFLINE", "").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return TestModel(call_tools="all", custom_output_text="offline local agent ready"), True
    return (
        OpenAIChatModel(
            args.model,
            provider=OpenAIProvider(base_url=args.base_url, api_key=args.api_key),
            profile=OpenAIModelProfile(
                openai_supports_strict_tool_definition=False,
                openai_supports_tool_choice_required=False,
                openai_chat_supports_multiple_system_messages=False,
            ),
            settings=model_settings,
        ),
        False,
    )


def build_toolset(args: argparse.Namespace) -> tuple[Any, set[str]]:
    """Attach the package MCP server through Pydantic AI's MCP toolset."""
    toolset = MCPToolset(
        StdioTransport(
            command=sys.executable,
            args=["-m", "local_llm_agent.mcp_server", "--stdio"],
            env=subprocess_environment(),
            cwd=os.getcwd(),
        ),
        id="local-llm-mcp",
    )
    allowed_tools = {tool.strip() for tool in str(args.allowed_mcp_tools).split(",") if tool.strip()}
    if allowed_tools and "*" not in allowed_tools:
        toolset = toolset.filtered(lambda _ctx, tool_def: tool_def.name in allowed_tools)
    return toolset, allowed_tools


def main() -> int:
    """Run one Pydantic AI agent turn."""
    args = build_parser().parse_args()
    model_settings = ModelSettings(
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        timeout=args.timeout_seconds,
        parallel_tool_calls=False,
    )
    selected_model, offline = select_model(args, model_settings)
    toolset, allowed_tools = build_toolset(args)
    agent = Agent(
        selected_model,
        system_prompt=args.system_prompt,
        name="local-llm-agent",
        retries=1,
        toolsets=[toolset],
    )
    result = agent.run_sync(
        str(args.prompt),
        usage_limits=UsageLimits(
            request_limit=args.request_limit,
            tool_calls_limit=args.tool_calls_limit,
        ),
    )
    payload = {
        "output": str(result.output),
        "usage": dataclasses.asdict(result.usage),
        "model": str(args.model),
        "base_url": str(args.base_url),
        "profile": str(args.profile),
        "offline": offline,
        "agent_package": AGENT_PACKAGE,
        "mcp_tools": sorted(allowed_tools) if allowed_tools else [],
    }
    if bool(args.text):
        print(payload["output"])
    else:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
