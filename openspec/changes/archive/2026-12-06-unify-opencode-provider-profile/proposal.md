# Proposal

## Why

OpenCode users expect to configure and switch across the many model providers OpenCode supports rather than being locked into one of four single-host profiles (`anthropic-api`, `openai-api`, `openrouter-api`, `opencode-zen`) chosen at setup time. Unifying `hull-slate`'s shipped provider profile into a single `opencode` profile that covers the 32 major fixed-host HTTPS providers compatible with `hull-slate`'s egress architecture removes setup friction and enables multi-provider workflows inside provider mode while keeping `hull-core` untouched.

## What Changes

- **BREAKING** Replace the four separate authentication/policy profiles (`anthropic`/`anthropic-api`, `openai`/`openai-api`, `openrouter`/`openrouter-api`, `opencode-zen`/`opencode-zen`) in `agent/profile.json`, `agent/policies/default.json`, and `agent/launcher.sh` with a single `opencode` profile (`policy_profile: "opencode"`, `login_args: ["auth", "login"]`, no fixed `credential_env`, `prompt_for_provider: false`).
- Populate the `opencode` profile with **32 verified fixed-host HTTPS:443 destinations** (the maximum allowed by `network/agent_profile.py` without modifying `hull-core`): Anthropic, OpenAI, Google Gemini, xAI, DeepSeek, Mistral, Cohere, OpenCode Models/Go, OpenRouter, Vercel AI Gateway, Helicone, Hugging Face, LLM Gateway, ZenMux, Groq, Cerebras, Fireworks AI, Together AI, Deep Infra, NVIDIA, Baseten, Nebius Token Factory, Modal, Venice AI, Ollama Cloud, 302.AI, Moonshot AI, MiniMax, Z.AI, Scaleway, OVHcloud AI Endpoints, and STACKIT.
- Because the single `opencode` profile declares no fixed `credential_env`, `launcher/core.sh` no longer reserves other profiles' API-key environment variables; users authenticate any of the 32 providers via `hull-slate auth login` (stored in `~/.local/share/opencode/auth.json`), `HULL_SLATE_ENV_VARS`, or `HULL_SLATE_PROVIDER` (extended to cover the supported provider variable sets in both `provider` and `unrestricted` modes).
- Add a dedicated documentation page [docs/providers.md](../../docs/providers.md) listing all 32 supported providers, their enabled hosts, their credential environment variables, and the excluded providers (dynamic-host cloud, browser-callback OAuth, local servers, and niche Directory entries) with guidance on custom policies; link it from `README.md`, `agent/readme-notes.md`, and `docs/network-contract.md`.
- Update `hull-slate`-specific wrapper, setup, and network-runtime tests to reflect the unified `opencode` profile, keeping all shared `hull-core` files unchanged.
- Local inference servers (Ollama, LM Studio, llama.cpp) are explicitly out of scope for this change and deferred to a follow-up change involving `hull-core`.

## Capabilities

### New Capabilities

### Modified Capabilities
- `network-egress`: Replace the four separate base OpenCode provider profiles with the single `opencode` profile covering the 32 fixed-host HTTPS:443 providers, and document the supported provider inventory.
- `shared-launcher`: Update `agent/launcher.sh` profile data (`AGENT_CREDENTIALS=(opencode=)`, `AGENT_POLICY_HOSTS`), help output, and provider environment handling to match the single `opencode` profile.
- `container-isolation`: Update `HULL_SLATE_PROVIDER`, `HULL_SLATE_ENV_VARS`, and documentation requirements for the unified `opencode` profile (no reserved per-profile credentials in provider mode; expanded provider variable sets; dedicated provider catalog page).
- `container-setup`: Update `Basic setup questions and defaults` so basic setup selects the single `opencode` profile without a multi-provider selection prompt.

## Impact

- Per-agent files in `hull-slate` only: `agent/profile.json`, `agent/policies/default.json`, `agent/launcher.sh`, `agent/readme-notes.md`, `README.md`, `docs/providers.md` (new), `docs/network-contract.md`, `docs/validation.md`, `AGENTS.md`, and `hull-slate`-specific tests (`tests/test_wrapper.py`, `tests/test_setup_wrapper.py`, `tests/test_network_runtime.py`, `tests/test_setup_runtime.py`).
- Zero changes to shared `hull-core` files (`launcher/`, `network/`, `setup/`, `tests/test_reference_copy.py`, `tests/test_alignment.py`).
- Pre-release breaking change: existing local `hull-slate` setups referencing `anthropic-api`, `openai-api`, `openrouter-api`, or `opencode-zen` should rerun `./hull-slate.sh --hull-setup` to adopt `opencode`.
