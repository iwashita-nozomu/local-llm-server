# Local LLM Runtime
<!--
@dependency-start
responsibility Documents standalone local LLM runtime configuration for coding-agent experiments.
upstream implementation Makefile exposes standalone command and release checks
downstream design model-selection.md local model selection rationale
downstream implementation src/local_llm_agent/agent_runner.py provides the package-backed agent runner
downstream implementation src/local_llm_agent/mcp_server.py provides the MCP stdio process
downstream environment pyproject.toml declares the Pydantic AI agent dependency
@dependency-end
-->

This vendored repository is the LocalLLM runtime, MCP, and agent CLI source of
truth. A parent repository may attach it as a submodule and delegate commands to
it, but the primary LocalLLM command surface does not require a parent
`Makefile`, parent `python/`, or parent `pyproject.toml`. The runtime source of
truth is `Dockerfile`: one LocalLLM MCP container starts `llama-server`
internally and exposes the MCP stdio process in the foreground.

## Decision

- Use `llama.cpp` / `llama-server` as the first this-PC serving target.
- Keep vLLM as a future GPU-host comparison path, not the default local path.
- Use `LOCAL_LLM_*` variables inside the MCP container as the boundary between
  `llama-server` and MCP tool code.
- Use `pydantic-ai-slim[mcp,openai]` for the first package-backed agent layer
  over the OpenAI-compatible LocalLLM endpoint and repo-local MCP tools.
- Keep devcontainers development-only. The development image must be able to
  build and run this MCP container for validation, but it is not the inference
  runtime.
- Use a parent repository's `experiments/local-llm-agent/` only for
  prompt/response experiments.
- Keep LocalLLM-specific skill packets under `local/skills/`; do not share them
  through AgentCanon or `.agents/skills/`.

## Endpoint Environment

Start from the example file:

```bash
mkdir -p .state
cp env.example .state/local-llm.env
```

Edit `.state/local-llm.env`. The MCP container consumes this file through
`docker run --env-file`; shell commands can still source it explicitly:

```bash
set -a
. .state/local-llm.env
set +a
```

Minimum variables for the combined MCP/LLM container:

```bash
export LOCAL_LLM_BASE_URL=http://127.0.0.1:8080/v1
export LOCAL_LLM_PROFILE=qwen3-4b-instruct-2507-llama-cpp
export LOCAL_LLM_MODEL=qwen3-4b-instruct-2507
export LOCAL_LLM_GGUF_PATH=/models/qwen3-4b-instruct-2507-q4_k_m.gguf
```

The LocalLLM MCP container reads these variables directly.

## MCP/LLM Container

Build the LocalLLM MCP container from this submodule:

```bash
make container-build
```

The image builds `llama.cpp` for the current CPU-only target with OpenMP,
OpenBLAS, LTO, and Haswell/AVX2 release flags. Runtime defaults are tuned for
single-user CLI use: `LOCAL_LLM_THREADS=28`, `LOCAL_LLM_THREADS_BATCH=28`,
`LOCAL_LLM_THREADS_HTTP=4`, `LOCAL_LLM_OMP_THREADS=28`,
`LOCAL_LLM_PARALLEL=1`, and `LOCAL_LLM_BLAS_THREADS=1`.

Runtime CPU placement can be adjusted without rebuilding:

```bash
LOCAL_LLM_THREADS=56
LOCAL_LLM_THREADS_BATCH=56
LOCAL_LLM_OMP_THREADS=56
LOCAL_LLM_CPU_RANGE=0-55
LOCAL_LLM_CPU_STRICT=1
LOCAL_LLM_PRIO=2
LOCAL_LLM_POLL=100
LOCAL_LLM_OMP_WAIT_POLICY=ACTIVE
```

Do not assume more threads are faster. On this host the physical-core baseline
is 28 threads; 56 threads uses SMT and must be measured. `LOCAL_LLM_POLL=100`
and `LOCAL_LLM_OMP_WAIT_POLICY=ACTIVE` can reduce wait latency but will burn CPU
while idle.

Run the actual container in offline health mode. This is the development
container smoke target: it validates that the dev environment can build and
start the MCP container without requiring a GGUF model download.

```bash
make container-health
```

Run the real MCP container with `llama-server` enabled after the GGUF file is
mounted:

```bash
make container-run
```

The container writes `llama-server` logs under `/runtime` so MCP stdio remains
clean JSON-RPC.

List the submodule-local MCP tools without a live model:

```bash
make mcp-tools
```

Run an offline host-side health check:

```bash
make mcp-health
```

SSH dispatch is available through `local_llm.ssh_exec`, but it defaults to
dry-run and only executes commands listed in `LOCAL_LLM_SSH_ALLOWED_COMMANDS`.
Use SSH for allowlisted operational dispatch only; do not install host-local
LLM runtime dependencies through SSH.

## Harness Smoke

Parent repositories can keep managed experiment targets outside this submodule.
From a parent repository root, validate those experiment shapes when present:

```bash
make local-llm-smoke
```

From a parent repository root, probe a real endpoint after
`LOCAL_LLM_BASE_URL` and `LOCAL_LLM_MODEL` are set:

```bash
make local-llm-probe
```

The probe writes canonical experiment artifacts under:

```text
experiments/local-llm-agent/result/<run_name>/
experiments/report/<run_name>.md
```

## Model Catalog

The repo-local shortlist is packaged at `src/local_llm_agent/models.toml`; the
reasoning and hardware tiers live in `model-selection.md`.

## Model Artifact Storage

Keep GGUF and other model weight files outside repository copies. The canonical
host cache for this repo is `.state/local-llm/models/`, mounted into the MCP
container as `/models`. That cache is ignored by git, excluded from Docker build
contexts, and excluded from fresh-clone/test overlays.

Do not put model binaries under tracked experiment results or template fixture
copies. Reports should record the model id, quantization, source URL or catalog
entry, file size, checksum when available, and the cache path used for the run.
If a container or test needs a model, download or mount it into the cache at
runtime instead of copying it with the repo workspace.

## MCP Tool CLI

Use the submodule-local MCP entrypoint for direct one-shot checks. It does not
use Codex skills, `.codex/agents`, or parent repository config.

```bash
make mcp-tools
make mcp-health
make chat ARGS='{"prompt":"Suggest a search strategy for a noisy optimization objective."}'
```

## Pydantic AI Agent Runner

Use the package-backed agent runner when you want the local LLM to operate
through an agent abstraction rather than direct chat. The runner uses
`pydantic-ai-slim[mcp,openai]` against `LOCAL_LLM_BASE_URL` and
`LOCAL_LLM_MODEL`, and attaches `python -m local_llm_agent.mcp_server --stdio`
through Pydantic AI's MCP toolset support. It does not replace the llama.cpp
engine.

Offline wiring check, no live model required:

```bash
make agent-offline
```

Run one real agent turn after the LocalLLM endpoint is reachable:

```bash
make agent ARGS='--prompt "Use your local tools, then summarize the configured model."'
```

The default tool surface is intentionally narrow:
`local_llm.health` reports the configured local runtime, and
`local_llm.model_info` reads the repo-local model catalog. Set
`LOCAL_LLM_AGENT_MCP_TOOLS=*` or pass `--allowed-mcp-tools '*'` only when the
full repo-local MCP toolset is desired.

## Package CLI

Install the package when you want direct console scripts:

```bash
python3 -m pip install -e .
local-llm-mcp --list-tools
local-llm-mcp --call local_llm.health
local-llm-agent --offline --prompt "Report local agent readiness."
```

Model swapping is intentionally catalog-driven. Change `LOCAL_LLM_PROFILE` or
`LOCAL_LLM_MODEL` without editing Codex or AgentCanon configuration.

AgentCanon remains a development harness for parent repositories. The local LLM
runtime code lives in `src/local_llm_agent/`, with model profiles in
`src/local_llm_agent/models.toml`.

## Release Preparation

Run the deterministic release-prep gate from this submodule:

```bash
make release-check
```

The gate verifies the tracked release surface, runs MCP tool listing, MCP
health, offline Pydantic AI agent wiring, pytest, pyright, ruff, a no-dependency
wheel build under `.release/wheels`, and installed console-script smoke for
`local-llm-mcp` and `local-llm-agent` from `.release/install` with runtime
dependencies installed. It does not require a live model, GGUF file, or parent
repository. Container release evidence is separate because it builds llama.cpp:

```bash
make container-health
```
