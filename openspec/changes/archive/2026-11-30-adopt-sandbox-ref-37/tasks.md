# Tasks

## 1. Propagate `sandbox-ref-37` shared files

- [x] 1.1 Stash `openspec/changes/adopt-sandbox-ref-37` (`git stash push -u -- openspec/changes/adopt-sandbox-ref-37`), run `python3 -I ../sandbox-container/tools/propagate.py ../opencode-container sandbox-ref-36 sandbox-ref-37 --apply` to create branch `adopt-sandbox-ref-37`, copy all 43 shared files, update `tests/test_reference_copy.py`, and rewrite mechanical tag references, then `git stash pop` back onto `adopt-sandbox-ref-37`; verify with `python3 -m unittest tests.test_reference_copy tests.test_alignment -v`.
- [x] 1.2 Confirm `opencode-container.ps1` and `.gitattributes` remain byte-identical to `sandbox-container` at `sandbox-ref-37` via `diff` and confirm `git status` shows no hand-edited shared files under `launcher/`, `network/`, `setup/`, or shared `tests/`.

## 2. Update OpenCode build context and static build-context tests

- [x] 2.1 Update `Containerfile` to copy `network/revisions.py` alongside `network/relay.py` and `network/mux.py` into `/opt/sandbox-egress/`, and add `!/network/revisions.py` to `.containerignore`; verify `BuildContextTests` after porting it in 2.2.
- [x] 2.2 Port `BuildContextTests` into `tests/test_image_pins.py` (adapting negative `.containerignore` mutations for OpenCode's leading-slash `!/network/revisions.py` and `!/network` rules) and update `tests/test_runtime.py` (`test_build_context`) to include `network/revisions.py` and expect 5 context files; verify with `python3 -m unittest tests.test_image_pins -v` and `python3 -m py_compile tests/test_runtime.py`.

## 3. Align OpenCode launcher help, runner, and per-agent test suites

- [x] 3.1 Update `agent/launcher.sh` comment and `agent_help()` text from `Offline and provider` to `Offline, mirror and provider`, and update `tests/test_wrapper.py` (strip `--mirror-only` / `--mirror-with-provider` after `RELAY` in `RestrictedTests.tail()`, add `run_mirror` coverage for restricted switches/XDG/native vars/no-provider-key/YOLO/shell, and assert `--container-mirror` and `Offline, mirror and provider` in help); verify with `bash -n opencode-container.sh agent/launcher.sh` and `python3 -m unittest tests.test_wrapper -v`.
- [x] 3.2 Add `test_dependency_mirror` and `test_mirror_profiles` to `shared=(...)` in `tests/run-runtime.sh` and verify syntax with `bash -n tests/run-runtime.sh`.
- [x] 3.3 Update `tests/test_setup_wrapper.py` (`answers()` and `test_managed_real_wrapper_admits_saved_modes_and_preserves_network_overrides`) for `mirror` mode acknowledgement, omitted auth prompt, egress runtime dir prompt, empty override behavior, and the four-mode diagnostic (`must be offline, mirror, provider, or unrestricted`); verify in `localhost/docgen:1.0.0` via `python3 -m unittest tests.test_setup_wrapper -v`.
- [x] 3.4 Update `tests/test_network_runtime.py` (`setUp` copying `setup/mirrors.py` and `setup/mirror-catalog`, and readiness protocol mutation `' mux=2'` -> `' mux=1'`) and `tests/test_setup_runtime.py` (`answers()` for `mirror`, `enforced revision=abi3-seccomp-mux-v2`, and `network/proxy.py` mutation replacing `' tls={ENFORCEMENT}'` with an inequality assertion); verify with `python3 -m py_compile tests/test_network_runtime.py tests/test_setup_runtime.py`.

## 4. Update OpenCode documentation and validation record

- [x] 4.1 Update `README.md`, `docs/setup.md`, `AGENTS.md`, and `docs/network-contract.md` for `sandbox-ref-37`, `mirror` mode, `--container-mirror`, the five-file runtime build context (`network/revisions.py`), `MUX_PROTOCOL=2` / `abi3-seccomp-mux-v2`, upgrade/requalification instructions, and the OpenCode parity row; verify with `git diff --check` and confirm no stale `sandbox-ref-36` or three-mode references remain outside historical entries.
- [x] 4.2 Record all working-session verification runs (host Python 3.11.2, `localhost/docgen:1.0.0` Python 3.12.3, Rocky Linux 9 `c7307cfbcff9` Python 3.9.25) and list post-closure follow-up suites as pending in `docs/validation.md`.

## 5. Cross-environment working-session integration verification

- [x] 5.1 Run host Python 3.11.2 unit suites (`test_reference_copy`, `test_alignment` including `LineEndings`, `test_image_pins`, `test_agent_profile`, `test_network_policy`, `test_mux`, `test_tls_client_hello`, `test_tls_proxy`, `test_platform`, `test_network_feasibility`, `test_windows_bootstrap`, `test_windows_enter`, `test_wrapper`) and verify 0 failures.
- [x] 5.2 Run full `python3 -m unittest discover -s tests -p 'test_*.py' -v` inside `localhost/docgen:1.0.0` (Python 3.12.3) with a private `0700` `tmpfs` `SANDBOX_TEST_TMPDIR` and verify 0 failures across all synthetic suites (accounting only for `LineEndings` where `git` is absent inside `docgen`, already verified in 5.1).
- [x] 5.3 Run the Python 3.9 compatibility sweep inside the local Rocky Linux 9 image (`c7307cfbcff9`, Python 3.9.25) with a private `0700` `tmpfs` and `PYTHONPATH=/work/tests` across `test_dependency_mirror`, `test_mirror_profiles`, `test_setup`, `test_setup_wrapper`, `test_launcher`, `test_toolchains`, `test_engine`, `test_qualification`, `test_session`, `test_guard`, `test_image_pins`, `test_wrapper`, `test_alignment`, and `test_reference_copy`, verifying 0 failures.
- [x] 5.4 Run `openspec validate adopt-sandbox-ref-37 --strict` and `git diff --check` and verify 0 errors and 0 warnings.

## Follow-up after closure

- Synchronize delta specs, archive `adopt-sandbox-ref-37`, commit, and merge `--no-ff` onto `opencode-container/main`.
- Synchronize the updated OpenCode row in the five-wrapper parity table across `sandbox-container` and sibling wrappers after all wrappers adopt `sandbox-ref-37`.
- On WSL and native Linux (Rocky Linux 9), run `bash ../sandbox-container/tools/shellcheck.sh .` and `bash ../sandbox-container/tools/powershell.sh .`.
- On WSL and native Linux (Rocky Linux 9) with `localhost/opencode-cli:latest` and `localhost/opencode-guard-toolchain:development` rebuilt under `OPENCODE_CONTAINER_MAINTENANCE=1`, run `bash ../sandbox-container/tools/adoption-run.sh .` (or all `tests/run-runtime.sh` modes including `--shared`, `--wrapper`, `--setup`, `--setup-runtime`, `--qualification`, `--guard`, `--network`, default) and `bash ../sandbox-container/tools/mirror-validate.sh .`, plus interactive OpenTUI PTY startup/quit.
- On Windows Podman Machine (PowerShell 5.1 and PowerShell 7), run `tools/windows-validate.ps1` and `tools/mirror-validate.ps1` against `opencode-container` and record results in `docs/validation.md`.
- Operator-run authenticated checks for `openai-api` and `opencode-zen` profiles remain separately tracked in `docs/validation.md`.
