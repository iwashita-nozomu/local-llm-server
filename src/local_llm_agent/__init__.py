# @dependency-start
# responsibility Exposes standalone LocalLLM agent package metadata.
# upstream design ../../README.md documents the submodule command surface.
# downstream implementation agent_runner.py provides the Pydantic AI CLI.
# downstream implementation mcp_server.py provides the MCP stdio tool server.
# @dependency-end
"""Standalone LocalLLM MCP and Pydantic AI command helpers."""

__version__ = "0.1.0"
