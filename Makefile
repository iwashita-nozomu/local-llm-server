# @dependency-start
# responsibility Exposes standalone LocalLLM submodule CLI and release-prep commands.
# upstream design README.md documents the command surface and release checklist.
# upstream implementation pyproject.toml defines package dependencies and console scripts.
# downstream environment Dockerfile packages the MCP/LLM runtime.
# @dependency-end

.PHONY: help install-dev mcp-tools mcp-health chat agent agent-offline container-build container-health container-run test pyright ruff wheel installed-scripts-smoke release-check

PYTHON ?= python3
IMAGE ?= local-llm-mcp
PYTHONPATH := $(CURDIR)/src
MODEL_CACHE ?= $(CURDIR)/.state/local-llm/models
RELEASE_DIR ?= $(CURDIR)/.release
ARGS ?=

help:
	@printf '%s\n' \
		'LocalLLM standalone commands:' \
		'  make mcp-tools          List MCP tools' \
		'  make mcp-health         Offline MCP health check' \
		'  make chat ARGS=...      One-shot local_llm.chat call' \
		'  make agent ARGS=...     One Pydantic AI agent turn' \
		'  make agent-offline      Offline Pydantic AI wiring check' \
		'  make container-build    Build MCP/LLM container' \
		'  make container-health   Build and run offline container health' \
		'  make container-run      Run llama-server + MCP stdio container' \
		'  make release-check      Run deterministic release-prep checks'

install-dev:
	$(PYTHON) -m pip install -e '.[dev]'

mcp-tools:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m local_llm_agent.mcp_server --list-tools

mcp-health:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m local_llm_agent.mcp_server --call local_llm.health

chat:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m local_llm_agent.mcp_server --call local_llm.chat --args '$(or $(ARGS),{"prompt":"ping"})'

agent:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m local_llm_agent.agent_runner $(ARGS)

agent-offline:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m local_llm_agent.agent_runner --offline --prompt "Report local agent readiness."

container-build:
	docker build -f Dockerfile -t $(IMAGE) .

container-health: container-build
	docker run --rm -e LOCAL_LLM_START_SERVER=0 $(IMAGE) python -m local_llm_agent.mcp_server --call local_llm.health

container-run:
	mkdir -p "$(MODEL_CACHE)"
	docker run --rm -i --env-file "$${LOCAL_LLM_ENV_FILE:-env.example}" -p 127.0.0.1:8080:8080 -v "$(MODEL_CACHE):/models:ro" $(IMAGE)

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m pytest tests

pyright:
	$(PYTHON) -m pyright src tests

ruff:
	$(PYTHON) -m ruff check src tests --select D,E,F,I,UP --ignore E501

wheel:
	mkdir -p "$(RELEASE_DIR)/wheels"
	$(PYTHON) -m pip wheel --no-deps --wheel-dir "$(RELEASE_DIR)/wheels" .

installed-scripts-smoke: wheel
	rm -rf "$(RELEASE_DIR)/install"
	$(PYTHON) -m pip install --upgrade --force-reinstall --target "$(RELEASE_DIR)/install" "$(RELEASE_DIR)"/wheels/local_llm_agent-*.whl
	PYTHONPATH="$(RELEASE_DIR)/install" "$(RELEASE_DIR)/install/bin/local-llm-mcp" --call local_llm.model_info
	PYTHONPATH="$(RELEASE_DIR)/install" "$(RELEASE_DIR)/install/bin/local-llm-agent" --offline --prompt "Report local agent readiness."

release-check: test wheel
