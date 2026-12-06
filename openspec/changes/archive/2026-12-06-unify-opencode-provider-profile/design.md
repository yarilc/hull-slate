# Design

## Context

See `proposal.md` for motivation. `hull-slate` shares `launcher/core.sh`, `network/agent_profile.py`, `network/policy.py`, `setup/setup.py`, and `tests/test_alignment.py` unchanged from `hull-core`. Two existing `hull-core` constraints govern this design:

1. `network/agent_profile.py` enforces `1 <= len(auth[method]['hosts']) <= 32` (while `network/policy.py` allows up to 128 destinations per profile).
2. `launcher/core.sh` maps each policy profile in `AGENT_CREDENTIALS` to at most one optional `credential_env` and reserves other profiles' `credential_env` names in `provider` mode.

## Goals / Non-Goals

**Goals:**
- Provide a single `opencode` authentication/policy profile in `hull-slate` covering 32 verified fixed-host HTTPS:443 inference providers compatible with `hull-slate`'s TLS SNI CONNECT proxy.
- Keep zero changes to shared `hull-core` files so `tests/test_reference_copy.py` and `tests/test_alignment.py` remain green.
- Allow users to authenticate any supported provider via `hull-slate auth login`, `HULL_SLATE_ENV_VARS`, or `HULL_SLATE_PROVIDER` without per-profile credential reservation conflicts.
- Ship a dedicated, maintainable `docs/providers.md` catalog of all 32 supported providers, their enabled hosts, their credential variables, and excluded provider categories.

**Non-Goals:**
- Modifying `hull-core` (neither raising the 32-host limit in `network/agent_profile.py` nor adding HTTP/loopback proxy exceptions).
- Supporting local inference servers (Ollama, LM Studio, llama.cpp), dynamic-host cloud providers (Bedrock, Azure, Vertex, SAP AI Core, Snowflake Cortex), or browser-callback OAuth inside the base `opencode` profile (deferred to future changes).

## Decisions

### 1. Single `opencode` profile with 32 fixed HTTPS:443 hosts
Replace the four `auth` entries (`anthropic`, `openai`, `openrouter`, `opencode-zen`) in `agent/profile.json` and `agent/policies/default.json` with one entry `opencode` (`policy_profile: "opencode"`, `login_args: ["auth", "login"]`, `prompt_for_provider: false`, no `credential_env`).

- **Selected 32 hosts (`:443`)**:
  - Big Labs & Core (8): `api.anthropic.com`, `api.openai.com`, `generativelanguage.googleapis.com`, `api.x.ai`, `api.deepseek.com`, `api.mistral.ai`, `api.cohere.com`, `opencode.ai`
  - Gateways & Routers (6): `openrouter.ai`, `ai-gateway.vercel.sh`, `ai-gateway.helicone.ai`, `router.huggingface.co`, `api.llmgateway.io`, `zenmux.ai`
  - Inference Cloud (12): `api.groq.com`, `api.cerebras.ai`, `api.fireworks.ai`, `api.together.xyz`, `api.deepinfra.com`, `integrate.api.nvidia.com`, `inference.baseten.co`, `api.tokenfactory.nebius.com`, `inference.us-west.modal.direct`, `api.venice.ai`, `ollama.com`, `api.302.ai`
  - Asia & EU Sovereign (6): `api.moonshot.ai`, `api.minimax.io`, `api.z.ai`, `api.scaleway.ai`, `oai.endpoints.kepler.ai.cloud.ovh.net`, `api.openai-compat.model-serving.eu01.onstackit.cloud`
- **Alternatives considered**:
  - *Keep 4 separate profiles plus `opencode`*: rejected because OpenCode users expect one unified setup without choosing a single vendor up front, and keeping the 4 single-host `credential_env` entries would cause `core.sh`'s `reserved_name()` to block `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, and `OPENCODE_API_KEY` when `opencode` is active.
  - *Raise `agent_profile.py` host limit to 128 in `hull-core` first*: deferred to avoid coupling this change to a `hull-core` release; 32 hosts cover every major fixed-host provider from `https://opencode.ai/v1/docs/providers` plus Google Gemini, Mistral, and Cohere.

### 2. Credential forwarding without fixed `credential_env`
Because `auth.opencode` omits `credential_env`, `AGENT_CREDENTIALS=(opencode=)` still keeps `${#AGENT_CREDENTIALS[@]} == 1` (so `provider` remains the default network mode in `launcher/core.sh`), while `reserved_name()` reserves zero provider API keys.
- `hull-slate auth login` stores keys in `~/.local/share/opencode/auth.json` for any provider.
- `HULL_SLATE_ENV_VARS` can forward any provider API key(s) explicitly.
- `HULL_SLATE_PROVIDER` is extended in `agent/launcher.sh` to work in both `provider` and `unrestricted` modes (forwarding only API-key variables in `provider` mode, excluding `OPENAI_BASE_URL` in restricted modes, and forwarding nothing in `offline`/`mirror` modes). All 32 providers' API-key names are also added to `native.protected_env` in `agent/profile.json` so toolchains cannot overwrite them.

### 3. Dedicated `docs/providers.md` and rendered `README.md`
Create `docs/providers.md` as the authoritative human-readable table of all 32 supported providers (name, OpenCode provider ID, enabled HTTPS:443 host, credential env var) plus a clear section explaining excluded providers (6 niche Directory entries omitted due to the 32-host profile cap, dynamic-host cloud providers, browser-callback OAuth, and local servers) and how to use custom operator policies (`HULL_SLATE_NETWORK_POLICY`). Re-render `README.md` via `../hull-core/tools/render_docs.py` and reference `docs/providers.md` from `agent/readme-notes.md`, `docs/network-contract.md`, and `agent_help()`.

## Risks / Trade-offs

- **[Broader provider-mode egress surface]** Allowing 32 inference hosts instead of 1 increases the set of reachable endpoints if a session is compromised → Document this trade-off clearly in `docs/network-contract.md` and `docs/providers.md`; operators requiring single-host isolation can still supply a narrow `HULL_SLATE_NETWORK_POLICY`.
- **[Upstream host drift across 32 providers]** Any provider could change its API hostname in future OpenCode releases → Pin policy revision `opencode-2026-12-06-v2` with source date, verify hosts against OpenCode `2.4.4` metadata and logging-proxy checks, and update `docs/providers.md` alongside `default.json` on version bumps.
- **[`README.md` and `--hull-help` width with 32 hosts]** `render_docs.py` and `launcher/core.sh` list all `hosts` of `auth.opencode` → Acceptable for one profile row, and `docs/providers.md` provides the clean per-provider table.
- **[Pre-release existing setups]** Users with an existing managed setup pointing to `anthropic-api`/`openai-api`/`openrouter-api`/`opencode-zen` will get a profile mismatch until they re-run `./hull-slate.sh --hull-setup` → Acceptable pre-release; document in `docs/validation.md`.
