# Design

## Context

`opencode-container` is clean on `main` (`2504fc6`), currently adopting `sandbox-ref-36`. Its shared `launcher/`, `network/`, `setup/`, and shared `tests/` files are copied byte-for-byte from `sandbox-container` and verified by `tests/test_reference_copy.py` and `tests/test_alignment.py`. `opencode-container.ps1` and `.gitattributes` are already byte-identical to `sandbox-ref-37`.

The dry run of `python3 -I ../sandbox-container/tools/propagate.py ../opencode-container sandbox-ref-36 sandbox-ref-37` confirms:
- 33 modified shared files and 10 added shared files (`network/mirror*.py`, `setup/mirrors.py`, `setup/mirror-catalog/{al2023,rocky9}.json`, `tests/test_dependency_mirror.py`, `tests/test_mirror_profiles.py`), 0 removed, 0 not adopted.
- Manifest update in `tests/test_reference_copy.py` to `sandbox-ref-37` (`be3756828e78aef03770ad8ad9d273051bfe2311`).
- Mechanical reference-tag rewrites in `README.md`, `AGENTS.md`, `docs/setup.md`, and `docs/network-contract.md`.

See [proposal.md](proposal.md) for motivation and capability scope.

## Goals / Non-Goals

**Goals:**
- Adopt `sandbox-ref-37` strictly via `tools/propagate.py --apply` with zero edits to shared files.
- Keep OpenCode's runtime image build context self-contained (`network/revisions.py` in `Containerfile` and `.containerignore`) and statically verified (`BuildContextTests` in `tests/test_image_pins.py`).
- Align all OpenCode per-agent files (`agent/launcher.sh`, `tests/run-runtime.sh`, `tests/test_wrapper.py`, `tests/test_setup_wrapper.py`, `tests/test_runtime.py`, `tests/test_network_runtime.py`, `tests/test_setup_runtime.py`) and docs with `mirror` mode, `--container-mirror`, `MUX_PROTOCOL=2`, and `abi3-seccomp-mux-v2`.
- Verify every check runnable inside this working session (host Python 3.11.2, `localhost/docgen:1.0.0` Python 3.12.3 full unit discovery, Rocky Linux 9 `c7307cfbcff9` Python 3.9.25 targeted/mirror verification, syntax/diff/OpenSpec strict validation) and separate real-engine / multi-host runs into post-closure follow-up.

**Non-Goals:**
- Modifying `agent/profile.json`, `agent/policies/default.json`, `OPENCODE_VERSION=1.19.5`, `OPENSPEC_VERSION=2.0.0`, `opencode-container.sh`, `opencode-container.ps1`, or `.gitattributes`.
- Adding OpenCode-specific mirror profiles or altering upstream shared files inside this repository.
- Running `git push` or rebuilding full OpenCode/guard-toolchain runtime images during the working session where `localhost/opencode-cli:latest` and `localhost/opencode-guard-toolchain:development` are absent.

## Decisions

### D1. Clean-tree handoff for `tools/propagate.py --apply`
`sandbox-container/tools/propagate.py --apply` refuses a dirty worktree (including untracked files under `openspec/changes/`), creates branch `adopt-sandbox-ref-37`, copies all 43 shared files, rewrites `tests/test_reference_copy.py`, and rewrites mechanical tag references.
- **Decision:** Temporarily stash `openspec/changes/adopt-sandbox-ref-37` with `git stash push -u`, execute `propagate.py --apply`, then `git stash pop` onto the newly created `adopt-sandbox-ref-37` branch.
- **Alternative rejected:** Copying shared files manually without `propagate.py`, which risks manifest drift or missed doc rewrites.

### D2. Leading-slash `.containerignore` and `BuildContextTests`
Unlike `sandbox-container`'s root `.containerignore` (which uses unprefixed `!network/...`), `opencode-container/.containerignore` uses leading slashes (`!/Containerfile`, `!/network`, `/network/**`, `!/network/relay.py`, `!/network/mux.py`). `Containerfile` line 66 must add `network/revisions.py`, and `.containerignore` must add `!/network/revisions.py`.
- **Decision:** Keep OpenCode's leading-slash style in `.containerignore` and adapt the negative mutation strings in `BuildContextTests` (`tests/test_image_pins.py`) to strip `'!/network/revisions.py\n'` and `'!/network\n'` (while keeping `containerignore_admits()` normalization identical to `sandbox-container`). Update `tests/test_runtime.py` (`test_build_context`) from 4 to 5 files with `network/revisions.py`.
- **Alternative rejected:** Changing `.containerignore` style unnecessarily, which would introduce noisy diffs unrelated to `sandbox-ref-37`.

### D3. OpenCode `agent/launcher.sh` and `tests/test_wrapper.py` alignment with `mirror` mode
In `sandbox-ref-37`, `launcher/core.sh` sets `restricted=1` for `offline`, `mirror`, and `provider`, so `AGENT_RESTRICTED_ENV` (`OPENCODE_DISABLE_*=1`) automatically applies in `mirror` mode, while `agent_environment()` returns early for all non-unrestricted modes and `network/session.py` appends `--mirror-only` (in `mirror` mode) or `--mirror-with-provider` (in `provider` mode) after `RELAY` (`['/usr/bin/python3', '-I', '/opt/sandbox-egress/relay.py']`).
- **Decision:**
  - Update the comment and `agent_help()` text in `agent/launcher.sh` from `Offline and provider` to `Offline, mirror and provider`.
  - Update `RestrictedTests.tail()` in `tests/test_wrapper.py` to strip `RELAY` plus any optional `--mirror-only` / `--mirror-with-provider` relay switch before asserting `[EXEC, ...]` or `['/bin/bash', ...]`.
  - Add `run_mirror` to `RestrictedTests` in `tests/test_wrapper.py` so OpenCode's restricted switches, XDG bases, native variables, absence of provider credentials, and YOLO/shell rules are directly verified for `mirror` mode alongside `offline` and `provider`, and assert `--container-mirror` in help output.
- **Alternative rejected:** Leaving `RestrictedTests.tail()` unchanged (which fails immediately once `session.py` emits `--mirror-with-provider` in `provider` mode) or leaving `mirror` mode untested in `test_wrapper.py`.

### D4. Runner and per-agent test updates (`run-runtime.sh`, `test_setup_wrapper.py`, `test_network_runtime.py`, `test_setup_runtime.py`)
- `tests/run-runtime.sh`: Append `test_dependency_mirror` and `test_mirror_profiles` to `shared=(...)` so `bash tests/run-runtime.sh --shared` (and `tools/adoption-run.sh`) executes all new shared mirror tests.
- `tests/test_setup_wrapper.py`: Extend `answers()` for `mirror` (mirror acknowledgement prompt, skip authentication method, prompt private egress runtime dir) and extend `test_managed_real_wrapper_admits_saved_modes_and_preserves_network_overrides` to include `'mirror'` (`auth='none'`, empty override triggers provider `setup required`, invalid-mode message `must be offline, mirror, provider, or unrestricted`).
- `tests/test_network_runtime.py`: Copy `setup/mirrors.py` and `setup/mirror-catalog` in `setUp()` so synthetic/runtime installations mirror real releases, and change readiness protocol tampering in `test_readiness_binds_policy_guard_and_protocol` from `ready.replace(' mux=1', ' mux=2')` to `ready.replace(' mux=2', ' mux=1')`.
- `tests/test_setup_runtime.py`: Extend `answers()` for `mirror`, update expected guard revision to `enforced revision=abi3-seccomp-mux-v2`, and mutate `network/proxy.py` readiness using `.replace(' tls={ENFORCEMENT}', '')` with an explicit inequality assertion so silent no-op mutations cannot pass.

### D5. Verification boundary in the working session
Following `AGENTS.md` ("Change workflow and validation environments"):
- Host Python 3.11.2 runs `test_reference_copy`, `test_alignment` (including `LineEndings`, which requires `git`), `test_image_pins`, `test_agent_profile`, `test_network_policy`, `test_mux`, `test_tls_client_hello`, `test_tls_proxy`, `test_platform`, `test_network_feasibility`, `test_windows_bootstrap`, `test_windows_enter`, `test_wrapper`, and `bash -n` / `py_compile` / `git diff --check` / `openspec validate --strict`.
- Because host `/tmp` and `/antigravity-home` have world-writable `1777` permissions that `trusted()` rejects, full `unittest discover` (including `test_dependency_mirror`, `test_mirror_profiles`, `test_setup`, `test_setup_wrapper`, `test_launcher`, `test_toolchains`, `test_engine`, `test_qualification`, `test_session`, `test_guard`) runs in `localhost/docgen:1.0.0` (Python 3.12.3) with a private `0700` `tmpfs` at `SANDBOX_TEST_TMPDIR`.
- Python 3.9 compatibility (matching Rocky Linux 9's host Python 3.9.25, including `test_dependency_mirror` and `test_mirror_profiles`) runs in the local Rocky Linux 9 image (`c7307cfbcff9`) with private `0700` `tmpfs` and `PYTHONPATH=/work/tests`.
- Real-engine suites (`tests/run-runtime.sh`, `tools/adoption-run.sh`, `tools/mirror-validate.sh`, `tools/shellcheck.sh`, `tools/powershell.sh`, and Windows PowerShell 5.1/7 `windows-validate.ps1` / `mirror-validate.ps1`) move to post-closure follow-up and are recorded as pending in `docs/validation.md`.

## Risks / Trade-offs

- **[Risk] Unrefreshed local installations break on `MUX_PROTOCOL=2` / `abi3-seccomp-mux-v2`** → Mitigation: Document clearly in `README.md` and `docs/setup.md` that existing users must rerun `--container-setup` (or rebuild runtime/proxy images, recompile the guard, and requalify), and verify `proxy.py` readiness failure in `test_setup_runtime.py` and `test_network_runtime.py`.
- **[Risk] `test_network_runtime.py`, `test_setup_runtime.py`, and `test_runtime.py` changes are not executed against a real OpenCode/guard-toolchain engine inside this session** → Mitigation: Verify syntax (`py_compile`), inspect every mutated line against `sandbox-ref-37` (`network/proxy.py`, `network/revisions.py`, `setup/setup.py`), cross-check against the validated `claude-container` port, and list real-engine runs in post-closure follow-up.
- **[Risk] `docs/network-contract.md` five-wrapper parity table drift** → Mitigation: Update the OpenCode row in `opencode-container/docs/network-contract.md` accurately for this change and record cross-repo parity synchronization as post-closure follow-up.

## Migration Plan

1. On apply: stash `openspec/changes/adopt-sandbox-ref-37`, run `python3 -I ../sandbox-container/tools/propagate.py ../opencode-container sandbox-ref-36 sandbox-ref-37 --apply`, and pop the stash onto branch `adopt-sandbox-ref-37`.
2. Apply OpenCode-specific edits (`Containerfile`, `.containerignore`, `agent/launcher.sh`, per-agent tests, `tests/run-runtime.sh`, docs).
3. Run all working-session verification suites (host Python 3.11.2, `localhost/docgen:1.0.0` Python 3.12.3, Rocky Linux 9 `c7307cfbcff9` Python 3.9.25, syntax/lint/OpenSpec strict validation).
4. On archive: sync specs, archive change, commit, merge `--no-ff` onto `main`, and execute post-closure follow-up on WSL, Rocky Linux 9, and Windows Podman Machine.
5. Rollback: existing managed installations retain their previous `sandbox-ref-36` release under `releases/` and can restore `current` if a candidate setup fails.
