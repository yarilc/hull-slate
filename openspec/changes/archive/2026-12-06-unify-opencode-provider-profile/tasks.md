# Tasks

## 1. Unified `opencode` profile and policy

- [x] 1.1 Update `agent/profile.json` to replace the four `auth` methods (`anthropic`, `openai`, `openrouter`, `opencode-zen`) with the single `opencode` method (`policy_profile: "opencode"`, `login_args: ["auth", "login"]`, no `credential_env`, `prompt_for_provider: false`), populate its 32 fixed HTTPS hosts, and expand `native.protected_env` to cover all 32 providers' API-key environment variables. Verify schema validity with `python3 -I -c "import network.agent_profile as ap; p = ap.load(); assert list(p.auth) == ['opencode'] and len(p.auth['opencode']['hosts']) == 32"`.
- [x] 1.2 Update `agent/policies/default.json` to replace the four base profiles with the single `opencode` profile containing all 32 HTTPS:443 destinations, bump `revision` to `opencode-2026-12-06-v2` and `sources` to reference `https://opencode.ai/v1/docs/providers`, and verify with `python3 -I -c "import network.agent_profile as ap, network.policy as pol; p = ap.load(); pol.load('agent/policies/default.json', p.policy_rules())"`.
- [x] 1.3 Update `agent/launcher.sh` to align `AGENT_CREDENTIALS=(opencode=)` and `AGENT_POLICY_HOSTS=("opencode=...")`, expand `opencode_provider_names()` to cover the supported provider variable sets (omitting `OPENAI_BASE_URL` in `provider` mode), allow `HULL_SLATE_PROVIDER` in both `provider` and `unrestricted` modes (forwarding nothing in `offline`/`mirror`), and update `agent_help()` to describe the unified `opencode` profile, `hull-slate auth login`, `HULL_SLATE_ENV_VARS`, and `docs/providers.md`. Verify with `bash -n hull-slate.sh agent/launcher.sh` and `python3 -B -m unittest tests.test_reference_copy tests.test_alignment`.

## 2. Documentation and provider catalog

- [x] 2.1 Create `docs/providers.md` listing all 32 supported providers in the `opencode` profile (provider name, OpenCode provider ID, enabled HTTPS:443 host, credential environment variable), authentication methods (`hull-slate auth login`, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_PROVIDER`), and excluded providers (niche Directory entries omitted by the 32-host cap, dynamic-host cloud providers, browser-callback OAuth, local inference servers) with custom-policy (`HULL_SLATE_NETWORK_POLICY`) guidance. Verify every host in `agent/policies/default.json` appears in `docs/providers.md`.
- [x] 2.2 Update `agent/readme-notes.md`, `docs/network-contract.md`, and `AGENTS.md` to reference the unified `opencode` profile and `docs/providers.md`, and re-render `README.md` with `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-2`. Verify with `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-2 --check` and `git diff --check`.

## 3. Agent test adaptation

- [x] 3.1 Update `tests/test_wrapper.py` and `tests/test_setup_wrapper.py` for the single `opencode` profile (`AGENT_CREDENTIALS=(opencode=)`, no multi-provider prompt in basic setup, `HULL_SLATE_PROVIDER` in `provider` and `unrestricted` modes, no reserved per-profile API keys in `provider` mode, `OPENAI_BASE_URL` omitted in `provider` mode). Verify with `python3 -B -m unittest tests.test_setup_wrapper tests.test_image_pins` and `tests.test_wrapper` (inside `localhost/hull-slate:latest` with short `HULL_TEST_TMPDIR`).
- [x] 3.2 Update `tests/test_network_runtime.py` and `tests/test_setup_runtime.py` to select the `opencode` profile (replacing `openai-api`, `anthropic-api`, `openrouter-api`, `opencode-zen`) and check the updated policy revision `opencode-2026-12-06-v2` and single-profile basic setup flow. Verify syntax with `python3 -m py_compile tests/test_network_runtime.py tests/test_setup_runtime.py`.

## 4. End-to-end verification and validation record

- [x] 4.1 Run parallel Gemini Hydrogen verification suites (`test_reference_copy`, `test_alignment`, `test_image_pins`, `test_setup_wrapper`, `test_wrapper`, `test_qualification`, `test_network_runtime`, `test_setup_runtime`, `shellcheck.sh`, `legacy-names.py`, `git diff --check`, and `openspec validate unify-opencode-provider-profile --strict`) plus a logging-proxy spot check confirming the `opencode` profile allows listed hosts and denies unlisted hosts (`models.opencode.ai`).
- [x] 4.2 Record the unified `opencode` profile inventory, test outcomes, and follow-up items in `docs/validation.md`, and confirm zero leftover containers or volumes.

## Workflow follow-up

- Re-run `./hull-slate.sh --hull-setup` on existing developer machines to migrate saved setups from the old per-provider profiles to `opencode`.
- Sync delta specs and archive `unify-opencode-provider-profile` after review requirements are satisfied.
- Follow-up change in `hull-core` + `hull-slate`: design controlled local inference access (`opencode-local`) and consider raising the 32-host profile cap in `network/agent_profile.py`.
