# @dependency-start
# responsibility Tests standalone package, Dockerfile, and release command surface metadata.
# upstream design ../README.md documents the standalone command surface.
# upstream implementation ../Makefile exposes release-check.
# upstream implementation ../pyproject.toml defines console scripts.
# downstream implementation ../Makefile release-check runs this test suite.
# @dependency-end
"""Tests for standalone command and packaging metadata."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_exposes_console_scripts() -> None:
    """Package metadata exposes direct LocalLLM command scripts."""
    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert 'local-llm-agent = "local_llm_agent.agent_runner:main"' in pyproject
    assert 'local-llm-mcp = "local_llm_agent.mcp_server:main"' in pyproject


def test_makefile_exposes_release_check() -> None:
    """The submodule has its own deterministic release-prep command."""
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")

    assert "release-check:" in makefile
    assert "tracked-surface-check:" in makefile
    assert "installed-scripts-smoke:" in makefile
    assert "--upgrade --force-reinstall --target" in makefile
    assert "--no-deps --force-reinstall --target" not in makefile
    assert "mcp-tools" in makefile
    assert "agent-offline" in makefile
    assert "wheel" in makefile


def test_dockerfile_uses_submodule_package_source() -> None:
    """Container build no longer copies parent-owned Python source."""
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY src /workspace/vendor/local-llm-server/src" in dockerfile
    assert "python -m pip install --no-cache-dir /workspace/vendor/local-llm-server" in dockerfile
    assert "COPY python/local_llm_agent" not in dockerfile


def test_no_model_artifact_patterns_are_allowed_by_gitignore() -> None:
    """Release prep keeps model artifacts outside tracked source."""
    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")

    assert "*.gguf" in gitignore
    assert "*.safetensors" in gitignore
    assert ".release/" in gitignore
