# Sandbox Alignment Acceptance

## Adoption of `hull-ref-23`: 2026-12-24

**Adopted.** `hull-core` tag `hull-ref-23`, commit `b9ec8a27b70bf455a633b19f6da928484fff8e1b`, from `hull-ref-22`. The [reference validation](https://github.com/yarilc/hull-core/blob/b9ec8a27b70bf455a633b19f6da928484fff8e1b/docs/validation.md#tag-hull-ref-23-2026-12-24) holds the reference's checks. The adoption checklist used map SHA-256 `cb047a9eefdcef2cdc775d60e9a3c0f0b225b730ad78e720bc8b85a438baa66b`.

`tools/propagate.py --apply` modified seven shared files — `launcher/engine/containers.conf`, `tests/fake_podman.py`, `tests/test_alignment.py`, `tests/test_engine.py`, `tests/test_guard.py`, `tests/test_launcher.py`, `tests/windows/shim_tests.ps1` — and added `tests/common_runtime_cases.py`, `tests/engine_runtime_cases.py`, `tests/spec_alignment.py` and `tests/systemd-sample.{aarch64,x86_64}.Containerfile`. It re-rendered `README.md`, `docs/security.md` and `docs/toolchains.md`, moved the `tests/test_reference_copy.py` manifest and the tag and commit references in `AGENTS.md`, `README.md`, `docs/setup.md` and `docs/network-contract.md`, and wrote `openspec/reference-requirements.json` for `hull-ref-23`.

**Review audit.** All 11 `review:` lines were checked and are references in prose or fixture code, not hand-written lists of `tests/` files: `AGENTS.md:44,55,81`; `agent/launcher.sh:3`; `docs/network-contract.md:30,41,192`; `tests/test_network_runtime.py:263`; `tests/test_setup_wrapper.py:7`; `tests/test_wrapper.py:4,23`. No review line needed an edit.

**Wrapper edits.**

- `tests/test_runtime.py`: removed the wrapper's own `SessionEngineTests`, the helpers/Alpine sample pins/systemd sample helpers used only by it, and every `RuntimeTests` case marked `dropped` for `hull-slate` in `docs/launcher-test-map.md#runtime-cases` (17 cases: `test_nonterminal_input_exit_status_and_pty`, `test_pseudo_terminals_and_device_masks`, `test_concurrent_reservation_with_stopped_container`, `test_signal_delivery_owned_cleanup_and_stubborn_process`, `test_real_worktrees`, `test_isolated_state_persists`, `test_effective_hardening_and_budgets`, `test_process_limit_enforced`, `test_process_rlimit_counts_per_container`, `test_lifetime_limit`, `test_sensitive_home_refused`, `test_image_default_host_is_removed`, `test_containerized_caller_with_remapped_socket`, `test_session_carries_only_the_ownership_label`, `test_read_only_state`, `test_toolchain_library_sources_environment_and_read_only_mount`, `test_toolchain_library_can_be_omitted`). Kept the five `kept` cases `test_tools_without_capabilities`, `test_build_context`, `test_version`, `test_yolo_resolved_permission` and `test_opentui_renderer`, and the agent/image parts of the split case `test_mounts_state_identity_and_entrypoint`: `~/.claude` refusal with and without `HULL_SLATE_AGENTS_DIR='1'`; provider plus `HULL_SLATE_ENV_VARS` by-name forwarding and non-forwarding/non-logging of unlisted secrets; the versioned `tests/image-smoke.sh` run with `EXPECTED_UID`, `EXPECTED_GID` and `EXPECTED_OPENCODE_VERSION`; and `XDG_CONFIG_HOME`/`XDG_DATA_HOME`/`XDG_CACHE_HOME`/`XDG_STATE_HOME` bases holding `opencode/sentinel` with ephemeral `/tmp` and `/var/tmp` gone. Dropped the `.agents` opt-in, guest-cache execution, log-scratch and ephemeral `$HOME/scratch` checks covered by `CommonRuntimeTests`. Added the two shared imports on their own lines:
  `from engine_runtime_cases import SessionEngineTests` and
  `from common_runtime_cases import CommonRuntimeTests`.
- `tests/run-runtime.sh`: already forwarded both `HULL_TEST_ENGINE_SAMPLE` and `HULL_TEST_SYSTEMD_SAMPLE`; no edit needed (`migration_notes()` returned `[]`).
- `CHANGELOG.md`: added the `hull-ref-23` adoption bullet under `### Changed`, keeping the existing `hull-ref-21` note and all existing entries, and the two `hull-ref-23` Fixed entries: **Nested task limits** and **Image tools in the security guide**.

**Specs.** By rule D4 of `define-two-cycle-process`, `align-nested-task-limit` was transcribed into `openspec/specs/session-container-engine/spec.md` with no wrapper OpenSpec change: added the two verbatim requirements `Nested engine defaults and PID-namespace-safe reconciliation` (2 scenarios) and `Nested containers have no default task limit` (3 scenarios). `tests.test_alignment` reports no spec departures and no stale exceptions against `openspec/reference-requirements.json`.

**Session.** Linux `aarch64`, kernel `7.2.11-300.fc45.aarch64`, host Python 3.11.2, workspace on `virtiofs`, rootless Podman server 6.2.1 with client 4.3.1 over TCP (`CONTAINER_HOST=tcp://127.0.0.1:2375`), without registry access. Subagents on a cheaper, faster model ran prepared scripts with short private `TMPDIR` and `HULL_TEST_TMPDIR` directories under the scratch directory; reports were checked against the logs.

| Check | Result |
| --- | --- |
| Post-edit migration and requirement check | `migration_notes()` returned `[]`; `tests.test_alignment` passed with the spec alignment check green (included in the checklist run below). |
| `HULL_TEST_TMPDIR=<private directory> python3 -B -m unittest -v tests.test_reference_copy tests.test_alignment tests.test_agent_profile tests.test_image_pins` | Passed: 96 tests, OK. |
| Beyond the checklist: `python3 -B -m unittest -v tests.test_setup_wrapper tests.test_release_packaging` | Passed: 41 tests, OK. |
| Isolated runtime discovery: `python3 -I -m unittest discover -s tests -p test_runtime.py` | Passed: 41 tests skipped (25 `CommonRuntimeTests`, 10 `SessionEngineTests`, 6 `RuntimeTests`). |
| `openspec validate --specs` | Passed: 23 specs, 0 failed. |
| Reference renderer: `python3 -I ../hull-core/tools/render_docs.py --check --target . --tag hull-ref-23` | Passed. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash -n tests/run-runtime.sh` | Passed. |
| Compilation, host and Python 3.9 | `COMPILE_OK` on host `python3 -I` and in cached Rocky Linux 9 image `459155a169a0` with `--interactive --network=none --read-only` for `tests/test_runtime.py`. |
| Runtime and engine modes | Unavailable: `localhost/hull-slate:latest`, `localhost/hull-slate-engine:latest`, `localhost/hull-slate-guard-toolchain:development` and `quay.io/podman/stable` are absent from the session engine (`podman image exists` exit 1), which has no registry access, and the session cannot start a nested engine (`newuidmap`). `--qualification`, `--wrapper`, the default mode and `--network` are pending host runs. |
| CI-equivalent packaging dry-run at Commit 1 `54578947f622c786f1ef1e106b89e17fba59edaa` | Passed with `--source-repository yarilc/hull-slate`, `--source-revision 54578947f622c786f1ef1e106b89e17fba59edaa`, `SOURCE_DATE_EPOCH=1798146395`. `sha256sum -c SHA256SUMS`: both archives OK. `--verify-archives`: `Verified hull-slate-v1.2.0.tar.gz and hull-slate-v1.2.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. Temporary archives were removed. |
| `git diff --check main HEAD` | Passed. |
| `python3 -I .github/scripts/privacy.py check --ref refs/heads/adopt-hull-ref-23` | Passed. |

Follow-up after closure:

- On WSL or the macOS Podman Machine, from `hull-core`, at the next product release: `bash tools/adoption-run.sh ../hull-slate hull-ref-15 <new reference>` (pending). It runs the runner modes in full, including the modes unavailable here.
- On a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1 (pending).
- Check hosted CI after the operator pushes the merge.

## Change: `polish-align-wrapper-specs-followups` (2026-12-24)

**Edit.** `openspec/specs/container-session/spec.md` line 29 drops the service
socket from the host-writable paths, and line 114 in the "YOLO enabled" scenario
drops "delegation settings"; the requirement and scenario titles and other text
are unchanged. Fix commit: `ab021b1` on `polish-align-wrapper-specs-followups`.

**Session.** Linux `aarch64`, kernel `7.2.11-300.fc45.aarch64`, host Python
3.11.2, workspace on `virtiofs`, rootless Podman server 6.2.1 with client 4.3.1
(`cgroupfs`) over TCP (`CONTAINER_HOST=tcp://127.0.0.1:2375`). The alignment
module ran through a prepared script; its log was read directly.

| Check | Result |
| --- | --- |
| `git diff 229fe14 HEAD` | Two lines changed in `openspec/specs/container-session/spec.md`. |
| `openspec validate --specs` | Passed: 23 specs, 0 failed. |
| `openspec validate container-session --type spec --strict` | Reports only the existing `requirements[0]` over-500-character warning; no new findings. |
| `tests.test_alignment` | Passed: 30 tests, OK. |
| `grep -n -i "service socket\|delegation" openspec/specs/container-session/spec.md` | No matches. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `git diff --check 229fe14 HEAD` | Passed. |
| `python3 -I .github/scripts/privacy.py check --ref refs/heads/polish-align-wrapper-specs-followups` | Passed. |

**Follow-up.** At the wrapper's `hull-ref-23` adoption, its checklist renders
the new `docs/security.md` text; the wrapper's rendered guide stays untouched
in this change.

## Change: `fix-wrapper-netlog-runtime-cleanup` (2026-12-24)

**Cause.** Since `hull-ref-13`, a provider session keeps its traffic log under
`<runtime>/netlog/<project key>/` after shutdown. The stale cleanup assertion in
this wrapper listed `self.runtime.iterdir()` directly, so it failed even when
session cleanup was correct (design D1, D2). This change adds `hull-core`'s
unchanged `NetworkRuntime.sessions()` helper right after `assert_success()` and
uses `list(self.sessions())` at the affected site.

**Edited sites.** `NetworkRuntime.sessions()` was added. `list(self.runtime.iterdir())`
became `list(self.sessions())` in
`NetworkRuntime.test_cli_credentials_permission_and_optional_controls_both_state_modes`
(line 382 at base). The assertion method and message are unchanged. Fix commit:
`a9286bd` on `fix-wrapper-netlog-runtime-cleanup`.

**Session.** Linux `aarch64`, kernel `7.2.11-300.fc45.aarch64`, host Python
3.11.2, workspace on `virtiofs`, rootless Podman server 6.2.1 with client 4.3.1
(`cgroupfs`) over TCP (`CONTAINER_HOST=tcp://127.0.0.1:2375`).

| Check | Result |
| --- | --- |
| Source check, base control (`fd752ec`) | Passed: 1 `self.runtime.iterdir()` call outside `sessions()` in `test_cli_credentials_permission_and_optional_controls_both_state_modes`; 0 inside, 0 `self.sessions()` calls. |
| Source check, branch | Passed: 0 calls outside `sessions()`, 1 inside; 1 `self.sessions()` call in the same method; `ast.dump()` parity with `hull-core` `9c7fb93` is `True`; `git grep -nF "runtime.iterdir()"` prints one line, inside `sessions()`. |
| Synthetic `sessions()` check (D4) | Passed: 6 cases (empty runtime; only `netlog/<64 hex>/`; `netlog` plus `session.abcdef123456`; only `netlog-old`; two fresh calls equal; control sees `netlog`). Before the edit it failed naming the missing `sessions` attribute. |
| Compilation, host | Passed: five edited files compiled in memory with `compile(source, path, 'exec')`; `COMPILE_OK 5`. |
| Compilation, Python 3.9 | Passed: `COMPILE_OK 5` in cached Rocky Linux 9 image `459155a169a0` (Python 3.9.25), `--network=none --read-only`, files mounted read-only. |
| Host unit modules | Passed: `tests.test_reference_copy`, `tests.test_alignment`, `tests.test_agent_profile` ran 62 tests, OK. |
| `tests.test_network_runtime` on host | Passed: 7 tests, OK (skipped=6); `test_checkout_installation_holds_every_qualified_file` passed and every `NetworkRuntime` case was skipped with `requires real rootless engine`. |
| Hygiene | Passed: `python3 -I ../hull-core/tools/legacy-names.py .`, `git diff --check fd752ec HEAD`, and `python3 -I .github/scripts/privacy.py check --ref refs/heads/fix-wrapper-netlog-runtime-cleanup`. |

**Unavailable in the session.** `test_cli_credentials_permission_and_optional_controls_both_state_modes`
was not run: it needs three containers at once (runner, proxy and agent) and the
wrapper's runtime, proxy and guard toolchain images, which the session engine
lacks (design D6). Its full `bash tests/run-runtime.sh --network` run stays
pending through `tools/adoption-run.sh` on WSL or the macOS Podman Machine at
the next product release.

## Spec alignment with the reference (2026-12-23)

**Change:** `align-wrapper-specs` in `hull-core`.

**Plan counts.** Before: 244 `before` items (111 different, 79 missing, 48 extra, 6 missing capabilities) and 2 `range` items. After: no `before` items and only the two `range` items of `align-nested-task-limit` (`session-container-engine` "Nested containers have no default task limit" and "Nested engine defaults and PID-namespace-safe reconciliation").

**Capabilities created:** egress-traffic-log, persistent-state, project-egress-acl, provider-mode-guidance, toolchain-state and wrapper-help.

**Exceptions (`openspec/reference-exceptions.json`):**
- `container-launcher` "Offline is the default runtime mode" - `omitted`: OpenCode declares authentication methods, so the shared rule defaults to provider mode and `Runtime modes with an offline default` states it.
- `network-egress` "Destination-binding acceptance evidence" - `omitted`: The requirement states the reference repository's acceptance evidence; wrapper adoptions carry their own validation records.
- `persistent-state` "Explicit isolated application home" - `variant`: The wrapper's native configuration directory is `.config/opencode`; its requirement text names that directory.
- `persistent-state` "Private credential directories" - `variant`: The wrapper's native configuration directory is `.config/opencode`; its requirement text names that directory.
- `persistent-state` "Resolved state paths and isolation scope" - `variant`: The wrapper's native configuration directory is `.config/opencode`; its requirement text names that directory.
- `persistent-state` "Shared state by default" - `variant`: The wrapper's native configuration directory is `.config/opencode`; its requirement text names that directory.
- `runtime-image` "The runtime image starts Bash" - `omitted`: The OpenCode runtime image starts the agent CLI.

**Extras moved:** `container-isolation` "Consistent effective HOME and XDG layout" to `container-session`; `container-isolation` "Explicit environment allowlist without credential arguments" to `container-session`; `container-isolation` "Exposure controls are documented" to `container-session`; `container-isolation` "Optional integrations require exact opt-in" to `container-session`; `container-isolation` "Physical bind paths and integration boundaries" to `container-session`; `container-isolation` "Provider credentials follow the selected provider" to `container-session`; `container-launcher` "YOLO switch" to `container-session`; `network-egress` "OpenCode local services and tools under the outer boundary" to `container-session`; `network-egress` "Other upstreams need named profiles" to `container-session`; `network-egress` "Separate OpenCode provider profiles" to `container-session`; `runtime-image` "Generic image with the common toolset" to `container-session`; `shared-launcher` "OpenCode XDG bases from the agent part" to `container-session`; `shared-launcher` "OpenCode native variables from the agent part" to `container-session`; `shared-launcher` "OpenCode restricted settings from the agent part" to `container-session`; `shared-launcher` "OpenCode standalone server mode from the agent part" to `container-session`.

**Extras deleted or replaced by the reference text:** `container-isolation` "Explicit ephemeral storage"; `container-isolation` "Hardening controls are documented"; `container-isolation` "Isolated persistent state option"; `container-isolation` "Operator-listed extra variables"; `container-isolation` "Other agents' state is never mounted"; `container-isolation` "Preserve sandbox identity and hardening"; `container-isolation` "Private persistent state preflight"; `container-isolation` "Read-only persistent state"; `container-isolation` "Sessions have explicit resource budgets"; `container-isolation` "Sessions receive no Podman socket"; `container-launcher` "Common entry point"; `container-launcher` "Complete launch verification responses"; `container-launcher` "Explicit image refresh and error handling"; `container-launcher` "Explicit parent workspace exposure"; `container-launcher` "Image name override"; `container-launcher` "Shell mode"; `container-launcher` "Transparent arguments and wrapper help"; `network-egress` "Guard runtime test uses the wrapper's native home"; `network-egress` "Launcher files are protected restricted inputs"; `network-egress` "Mandatory TLS server-name binding"; `network-egress` "Operator-selected runtime modes"; `runtime-image` "Default-deny build context"; `runtime-image` "Image working directory exists in the image"; `runtime-image` "Pinned CLI matches the tested policy version"; `runtime-image` "Proxy image acquisition requires maintenance and a digest"; `runtime-image` "Restricted sessions use an immutable runtime image identity"; `runtime-image` "Separate runtime and session engine images"; `runtime-image` "Version updates follow explicit maintenance"; `shared-launcher` "OpenCode agent launcher part"; `shared-launcher` "OpenCode launcher tests cover only OpenCode's part"; `shared-launcher` "Guest storage in the shared core"; `shared-launcher` "Launcher runs on the shared core"; `toolchain-library` "OpenCode variables are protected from toolchains".

**Copies removed from own capabilities:** `container-session` "Optional session lifetime limit"; `container-session` "Restricted launches require current local qualification"; `container-session` "Consistent restricted prerequisite decisions"; `container-session` "Qualification binds agent hardening settings"; `container-session` "Unenforced budgets are announced"; `container-session` "A released name is created once more".

**Defects found:** None.

**Checks:**
- `python3 -I tools/propagate.py ../hull-slate hull-ref-22 HEAD` from `hull-core`: 2 requirement work items, both `range`; exit 0.
- `openspec validate --specs` in `hull-slate`: 23 passed, 0 failed.
- `git diff --check`, `python3 -I ../hull-core/tools/legacy-names.py .` and a title search for the renamed titles outside `openspec/changes/archive/`: passed. The shared `tests/windows/shim_tests.ps1` keeps the pre-`hull-ref-23` test labels until the adoption.
- `python3 -I .github/scripts/privacy.py check --ref refs/heads/align-wrapper-specs`: passed.

No runner mode covers these specification and document changes.

### Fixes after verification (2026-12-24)

**Housekeeping.** Branch `align-wrapper-specs-fixes` from `main`. Product specs take the reference texts of group 10: "Transparent invocation and terminal handling", the renamed "Runtime modes with a profile default", and the seven requirements added to `container-launcher`, `network-egress` and `shared-launcher` ("Approval bypass preference validation", "Launch verification boundaries are documented", "Workspace-index container names", "Owned container identity evidence", "Interrupted creation reconciliation", "Agent session settings win over toolchain variables" and "Other provider upstreams need named profiles").

**Own-capability decisions.**
- **Removed restatements:** `container-session` "Checked bounded name reservation" (`container-launcher/Owned container lifecycle`, `A released name is created once more`, `Workspace-index container names`); "Input and terminal attachment" (`Transparent invocation and terminal handling`); "Application and interruption statuses" (`Owned container lifecycle`, `Bounded session shutdown`, `Signals reach the session once`); "Bounded owned shutdown and reconciliation" (`Bounded session shutdown`, `Owned container lifecycle`, `Interrupted creation reconciliation`); "Explicit network mode admission" (`network-egress/Runtime modes with a profile default`, `container-launcher/Missing offline installation directs to setup`); "Name collisions are confirmed by ownership" (`Owned container lifecycle`); "Session name and init process" (`Owned container lifecycle`); "Read-only engine queries are bounded" (`Verified launch engine`); "First-user setup guidance" (`First-user setup and migration guidance`).
- **Removed shared-behavior copies now in the reference:** "Owned identity and creation diagnostics" (`Owned container identity evidence`); "Other upstreams need named profiles" (`Other provider upstreams need named profiles`).
- **Split:** "Consistent effective HOME and XDG layout" keeps OpenCode's fixed host OpenCode directories, guest cache/scratch paths, `HULL_SLATE_CONFIG_DIR` override and desktop-root layout; shared state, home and temporary-storage rules are in `persistent-state/Shared state by default`, `Explicit isolated application home`, `Read-only state`, `storage-classes/Project- and state-scoped agent-writable guest cache` and `container-isolation/Ephemeral constrained temporary storage`. "Physical bind paths and integration boundaries" keeps OpenCode's host-writable directories and opted-in read-only mounts; shared physical mount rules are in `workspace-mounts/Default workspace mount`, `Launch directory is the working directory` and `persistent-state/Resolved state paths and isolation scope`. "Explicit environment allowlist without credential arguments" keeps OpenCode native variables, selected provider credentials and `HULL_SLATE_ENV_VARS` by-name forwarding; generic environment, proxy and identity rules are in `container-launcher/Transparent invocation and terminal handling` and `Extra variables forwarded by name`. "Optional integrations require exact opt-in" keeps the `/etc/opencode` `HULL_SLATE_SYSTEM_CONFIG=1` opt-in; the shared `.agents` opt-in is in `storage-classes/Centralized read-only global skills opt-in`. "Exposure controls are documented" keeps OpenCode's variables, provider catalog and Windows guidance; side-effect-free help and provider-host documentation are in `container-launcher/Side effect free wrapper help` and `network-egress/Provider access for remote inference`. "YOLO switch" keeps OpenCode's `OPENCODE_CONFIG_CONTENT` permission configuration and host-config conflict; boolean validation, shell/probe exclusion and unchanged mounts, forwarding, delegation and hardening are in `container-launcher/Approval bypass preference validation` and `container-isolation/Shell options do not weaken the network boundary`. "OpenCode restricted settings from the agent part" keeps `OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1` and the removed v1 switches; precedence and skipped forwarded names are in `shared-launcher/Agent session settings win over toolchain variables` and `container-launcher/Extra variables forwarded by name`.
- **Agent rules kept:** "Common label namespace", "Provider credentials follow the selected provider" (the earlier record's Pi wording was a copy error; OpenCode's provider selection is its own rule), "OpenCode local services and tools under the outer boundary", "Separate OpenCode provider profiles", "Generic image with the common toolset", "OpenCode XDG bases from the agent part", "OpenCode native variables from the agent part" and "OpenCode standalone server mode from the agent part".
- **Entrypoint requirement added:** "Runtime image entrypoint and home" states the `opencode` entrypoint, `/hull-home` and `HULL_SLATE_CONFIG_DIR=/hull-home/.config/opencode` from `Containerfile` and the profile.

**Exception reasons edited.** `container-launcher` "Offline is the default runtime mode" names "Runtime modes with a profile default". `runtime-image` "The runtime image starts Bash" names `container-session` "Runtime image entrypoint and home".

**Checks.**
- `python3 -I tools/propagate.py ../hull-slate hull-ref-22 HEAD` from `hull-core`: `requirement work: 2`, both `range` (`session-container-engine` "Nested containers have no default task limit" and "Nested engine defaults and PID-namespace-safe reconciliation", both missing).
- `openspec validate --specs`: 23 passed, 0 failed.
- `git diff --check`, `python3 -I ../hull-core/tools/legacy-names.py .` and the title search outside archive and validation record: passed.
- `python3 -I .github/scripts/privacy.py check --ref refs/heads/align-wrapper-specs-fixes`: passed.
- Own-capability check: no restatement remains; each split states only the agent's part; an own requirement states the `opencode` entrypoint of `Containerfile`.

No runner mode covers these specification and document changes.

### Warning fixes after verification (2026-12-24)

**Housekeeping.** Branch `align-wrapper-specs-warnings` from `main`. Product specs take the reference texts of group 13: `runtime-image` "The runtime image home and working directory" and "The runtime image provides the common toolset" added, "The runtime image sets the default editor" removed, and `container-launcher` "Session containers carry one ownership label" added with `io.hull-slate` names; the own requirement "Common label namespace" is removed.

**Revised own-capability decisions.**
- `container-session` "Generic image with the common toolset" supersedes the 10.2 decision `agent rule` with `split`: the pinned base and absence of OpenSpec are `runtime-image` "Runtime image inputs are pinned"; the common package list is `runtime-image` "The runtime image provides the common toolset"; Python 3, Bubblewrap and `nano` have product requirements of their own; the entrypoint is stated by `container-session` "Runtime image entrypoint"; the requirement keeps `opencode` availability, the absence of caller-derived user identity and the OpenTUI interactive scenario.
- `container-session` "Common label namespace" supersedes the 10.2 decision `agent rule` and is removed: the ownership label, the absence of other `io.hull-slate.*` labels and the pre-rename rejection are `container-launcher` "Session containers carry one ownership label".
- `container-session` "Runtime image entrypoint and home" becomes "Runtime image entrypoint" (supersedes the entrypoint requirement added after the 10.2 list): it states only the `opencode` entrypoint; `Containerfile` sets no configuration variable (the shared launcher sets `HULL_SLATE_CONFIG_DIR`), and `runtime-image` "The runtime image home and working directory" states the home and working directory.

**Exceptions edited.** `runtime-image` "The runtime image starts Bash" carries the new digest `f35bfa64762ef87e6b6ba51e443bcbd08c8c2741ce2171fbb33c13501cc1c855` and names `container-session` "Runtime image entrypoint".

**Checks.**
- `python3 -I tools/propagate.py ../hull-slate hull-ref-22 HEAD` from `hull-core`: `requirement work: 2`, both `range` (`session-container-engine` "Nested containers have no default task limit" and "Nested engine defaults and PID-namespace-safe reconciliation", both missing); no stale, unknown or unneeded exception.
- `openspec validate --specs`: 23 passed, 0 failed.
- `git diff --check`, `python3 -I ../hull-core/tools/legacy-names.py .` and the title and sentence search outside archive and validation record: passed.
- Image check: each `runtime-image` product requirement that names an image fact and the own entrypoint requirement match `Containerfile`; "The runtime image starts Bash" is declared `omitted`.
- `python3 -I .github/scripts/privacy.py check --ref refs/heads/align-wrapper-specs-warnings`: passed.

No runner mode covers these specification and document changes.

## Real-account checks (2026-12-23)

The operator reported that they tested every version of `hull-slate` pushed
to GitHub with a real account, in provider mode, on the Mac and on Windows.
That covers `v1.2.0`, with OpenCode 2.4.4, and `main` as pushed on
2026-12-23, with OpenCode 2.6.5. The account was the operator's OpenCode Go
subscription, through the `opencode` profile, the only one the policy
declares.

This resolves the real-account follow-up of
[OpenCode update (2026-12-21)](#opencode-update-2026-12-21).
Authenticated checks that older records list as not yet covered stay as
they are.

## Stale engine wording (2026-12-23)

The [`hull-ref-21` adoption](#adoption-of-hull-ref-21-2026-12-22) of the reference found text that still tied the session engine to the images of the toolchain library. A search of the family's current documents and specs by this update found the rest. Since `always-start-session-engine`, every session starts the engine unless `HULL_SLATE_ENGINE=0`. This maintenance update corrects:

- `AGENTS.md`: the Windows entry, the engine definition and the host Podman delegation bullet. That bullet also said that no engine starts with `HULL_SLATE_TOOLCHAINS=0`. The engine still starts then, without the library's `.images` store.
- `docs/setup.md`: the engine image paragraph said that sessions run the engine when the toolchain library holds image toolchains.
- `docs/setup.md`: the sentence on sessions before the one-time image store rebuild. They start their engine without the library's image store and warn, as the scenario "Store written for fuse-overlayfs" of `session-container-engine` states, instead of starting without an engine.

`CHANGELOG.md` gains a `Fixed` entry under `[Unreleased]` for the setup guide.

The adoption applied the `always-start-session-engine` deltas to `session-container-engine`, but scenarios of this wrapper's own specs still tied the engine, or the absence of `CONTAINER_HOST`, to library images. They now follow the adopted requirement "Engine in every session". The edits are made in place in the main specs, as rule D4 of `define-two-cycle-process` applies adoption deltas. Changed lines:

- `openspec/specs/network-egress/spec.md` line 37, scenario "Unrestricted keeps current behavior": starts a private session engine unless `HULL_SLATE_ENGINE=0`, instead of "only when the library holds images".
- `openspec/specs/container-isolation/spec.md` lines 428 and 429: the scenario "Unrestricted session without library images" becomes "Unrestricted session without an engine", for a session started with `HULL_SLATE_ENGINE=0`. Its outcome is unchanged.

No code or test changes. The behavior is the one `hull-ref-21` brought.

A subagent on a cheaper, faster model ran the unit command from a prepared script, with its own scratch directory and one log per wrapper. Its report was checked against the logs. The other checks ran in the working session. None used the container engine.

| Check | Result |
| --- | --- |
| Reference `tools/legacy-names.py` on the wrapper, and `git diff --check main HEAD` | Passed. |
| `render_docs.py --check --target ../hull-slate --tag hull-ref-22`, with the renderer of `hull-ref-22` | Passed. The renderer of `hull-core` `main` reports `docs/toolchains.md` as out of date, because `align-nested-task-limit` changed its template after the tag; the next adoption brings it. |
| `openspec validate --specs` | Passed: 17 items. With `--strict`, 10 items fail on 21 warnings, "Requirement text is very long (>500 characters)", the same as on `main`; the changed scenarios add or remove none. |
| `HULL_TEST_TMPDIR=<scratch directory> python3 -B -m unittest -v tests.test_reference_copy tests.test_alignment tests.test_agent_profile tests.test_release_packaging`: the host unit modules of the adoption checklist, and the changelog tests | Passed: 92 tests, none skipped. |
| `privacy.py staged` before each commit, and `privacy.py check --ref refs/heads/fix-stale-engine-wording` | Passed. |

No runner mode or other check covers these files, so none is unavailable.

### Follow-up after closure

- Check hosted CI after the operator pushes `main`.

## Adoption of `hull-ref-22`: 2026-12-23

**Adopted.** `hull-core` tag `hull-ref-22`, commit `439f7409ac242912037f36332bb44010534fdf12`, from `hull-ref-21`. `tools/propagate.py` copied three changed shared files, with none added or removed: `tests/guard_runtime_fixture.py`, `tests/test_session.py` and `tests/test_setup.py`. The `tests/test_reference_copy.py` manifest moved to the tag, and the tag and commit moved in `AGENTS.md`, `README.md`, `docs/setup.md` and `docs/network-contract.md`. The plan printed no `review:` or `migration:` line.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/a0bd1ece3745ae9e3ceeb2b08eb60c03f32c9821/docs/validation.md#tag-hull-ref-22-2026-12-22) holds the reference's checks of the shared files. Its one reference change, `host-runs-on-wsl-and-macos`, has no spec in this wrapper, and its changelog entry concerns only the reference's setup guide. The adoption checklist used map SHA-256 `d520288993127d23a4577539550c30a9d13c40e711ac65e60a59bc68d6653e56`.

**Session.** Linux `aarch64`, kernel `7.2.11-300.fc45.aarch64`, Python 3.11.2, with the workspace on `virtiofs` and `/tmp` `noexec`, and a rootless Podman 6.2.1 engine over TCP without registry access. A subagent on a cheaper, faster model ran a prepared script with private workspace `HULL_TEST_TMPDIR` and `TMPDIR` directories and one log per command. Its report was checked against the logs. None of these checks used the container engine.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 62 tests. |
| Beyond the checklist: `python3 -m unittest tests.test_setup_wrapper`, which imports the copied `tests/test_setup.py` | Passed: 11 tests. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-22` | Passed. |
| `git diff --check` | Passed, on the working tree before the commit. |
| `bash tests/run-runtime.sh --setup-runtime` | Unavailable: `localhost/hull-slate:latest` is absent, and the session engine cannot resolve the image registry to build it. |
| CI-equivalent packaging dry-run at adoption commit `05d31fb6074c96ba63241aa81262f0851015674d` | Passed (`--source-repository yarilc/hull-slate`, `--source-revision 05d31fb6074c96ba63241aa81262f0851015674d`, `SOURCE_DATE_EPOCH=1797984828`, `sha256sum -c SHA256SUMS` OK). `Verified hull-slate-v1.2.0.tar.gz and hull-slate-v1.2.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. The temporary archives were removed. |
| `python3 -I .github/scripts/privacy.py staged` and `check --ref refs/heads/adopt-hull-ref-22` | Passed. |

Follow-up after closure:

- On WSL or the macOS Podman Machine, from `hull-core`, at the next product release: `bash tools/adoption-run.sh ../hull-slate hull-ref-15 <new reference>` (pending). It runs `--setup-runtime` and the other runner modes in full.
- Check hosted CI after the operator pushes the merge.

## Runtime runner comment placement (2026-12-22)

The lines added by [host-runs-on-wsl-and-macos](#change-host-runs-on-wsl-and-macos-2026-12-22)
separated the temporary storage comment in `tests/run-runtime.sh` from the
`podman run` it explains. The comment now sits directly above that command.
No command line changed, so no test or changelog entry changes.

| Check | Result |
| --- | --- |
| Non-comment lines of `tests/run-runtime.sh` compared with `main` | Identical. |
| `bash -n tests/run-runtime.sh`, `git diff --check` and the reference legacy-name check | Passed. |
| `privacy.py staged` and `privacy.py check --ref refs/heads/polish-host-run-procedure` | Passed. |
| ShellCheck | Unavailable. The pinned ShellCheck image was absent, and the session engine could not resolve the image registry. |

### Follow-up after closure

- Check hosted CI after the operator pushes the merge.

## Change: host-runs-on-wsl-and-macos (2026-12-22)

On SELinux engines, the runtime runner disables labels for the container
that mounts the engine socket. The containers it starts retain their labels.
It forwards `HULL_TEST_ENGINE_SAMPLE` and `HULL_TEST_SYSTEMD_SAMPLE` when set. Setup acceptance compares the stable
fields and permissions of reports that require requalification. Reusable reports still
require identical bytes.

`tests/test_runtime.py` selects the admitted Alpine 3.25.1 children `sha256:4982316723c1242097cdb63f1362899011d8f95168da8a619a774453b7d9e1c1` (`amd64`) and `sha256:b5ac4df5e99669dffdfe70f57cf3002dc86c84de66424814811c8c035428ed4a` (`arm64`). [Alpine pin admission](https://github.com/yarilc/hull-core/blob/ac7cbfe45377ed8ba2e18351204abb052e6a5100/docs/validation.md#change-migrate-guard-compiler-alpine-2026-12-19)

The working session used Linux `aarch64`, Python 3.11 and a rootless session
Podman engine. The unit runs used separate private workspace directories.

| Check | Result |
| --- | --- |
| Adoption unit command (`test_reference_copy`, `test_alignment`, `test_agent_profile`, `test_image_pins`, `test_setup_wrapper`) | 82 passed on both this branch and `main`. |
| `bash -n tests/run-runtime.sh`, Python compile, legacy-name and diff checks | Passed. The old Alpine pin is absent from `tests/`. |
| Stubbed Podman and synthetic qualification reports | Passed. The six combinations verified SELinux on and off with populated, unset and empty sample overrides. The report checks accepted refreshed measurement fields and rejected changes to the identity, permissions and reusable bytes. |
| CI-equivalent packaging of `5e0721de4599f73d971dca9ba496eeb878ad0fe6` | Passed with `--source-repository yarilc/hull-slate`, `--source-revision 5e0721de4599f73d971dca9ba496eeb878ad0fe6` and `SOURCE_DATE_EPOCH=1797981469`. `sha256sum -c SHA256SUMS` passed. `Verified hull-slate-v1.2.0.tar.gz and hull-slate-v1.2.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. |
| `privacy.py staged` and `privacy.py check --ref refs/heads/host-runs-on-wsl-and-macos` | Passed. |
| ShellCheck, `--setup-runtime` and the default runtime mode | Unavailable. The pinned ShellCheck and wrapper runtime images were absent. The session engine could not resolve the image registry. |

### Follow-up after closure

- Run this wrapper's adoption checklist on WSL or the macOS Podman Machine
  at the next product release. Include the runtime checks listed as unavailable.
- Check hosted CI after the operator pushes the merge.

## Adoption of `hull-ref-21`: 2026-12-22

**Adopted.** `hull-core` tag `hull-ref-21`, commit `ac7cbfe45377ed8ba2e18351204abb052e6a5100`, from `hull-ref-20`. `tools/propagate.py` copied 46 changed shared files, with none added or removed: `.github/scripts/package_release.py`, `.github/scripts/privacy.py`, `launcher/core.sh`, `launcher/engine/containers.conf`, `network/README.md`, `network/agent_profile.py`, `network/control.py`, `network/hull-fetch`, `network/mirror_policy.py`, `network/proxy.py`, `network/qualification_probe.py`, `network/qualification_proxy.py`, `network/qualification_records.py`, `network/qualify.py`, `network/relay.py`, `network/session.py`, `setup/acl.py`, `setup/common.py`, `setup/engine.py`, `setup/netlog.py`, `setup/setup.py`, `setup/toolchains.py`, `tests/fake_podman.py`, the eight fixture help files `tests/fixtures/{agent,shell-agent}/help/{acl,main,netlog,toolchain}.txt`, `tests/test_acl.py`, `tests/test_alignment.py`, `tests/test_engine.py`, `tests/test_guard.py`, `tests/test_launcher.py`, `tests/test_macos_launcher.py`, `tests/test_netlog.py`, `tests/test_network_policy.py`, `tests/test_qualification.py`, `tests/test_release_packaging.py`, `tests/test_session.py`, `tests/test_setup.py`, `tests/test_tls_proxy.py`, `tests/test_toolchains.py` and `tests/windows/shim_tests.ps1`. The `tests/test_reference_copy.py` manifest moved to the tag. `README.md`, `docs/{mirrors,security,toolchains,windows}.md` and `help/{acl,main,netlog,toolchain}.txt` were re-rendered from `hull-core`'s templates, and the tag references in `AGENTS.md`, `docs/setup.md` and `docs/network-contract.md` moved to `hull-ref-21`. The 13 commit-pinned record links of `docs/network-contract.md` were kept unchanged. The plan listed no `review:` or `migration:` line.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/ac7cbfe45377ed8ba2e18351204abb052e6a5100/docs/validation.md#release-hull-ref-21-2026-12-22) lists the 13 reference changes the tag carries and holds the reference's checks of the shared files, with its runner modes. The adoption checklist used map SHA-256 `8219f96c605262d19e594a56823e48a248eb02e950c80f8467145236d72efea9`.

**Wrapper edits:**

- The `[Unreleased]` section of `CHANGELOG.md` carries the reference's entries since `hull-ref-20`, worded for this wrapper: tunnel grants, `--hull-netlog --denied`, `HULL_SLATE_ENGINE`, the engine's CPU budget and exec cleanup, the engine in every session, `HULL_SLATE_TOOLCHAINS=0` keeping the engine (breaking) and the mirror sessions' CONNECT frontend.
- `tests/test_wrapper.py`, `RuntimeTests` in `tests/test_runtime.py` and `tests/test_network_runtime.py` set `HULL_SLATE_ENGINE=0` by default, as the reference's harnesses do (design D8 of `always-start-session-engine`). `SessionEngineTests` keeps the engine.
- In `SessionEngineTests`, `test_no_engine_without_library_images` became `test_engine_without_library_images`, as in the reference: without library images a session now has an engine on `tcp://127.0.0.1:2375` with an empty image store.

**Specs.** By rule D4 of `define-two-cycle-process`, the reference deltas were applied directly to this wrapper's main specs, with no wrapper OpenSpec change. Each requirement is a three-way merge of this wrapper's text, the reference's `hull-ref-20` text and its `hull-ref-21` text, with this wrapper's names:

- `network-egress`, from `add-acl-tunnel-grants`: "Restricted sessions have no direct external path" merged by hand: the reference's edit applied to this wrapper's wording; "Client compatibility does not establish enforcement" merged by hand: the reference's edit applied to this wrapper's wording; "Credential-free local enforcement qualification" merged word by word without conflict.
- `session-container-engine`, from `always-start-session-engine` and `tune-session-engine-capacity`: "Engine for sessions with library images" was renamed "Engine in every session". "Engine in every session" merged word by word without conflict; "Engine mounts only the workspace and the image store" replaced, because this wrapper held the old reference text; "Engine documentation" merged word by word without conflict. "Engine storage on kernel overlay" and "Engine budgets" were replaced, because this wrapper held the old reference text. "Empty image store at launch", "Engine errors name the opt-out", "Engine setting in wrapper help" and "Prompt cleanup of finished exec sessions" were added.
- `toolchain-library`, from `always-start-session-engine`: "Self-describing library for the agent" merged by hand: the reference's edit applied to this wrapper's wording; "Image removal waits for idle engines" replaced, because this wrapper held the old reference text.
- `container-setup`, from `fix-hull-ref-20-adoption-defects`: "State mode explanation names the shared directories" was added.

The other reference changes carry no delta for a capability of this wrapper.

**Session.** Linux `aarch64`, kernel `7.2.11-300.fc45.aarch64`, Python 3.11.2, with the workspace on `virtiofs` and `/tmp` `noexec`. The session reached a shared rootless Podman 6.2.1 engine over TCP (client 4.3.1, `crun`, `cgroupfs`), and could not start a session container engine there (`newuidmap`), as the reference's record states.

- Claude Haiku subagents ran a prepared script with its own log: the checklist's unit command with a private workspace `HULL_TEST_TMPDIR`, then `tests/test_wrapper.py` with a native `TMPDIR`. A first run used a longer fixture path. Each report was checked against its log, and none of these checks used the container engine.
- `--hull-build` refuses a TCP engine, so `localhost/hull-slate:latest` was built with `podman build --format docker`, the `build-ca` secret and the launcher's `build-inputs-hash` label `2baa7d6b3f5ec68aa7b4ac99af7dadcf1425220df2f2af4b0e44c3a4b2530d88`: image `680a706da4f1d5c9519bf9e2d5e534db945dcfe8ed07f1a8a364b52124039b97`, `arm64`. `localhost/hull-slate-engine:latest` (`podman build --pull=never launcher/engine`) is image `7721eb39db932ce7a4326272579d8abdae8225607414264e20beb960d53cf177`, and `localhost/hull-slate-guard-toolchain:development` is image `0af81efbad8d0c3dd46ca63c960248424aa313e32712e5d94db861ae7fbaa05d`, both the reference's images.
- The runner modes ran serially in the main session, on the working tree that became the adoption commit. A scratch copy of `tests/run-runtime.sh` ran from the checkout's absolute path and as the engine user (`--user 1000:1000`), because the session UID 501 cannot write the engine-owned test volume. It also bound the engine's own Unix socket, `/run/user/1000/podman/podman.sock`, in place of the lines that ask a Unix `CONTAINER_HOST` or the session user's socket for its path, because the session reaches the engine over TCP. The first queue run of this wrapper stopped at that lookup (exit 125) before any test. No other line changed.
- A sampler counted the running containers every second. No run had more than two.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile tests.test_image_pins tests.test_setup_wrapper` | Passed: 82 tests, none skipped. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| Beyond the checklist: `python3 -m unittest tests.test_wrapper` on the host | 16 tests, 1 failure: `test_restricted_shell_and_probe_get_no_bypass`, because its isolated qualification home lies under the workspace fixture, and the launcher refuses a guest cache on `virtiofs`. It passed in `--wrapper` mode on native storage. |
| `bash tests/run-runtime.sh --setup-runtime`, `test_unrestricted_fresh_setup_and_shell` | Failed for the session's reason: setup's smoke session now starts the container engine (`always-start-session-engine`), and the engine did not start in this session: it did not answer as a rootless engine, or it was gone before its budget inspection (`no such container`). The reference's `--setup-runtime` failed the same way. |
| `bash tests/run-runtime.sh --qualification`, 56 of 62 cases | Passed, none skipped: the 54 `QualificationContracts` cases, `test_ordinary_report_check_interruption_preserves_shutdown_budget` and `test_record_publication_is_atomic_and_refuses_unsafe_paths`. |
| `bash tests/run-runtime.sh --wrapper` | Passed: 16 tests, none skipped. |
| `bash tests/run-runtime.sh`, 19 of 23 `RuntimeTests` cases | 18 passed and none skipped. `test_tools_without_capabilities` failed for the session's reason, as at `hull-ref-20`: `bwrap: Can't mount proc on /proc: Operation not permitted`, because this session refuses a new `proc` mount. Not run, because each needs a third container at once: `test_concurrent_reservation_with_stopped_container`, `test_process_rlimit_counts_per_container`, `test_containerized_caller_with_remapped_socket` and `test_toolchain_library_sources_environment_and_read_only_mount`. |
| `bash tests/run-runtime.sh --network` | `NetworkRuntimeInstallation`: `test_checkout_installation_holds_every_qualified_file` passed. |
| Unavailable in the session | `bash tests/run-runtime.sh -k SessionEngineTests` (6 cases), the other `--setup-runtime` cases (`test_fresh_provider_new_terminal_rerun_offline_and_failed_update`), the other six `QualificationRuntime` cases of `--qualification` and the 6 `NetworkRuntime` cases of `--network`. They need at least three containers at once, and the session runs at most two; the session engine also cannot start here. |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-21` | Passed. |
| `git diff --check` | Passed, on the working tree before the commit. |
| `openspec validate --specs --strict` (OpenSpec 2.4.1) | No errors. 21 warnings in 10 of 17 specs, the same requirements and messages as on `main`: all for requirement text that already exceeded 500 characters. |
| CI-equivalent packaging dry-run at adoption commit `648581985796f82200237817c2ad15a67d25d906` | Passed (`--source-repository yarilc/hull-slate`, `--source-revision 648581985796f82200237817c2ad15a67d25d906`, `SOURCE_DATE_EPOCH=1797973547`, `sha256sum -c SHA256SUMS` OK). `Verified hull-slate-v1.2.0.tar.gz and hull-slate-v1.2.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. The temporary archives were removed. |
| `python3 -I .github/scripts/privacy.py check --ref refs/heads/adopt-hull-ref-21` | Passed. |

Follow-up after closure:

- On WSL or the native Linux host, from `hull-core`, at the next product release: `bash tools/adoption-run.sh ../hull-slate hull-ref-20 hull-ref-21` (pending). It runs the runner modes in full, including those unavailable here.
- On a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1 (pending).
- On each host where this wrapper is installed (pending): rerun `--hull-setup`, because the engine image and the shared setup change, then open a session and confirm that its container engine starts.

## OpenCode update (2026-12-21)

An update check at 2026-12-21T10:27Z, under the admission policy in `hull-core`
`docs/propagation.md` ("Updating pinned upstream inputs"), admits OpenCode
2.6.5. The checks of 2026-12-20 had held this input until 2.6.5 reached 36
hours. Product release `v1.2.0` ships 2.4.4; this update is outside it.

| Input | Current pin | Releases after the pin (publication time, source) | Excluded (condition, source read) | Decision | Pending (candidate at) |
| --- | --- | --- | --- | --- | --- |
| OpenCode | `2.4.4` | 2.4.5 (12-04T23:55Z), 2.4.6 (12-08T06:21Z), 2.5.0 (12-09T05:18Z), 2.5.1 (12-09T20:39Z), 2.6.0 (12-17T08:44Z), 2.6.1 (12-17T12:59Z), 2.6.3 (12-17T20:43Z), 2.6.4 (12-18T11:30Z), 2.6.5 (12-19T21:22Z), 2.6.6 (12-20T07:28Z); GitHub `published_at` of `anomalyco/opencode` | 2.6.6: under 36 hours. `cli-rs-v0.1.0-preview.*`: pre-releases of another component | admit `2.6.5` | 2.6.6 at 12-21T19:28Z |

- **Review:** 2.6.5 was 37 hours old at the check. The release notes from 2.4.5
  to 2.6.5 were read except their Desktop sections, which are outside the
  family's use, and those of 2.6.6 in full. 2.6.6 changes the Desktop and Web applications and adds
  optional parameters to the GUI plugin API; it fixes nothing in the CLI, the
  TUI or the server, so it does not exclude 2.6.5.
- **Advisories:** the newest, GHSA-6rrh-crf8-pfvx, affects 2.0.0 up to 2.2.6,
  before the previous pin.
- **Known issues read:** #72070 (`opencode run` can stay open after its answer
  when an item reaches the session's inbox without waking it) was reported on
  2.5.1. Its fix, #74358, was merged on 2026-12-21 and is in no release.
  #74203 (a background TUI tab waits for a permission request) was closed as a
  duplicate of the older #44007. Neither is a fix in a younger release.
- **Artifacts:** the `x64` and `arm64` archives match upstream's `SHA256SUMS`
  and the digests of the GitHub API. The `x64` and `x64-baseline` entries are
  still identical. The 2.4.4 `arm64` archive still matches the previous pin.
- **Static inventory** (`arm64` binaries): 2.6.5 adds the service hosts
  `api.perplexity.ai`, `api.deepgram.com` and `api.portkey.ai`, plus links to
  documentation and Google AI pages. It drops two notification relay hosts,
  `json.schemastore.org`, `one.google.com` and `psychoscript.com`. No profile
  allows the new hosts, so provider sessions deny them.
- **Provider metadata** (`https://models.opencode.ai/api.json`, read again): the
  32 providers keep the hosts and variables of `docs/providers.md`. Single models
  of three providers use another host, which the policy does not allow:
  `api.cohere.ai` (two Cohere models, in the metadata since 2026-10-22),
  `us.api.fireworks.ai` and `ai.api.nvidia.com`. The policy revision stays
  `opencode-2026-12-06-v2`.
- **Launcher:** `opencode -p` is the short form of `--prompt` since 2.4.5.
  `agent/launcher.sh` now reads it as an option with a value; before, a one-word
  prompt that names a subcommand (`-p serve`) lost `--standalone`.
  `test_standalone_flag_injection_and_exclusions` covers both forms.
- **Other edits:** `Containerfile` (version, both URLs and SHA-256 values),
  `tested.cli` in `agent/policies/default.json`, the version in `AGENTS.md`,
  `docs/network-contract.md` and `docs/providers.md`, and the `CHANGELOG.md`
  entry. `docs/opencode.md` gains "Updating pinned image inputs", which the
  `Containerfile` named in a `README.md` section that did not exist. The
  superseded `upgrade-opencode` plan is removed.

Session checks (Linux `aarch64`, Python 3.11.2, session engine Podman 6.2.1), on
the pin commit `d279849`:

- **Image build:** `podman build --pull=never` from the pinned
  `node:24-bookworm-slim` base built image `53450349b947`. In a container with no
  network, a read-only root, all capabilities dropped and user 1000,
  `opencode --version` printed `opencode v2.6.5`; Node.js is v24.24.0, `libc6`
  2.36-9+deb12u15, and `openspec` is absent. The binary's SHA-256 is
  `c8781f96a411b32462ec1593b0e380d8a163d05fb4a4bb88d35f74a44966fa46`.
- **2.4.4 and 2.6.5 compared** in that image, with the same container settings
  and a loopback proxy that refuses and logs every CONNECT:

| Check | Result |
| --- | --- |
| `models` with `OPENCODE_DISABLE_MODELS_FETCH=1` | Both: no request, 10 bundled free models; none with `OPENCODE_DISABLE_FREE_MODELS=1` |
| `models` with the switch unset | Both: only `models.opencode.ai:443` |
| `models` and `run` with a synthetic key for `anthropic`, `openai`, `openrouter`, `opencode`, `google` and `cohere` | Both: only the provider's own policy host |
| `run` with both switches unset and `autoupdate: true` | Both: only `models.opencode.ai:443` and `opencode.ai:443` |
| `run` with a synthetic loopback chat API | Both: the `shell` tool ran, the session completed, no outside request |
| `HULL_SLATE_YOLO` configuration over user `ask` and `deny` rules (`debug agents`) | Both: the `allow` rule comes last; without it the `deny` rule wins |
| TUI in a pseudo-terminal | Both: the welcome prompt in 0.3 seconds, exit 0 on Ctrl+C |
| `--standalone` before 19 invocations | Both: 10 accept it and 9 refuse it, as `agent_command_args` expects |
| Empty read-only configuration, data and state directories | Both stop: `EROFS` on `mkdir` of `repos` in the data directory |
| One data directory used by 2.4.4, 2.6.5 and 2.4.4 again | Each run completed and listed the earlier sessions. Upstream still calls its migrations forward-only |

- **Unit tests,** run by two Haiku subagents from prepared scripts, each report
  checked against its log:
  - on the session host, `test_image_pins`, `test_agent_profile`,
    `test_alignment` and `test_reference_copy` ran 72 tests, and
    `test_network_policy` and `test_release_packaging` ran 45: all passed;
  - in `localhost/docgen:1.0.0`, because the session host denies Unix sockets,
    `test_wrapper` ran 16 tests and `test_setup_wrapper` 11: all passed.
- **Static checks:** `bash -n`, `hull-core`'s `shellcheck.sh`,
  `legacy-names.py` and `render_docs.py --check`, `py_compile` of the runtime
  test modules, and `git diff --check` passed.
- **Packaging:** the release packaging dry-run and `--verify-archives` passed at
  the record commit.
- **Unavailable in the session:** the runner modes, which need a protected
  installation, the guard and more than two containers; the `amd64` image. The
  `x64` archive was checked by SHA-256 only.

Follow-up after closure:

- On each host, rebuild with `HULL_SLATE_MAINTENANCE=1 --hull-build` and rerun
  `--hull-setup`, because the runtime image identity changes.
- The runner modes, through `tools/adoption-run.sh` after the next product
  release that ships this pin.
- A provider session with a real account, separately authorized by the
  operator: passed, see "Real-account checks (2026-12-23)" above.
- 2.6.6 reaches 36 hours at 2026-12-21T19:28Z. The next update check decides on
  it.

## Node.js 24 runtime base (2026-12-20)

This wrapper's part of the `hull-core` planned change
`migrate-hull-runtime-node24`, shipped in product release `v1.2.0`. The
admission, the Node.js 22 to 24 notes and the CLI engine constraints are in
`hull-core` `docs/validation.md`, "Change `migrate-hull-runtime-node24`".
The `hull-core` recheck at 2026-12-20T23:19Z admitted the Node.js 24 index
below: Docker Hub still served it, with no push after 2026-12-19T08:40:29Z,
and nodejs.org listed no Node.js 24.x newer than v24.24.0. The wrapper keeps
`hull-ref-20`.

- **Change:** the root `Containerfile` `FROM` line moves from
  `node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070`
  to
  `node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202`,
  the digest `hull-core` pins. Also edited: `Containerfile`, the third-party image case of `tests/test_image_pins.py`, `agent/policies/default.json` `tested.node` (`24 (image base; OpenCode runs on its bundled Bun runtime)`), and the requirement "Generic image with the common toolset" of `openspec/specs/runtime-image/spec.md`, whose text names `docker.io/library/node:24-bookworm-slim`. `CHANGELOG.md`
  names the previous and new lines. No other pin changes.
- **Image:** `podman build --pull=never` on the session's aarch64 engine
  passed, with the Debian packages fetched over verified HTTPS. In the
  image (`ff3af48128fc`): Node.js v24.24.0, npm 11.21.3, Debian 12.15,
  `libc6` 2.36-9+deb12u15, no `openspec`; `opencode --version` printed `opencode v2.4.4`.
- **Unit tests on the session host** (`HULL_TEST_TMPDIR` on the workspace
  mount): `test_image_pins`, `test_agent_profile`, `test_network_policy`,
  `test_alignment` and `test_reference_copy` ran 89 tests, OK.
  `legacy-names.py` of `hull-core` and `git diff --check` passed.
- **`test_wrapper`** in `localhost/docgen:1.0.0`, because the session host
  denies Unix sockets: 16 tests, OK.
- **Unavailable in the session:** the runner modes of the adoption checklist
  (`--setup-runtime`, `--qualification`, `--wrapper`,
  `-k SessionEngineTests` and `--network`), the session engine and guard
  toolchain images they use, and a maintenance rebuild through the wrapper,
  because the session's Podman service is reached over TCP and the launcher
  accepts only a same-host Unix launch service; the amd64 image. They move to
  the host runs of product release `v1.2.0`.

## Reference changelog entries for v1.2.0 (2026-12-20)

A maintenance update before step 3 of the product release (`hull-core`
`docs/release-cycles.md`). This wrapper shipped `hull-ref-15` in `v1.1.0` and
adopted `hull-ref-16` to `hull-ref-20` without changelog entries. The
`## [Unreleased]` section now carries the reference's unreleased entries, as
completed in `hull-core` ("Changelog completion for v1.2.0"), with the
reference's variable prefix replaced by this wrapper's. An adoption line names
the reference range, and this wrapper's own entries stay in place.
`git diff --check` passed.

## Tests read the agent CLI pin (2026-12-20)

The version assertions and image smoke test read the `Containerfile` pin
`2.4.4`. All 89 host unit tests passed on `main`, the change branch, and
a disposable copy with pin `2.4.5`. The runtime expectations matched the
version evidence and the changed Python modules passed `py_compile`.
The image smoke script passed Bash syntax checking and ShellCheck. Both
release archives passed the packaging dry-run, checksum and extracted-tree
checks. The legacy-name scan and branch diff check passed.

Pending after the next product release: the default runtime mode,
`--network` and `--setup-runtime`, via `tools/adoption-run.sh` on WSL
or the native Linux host. The session had a TCP Podman service and lacked
the wrapper runtime image. See the [family validation record](https://github.com/yarilc/hull-core/blob/b598dc2b46b721ca6600df147e8d2928caafa777/docs/validation.md#change-define-two-cycle-process-2026-12-20).

## Adoption of `hull-ref-20`: 2026-12-19

**Adopted.** `hull-core` tag `hull-ref-20`, commit `1c2859840711160633d319274258df359e025ba0`, from `hull-ref-19`. `tools/propagate.py` copied 15 shared files: `.github/scripts/package_release.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `launcher/engine/Containerfile`, `network/Containerfile`, `network/README.md`, `network/control.py`, `network/guard-build.Containerfile`, `tests/test_alignment.py`, `tests/test_guard.py`, `tests/test_launcher.py`, `tests/test_platform.py`, `tests/test_release_packaging.py`, `tests/test_setup.py` and `.github/scripts/privacy.py`. The privacy gate `.github/scripts/privacy.py` is new in this wrapper. The `tests/test_reference_copy.py` manifest moved to the tag, `README.md` was re-rendered from `hull-core`'s templates, and the tag references in `AGENTS.md`, `docs/setup.md` and `docs/network-contract.md` moved to `hull-ref-20`. The 39 commit-pinned record links of `docs/network-contract.md` were kept unchanged.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/1c2859840711160633d319274258df359e025ba0/docs/validation.md#release-hull-ref-20-2026-12-19) lists the changes the tag carries and holds the reference's checks of the shared files, with its runner modes. The adoption checklist used map SHA-256 `8e60056d2c74cb7972deb8b04dd2b4ca11e539e7bdb2d389dc411dea8ac7c608`.

**Wrapper edits.** None. The two `AGENTS.md` lines that name `.github/scripts/privacy.py` belong to the family block, and they are correct now that the file exists. `migration_notes()` returns `[]`.

**Specs.** The archived change `2026-12-19-adopt-hull-ref-20` synced `network-egress` with `fix-non-dumpable-guard-tests`. In "Restricted sessions run the application under a confined init", the waiting guard is non-dumpable, and the "Confined supervisor" scenario adds that the application cannot list the waiting guard's descriptors or open its memory. The block starts from this wrapper's text, which already carried the reference's wording, and keeps every scenario.

**Session.** Linux `aarch64`, Python 3.11.2, private `0700` workspace-mounted `HULL_TEST_TMPDIR` (`/tmp` is `noexec`). One Claude Haiku subagent ran a prepared script with its own log: the unit triad, `legacy-names.py`, `git diff --check`, the tagged render check, `openspec validate --specs --strict` against `main`'s warnings, the packaging dry-run at the adoption commit and the privacy check of the branch. Its report was checked against its log, and none of these checks used the container engine.

The runner modes ran serially in the main session, on the session's TCP-connected Podman 6.2.0 engine, by the method of the reference's "Release `hull-ref-20`" record:

- `--hull-build` refuses a TCP engine, so `localhost/hull-slate:latest` was built with `podman build --format docker` and the launcher's `build-inputs-hash` label `318052d200d5e389d8c1e2d8f55610aaf5909a016bc4c66a68dc07731cc6a781`: image `214e2d220bfa008b30312115fcab7c560e047cf1e78e26cb31780f0e49c580fa`, `arm64`. The guard toolchain `localhost/hull-slate-guard-toolchain:development` was built from `network/guard-build.Containerfile` on Alpine 3.25.1: image `4dcdcb7b36995d7e7bf69f8de738ec627599fac002081496fe102d461f7c0964`.
- A scratch copy of `tests/run-runtime.sh` ran from the checkout's absolute path and as the engine user (`--user 1000:1000`), because the session UID 501 cannot write the engine-owned test volume. It also bound the engine's own Unix socket, `/run/user/1000/podman/podman.sock`: the runner reads only a Unix `CONTAINER_HOST` or the session user's socket, and the session reaches its engine over TCP. No other line changed.
- A sampler counted the running containers every second. No run had more than two: the runner and one test container.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 63 tests, none skipped. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash tests/run-runtime.sh --setup-runtime`, the unrestricted cases | `test_unrestricted_fresh_setup_and_shell` passed. |
| `bash tests/run-runtime.sh --qualification`, 50 of 56 cases | Passed, none skipped: the 48 `QualificationContracts` cases, and `test_ordinary_report_check_interruption_preserves_shutdown_budget` and `test_record_publication_is_atomic_and_refuses_unsafe_paths`, the two `QualificationRuntime` cases the reference ran. |
| `bash tests/run-runtime.sh --wrapper` | Passed: 16 tests, none skipped. |
| `bash tests/run-runtime.sh --network`, `NetworkRuntimeInstallation` | `test_checkout_installation_holds_every_qualified_file` passed. |
| Unavailable in the session | `bash tests/run-runtime.sh -k SessionEngineTests` (6 cases), the other `--setup-runtime` cases (`test_fresh_provider_new_terminal_rerun_offline_and_failed_update`), the other six `QualificationRuntime` cases of `--qualification` and the 6 `NetworkRuntime` cases of `--network`. They need at least three containers at once, and the session runs at most two: the runner beside a session and its engine, the restricted setup's qualification, the qualification peer and probe, and the guarded proxy and agent. The session engine also never reached readiness in this session (`newuidmap`), as the reference's record states. |
| Beyond the checklist: `bash tests/run-runtime.sh`, 19 of 23 `RuntimeTests` cases | 18 passed and none skipped. `test_tools_without_capabilities` failed for the session's reason: `bwrap: Can't mount proc on /newroot/proc: Operation not permitted` inside the nested session engine, where this session refuses a new `proc` mount. Not run, because each needs a third container at once: `test_concurrent_reservation_with_stopped_container`, `test_process_rlimit_counts_per_container`, `test_containerized_caller_with_remapped_socket` and `test_toolchain_library_sources_environment_and_read_only_mount`. |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-20` | Passed. |
| `git diff --check` | Passed, between `main` and the adoption commit, and on the working tree. |
| Strict validation of `adopt-hull-ref-20` | Valid, with no warnings. The archive's proposal check warned that the Why section exceeded 1000 characters, and it was shortened to 745 characters before the commit. |
| `openspec validate --specs --strict` after the archive | No errors. 21 warnings in 10 of 17 specs, the same requirements and messages as on `main`: all for requirement text that already exceeded 500 characters. |
| CI-equivalent packaging dry-run at adoption commit `bf36af8e256b43d297dc8cddb28dfed431e44ce9` | Passed (`--source-repository yarilc/hull-slate`, `--source-revision bf36af8e256b43d297dc8cddb28dfed431e44ce9`, `SOURCE_DATE_EPOCH=1797715844`, `sha256sum -c SHA256SUMS` OK). `Verified hull-slate-v1.1.0.tar.gz and hull-slate-v1.1.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. The temporary archives were removed. |
| `python3 -I .github/scripts/privacy.py check --ref refs/heads/adopt-hull-ref-20` | Passed. |

Follow-up after closure:

- Pushed on 2026-12-19 at `ee0d504`. [Hosted CI failed at Host unit tests](https://github.com/yarilc/hull-slate/actions/runs/50550970120). The fix-wrapper-image-pin-tests change corrects the guard recipe's unpinned package test.
- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-19 hull-ref-20` (pending). It runs the runner modes in full, including those unavailable here.
- On each host where this wrapper is installed (pending): rerun `--hull-setup`, because the proxy, engine and guard images change, then confirm restricted qualification.

## Adoption of `hull-ref-19`: 2026-12-17

**Adopted.** `hull-core` tag `hull-ref-19`, commit `7d06d4ec04ba8ab26c66ad04331ae48375f28502`, from `hull-ref-18`. `tools/propagate.py` copied 10 shared files: `launcher/engine/Containerfile`, `launcher/engine/storage.conf`, `network/qualify.py`, `setup/engine.py`, `setup/setup.py`, `setup/toolchains.py`, `tests/test_engine.py`, `tests/test_qualification.py`, `tests/test_setup.py` and `tests/test_toolchains.py`. The `tests/test_reference_copy.py` manifest moved to the tag, `README.md` and `docs/toolchains.md` were re-rendered from `hull-core`'s templates, and the tag references in `AGENTS.md`, `docs/setup.md` and `docs/network-contract.md` moved to `hull-ref-19`. The 13 commit-pinned record links of `docs/network-contract.md` were kept unchanged.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/7d06d4ec04ba8ab26c66ad04331ae48375f28502/docs/validation.md#release-hull-ref-19-2026-12-17) holds the shared fixture unit results, Python 3.9 compilation and the packaging dry-run, and cites the macOS runtime evidence for the kernel-overlay engine. The adoption checklist used map SHA-256 `0b396a568f311178a932e50a7136dc31ba3e71730b98e8c822292a438e3e7bb4`.

**Wrapper edits:**

- `docs/setup.md` carries the reference's one-time image store rebuild, after its shared-store paragraph and before "The previous release is retained.": setup checks `.images/storage/overlay/.has-mount-program`, deletes an old-format store without image toolchains after consent, and otherwise stops with the steps for macOS and Windows (recreate the machine, restore, and rebuild the local images with their kits) and for native Linux (remove, rerun setup, add again).

The plan's `migration:` lines are gone (`migration_notes()` returns `[]`).

**Specs.** The archived change `2026-12-17-adopt-hull-ref-19` synced `session-container-engine`, `toolchain-library` and `container-setup` with `use-native-overlay-in-session-engine` and `rebuild-local-images-after-machine-recreation`. It added `Engine storage on kernel overlay`, `Old-format image store is refused`, `Restore reports local images lost with the machine`, `Setup deletes an empty old-format image store` and `Setup stops on an old-format store with image toolchains`; it added `Local images on machine hosts are documented` in the reference's final text: this wrapper never synced it from `document-machine-lease-contract`. The modified requirements start from this wrapper's own text and carry only the reference's edits.

**Session.** Linux `aarch64`, Python 3.11.2, private `0700` workspace-mounted `HULL_TEST_TMPDIR` (on `fuseblk`; `/tmp` is `noexec`). One Claude Haiku sub-agent per wrapper ran the unit triad, `legacy-names.py`, `git diff --check`, the tagged render check and strict OpenSpec validation on the uncommitted adoption, each report checked against its log; none of them used the container engine. The serial runner probes and the packaging dry-run ran in the main session, on the session's TCP-connected Podman 6.2.0 engine.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 63 tests, none skipped. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash tests/run-runtime.sh` modes `--setup-runtime`, `--qualification`, `--wrapper`, `-k SessionEngineTests`, `--network` | Unavailable (exit `125`) because `tests/run-runtime.sh` needs a Unix Podman socket (`$XDG_RUNTIME_DIR/podman/podman.sock`) and this session denies `AF_UNIX` sockets (`socket: operation not permitted`). |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-19` | Passed. |
| `git diff --check` | Passed, against `main`, on the uncommitted adoption (untracked files included) and again on the adoption commit. |
| Strict validation of `adopt-hull-ref-19` | Valid, with no warnings. |
| `openspec validate --specs --strict` after the archive | No errors. 21 warnings in 10 of 17 specs, the same requirements and messages as on `main`: all for requirement text that already exceeded 500 characters. No added or modified requirement crosses the limit. |
| CI-equivalent packaging dry-run at adoption commit `f78d5dcdaf735c6a3f4d59c7427d06c39c57d8a3` | Passed (`--source-repository yarilc/hull-slate`, `--source-revision f78d5dcdaf735c6a3f4d59c7427d06c39c57d8a3`, `sha256sum -c SHA256SUMS` OK). `Verified hull-slate-v1.1.0.tar.gz and hull-slate-v1.1.0.zip (91 files): identical trees, manifest complete, --hull-version and --hull-help passed`. The temporary archives were removed. |

Follow-up after closure:

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-18 hull-ref-19` (pending). It covers the runner modes that need the wrapper's image.
- On each host where this wrapper is installed (pending): rerun `--hull-setup`, rebuild an old-format image store once as `docs/setup.md` describes, then open a OpenCode session with a library image and confirm that its engine runs on kernel overlay.

## Adoption of `hull-ref-18`: 2026-12-16

**Adopted.** `hull-core` tag `hull-ref-18`, commit `93259e4095c57536d51be6c6b385d43907f9dd48`, from `hull-ref-17`. `tools/propagate.py` copied 34 shared files and added `setup/cache.py`, `tests/test_cache.py`, `tests/fixtures/agent/help/cache.txt` and `tests/fixtures/shell-agent/help/cache.txt`. The `tests/test_reference_copy.py` manifest moved to the tag, and `README.md`, `docs/{linux,macos,windows,mirrors,security,toolchains}.md` and `help/{main,cache}.txt` were re-rendered from `hull-core`'s templates.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/93259e4095c57536d51be6c6b385d43907f9dd48/docs/validation.md#release-hull-ref-18-2026-12-15) holds the shared fixture unit results, Python 3.9 compilation, PowerShell checks and the packaging dry-run. The adoption checklist used map SHA-256 `df93ba54c90bc8562e50f4a050d9ea60c9992c1de0c859f469f8743b954051a3`.

**Wrapper edits:**

- `agent/profile.json` moves `.cache/opencode` from `native.shared_dirs` to `native.cache_dirs` with `exec: true` (OpenCode extracts and runs its `opencode-pty` helper there) and adds `native.scratch_dirs` (`.local/share/opencode/log`); `.local/share/opencode` and `.local/state/opencode` stay private shared directories and `native.exec_tmp` stays true. `agent/launcher.sh` mirrors it with `AGENT_SHARED_DIRS=(.local/share/opencode .local/state/opencode)`, `AGENT_CACHE_DIRS=(.cache/opencode:exec)` and `AGENT_SCRATCH_DIRS=(.local/share/opencode/log)`. The values match the tag's `setup/family-paths.json`.
- `agent/launcher.sh` drops `opencode_agents_dir` and its `.agents` entry in `agent_mounts`, which keeps only the read-only `/etc/opencode` for `HULL_SLATE_SYSTEM_CONFIG=1`; `agent/help.txt` drops the `HULL_SLATE_AGENTS_DIR` lines. The core mounts global skills `ro,nosuid,nodev` only for the exact `HULL_SLATE_AGENTS_DIR=1` and lists the variable among the common variables. `README.md` and `help/main.txt` were re-rendered after these edits.
- `docs/opencode.md`, `AGENTS.md` and `docs/network-contract.md` describe the executable guest cache, the per-session log scratch, the executable guest-scratch home, the read-only skills opt-in and the 128, 64 and 32 MiB `tmpfs` sizes. `docs/setup.md` carries the reference's SELinux labeling paragraph and names `shared/.agents` as the optional read-only skills directory.
- `tests/test_wrapper.py` expects three host binds without `.cache/opencode`, the executable `/hull-home/.cache/opencode` from the guest project cache, the log bind from per-session scratch, an executable guest-scratch `/hull-home` instead of the `tmpfs`, an executable 128 MiB `/tmp` and a `noexec` 64 MiB `/var/tmp`, an isolated-state case whose cache and log binds stay off the state directory, and the core's `ro,nosuid,nodev` `.agents` mount and missing-directory message. Like the reference's tests, it points `XDG_CACHE_HOME` and `XDG_STATE_HOME` at a native temporary directory when its base lies on a host share, ignores per-session scratch paths when it compares engine arguments, and clears both variables for the qualification probe. `tests/test_runtime.py` checks the three host directories, an executable cache that stays warm across sessions, a per-session log directory, a home that is not a `tmpfs`, an isolated cache outside the state directory, and read-only state with a fresh cache and a writable log; `tests/image-smoke.sh` expects the 128 and 64 MiB capacities.

The plan's `migration:` lines are gone (`migration_notes()` returns `[]`), and `bash -n agent/launcher.sh` passes.

**Specs.** The archived change `2026-12-16-adopt-hull-ref-18` synced `container-setup`, `dependency-mirror`, `macos-launcher` and `windows-launcher` with the reference's storage changes, updated `container-isolation`, `network-egress` and `shared-launcher` for OpenCode's storage (`OpenCode agent launcher part` now leaves `HULL_SLATE_AGENTS_DIR` to the core and lists `cache_dirs` and `scratch_dirs`, and `Guest storage in the shared core` is added), and added the `storage-classes` and `guest-cache-management` specs.

**Session.** Linux `aarch64`, Python 3.11.2, private `0700` workspace-mounted `HULL_TEST_TMPDIR` (on `virtiofs`; `/tmp` is `noexec`). Parallel Claude Haiku sub-agents ran the unit modules, each report checked against its log. `tests.test_wrapper` also ran in `localhost/docgen:1.0.0` (Python 3.12.3, as root, `--network=none`, `HULL_TEST_TMPDIR` on the container's native root filesystem). The Docgen candidate and baseline runs shared the session's TCP-connected Podman 6.2.0 engine with each other and with the host runs; no failure came from that sharing. The baseline is the wrapper's `main` at `hull-ref-17`, extracted with `git archive`. Static checks, the tagged render check, the serial runner probes and the packaging dry-run ran in the main session.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 63 tests, 1 skipped (`test_protected_path_and_writable_overlap`, needs `HULL_TEST_STATE_ROOT`). The sibling checks passed. |
| `python3 -m unittest tests.test_wrapper`, session host | 16 tests; 13 failures in 6 `RestrictedTests` methods: 12 provider- and mirror-mode cases, where the synthetic installation's `network/control.py` cannot bind its `AF_UNIX` socket in this session (`Operation not permitted`), and the qualification probe part of `test_restricted_shell_and_probe_get_no_bypass`, which the core stops because the fixture home, and with it the probe's guest cache, lies on `virtiofs` (`guest cache directory must reside on native Linux guest storage`). On the `hull-ref-17` baseline 15 tests and the same 12 `AF_UNIX` cases fail. Only the probe part fails on the candidate alone, because `hull-ref-18` keeps guest storage off host shares; it passes in Docgen. |
| `python3 -m unittest tests.test_wrapper`, Docgen | Passed: 16 tests. The baseline passed its 15 tests there too. |
| `python3 -m unittest tests.test_setup_wrapper` | Passed: 11 tests. The `hull-ref-17` baseline also passed its 11 tests. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash tests/run-runtime.sh` modes `--setup-runtime`, `--qualification`, `--wrapper`, `default`, `--network` | Unavailable (exit `125`) because `tests/run-runtime.sh` needs a Unix Podman socket (`$XDG_RUNTIME_DIR/podman/podman.sock`) and this session denies `AF_UNIX` sockets (`socket: operation not permitted`). |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-18` | Passed. |
| `git diff --check`, `bash -n` on the entry, the core and the agent part | Passed. |
| Strict validation of `adopt-hull-ref-18` | No errors and no warnings. Requirements whose text already exceeded 500 characters on `main` did not grow. |
| `openspec validate --specs --strict` after the archive | No errors. 21 warnings in 10 of 17 specs, for the same requirements as on `main` (21 warnings in 10 of 15 specs), whose text already exceeded 500 characters there; the new `storage-classes` and `guest-cache-management` specs pass. |
| CI-equivalent packaging dry-run at the adoption commit `a2f7558fc3e25052f69242f45e3e2759f7e496a8` | Passed. Both archives were built with `--source-repository yarilc/hull-slate` and `--source-revision` set to the adoption commit, and `sha256sum -c SHA256SUMS` passed. `--verify-archives` found 91 files in identical trees with a complete manifest, and `--hull-version` and `--hull-help` passed. |

Follow-up after closure:

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-17 hull-ref-18` (pending). It covers the runner modes that need the wrapper's image.
- On a real host (pending): open a shared-state, an isolated-state and a read-only-state OpenCode session, confirming the executable `.cache/opencode` warm per project, per-session logs, OpenTUI startup from the 128 MiB `/tmp` and `HULL_SLATE_AGENTS_DIR=1` read-only, and confirm `/hull-cache`, `/hull-scratch`, the guest-scratch `/hull-home` and `--hull-cache list`.

## Adoption of `hull-ref-17`: 2026-12-14

**Adopted.** `hull-core` tag `hull-ref-17`, commit `6d60f4a00e3019c4aaf42402f7404573306268f3`, from `hull-ref-16`. The copied files are `setup/setup.py` and `tests/test_setup.py`. The `tests/test_reference_copy.py` manifest moved to the tag, and `README.md`, `docs/mirrors.md`, and `docs/toolchains.md` were re-rendered from `hull-core`'s templates.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/6d60f4a00e3019c4aaf42402f7404573306268f3/docs/validation.md#release-hull-ref-17-2026-12-14) holds the shared fixture unit results, Python 3.9 compilation, and real-Podman 6.2.0 verification. The adoption checklist used map SHA-256 `0ef556f5255e45fa60e794d8efad6eff0e90dae73c8b413eccfaff527ed5096e`.

**Guide edits** in `docs/setup.md`:

- Replaced the `"Wrappers share images."` section through the untag warning with the reference's `"Each wrapper owns its setup image IDs."` section (`isolate-wrapper-setup-images`).
- Added the consolidated shared-store upgrade reset checklist under `## Managed installation and launch` with `hull-slate` commands (`document-upgrade-shared-store-reset`).

The plan's `migration:` line for `docs/setup.md` is gone (`migration_notes()` returns `[]`).

**Specs.** The archived change `2026-12-14-adopt-hull-ref-17` synced `openspec/specs/container-setup/spec.md` with the updated `Manual tag removal keeps in-use images` requirement and the added `Per-wrapper setup image identity` and `Upgrade documentation covers shared-store reset` requirements.

**Session.** Linux `aarch64`, Python 3.11.2, private `0700` workspace-mounted `HULL_TEST_TMPDIR`. Parallel Gemini Hydrogen (`flash`) sub-agents ran the unit triad; static checks, tagged render check, serial runner probes, and the CI-equivalent packaging dry-run ran in the main session.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 61 tests, 1 skipped (`test_protected_path_and_writable_overlap`, needs `HULL_TEST_STATE_ROOT`). The sibling check at `hull-ref-17` passed. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash tests/run-runtime.sh --setup-runtime` | Unavailable (exit `125`) because the session cannot open the Podman Unix socket `/tmp/hull-runtime/podman/podman.sock` (`operation not permitted`). |
| `bash tests/run-runtime.sh --wrapper` | Unavailable (exit `125`) because the session cannot open the Podman Unix socket `/tmp/hull-runtime/podman/podman.sock` (`operation not permitted`). |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-17` | Passed. |
| `git diff --check` | Passed. |
| Strict spec validation of `container-setup` | Valid with no errors; keeps only the 2 pre-existing long-requirement warnings already on `main`. |
| `openspec validate --specs` | Passed, 16 items. |
| CI-equivalent packaging dry-run at adoption commit `530c5395d7c3ba319076d02063e94020577cdc37` | Passed (`--source-repository yarilc/hull-slate`, `--source-revision 530c5395d7c3ba319076d02063e94020577cdc37`, `sha256sum -c SHA256SUMS` OK). `Verified hull-slate-v1.1.0.tar.gz and hull-slate-v1.1.0.zip (89 files): identical trees, manifest complete, --hull-version and --hull-help passed`. |

Follow-up after closure:

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-16 hull-ref-17` (pending).
- After rerunning `--hull-advanced-setup` on a real host alongside another adopted wrapper (pending): confirm distinct `io.hull.product=hull-slate` image IDs and matching wrapper tags in `podman ps`.

## Adoption of `hull-ref-16`: 2026-12-14

**Adopted.** `hull-core` tag `hull-ref-16`, commit `86ad198e8a977bd05f23b7e760fb37a5a2cbcad1`, from `hull-ref-15`. The copied files are `.github/scripts/package_release.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `setup/setup.py`, `tests/test_release_packaging.py`, `tests/test_setup.py`. The `tests/test_reference_copy.py` manifest moved to the tag.

**Evidence.** The [reference validation](https://github.com/yarilc/hull-core/blob/86ad198e8a977bd05f23b7e760fb37a5a2cbcad1/docs/validation.md#release-hull-ref-16-2026-12-14) holds the results of the shared tests that use the fixture profiles. The adoption checklist used map SHA-256 `0ef556f5255e45fa60e794d8efad6eff0e90dae73c8b413eccfaff527ed5096e`.

**Guide edits** in `docs/setup.md`:

- The "Tags of earlier runs" paragraph and its code block are replaced with the reference text, from "Wrappers share images." through the untag warning.
- The abandoned-candidate sentence now lists the runtime, engine, proxy and toolchain tags, including those added to reused images.
- "proxy references are immutable IDs" now reads "proxy, engine and toolchain references are immutable IDs", as in the reference, so that it agrees with the copied text.

The plan's `migration:` line for `docs/setup.md` is gone.

**Specs.** The archived change `2026-12-14-adopt-hull-ref-16` synced into the main specs the two `container-setup` requirements of `protect-shared-setup-images` and the `shared-launcher` analyzer-pin requirement of `align-toolchain-docs-and-pssa-pin`.

**Session.** Linux `aarch64`, Python 3.11.2, workspace-mounted test storage. Two Haiku sub-agents ran prepared scripts, and each report was checked against its log:

- one ran the unit triad, `legacy-names.py`, the render check and `git diff --check`;
- the other ran the runner modes and the PowerShell check serially, on the shared session engine.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 61 tests, one skipped. The skipped test is `test_protected_path_and_writable_overlap`, which needs `HULL_TEST_STATE_ROOT`. The sibling check at `hull-ref-16` passed. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| `bash tests/run-runtime.sh --setup-runtime` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |
| `bash tests/run-runtime.sh --wrapper` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |
| Reference renderer, `--check --target ../hull-slate --tag hull-ref-16` | Passed. |
| `git diff --check` | Passed. |
| `bash ../hull-core/tools/powershell.sh .` | Passed. PSScriptAnalyzer 1.25.0, from the registered `powershell` toolchain image, reported nothing, and the 78 shim cases passed. |
| Strict spec validation of `container-setup` and `shared-launcher` | Valid, with no errors. `container-setup` keeps the 2 long-requirement warnings that were already on `main`; `shared-launcher` has no warning. |
| `openspec validate --specs` | Passed, 15 items. |
| CI-equivalent packaging dry-run at the adoption commit `cfeba9607e002500ffda68aa82eff8ddf576aa92` | Passed. Both archives were built with `--source-repository yarilc/hull-slate` and `--source-revision` set to the adoption commit, and `sha256sum -c SHA256SUMS` passed. `--verify-archives` found 89 files in identical trees with a complete manifest, and `--hull-version` and `--hull-help` passed. |

Follow-up after closure:

- On WSL or the native Linux host, from hull-core: `bash tools/adoption-run.sh ../hull-slate hull-ref-15 hull-ref-16` (pending).
- After setup runs again from this checkout (pending):
  - check that the recorded proxy and toolchain images carry the new release's `setup-<release>` tag;
  - check that the guide's listing prints no tag that a `setup.json` names or records.

## Node.js 22.24.0 runtime base (2026-12-10)

The root `Containerfile` pins the multi-platform index `sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070`. The Docker Registry configs for `linux/amd64` and `linux/arm64` both report Node.js 22.24.0.

The credential-free `python3 -B -m unittest tests.test_image_pins tests.test_alignment tests.test_reference_copy` run passed **44 tests**. The shared base digest was the only change in the root recipe.

The synthetic stale-image case `test_image_freshness_and_build_arguments` passed with a private executable fixture directory on the workspace mount. It verifies stale-image rejection and the maintenance build arguments.

The Linux arm64 session exposes its rootless Podman service over TCP. `HULL_SLATE_NETWORK=unrestricted HULL_SLATE_MAINTENANCE=1 ./hull-slate.sh --hull-build` exited before the pull because the launcher requires local Podman or a same-host Unix socket. The local engine probe also lacked subordinate UID/GID mappings and writable CNI configuration. On a supported host, repeat the maintenance rebuild and verify `node --version` reports `v22.24.0`, then run `bash tests/run-runtime.sh` (including image smoke) and `bash tests/run-runtime.sh --qualification` for the supported restricted modes.

## Adoption of `hull-ref-15` (2026-12-10)

Adopted `hull-core` commit `c16ab0d4b013739314ed63e83b72dedc8f7f7211` from `hull-ref-14`.
The copied files are `.github/scripts/package_release.py`, `setup/netlog.py`,
`tests/test_netlog.py` and `tests/test_release_packaging.py`. The manifest checks
all shared files against the reference. The
[reference validation](https://github.com/yarilc/hull-core/blob/c16ab0d4b013739314ed63e83b72dedc8f7f7211/docs/validation.md#release-hull-ref-15-2026-12-10)
holds the results for shared tests and both fixes. The adoption checklist used
map SHA-256 `1eb6b04bd0d60a1f72a7dbbddc6e905662c040f3b5a92f2ec66002c7365dbbd4`.

The working session used Python 3.11.2 and executable workspace-mounted test
storage. The runtime modes ran serially through the session's Podman setup.
The setup guide now links to its Desktop Podman Machine setup heading.

| Check | Result |
| --- | --- |
| `python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed, 61 cases with one skip. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed. |
| Reference renderer with `--check --target ../hull-slate --tag hull-ref-15` | Passed. |
| `bash tests/run-runtime.sh --setup-runtime` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |
| `bash tests/run-runtime.sh --qualification` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |
| `bash tests/run-runtime.sh --wrapper` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |
| `bash tests/run-runtime.sh --network` | Unavailable (exit `125`) because the session refused access to the runner's local Podman Unix socket. |

Follow-up after closure:

- Run `bash tools/adoption-run.sh ../hull-slate hull-ref-14 hull-ref-15` from the reference checkout on native Linux or WSL with the prepared images and supported rootless Podman service.

## Stale host-unit-test assertions (2026-12-10)

Change `fix-opal-slate-host-unit-tests` corrected two wrapper-owned assertions
after `hull-ref-14`: the `/hull-home` tmpfs check now requires the adopted
`notmpcopyup` flag while keeping the independent `/tmp` check, and the setup
dispatch check now requires the rendered `Session options:` heading. No shared
file, launcher, or runtime behavior changed.

Commands ran with `HULL_TEST_TMPDIR` pointed at a private directory on the
workspace mount. Two environments were used:

| Environment | Result |
| --- | --- |
| Session host: Linux `aarch64`, Python 3.11.2, remote TCP Podman context only, `AF_UNIX` bind through `/proc/self/fd` denied | `python3 -B -m unittest discover -s tests -p test_wrapper.py -v`: 15 tests, the corrected `test_fixed_xdg_bases_and_unrestricted_layout` passed; 12 other `RestrictedTests` failed because the shared synthetic control helper could not bind its Unix socket (`PermissionError: [Errno 1] Operation not permitted`). `python3 -B -m unittest discover -s tests -p test_setup_wrapper.py -v`: 11/11 passed, including `test_missing_mode_keeps_help_setup_and_fixed_qualification_dispatch`. |
| Disposable `localhost/al2023-systemd:1.0.0` container on the same `aarch64` engine, `--network=none`, private workspace mount, Python 3.9.25, non-root uid `501:1000`; Unix socket binds succeed | `python3 -B -m unittest discover -s tests -p test_wrapper.py -v`: 15/15 passed (94.651 s). `python3 -B -m unittest discover -s tests -p test_setup_wrapper.py -v`: 11/11 passed (19.225 s). |

The container run supplies the socket-capable Linux evidence the sandbox host
cannot. The session's socket restriction is an environment limit, not a
regression from these assertion updates.

Pending evidence, kept separate from the results above:

- the `verify` job for the candidate commit, once publication makes that commit
  available on GitHub: confirm the full `Host unit tests` step passes, including
  `setup_wrapper`, and that the release packaging dry-run passes;
- a rerun on a native x64 Linux host remains follow-up verification, not a
  blocker for this change.

Integration checks in this checkout: `git diff --check` exited 0, and
`python3 -B -m unittest discover -s tests -p test_reference_copy.py -v` passed
5/5, including `test_sibling_checkout_at_the_reference_tag_matches`, which
compared the shared files with the sibling `hull-core` tree. The manifest still
selects `hull-ref-14` at `c0888449eae94fa1eeb156a25b47fef3805bf1b2`; no shared
file was edited.

Hosted verification is pending: no candidate commit has been published yet
(the fixes are uncommitted on the `hull-ref-14` baseline), and no GitHub CLI is
available in this session. The `verify` job links and outcomes for the exact
candidate commits will be added here once publication makes those runs
available.

## Adoption of `hull-ref-14`: 2026-12-10

Copied from `hull-core` tag `hull-ref-14` (commit `c088844`): `.github/workflows/ci.yml`.
The `tests/test_reference_copy.py` manifest moved to the tag (`checklist map: tools/test-areas.json sha256 1eb6b04bd0d60a1f72a7dbbddc6e905662c040f3b5a92f2ec66002c7365dbbd4`).

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 61 tests (60 passed, 1 skipped, 0 failed). The reference-copy suite passed 5/5, including `test_sibling_checkout_at_the_reference_tag_matches`, which reads the tagged tree from `hull-core`. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (0 findings). |

Follow-up after closure:

- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-13 hull-ref-14`: pending

## Adoption of `hull-ref-12`: 2026-12-08

Copied from `hull-core` tag `hull-ref-12` (commit `48fa126`): `network/qualify.py`, `tests/test_guard.py`, `tests/test_launcher.py`, `tests/test_qualification.py`, `tests/test_session.py`, `tests/test_setup.py`.
The `tests/test_reference_copy.py` manifest moved to the tag (`checklist map: tools/test-areas.json sha256 98170a496ecc4c568f3e1e2a5c36f96191a4026201c12871f3e9c4d0c5cad569`).

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 52 tests (51 passed, 1 skipped, 0 failed). |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (0 findings). |
| `git diff --check` | Passed. |
| Targeted Podman unit tests (`localhost/al2023-systemd:1.0.0`, deep `HULL_TEST_TMPDIR`: `test_qualification`, `test_session`, `test_launcher`, `test_setup`) | Passed (9/9). |
| `bash tests/run-runtime.sh` (`--setup-runtime`, `--qualification`, `--wrapper`) | Unavailable in the session: `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` are absent in the sandbox engine. |

Follow-up after closure:

- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-11 hull-ref-12`: pending

## Adoption of `hull-ref-5`: 2026-12-07

Copied from `hull-core` tag `hull-ref-5` (commit `30dc1a2`): `launcher/core.sh`, `launcher/engine/containers.conf`, `network/mirror.py`, `network/platform_check.py`, `network/proxy.py`, `network/qualify.py`, `tests/test_dependency_mirror.py`, `tests/test_platform.py`.

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 52 tests (51 passed, 1 skipped, 0 failed). |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (0 findings). |
| `git diff --check` | Passed. |
| `bash tests/run-runtime.sh` (`--setup-runtime`, `--qualification`, `--wrapper`, default, `--network`) | Unavailable in the session: `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` are absent in the sandbox engine. |

Follow-up after closure:

- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-4 hull-ref-5`: pending
- verify setup and launch on Apple Silicon with rootless `libkrun` using the `docs/macos.md` checklist: pending
- on a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1: pending

## Adoption of `hull-ref-4`: 2026-12-07

Copied from `hull-core` tag `hull-ref-4` (commit `cffd940`): `launcher/macos/entry.py`, `launcher/windows/core.ps1`, `network/agent_profile.py`, `tests/test_agent_profile.py`, `tests/test_macos_launcher.py`.
Wrapper-specific Wave 2 alignment: Added `OVHCLOUD_API_KEY` and `STACKIT_API_KEY` to `native.protected_env`, declared `native.forwarded_env` (`OPENCODE_` + provider API keys) for macOS/Windows forwarding, wired `NODE_EXTRA_CA_CERTS` + `--ignore-scripts` for `@fission-ai/openspec`, and added `--proto-redir '=https'` on `curl`.

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 52 tests (51 passed, 1 skipped, 0 failed). |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (0 findings). |
| `git diff --check` | Passed. |
| `bash tests/run-runtime.sh` (`--setup-runtime`, `--qualification`, `--wrapper`, default, `--network`) | Unavailable in the session: `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` are absent in the sandbox engine. |

Follow-up after closure:

- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-3 hull-ref-4`: pending
- verify setup and launch on Apple Silicon with rootless `libkrun` using the `docs/macos.md` checklist: pending
- on a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1: pending

## Adoption of `hull-ref-3`: 2026-12-07

Copied from `hull-core` tag `hull-ref-3` (commit `d86e0c6`): `launcher/core.sh`, `launcher/macos/entry.py`, `launcher/macos/guest.py`, `launcher/windows/core.ps1`, `network/agent_profile.py`, `network/guard.c`, `network/policy.py`, `network/relay.py`, `setup/common.py`, `setup/setup.py`, `setup/toolchains.py`, `tests/test_agent_profile.py`, `tests/test_alignment.py`, `tests/test_launcher.py`, `tests/test_macos_launcher.py`, `tests/test_network_policy.py`, `tests/test_setup.py`, `tests/test_toolchains.py`, `tests/windows/shim_tests.ps1`.
The `tests/test_reference_copy.py` manifest moved to the tag (checklist map `tools/test-areas.json` SHA-256 `85139f0882425b96bd06d0f75f257ac9a3650d982489aaa0488e06d7f8a61857`).

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 51 tests (50 passed, 1 skipped, 0 failed). |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (0 findings after renaming `OPENCODE_*` test vars to `HULL_*` and fixing `io.opencode` -> `io.hull-slate` in `tests/test_runtime.py:590`). |
| `git diff --check` | Passed. |
| `bash tests/run-runtime.sh` (`--setup-runtime`, `--qualification`, `--wrapper`, default, `--network`) | Unavailable in the session: `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` are absent in the sandbox engine. |

Follow-up after closure:

- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-2 hull-ref-3`: pending
- verify setup and launch on Apple Silicon with rootless `libkrun` using the `docs/macos.md` checklist: pending
- on a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1: pending

## Unified `opencode` provider profile (2026-12-06)

Replaced the four separate provider profiles (`anthropic-api`, `openai-api`, `openrouter-api`, `opencode-zen`) with a single protected `opencode` profile (`agent/profile.json`, `agent/policies/default.json` revision `opencode-2026-12-06-v2`, `agent/launcher.sh`) covering 32 verified fixed-host HTTPS (`:443`) inference providers (the `network/agent_profile.py` host cap, with zero modifications to shared `hull-core` files), plus a dedicated [docs/providers.md](providers.md) catalog and re-rendered `README.md`. Local inference servers (`opencode-local`) are deferred to a follow-up change involving `hull-core`.

- **Policy and credential contract**:
  - `agent/profile.json` declares one auth method (`opencode`, `policy_profile: "opencode"`, `login_args: ["auth", "login"]`, `prompt_for_provider: false`, no fixed `credential_env`, 32 hosts, 32 `native.protected_env` entries).
  - `agent/policies/default.json` (`opencode-2026-12-06-v2`, SHA-256 `4b56a19d691132770c58409194870362b52b11d2c2075e7f6035f00f2fd675ec`) lists the 32 HTTPS:443 destinations and excludes `models.opencode.ai`, `models.dev`, `opncd.ai`, and `registry.npmjs.org`.
  - `HULL_SLATE_PROVIDER` works in both `provider` and `unrestricted` modes (omitting `OPENAI_BASE_URL` in `provider` mode and forwarding nothing in `offline`/`mirror`); `hull-slate auth login` and `HULL_SLATE_ENV_VARS` work without per-profile reserved-key conflicts.

### Suite results

Suites ran via Gemini Hydrogen subagents on Linux `aarch64` against `localhost/hull-slate:latest` (`6c7176e8a6d8`) and the session Podman engine (disposable runner containers cleaned up with zero leftover containers or runner volumes):

| Check | Result |
| --- | --- |
| `tests.test_reference_copy`, `tests.test_alignment`, `tests.test_image_pins` | 35/35 passed (`test_reference_copy` 5, `test_alignment` 21, `test_image_pins` 9). |
| `tests.test_setup_wrapper` (inside `localhost/hull-slate:latest` with private `/t` tmpfs) | 11/11 passed (`8.892s`), confirming basic setup selects `opencode` with no multi-provider prompt. |
| `tests.test_wrapper` (inside `localhost/hull-slate:latest` with private `/t` tmpfs) | 15/15 passed (`69.790s`), confirming `AGENT_CREDENTIALS=(opencode=)`, `HULL_SLATE_PROVIDER` in `provider` and `unrestricted` modes, `OPENAI_BASE_URL` omission in `provider` mode, and unreserved `HULL_SLATE_ENV_VARS`. |
| `tests.test_qualification` (runner container with `/run/user/1000/podman/podman.sock`) | 54/54 passed (`87.028s`). |
| `tests.test_network_runtime` (runner container with `/run/user/1000/podman/podman.sock`) | 7/7 passed (`252.391s`), `policy=opencode-2026-12-06-v2`, confirming `controlled-opencode` TLS SNI binding for allowed hosts, `policy-denied` for `models.dev`/`opncd.ai`/`registry.npmjs.org`, credential forwarding, OpenTUI, and v2 `shell` tool execution. |
| `tests.test_setup_runtime` (runner container with `/run/user/1000/podman/podman.sock`) | 1/2 passed (`121.190s`): `test_unrestricted_fresh_setup_and_shell` passed; `test_fresh_provider_new_terminal_rerun_offline_and_failed_update` completed all `opencode` setup prompts and candidate image builds, then hit the preexisting nested-engine rootless qualification error (`the qualification container engine did not answer as a rootless engine`). |
| Static checks (`bash -n`, `legacy-names.py`, `render_docs.py --tag hull-ref-2 --check`, `git diff --check`, `openspec validate unify-opencode-provider-profile --strict`) | Passed (exit `0`). `shellcheck.sh` reported 0 warnings on `agent/launcher.sh` and only the preexisting `SC2154` warning in untouched `launcher/core.sh:1379`. |

### Follow-up after closure

- Re-run `./hull-slate.sh --hull-setup` (macOS/Linux/WSL) or `.\hull-slate.ps1 --hull-install` (Windows) on existing developer installations to migrate from the old per-provider profiles to `opencode`.
- Complete native-host `tests/run-runtime.sh --setup-runtime` on WSL2/Linux and live API-key checks across additional providers from `docs/providers.md`.
- Plan a follow-up change in `hull-core` + `hull-slate` for controlled local inference (`opencode-local`) and optionally raising the 32-host profile cap in `network/agent_profile.py`.

## OpenCode 2.4.4 and OpenSpec 2.3.0 migration (2026-12-06)

Migrated `hull-slate` from OpenCode `1.19.5` (legacy `opencode-ai` npm package) and OpenSpec `2.0.0` to OpenCode `2.4.4` (official GitHub Release tarballs with strict `sha256sum` verification, published `2026-12-03T00:36:04Z` / `00:37:51Z`, past the 72-hour soak threshold) and OpenSpec `2.3.0` (`@fission-ai/openspec@2.3.0` on npm), with a clean v2-only environment surface (`OPENCODE_CONFIG_CONTENT` YOLO bypass, automatic `--standalone` injection, and policy revision `opencode-2026-12-06-v1`). Shared `hull-core` files and the four provider profile host lists (`api.anthropic.com`, `api.openai.com`, `openrouter.ai`, `opencode.ai`) remain unchanged.

### Built image and artifact digests

- **Runtime image (`localhost/hull-slate:latest`)** built via `HULL_SLATE_MAINTENANCE=1 HULL_SLATE_NETWORK=unrestricted ./hull-slate.sh --hull-build` on Linux `aarch64` against the session Podman `6.2.0` engine (`CONTAINER_HOST=tcp://127.0.0.1:2375`):
  - Image ID: `6c7176e8a6d813f64ae3ccdf95c3755f49bd6ef232a6dca3e761f6bbb4ae48a0` (`804 MB`)
  - Label `build-inputs-hash`: `ba471121374a7bf7dc0a91fd1c1c55c6b4713cef039aa86e8bc6dae079d9630d`
  - Companion test images on the session engine: `localhost/hull-slate-egress:latest` (`f5039bb1aa0c`), `localhost/hull-slate-guard-toolchain:development` / `:latest` (`6f1ecdda37d5`)
- **Pinned OpenCode `2.4.4` tarballs** (verified via `sha256sum --check --strict` over HTTPS with `/etc/ssl/certs/ca-certificates.crt` plus optional `/run/secrets/build-ca`):
  - `amd64` (`opencode-linux-x64.tar.gz`, byte-identical to `opencode-linux-x64-baseline.tar.gz`): `c70a43cb2fbbf9724aaba2c7fa47124f5af434f382083fab01508e08ed51c93c`
  - `arm64` (`opencode-linux-arm64.tar.gz`): `dabc62db332545a43a8fa176fefd99294527ddf44d882772a6a9b527430a2e9a`
  - Extracted `/usr/local/bin/opencode` (`aarch64` ELF, dynamic deps limited to `libc.so.6`, `libpthread.so.0`, `libdl.so.2`, `libm.so.6`): `e723c791a60d354708fffa446f2201548f0841fb62687dc30662bfdda44e761a` (byte-identical to npm `@opencode/cli-linux-arm64@2.4.4`)
- **In-image verification**: `opencode --version` -> `opencode v2.4.4`, `openspec --version` -> `2.3.0`, `/hull-home` empty (`1777 0:0`), `/workspace` (`755 0:0`), Debian sources strictly `https://`, no `/tmp/apt-bootstrap-ca.pem` or `/tmp/opencode-install` residue.

### Live behavior and egress measurements

Checks ran inside `localhost/hull-slate:latest` (`--network=none`, `--read-only`, `--cap-drop=all`, `no-new-privileges`, `--user 1000:1000`) by a Gemini Hydrogen subagent against a loopback 403 logging proxy:

- **Provider egress (with `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`, `--standalone`)**:
  - `anthropic-api` (`anthropic/claude-fable-5`, 17 models): 5 attempts, `unique_targets=['api.anthropic.com:443']`
  - `openai-api` (`openai/chat-latest`, 73 models): 6 attempts, `unique_targets=['api.openai.com:443']`
  - `openrouter-api` (`openrouter/~anthropic/claude-fable-latest`, 339 models): 9 attempts, `unique_targets=['openrouter.ai:443']`
  - `opencode-zen` (`opencode/gpt-5`, 82 models): 7 attempts, `unique_targets=['opencode.ai:443']`
- **Optional traffic controls (`models --standalone` and `run --standalone`)**:
  - `OPENCODE_DISABLE_MODELS_FETCH` unset: 2 requests to `models.opencode.ai:443` (10 models listed)
  - `OPENCODE_DISABLE_MODELS_FETCH=1`: 0 requests (`[]`, 10 bundled free models listed)
  - `OPENCODE_DISABLE_MODELS_FETCH=1` + `OPENCODE_DISABLE_FREE_MODELS=1`: 0 requests (`[]`, 0 models listed)
  - `run --standalone` with controls unset and `{"autoupdate":true}`: contacted only `models.opencode.ai:443` and the configured provider host (no `registry.npmjs.org`)
- **YOLO bypass (`OPENCODE_CONFIG_CONTENT`) and `--standalone`**:
  - `opencode debug agents --standalone` confirmed `HULL_SLATE_YOLO=1` appends `{"action":"*","resource":"*","effect":"allow"}` after user `ask` and `deny` rules in the `build` agent's `permissions` array; combining `HULL_SLATE_YOLO=1` with a nonempty host `OPENCODE_CONFIG_CONTENT` fails fast in `agent_validate()`.
  - `agent_command_args()` prepends `--standalone` on server-backed invocations and skips it when `--standalone` or `--server`/`--server=*` is already present or when invoking local-only/incompatible subcommands (`upgrade`, `update`, `uninstall`, `acp`, `service`, `pair`, `serve`, `machine`, bare `debug`/`mcp`/`plugin`, `debug paths`, `debug heap-dump`, `mcp add`, `plugin add`, `plugin remove`).
- **`HULL_SLATE_READONLY_STATE=1` / `opencode-pty` finding**:
  - Cold read-only `.cache/opencode` fails (`rc=1`, `EACCES: permission denied, mkdir '/hull-home/.cache/opencode/bin'`); pre-warmed read-only `.cache/opencode` containing `bin/opencode-pty/0.6.0-7a0f3fa51d79d068/opencode-pty` succeeds (`rc=0`, `ro-ok`). Mounting all four XDG directories read-only fails (`rc=1`) because OpenCode opens `/hull-home/.local/share/opencode/log/opencode.log` even for `--version` and `models`. Documented in `agent/readme-notes.md` and `README.md`.
- **Offline OpenSpec `2.3.0` round-trip (`--network=none`)**: `openspec init --tools none --force`, `new change test-rt`, `validate test-rt --strict`, `doctor --json` (`healthy: true`), and `archive test-rt --yes` all exited `0`.
- **`tests/image-smoke.sh`**: Passed (`Image smoke checks passed.`).
- **Live operator smoke test (`opencode-zen` free model)**: Launched a real `hull-slate` session with OpenCode `2.4.4` using an OpenCode-provided free model. The agent authenticated, invoked the v2 `shell` tool inside the sandbox, and ran `bash -n hull-slate.sh agent/launcher.sh`, `git diff --check`, `openspec validate migrate-opencode-2-4-4 --strict`, `openspec validate --specs` (15 passed), and `unittest` across `test_image_pins`, `test_reference_copy`, `test_alignment`, `test_agent_profile`, and `test_setup_wrapper` (70 tests passed, 3 expected skips), confirming both live inference and sandbox boundary enforcement (host Unix socket unavailable, `1777` paths rejected by protected-path checks).

### Suite results

Suites ran in parallel via Gemini Hydrogen subagents on Linux `aarch64` against the shared session Podman engine (re-verified on `HEAD` `a00c90f` after `hull-ref-2` landed):

| Check | Result |
| --- | --- |
| `tests.test_image_pins`, `tests.test_reference_copy`, `tests.test_alignment`, `tests.test_setup_wrapper` (post-`hull-ref-2` `a00c90f`) | 46/46 passed (`test_image_pins` 9, `test_reference_copy` 5, `test_alignment` 21, `test_setup_wrapper` 11). |
| `tests.test_wrapper` (inside `localhost/hull-slate:latest` with short tmpfs `HULL_TEST_TMPDIR=/t` to stay under the 108-byte `AF_UNIX` path limit) | 15/15 passed (`WrapperTests` 9, `RestrictedTests` 6). |
| `tests.test_qualification` (against `6c7176e8a6d8`) | 54/54 passed (`QualificationContracts` 46, `QualificationRuntime` 8). |
| `tests.test_network_runtime` (against `6c7176e8a6d8`) | 7/7 passed, including `test_actual_opencode_shell_tool_with_synthetic_chat_api` (`policy=opencode-2026-12-06-v1`), `test_opentui_starts_and_quits_under_the_guard`, `test_guarded_arguments_stdin_status_and_tty_both_state_modes`, and `test_cli_credentials_permission_and_optional_controls_both_state_modes`. |
| `tests.test_runtime` (against `6c7176e8a6d8`) | 19/23 passed, 1 skipped (`SessionEngineTests`, `localhost/hull-slate-engine:latest` absent), 3 preexisting failures unrelated to this change: `test_session_carries_only_the_ownership_label` (preexisting `io.opencode` label-prefix typo at line 590), `test_tools_without_capabilities` (nested `bwrap` `EPERM`), `test_containerized_caller_with_remapped_socket` (Podman 6.2 `unix://` prefix in `RemoteSocket.Path`). `test_version`, `test_yolo_resolved_permission`, `test_opentui_renderer` (`rc=0`, `16127 B`), and `test_read_only_state` all passed. |
| `tests.test_setup_runtime` (post-`hull-ref-2` `a00c90f`, against `6c7176e8a6d8`) | 1/2 passed (`test_unrestricted_fresh_setup_and_shell` passed; `test_fresh_provider_new_terminal_rerun_offline_and_failed_update` completed all `hull-ref-2` prompts and candidate image builds, then hit the preexisting nested-engine rootless qualification check: `the qualification container engine did not answer as a rootless engine`). |
| Static checks (`bash -n`, `legacy-names.py`, `git diff --check`, `openspec validate migrate-opencode-2-4-4 --strict`) | Passed (exit `0`). `shellcheck.sh` reported 0 warnings on `agent/launcher.sh` and only the preexisting `SC2154` warning in untouched `launcher/core.sh:1381`. |

### Follow-up after closure

- Clear or isolate any pre-release `1.x` OpenCode state (`~/.local/share/opencode`, `~/.config/opencode`) and complete live operator smoke tests with real API keys for the remaining provider profiles (`anthropic-api`, `openai-api`, `openrouter-api`; `opencode-zen` free model verified above).
- Refresh host installations with `./hull-slate.sh --hull-setup` (macOS/Linux/WSL) and `.\hull-slate.ps1 --hull-install` (Windows).
- Run native-host `tests/run-runtime.sh` modes on WSL2 and native Linux (`x86_64`), plus `tools/windows-validate.ps1` on Windows PowerShell 5.1/7.
- Consider a small follow-up pin bump to OpenCode `2.4.5` once it clears 72 hours (`2026-12-07T23:52Z`) and a separate fix for the preexisting `io.opencode` label-prefix check in `tests/test_runtime.py`.

## Provider setup guidance (hull-ref-2)

The wrapper adopts reference commit `ec1c785eb454e9fe041475868368a9ccf3d6ccc6`. The reference copy, alignment and agent profile modules ran 50 tests with one skip and zero failures. The generated documentation, legacy-name scan and diff checks passed. The Rocky Linux PTY setup run against the updated shared inputs recorded 11 passed.

The adoption checklist selected setup runtime, qualification, wrapper, default runtime and network. All five stopped before discovery because the session could not open the launch service socket. Runtime verification on a prepared host remains pending.

## Adoption of `hull-ref-1` (2026-12-05)

Adopted `sandbox-ref-59` through `hull-ref-1`, commit `e4a84058fdcea5df4059d3fb49b1bbb5c6efb9dd`, and renamed the wrapper to `hull-slate` (workspace change `rename-to-hull`). The propagation tool updated the changed shared files and moved the manifest to `hull-ref-1` with the `hull-core` sibling. The README and six guides match the tag's rendered output with the new profile, which declares the OpenCode harness.

The checks ran in a Claude Code session on Linux aarch64 with independent Haiku subagents and private workspace scratch storage. Every report was checked against its log. The Rocky Linux 9 container and the runner attempts shared the session's Podman engine; the runner attempts stopped at their image preflight. The adoption checklist used map SHA-256 `85139f0882425b96bd06d0f75f257ac9a3650d982489aaa0488e06d7f8a61857`.

| Check | Result |
| --- | --- |
| `python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile tests.test_wrapper tests.test_setup_wrapper tests.test_image_pins` on the host (npm absent from `PATH`) | 83 tests: 13 `RestrictedTests` failures. Each fails because the synthetic control process gets `EPERM` for its `AF_UNIX` socket in the session. |
| Same modules on `main` (`28e19eb`, exported, `SANDBOX_` test variables) | 81 tests, the same 13 failures, and 2 skips (no siblings beside the export). The adoption adds no failure. |
| `tests.test_wrapper` and `tests.test_setup_wrapper` on Rocky Linux 9.8 (offline, named non-root user, private `/work`) | Passed: 25 tests, including every restricted wrapper case and the four provider profiles. |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Before archiving, it reported only main specs, which this change's deltas rename. After the sync it passed (exit 0). |
| `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-1 --check`, `bash -n`, `git diff --check`, `openspec validate adopt-hull-ref-1 --strict`, `openspec validate --specs` | Passed. |
| `bash tests/run-runtime.sh` modes `--setup-runtime`, `--qualification`, `--wrapper`, default and `--network` | Unavailable (125). With a TCP `CONTAINER_HOST`, the runner looks for the launch service socket under `XDG_RUNTIME_DIR`. The session sets that variable to `/tmp/sandbox-runtime`, because it was started by the wrapper's pre-rename installation, and opening the socket was not permitted. The runtime image `localhost/hull-slate:latest` is absent as well. The Rocky Linux container shared the engine with the cobalt and quartz checks. |

### Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate sandbox-ref-59 hull-ref-1`: pending.
- On Apple Silicon, the Darwin dispatch checklist of `docs/macos.md` and a first `--hull-setup`: pending.
- On Windows PowerShell 5.1, `tools/windows-validate.ps1` from `hull-core` and a first `--hull-install`: pending.
## Adoption of `sandbox-ref-59` (2026-12-05)

Adopted `sandbox-ref-38` through `sandbox-ref-59`, commit `413bca58abcb01c87d5c9d28a5608884f1cbec02`.
The propagation tool applied 45 updates, five additions and 12 catalog removals in shared files. Both thin entries match the
reference. The README and six platform and operator guides match the tag's
rendered output.

The historical `sandbox-ref-38` alias was reconstructed at `8f5495a6a12b4698e106ebdf0103dafed30811a4` in a disposable reference clone named `sandbox-container`. The primary reference refs retain their original tag history.

OpenCode’s runner now selects its own wrapper tests, and its network fixture copies the qualified file inventory from `SHARED_CODE`. The production TLS, OpenCode tool and OpenTUI cases remain available in the network suite. Native scratch keeps CA stage paths visible to Podman, and run-specific workspace names scope resource checks.

The adoption checklist used map SHA-256
`f124dcd8048337ee3be59f9bd09a2c22206f56bb2c7fb809929868ab1091155b`. The [reference release evidence](../../sandbox-container/docs/validation.md#release-sandbox-ref-59-2026-12-05)
records the shared fixture suites and tag-tier runner attempts. The
wrapper used independent `gpt-6-luna` host checks on the session's Linux
aarch64 environment with private workspace scratch. The real runner attempts
below shared the rootless Podman engine and ran sequentially.

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | 48 tests passed, 0 failed; shared files and Bash/PowerShell entries match sandbox-ref-59 (413bca58abcb01c87d5c9d28a5608884f1cbec02). |
| Host synthetic wrapper, setup, profile, image pin and fixture checks | 82 cases with 13 restricted socket subcase failures, no errors or skips. OpenCode main reproduced the same 13 socket subcase failures. The offline qualification probe passed with its updated scratch fixture. Restricted fixture failures occur when the fake control process tries to open an `AF_UNIX` socket in the session. |
| Restricted wrapper cases on Rocky Linux 9 | All six wrapper cases passed in an offline, disposable container using Python 3.9.25. |
| Provider and desktop preferences | Basic setup required an explicit initial choice, preserved the saved OpenCode Zen choice on recovery and left the selected release and preferences intact after a failed candidate smoke check. The four authentication names selected their existing protected profiles and printed the corresponding key guidance with synthetic state. |
| `podman build --pull=never --tag localhost/opencode-cli-engine:latest launcher/engine` | Unavailable (125). The pinned Podman 6.2.0 base was absent. Image identity and capability label remain unverified. |
| `podman build --pull=never --tag localhost/opencode-cli:latest .` | Unavailable (125). The pinned Node base was absent and the Docker Hub registry was unreachable in this session. |
| `bash tests/run-runtime.sh --setup-runtime` | Unavailable (125). The runner needs a same-host rootless Unix Podman service. The working engine used loopback TCP, and opening the runner's Unix socket was denied. |
| `bash tests/run-runtime.sh --qualification` | Unavailable (125). The runner needs a same-host rootless Unix Podman service. The working engine used loopback TCP, and opening the runner's Unix socket was denied. |
| `bash tests/run-runtime.sh --wrapper` | Unavailable (125). The runner needs a same-host rootless Unix Podman service. The working engine used loopback TCP, and opening the runner's Unix socket was denied. |
| `bash tests/run-runtime.sh` | Unavailable (125). The runner needs a same-host rootless Unix Podman service. The working engine used loopback TCP, and opening the runner's Unix socket was denied. |
| `bash tests/run-runtime.sh --network` | Unavailable (125). The runner needs a same-host rootless Unix Podman service. The working engine used loopback TCP, and opening the runner's Unix socket was denied. |
| Static checks | Bash syntax, tagged render check, `git diff --check` and strict OpenSpec change validation passed. |

### Follow-up after closure

- Run `bash tools/adoption-run.sh ../opencode-container sandbox-ref-38 sandbox-ref-59`
  from the reference checkout on native Linux or WSL with the prepared images.
- Verify both setup modes and CPU and memory replacement guidance on Apple
  Silicon. With a registered image toolchain and delegated controllers,
  measure the default engine's 2 CPUs, 4 GiB and 921 tasks.
- On Windows PowerShell 5.1, verify the live WSL CPU and memory display,
  portable OpenCode preferences and `tools/windows-validate.ps1`.

Change: `align-sandboxing-contracts` (2026-11-03).

## Environment and isolation

Checks ran from a containerized caller using an explicit same-host Unix endpoint.
The launch service reported `true linux true`; its rootless host socket path was
remapped into the caller. The image identity was `node`, UID/GID `1000:1000`,
with tag `localhost/opencode-sandbox:1.18.3-node-1000-1000`.
The production Dockerfile and default OpenCode version remain unchanged.

Synthetic checks use an isolated environment, fake engine, temporary HOME/XDG,
and dummy credentials. Real checks use disposable projects, native Linux state
volumes, explicit test-owned container IDs/labels, and credential-free state.
The runner uses the already available `localhost/claude-code:latest` solely for
Python/Bash/GNU timeout/Podman test tooling. Production OpenCode remains independent
of that image. No user service was started, no host policy weakened, and no
real provider credentials or authentication sessions were imported.

## Commands and results

Static checks (run before suites):

```bash
bash -n opencode-wrapper
bash -n opencode-entrypoint
bash -n tests/run-runtime.sh
bash -n tests/image-smoke.sh
```

ShellCheck is supplied through rootless Podman:

```bash
podman run --rm --volume "$PWD:$PWD:ro" --workdir "$PWD" \
  docker.io/koalaman/shellcheck:stable \
  opencode-wrapper opencode-entrypoint tests/run-runtime.sh tests/image-smoke.sh
```

The current-user production image was built with:

```bash
podman build \
  --tag localhost/opencode-sandbox:1.18.3-$(id -un)-$(id -u)-$(id -g) \
  --build-arg OPENCODE_VERSION=1.18.3 \
  --build-arg USER_NAME=$(id -un) \
  --build-arg USER_ID=$(id -u) \
  --build-arg GROUP_ID=$(id -g) .
```

Synthetic and real evidence are separate:

```bash
python3 -m unittest discover -s tests -p test_wrapper.py -v
./tests/run-runtime.sh
```

| Verification | Result |
| --- | --- |
| Bash syntax (wrapper, entrypoint, runner, smoke script) | PASS |
| ShellCheck via rootless Podman | PASS, no diagnostics |
| Production per-user image build | PASS |
| Synthetic suite | PASS: 19 test methods, 80.176 seconds (with parameterized subtests) |
| Real rootless suite | PASS: 11 test methods, 64.020 seconds |
| Version via normal wrapper entrypoint | PASS: exact `1.18.3` |
| Targeted OpenTUI welcome/terminal-quit recheck | PASS: 21.264 seconds, terminal quit status 130 |
| Wrapper/test-owned container and volume inspection | PASS: no remaining resources |

Built production image ID:
`36a4ca9178074ad28b90e2c67b599604679753776be262693961810a5bd7fce8`.
The renderer transcript was inspected independently and contained the welcome
prompt `Ask anything`, agent/command controls, and version `1.18.3`; it contained
no permission or shared-library load errors. A targeted renderer recheck also
requires successful terminal quit (no forced-cleanup fallback) and confirms the
stronger welcome-prompt assertions.

## Checklist coverage

This table maps the pre-implementation `todo.md` review to independent evidence.
Test names are methods in `tests/test_wrapper.py` and `tests/test_runtime.py`.
Synthetic subtests cover multiple malformed values, modes and signal cases.

| Original checklist item | Synthetic evidence | Real-engine evidence |
| --- | --- | --- |
| Complete launch-engine contract | `test_launch_validation` | Explicit Unix Linux/rootless launch throughout the suite |
| Complete engine responses/status | `test_launch_validation`, `test_socket_validation_and_precedence` | Valid launch and exact selected-service queries |
| Exact disabled-by-default delegation | `test_exact_delegation_and_remapping` | `test_image_default_host_is_removed`, smoke with disabled service access |
| Socket selection/remapping | `test_socket_validation_and_precedence` | `test_containerized_caller_with_remapped_socket`, `test_child_container_host_bind` |
| Preserve host security policy | Hardening assertions in `test_exact_delegation_and_remapping` | Standard-policy startup and socket delegation; actual image smoke verifies capabilities and no-new-privileges |
| Private persistent XDG and HOME | `test_private_xdg_and_umask`, `test_state_files_broken_links_and_resolution`, `test_entrypoint_home` | `test_mounts_state_identity_and_entrypoint`: nonstandard HOME, real entrypoint, four persistent directories |
| Explicit temporary filesystems | `test_tmpfs_and_named_environment` | Image smoke verifies root ro, capacities, modes, nosuid/nodev, executable `/tmp`, noexec `/run` and `/var/tmp`, and fresh mounts next session |
| By-name allowed credentials | `test_tmpfs_and_named_environment` | Allowed synthetic key arrives while unlisted variable remains absent |
| Comma/space physical bind paths | `test_mount_paths_and_boundaries`, socket remapping cases | Workspace path contains spaces/commas; real child binds and remapped sources |
| Bounded atomic reservation | `test_names_failures_and_owned_records` | `test_concurrent_reservation_with_stopped_container`: existing `08`, concurrent `9`/`10`, stopped container preserved |
| Signals and owned cleanup | `test_creation_signals`, attached signal matrix, stalled-create/control tests, application-status cleanup tests | `test_signal_delivery_owned_cleanup_and_stubborn_process`: TERM/INT/HUP, stubborn application, unrelated stopped container survives |
| Stdin independent of TTY | Baseline input and `test_tty_and_mixed_streams` | `test_nonterminal_input_exit_status_and_pty`: pipe/file/EOF/PTY and application 125 |
| Unexpected image-inspection failures | `test_image_inspection_and_build` | Current-user image build and reuse; synthetic failures distinguish status 1 from engine errors |
| Explicit wrapper modes/help | `test_help_and_arguments`, `test_modes` | Shell sessions, PTY, version forwarding, `test_real_worktrees` metadata outside the current directory |
| Default-deny build context | Policy inspected alongside recipe inputs | `test_build_context`: only three root inputs visible, required entrypoint COPY succeeds, forbidden COPY fails |
| Acceptance/documentation | Complete synthetic suite and static checks | Complete real suite, independent version and interactive OpenTUI tests, resource inspection |

## Renderer evidence

`test_version` invokes the wrapper normally and requires exact output `1.18.3`.
`test_opentui_renderer` separately starts the actual OpenTUI in a 110x30 PTY,
responds to terminal queries, observes its rendered welcome interface, sends
terminal interruption to quit, waits for owned cleanup, and checks for no
remaining session container. It uses disposable credential-free HOME/XDG and
explicit auto-update/plugin/model-fetch controls. The ignored local transcript
is `.test-state/renderer-last.txt`. Version output is not used as renderer proof.

## Limits retained

An enforcing SELinux host was not available; tests verify no label disabling or
relabel flags and use the current host's standard policy. Malformed engines,
failed control calls and indefinite stalls are intentionally synthetic probes.
Real acceptance does not claim an engine remains reachable during host failure.
SIGKILL/engine loss can leave resources; diagnostics identify the owned session
for manual inspection. The previously documented Alpine existing-GID collision
is outside this change. Socket access still delegates the service user's full
Podman authority, and by-name forwarding does not hide secrets from engine
inspection or container processes.

## Common specification names: 2026-11-09

The OpenSpec capabilities were renamed to the scheme shared by the five wrappers (Wave 1, `sandbox-ref-2`). Requirements and scenarios are unchanged; only directory names and spec titles changed. Earlier sections and archived changes keep the names that were current at the time.

| Previous name | Current name |
| --- | --- |
| `wrapper-interface` | `container-launcher` |
| `session-lifecycle` | `container-session` |
| `engine-authority` | `container-podman-access` |
| `sandbox-storage` | `container-isolation` |

The evidence file was renamed from `docs/sandbox-acceptance.md` to `docs/validation.md`, the common name across the five wrappers; its earlier content is unchanged.

`openspec validate --specs` passed: 4 specs, 0 failures.

## Narrowed exposed state (A06, A07): 2026-11-09

Change `narrow-exposed-state` (Wave 2). Host: rootless Podman 4.9.3 server.
Images: session image `localhost/opencode-sandbox:1.18.3-node-1000-1000`
(`36a4ca917807`, unchanged by this change), runner `localhost/claude-code:latest`
(`7cd81e8ccd06`). No credentials, provider login or model requests were used;
every credential value was synthetic.

Behavior changes:

- `~/.claude` is never mounted. `~/.agents` and `/etc/opencode` are mounted
  read-only only with exact `OPENCODE_CONTAINER_AGENTS_DIR=1` and
  `OPENCODE_CONTAINER_SYSTEM_CONFIG=1`. An opt-in for a missing directory
  stops before engine queries.
- Provider variables are forwarded only for `OPENCODE_CONTAINER_PROVIDER`.
  GitHub tokens and other providers' keys are no longer forwarded by default.
  Extra names come from `OPENCODE_CONTAINER_ENV_VARS`. When no provider is
  selected, a one-line notice names formerly forwarded variables that are set,
  without their values.

Provider metadata source: the `env:[...]` provider entries embedded in
`/usr/local/bin/opencode` of `ghcr.io/anomalyco/opencode:1.18.3`, read on
2026-11-09 with the network disabled. `AWS_SESSION_TOKEN` and `OPENAI_BASE_URL`
are read by the same binary and were already forwarded, so they remain in their
profiles. OpenCode's `azure` provider reads `AZURE_RESOURCE_NAME` and
`AZURE_API_KEY`; the previously forwarded `AZURE_OPENAI_*` names are covered only
by the migration notice. Google Vertex needs a host credentials file that is not
mounted and is unsupported.

| Check | Result |
| --- | --- |
| Baseline wrapper suite before the change | 19 tests, OK |
| `tests/test_wrapper.py` after the change (runner container) | 26 tests, OK |
| Full unit discovery (`test_*.py`; runtime tests skipped without opt-in) | 37 tests, OK (11 skipped) |
| `bash tests/run-runtime.sh` (real rootless engine) | 11 tests, OK; OpenTUI welcome prompt observed |
| `bash -n`, ShellCheck (`koalaman/shellcheck:stable`), `git diff --check` | Passed |
| Test-owned managed containers after the runs | None |

New wrapper cases:
- `~/.claude` containing `.credentials.json` is never in the create arguments;
- integrations require exact `1`, and a missing opted-in directory fails with no
  engine call or state;
- the matrix over all eight provider values;
- unsupported values (empty, `Anthropic`, `vertex`, a list, `google-vertex`);
- the notice: present, single, value-free, suppressed by `none` or a provider,
  and excluding listed names;
- extra names with deduplication, invalid tokens and reserved names that leave
  `CONTAINER_HOST` unset;
- help listing the controls.

The real-engine check confirmed:
- `$HOME/.claude` and `$HOME/.agents` are absent by default, and `.agents` is
  read-only with the opt-in;
- with `openai` only the synthetic `OPENAI_API_KEY` and the listed
  `DATABASE_URL` arrive, while `ANTHROPIC_API_KEY`, `GH_TOKEN` and an unlisted
  variable do not;
- with no provider the notice names `OPENAI_API_KEY` without its value.

Initial failures and reruns (all in the tests, not the wrapper):
- the new assertions expected only `LANG` among base names, but the runner
  environment also supplies `TERM`, which is in the unchanged base allowlist,
  so the helper now ignores both;
- refusal subtests reused the log and home of an earlier successful run and
  now use fresh ones.

Unit suites run in a runner container with an executable tmpfs `/tmp`, because
the agent sandbox mounts `/tmp` `noexec` and cannot bind Unix sockets on its
workspace filesystem.

## Common wrapper baseline (A01, A02, A08, A09): 2026-11-09

Change `align-wrapper-baseline` (Wave 2). Host: rootless Podman 4.9.3 server.
Session image `localhost/opencode-sandbox:1.18.3-node-1000-1000` (`36a4ca917807`)
rebuilt from the renamed `Containerfile` with an identical ID, runner
`localhost/claude-code:latest` (`7cd81e8ccd06`). No credentials, provider login
or model requests were used.

User-facing changes:
- `opencode-container.sh` is the entry point, and `opencode-wrapper` is a
  deprecated shim that warns once and execs it;
- `Containerfile`/`.containerignore` replace `Dockerfile`/`.dockerignore`;
- `OPENCODE_CONTAINER_IMAGE` is new;
- `OPENCODE_CONTAINER_VERSION` replaces `OPENCODE_VERSION`, which is still read
  with a warning;
- `OPENCODE_CONTAINER_YOLO` is new;
- labels move to `io.opencode-container.*`.

Measured OpenCode 1.18.3 facts, on `ghcr.io/anomalyco/opencode:1.18.3` with
the network disabled:
- `opencode --auto debug paths` and an unknown flag before a subcommand fail.
  `--auto`, `--yolo` and `--dangerously-skip-permissions` exist only on the
  default interface and `run`.
- `OPENCODE_PERMISSION` is parsed as JSON and merged after the configuration
  files. With a configuration containing `bash: {"rm *": "deny"}` and
  `edit: "ask"`, `opencode debug agent build` lists
  `{"permission":"*","action":"allow"}` after the user rules. YOLO therefore
  overrides configured `ask`/`deny` rules, as the other wrappers' native bypass
  flags do.

| Check | Result |
| --- | --- |
| `tests/test_wrapper.py` (runner container) | 30 tests, OK (4 new: shim, labels, version/image, YOLO) |
| Full unit discovery (runtime tests skipped without opt-in) | 43 tests, OK (13 skipped) |
| `bash tests/run-runtime.sh` (real rootless engine) | 13 tests, OK; OpenTUI welcome prompt observed |
| `bash -n` (wrapper, shim, entrypoint), ShellCheck on all shell files, `git diff --check` | Passed |
| `AGENTS.md` build command | Succeeded with the renamed recipe |
| Managed containers after the runs (old and new labels) | None |

New real-engine checks:
- `opencode debug config` in a real session reports permission
  `{"*":"allow"}` with YOLO, and not without it;
- a session started through the `opencode-wrapper` shim carries only
  `io.opencode-container.*` labels, exits with the shell status, prints one
  deprecation warning and leaves no container;
- the build-context probe passes with `Containerfile` and `.containerignore`.

Initial failures and reruns:
- An earlier editing attempt failed before changing any file, because a nested
  heredoc ended the outer one.
- The first shim runtime check could not find the session: Podman label
  filters cannot express the test workspace path, which contains a comma. The
  check now filters on `io.opencode-container.managed=true` and compares the
  workspace label in Python.

README and `AGENTS.md` were reorganized into the common section structure. Every
statement of the previous files was checked against the new text with a
sentence-level comparison. The remaining differences are retitled sections,
statements moved into tables, and the intended renames.

## Runtime image and session baseline (A03, A04, A05, A11): 2026-11-09

Change `align-runtime-image` (Wave 2). Host: rootless Podman 4.9.3 server.
The new image `localhost/opencode-cli:latest` (`e606ff13a67e`) was built with
`--no-cache` from `Containerfile`. The runner image is
`localhost/claude-code:latest` (`7cd81e8ccd06`). No credentials, provider login
or model requests were used.

Pinned inputs:
- base `docker.io/library/node:22-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da`;
- `opencode-ai@1.18.3`;
- `@fission-ai/openspec@1.16.0`.

npm channel facts:
- `npm view opencode-ai@1.18.3` reports a registry SHA-512 integrity and
  exact-version optional platform packages, such as `opencode-linux-x64`
  1.18.3.
- Its postinstall copies the matching binary and selects AVX2 or baseline from
  the build host's CPU.
- The installed binary links only against glibc.
- The build fails unless `opencode --version` and `openspec --version` equal the
  recorded versions.

Baseline before the change, measured in a real session through the runner with
native Linux state, on the per-user Alpine image `36a4ca917807`:
- all five capability sets were zero and `NoNewPrivs` was `1`;
- `memory.max=max`, `pids.max=512`, `cpu.max=max 100000`;
- `HOME` and the XDG bases were host paths;
- missing tools: `bwrap`, `file`, `gawk`, `nano`, `patch`, `python3`, `xz`,
  `zip` and `openspec`.

After the change, in a real session:
- `HOME=/opencode-home`, with the XDG bases below it;
- all capability sets are zero and `NoNewPrivs` is `1`;
- `memory.max=4294967296`, `pids.max=512`, `cpu.max=200000 100000`, and the
  overrides (`1g`, `1.5`, `256`) apply with and without delegation;
- every toolset command is present, OpenCode reports `1.18.3` and OpenSpec
  `1.16.0`.

| Check | Result |
| --- | --- |
| Unit discovery (`test_wrapper.py`, `test_image_pins.py`; runtime skipped without opt-in) | 56 tests, OK (19 skipped) |
| `bash tests/run-runtime.sh` (real rootless engine) | 19 tests, OK |
| Lifetime expiry (`OPENCODE_CONTAINER_RUN_TIMEOUT=3`, `sleep 30`) | Stopped; client status 255; notice printed |
| Process limit 32 | Process creation refused inside the session |
| `bwrap --unshare-all`, Git, OpenSpec, delegated child container | Work without capabilities |
| OpenTUI on glibc in a PTY | Welcome prompt observed; quit cleanly |
| Shared state, ephemeral home, isolated `OPENCODE_CONTAINER_STATE_DIR` persistence | Passed |
| Refused home workspace | Exit 1 before engine use |
| `bash -n`, ShellCheck, `git diff --check` | Passed |
| Test-owned managed containers after the runs | None |

Initial failures and reruns:
- **Build:** the first build failed because the version check created
  `/opencode-home` before the final `mkdir`. The recipe now removes it and
  recreates it with mode 1777.
- **First wrapper run:** after the code change, the existing assertions failed
  as expected, because the fake engine had no budget inspection and the layout
  expectations were stale. Both were updated.
- **Lifetime test:** it assumed that `0007` was accepted. The reference
  validation rejects leading zeros, so the case moved to the rejected set.
- **State inside the workspace:** shared state below the workspace was rejected
  in the old layout only because the mount destinations coincided. With fixed
  destinations below `/opencode-home` it no longer conflicts and is now
  allowed. This keeps the unsafe-workspace override usable from the home
  directory. Isolated state must still not overlap the workspace.
- **Process-limit test:** the first version used Bash background jobs, so a
  refused fork ended the script. It now uses the Python child-process probe
  from the Codex suite.
- **ShellCheck:** it reported SC2015 on two validation lines copied from the
  reference. They are annotated, because `die` must also run when the second
  test fails.

Known limitations:
- The lifetime notice compares whole seconds, so with a 1-second limit a fast
  non-zero exit can print it.
- With keep-id, a caller UID that already exists in the base image shows the
  image user name, for example `node` for UID 1000. `USER` is still the host
  name.
- An image built on an AVX2 host must not be copied to a host without AVX2.

## Network egress port (`add-network-egress`): 2026-11-10

Target: WSL2 kernel 6.6.87.2, Podman client 4.3.1 and server 4.9.3, Netavark.
Image `localhost/opencode-cli:latest` (`e606ff13a67e`), OpenCode 1.18.3; the
platform binary `opencode-linux-x64/bin/opencode` has SHA-256
`fdf58364c969a144fff0ae3a30f2fb6e705ada06864842613de1f9ecc70feb20`.

### Measured OpenCode endpoints (static inventory and logging proxy)

The inventory combines the URL strings in the 1.18.3 binary with credential-free
runs (`opencode models`, `opencode run`, `opencode upgrade`) inside
`--network=none` containers. `HTTPS_PROXY` pointed at a loopback proxy that
logged every request and answered 403. Each run used dummy keys.

| Use | Host | Notes |
| --- | --- | --- |
| Anthropic API | `api.anthropic.com` | `opencode run -m anthropic/...` |
| OpenAI API | `api.openai.com` | `opencode run -m openai/...` |
| OpenRouter | `openrouter.ai` | `opencode run -m openrouter/...` |
| OpenCode Zen | `opencode.ai` | Provider `opencode`, `https://opencode.ai/zen/v1`; OpenCode Go uses `https://opencode.ai/zen/go/v1` on the same host |
| Model catalog | `models.dev` | Fetched at startup unless `OPENCODE_DISABLE_MODELS_FETCH`; the binary carries a bundled snapshot that `opencode models` uses without network |
| Session sharing | `opncd.ai` | Contacted with `share: "auto"`; not the Zen host |
| Updates and `opencode upgrade` | `registry.npmjs.org` | `opencode-ai/latest` |
| Configuration dependency install | `registry.npmjs.org` | `@opencode-ai/plugin` is installed in the background into every configuration directory, unconditionally; failure only logs a WARN |
| Other strings | `opencode.ai` (themes, schema, docs), `api.opencode.ai`, `app.opencode.ai`, `console.opencode.ai`, `github.com`, `api.github.com`, `raw.githubusercontent.com`, `api.githubcopilot.com`, `auth.openai.com` | GitHub app, web console, Copilot and ChatGPT login paths; not part of any profile |

Login: the four profiles use API keys from the environment. Keys stored by
`opencode auth login` were not measured. The OAuth methods (ChatGPT, GitHub
Copilot, GitLab) are not part of any profile and remain unsupported in
restricted modes.

### Optional-traffic controls

| Control | Effect in 1.18.3 | Precedence |
| --- | --- | --- |
| `OPENCODE_DISABLE_AUTOUPDATE` | Skips the startup update check | Either the variable or `autoupdate: false` disables; `autoupdate: true` cannot re-enable it |
| `OPENCODE_DISABLE_MODELS_FETCH` | No `models.dev` request; the cached or bundled catalog is used | No configuration key |
| `OPENCODE_DISABLE_SHARE` (`1` or `true`) | Share synchronization returns early; no `opncd.ai` request with `share: "auto"` | Wins over `share: "auto"` |
| `OPENCODE_DISABLE_DEFAULT_PLUGINS` | Internal plugins are not loaded | Plugins named in configuration still try `registry.npmjs.org` and are denied |
| `OPENCODE_DISABLE_LSP_DOWNLOAD` | LSP binaries are not downloaded | No configuration key |
| None | Background `@opencode-ai/plugin` install and an explicit `opencode upgrade` | The proxy denies them; startup continues |

With all five variables set and `OPENCODE_CONFIG_CONTENT='{"share":"auto","autoupdate":true}'`,
`opencode run` contacted only the provider host and `registry.npmjs.org`. Without
them, the same run also contacted `models.dev` and `opncd.ai`.

### Bun client behavior

- **Proxy:** OpenCode's HTTPS requests use CONNECT through `HTTPS_PROXY`.
- **Loopback bypass:** with `NO_PROXY=localhost,127.0.0.1,::1`, `opencode run --attach http://127.0.0.1:4096` reached the local server directly. With an empty `NO_PROXY`, the same request went to the proxy as `POST http://127.0.0.1:4096/session` and failed. The loopback bypass is therefore required.
- **CA trust:** a fixture CA with a `CA:FALSE`, `serverAuth` leaf for `api.anthropic.com` was tested behind a CONNECT proxy:
  - without CA variables, OpenCode refused the server (`unable to verify the first certificate`);
  - with `NODE_EXTRA_CA_CERTS` or `SSL_CERT_FILE`, the request `POST /v1/messages` reached the fixture.

### OpenCode under the guard (offline)

The guard was packaged with `network/build-guard.sh` under
`OPENCODE_CONTAINER_MAINTENANCE=1` from toolchain
`localhost/opencode-guard-toolchain:development`. The toolchain ID is
`0b69ba43c894…`; it is the reference toolchain, rebuilt from cache. The guard
SHA-256 is `0c647dfea75667a46a8cd4cc4dfea4ee3d10363752ea7ce5957162bacd6d7ec9`,
identical to Claude and Codex. Every run below used `--network=none`, private
PID and IPC namespaces, a read-only root, no capabilities and
no-new-privileges.

| Check | Result |
| --- | --- |
| `opencode run` against a loopback OpenAI-compatible stub (`@ai-sdk/openai-compatible`, `baseURL` `http://127.0.0.1:18080/v1`) | The stub returned a `bash` tool call. The tool ran and wrote the sentinel to the workspace, owned by the caller UID 1000, and the second turn returned `fixture-done` |
| OpenTUI in a PTY | Rendered, then exited with status 0 after two Ctrl+C presses |
| `bwrap` | Fails (`Failed to make / slave: Operation not permitted`). The OpenCode 1.18.3 binary contains no `bwrap` or `bubblewrap` reference, so OpenCode never uses it; it stays in the image only as a general tool |
| Named Unix socket in `/tmp` | Denied (`PermissionError`), as specified; neither the `run`, tool and TUI paths nor the local server needed one |
| LSP servers and formatters | None are preinstalled. Automatic LSP downloads are disabled in restricted modes, so those features fail until a maintenance change preinstalls the servers |
| Layout with `/tmp`, `/var/tmp` and `/opencode-home` as executable tmpfs mounts and the four state directories bind-mounted below the home | The guard reported `enforced revision=abi3-seccomp-mux-v1 abi=3`; `opencode --version` printed 1.18.3; executing a file from `/tmp` worked; OpenCode wrote `opencode.db` and `log/` to the data bind, owned by the caller |

### Shared reference, artifacts and suites

| Check | Result |
| --- | --- |
| Shared copy | `git archive` of `network/`, `setup/diagnostics.py` and 21 shared tests from `sandbox-ref-2`; `tests/test_guard.py` recopied from `sandbox-ref-3`. `diff -r` against the `sandbox-ref-3` tree: no differences |
| Shared-test defect | Under the guard, `tests/test_guard.py` ran `<agent> --version` with a read-only root and no writable home. OpenCode writes `$HOME/.local` at startup, so the test failed with `EROFS`. Fixed in `claude-container` (tag `sandbox-ref-3`, commit `449ce60`) by mounting an empty `notmpcopyup` tmpfs at the profile home; adopted by Codex and this repository |
| `tests/test_reference_copy.py` (on the host, with the sibling checkout at the tag) | Passed: 5 tests, including an injected byte change, a missing and an extra file, and an injected `OpenCode` literal |
| Profile and policy | `agent/profile.json` validates; the policy `opencode-2026-11-10-v1` validates against the profile rules; the identifiers `opencode`, `anthropic`, `openai` and `openrouter` occur in no shared file |
| Toolchain `localhost/opencode-guard-toolchain:development` | ID `0b69ba43c894c4599fcfc0fa7b5e3c150ec26fcf7a2690e3c83708688ff9402c` (the reference toolchain) |
| Guard | SHA-256 `0c647dfea75667a46a8cd4cc4dfea4ee3d10363752ea7ce5957162bacd6d7ec9`, identical to Claude and Codex |
| Proxy `localhost/opencode-egress:local` | ID `13adbfafd7bdc49393c142ecb7ede21ae6e1a7e4c1d842b1518078cdb5590621`, the same agent-neutral image as Codex |
| Runtime image `localhost/opencode-cli:latest` | ID `6a65050ddeb734005fe908c8a8f6b6f00ede5c457e7dfadc91e8ee4dd8707893`, OpenCode 1.18.3; `/opt/sandbox-egress/relay.py` and `mux.py` match `network/` by SHA-256 |
| `tests/test_image_pins.py` | Passed: 2 tests, including an injected `OPENCODE_VERSION` divergence that names both versions |
| Build-context probe (`test_runtime.py::test_build_context`) | Exactly four files reach the build; nested lookalikes, `network/proxy.py` and `network/bin` are excluded |

### Runner modes (`bash tests/run-runtime.sh <mode>`, final run)

| Mode | Result |
| --- | --- |
| `--wrapper` | Passed: 50 tests, covering modes, delegation, maintenance, proxy image, state, CA, offline and provider order and arguments, credentials per profile, protected values, reserved names, interrupted helpers and qualification entry points |
| `--shared` | Passed: 133 tests, 27 skipped (real-engine checks, run by the modes below) |
| `--qualification` | Passed: 18 tests |
| `--network-feasibility` | Passed: 1 test |
| `--network-policy` | Passed: 14 tests |
| `--mux` | Passed: 26 tests |
| `--guard` | Passed: 19 tests, 1 skipped (the idle check), including the three guarded multiplex checks through the OpenCode `test_network_runtime.py` fixture |
| `--guard-idle` | Passed: 1 test (the idle provider channel resumes after 305 seconds) |
| default (unrestricted runtime suite) | Passed: 19 tests |
| `--network` | 21 tests. One failure: `test_agent_budgets_are_effective_and_lifetime_cleans_owned_proxy` exited with status 255 without the lifetime notice. The notice compares whole seconds, the known lifetime limitation. Rerun alone, the test passed |

The `--network` suite covers:
- offline and provider acceptance through the wrapper after `--container-qualify`;
- denials: IPv4, IPv6, DNS and UDP egress, host and abstract sockets;
- the controlled TLS profiles: `controlled-test` and the four base profiles, with exact addresses;
- policy denials of `models.dev`, `opncd.ai`, `registry.npmjs.org` and another provider's host under `controlled-opencode-zen`;
- redirect, IP-literal, deceptive-suffix, port and administration denials;
- WebSocket upgrade, proxy loss, budgets and hardening;
- CA trust off and on;
- interrupted creation, bootstrap failures and readiness identities;
- arguments, stdin, status and TTY in both state modes;
- concurrent policies with owned cleanup.

Two checks are specific to OpenCode:
- **Bash tool through the relay.** A real `opencode run` used the synthetic OpenAI-compatible Chat Completions fixture (`@ai-sdk/openai-compatible`, CA trust enabled) through the relay. Its `bash` tool wrote the sentinel in both state modes.
- **OpenTUI in a PTY.** OpenTUI started under the guard in offline mode and exited with status 0 after Ctrl+C.

After the runs, no container, volume or test image labeled for `io.opencode-container` remained. The pre-existing containers of other projects were not touched.

Not run:
- a concurrent restricted session of a sibling wrapper (the suite covers two concurrent OpenCode policies with distinct ownership);
- the operator-run authenticated checks for `anthropic-api`, `openai-api`, `openrouter-api` and `opencode-zen` (a real request, streaming, a long-lived request and OpenTUI with each key). They are unavailable until the operator runs them, so no profile is declared verified.

### Static checks

| Check | Result |
| --- | --- |
| `bash -n opencode-container.sh opencode-wrapper` | Passed |
| ShellCheck (`koalaman/shellcheck:stable`) on the wrapper and `tests/run-runtime.sh` | No findings |
| markdownlint (`davidanson/markdownlint-cli2:v0.17.2`) | Only line-length (MD013) and list-spacing (MD032) findings, the same classes as the existing documents |
| `openspec validate add-network-egress --strict` | Valid |
| `git diff --check` | Clean |

Known limitations, unchanged:
- **Lifetime notice.** It compares whole seconds, so it can be missing when a lifetime-limited session ends just past the limit.
- **Test runner stdin.** `tests/run-runtime.sh` passes `--interactive`, so suites that inherit stdin need it closed: run the runner with `</dev/null`, or give the calls explicit input, as `test_deprecated_shim` now does.

## Guided setup (`add-container-setup`): 2026-11-10

Environment as in the network egress section. The shared code was moved to
`claude-container` tag `sandbox-ref-5` (commit
`3388b6ee45a1b9943f8f4aed77c0b1740a9ab4f8`). This port found two defects in
the shared setup test, fixed in Claude and adopted by Codex:
- **`sandbox-ref-4`:** the test required an authentication method with
  `login_args`. OpenCode's methods are API-key only, so it raised
  `StopIteration` at import.
- **`sandbox-ref-5`:** two checks assumed a single-component `config_home`.
  OpenCode's is `.config/opencode`, so they raised `FileNotFoundError`.

Wrapper-side alignments found by the shared tests:
- **Engine message.** The engine-query failure message now uses the reference
  wording, `cannot query Podman or invalid engine response; ...`.
- **State order.** `OPENCODE_CONTAINER_STATE_DIR` is created and validated
  after the engine verification, following the reference order. The lexical
  checks (absolute path, workspace overlap) still precede the engine. Before
  this change, a failed engine query left a new isolated directory behind.
- **Configuration variable.** The shared smoke check requires the profile's
  configuration variable to name a writable directory inside the session. The
  wrapper now sets `OPENCODE_CONTAINER_CONFIG_DIR=/opencode-home/.config/opencode`
  in every session; the host value is never forwarded.

### Setup acceptance

| Check | Result |
| --- | --- |
| Shared copy | `setup/`, `tests/test_setup.py` and `tests/test_alignment.py` from `sandbox-ref-5`; `diff -r` against the tag: no differences |
| `tests/test_reference_copy.py` (on the host, with the sibling checkout at the tag) | Passed: 5 tests; an injected byte change in `setup/common.py` is reported |
| `bash tests/run-runtime.sh --setup` (shared `test_setup.py`) | Passed: 63 tests |
| `tests/test_alignment.py` | Passed: 9 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests. Covered: provider setup with CA trust and the `openrouter` method; a managed `--version` from a fresh environment, through the guard and the diagnostics filter; the shell smoke check; a failed candidate update rolled back; an offline rerun; a relocated managed command; unrestricted setup and shell. Disposable `HOME`, installation and proxy image; no systemd change, credentials or model request |
| Provider setup transcript | Driven through a real pseudo-terminal with the acceptance harness, a disposable `HOME` and the `openrouter` method with no key set. Observed, in order: the residual-exfiltration notice, listing every method's host, with its required acknowledgement; `protected profile: openrouter-api`; the maintenance warning and authorization; `Sandbox qualification: locally-qualified`; `Sandbox: ready`; `Authentication pending. Supply OPENROUTER_API_KEY ...`; `Authentication: pending` |
| Real systemd user-service activation, real API-key requests | Unavailable (not exercised) |

### Final verification (task 4.3)

| Check | Result |
| --- | --- |
| `bash -n`, ShellCheck | Passed, no findings |
| `--wrapper` | Passed: 53 tests, including the setup entry point, the setup-required message, the diagnostics filter, the session configuration variable and the isolated-state order |
| `--shared` (includes `test_alignment.py` and `test_reference_copy.py`) | Passed: 142 tests, 27 skipped (run by the modes) |
| `--setup` | Passed: 63 tests |
| `--setup-runtime` | Passed: 2 tests |
| `--qualification` | Passed: 18 tests |
| default (unrestricted runtime suite) | Passed: 19 tests |
| `--network` | Passed: 21 tests |
| markdownlint | Only line-length (MD013) and list-spacing (MD032) findings, as in the existing documents |
| `openspec validate add-container-setup --strict`, `git diff --check` | Valid, clean |

No container, volume or test image labeled for `io.opencode-container` remained after the runs.

## Adoption of `sandbox-ref-6`: 2026-11-10

`claude-container` `sandbox-ref-6` (commit `3150bfe`) adds the optional profile
field `install.files`: setup installs the declared agent files, the
qualification identity binds them, and the shared qualification test
installation copies them with `Containerfile` and `.containerignore`. This
repository declares none, so its installation is unchanged. The changed shared
files are copied unchanged and `tests/test_reference_copy.py` moves to the
tag.

| Check | Result |
| --- | --- |
| `--shared` (includes `test_reference_copy.py`) | Passed: 143 tests, 27 skipped (run by the modes) |
| `--setup` | Passed: 63 tests |
| `--qualification` | Passed: 18 tests |

## Adoption of `sandbox-ref-7`: 2026-11-10

`claude-container` `sandbox-ref-7` (commit `d52a031`) adds the optional profile
field `install.runtime_build`. With `wrapper`, setup builds the runtime image
through the installed wrapper's build-only `--container-build`; the default
`recipe` keeps the direct `podman build`. This repository declares nothing, so
its setup is unchanged. The changed shared files are copied unchanged and
`tests/test_reference_copy.py` moves to the tag.

| Check | Result |
| --- | --- |
| `--shared` (includes `test_reference_copy.py`) | Passed: 144 tests, 27 skipped (run by the modes) |
| `--setup` | Passed: 64 tests |
| `--qualification` | Passed: 18 tests |

## Adoption of `sandbox-ref-8`: 2026-11-10

`claude-container` `sandbox-ref-8` (commit `12cffab`) changes only the shared
`tests/test_setup.py`: the runtime build test patches the dispatch point
`build_runtime`, so it also holds for profiles that build through the wrapper.

| Check | Result |
| --- | --- |
| `--shared` (includes `test_reference_copy.py`) | Passed: 144 tests, 27 skipped (run by the modes) |
| `--setup` | Passed: 64 tests |

## Adoption of `sandbox-ref-9`: 2026-11-10

`claude-container` tag `sandbox-ref-9` (commit `8b191e5`) lets an account method
declare empty `login_args`, so setup can offer sign-in inside the interactive
agent (needed by Antigravity, whose CLI has no login command). The changed
shared files `network/agent_profile.py`, `setup/setup.py`,
`tests/test_agent_profile.py` and `tests/test_setup.py` were copied unchanged;
the `tests/test_reference_copy.py` manifest moved to the tag. This profile is
unaffected: its methods keep their current setup behavior.

| Check | Result |
| --- | --- |
| `bash tests/run-runtime.sh --shared` | Passed: 145 tests, 27 skipped (run by the modes) |
| `bash tests/run-runtime.sh --setup` | Passed: 65 tests |

## Adoption of `sandbox-ref-10`: 2026-11-11

Copied from `claude-container` tag `sandbox-ref-10` (commit `0f6585f`):

- `network/agent_profile.py`, `setup/common.py`, `setup/setup.py`;
- `tests/test_agent_profile.py`, `tests/test_setup.py`.

The `tests/test_reference_copy.py` manifest moved to the tag.
`agent/profile.json` sets `native.private_shared_dirs: true`: the wrapper
already refuses non-private shared directories, and setup now refuses them too,
before image work. A failed setup smoke launch also shows the wrapper's
sanitized stderr. The profile is part of the qualified code identity, so
existing installations requalify on their next setup.

| Check | Result |
| --- | --- |
| `bash tests/run-runtime.sh --shared` | Passed: 146 tests, 27 skipped (run by the modes) |
| `bash tests/run-runtime.sh --setup` | Passed: 68 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --wrapper` | Passed: 53 tests |

A first run of all wrappers' suites was interrupted by a host crash. Its
leftover test containers were removed before this run.

## Operator authenticated session: 2026-11-11

The operator ran an authenticated OpenCode session in provider mode with the
setup-default profile `anthropic-api`. In the TUI, they asked the model to confirm
that it could use the harness tools and to report the sandbox's access limits.
The model did both, and the operator found the result correct.

The first attempt stalled because of plugins in the operator's earlier host configuration (README, "Plugins and network modes"). The session that passed used fresh state.

This covers an authenticated model request with tool use through the sandbox.
The `openai-api`, `openrouter-api` and `opencode-zen` profiles remain pending. Full profile verification under the readiness checklist is not
claimed. The checklist also covers streaming and long-lived requests,
WebSockets, sign-in, token reuse and refresh, CA behavior and shell mode.

## Adoption of `sandbox-ref-11` and lab-host fixes (`adopt-lab-host-fixes`): 2026-11-12

Copied from `claude-container` tag `sandbox-ref-11` (commit `d17e865`):

- `network/.containerignore`, `network/README.md`, `network/agent_budgets.py`;
- `network/control.py`, `network/guard-build.Containerfile`, `network/guard.c`;
- `network/proxy.py`, `network/proxy_hardening.py`;
- `network/qualification_peer.py`, `network/qualification_probe.py`,
  `network/qualification_records.py`, `network/qualification_runtime.py`;
- `network/qualify.py`, `network/session.py`;
- `setup/setup.py`, `setup/smoke.py`;
- `tests/test_guard.py`, `tests/test_network_policy.py`,
  `tests/test_qualification.py`, `tests/test_session.py`, `tests/test_setup.py`.

The `tests/test_reference_copy.py` manifest moved to the tag.

The same change ports the reference's lab-host adaptations to OpenCode. They
are the same ones Codex adopted on 2026-11-12:

- the Podman 5 `unix://` host socket report is reduced to its pathname
  before the socket check;
- each budget is requested only when the engine reports its cgroup
  controller. An unenforced budget gets a notice, and the inspection
  requires every enforced budget and no unenforced one;
- `/run/secrets` is masked with an empty read-only tmpfs;
- `--read-only-tmpfs=false` is replaced by a `noexec` 64 MiB `/dev`, `devpts`
  and an empty read-only `/dev/shm`. Executable `/tmp`, `noexec` `/var/tmp`,
  `noexec` `/run` and the home tmpfs are unchanged;
- the opted-in host CA is passed to `build_current_image` as the `build-ca`
  secret, and `.containerignore` admits `/podman-build-secret*`;
- Debian packages are fetched over verified HTTPS;
- `/workspace` is created in the package step. In Codex, the missing image
  `WORKDIR` made the gate containers fail on the Rocky host's domain UID.

The wrapper fixture copies `network/agent_budgets.py`, answers the controller
query and derives the fake inspection from the create arguments. In
`tests/test_image_pins.py`, the toolset check now matches
`apt-get -o ... install`, because it previously needed the literal
`apt-get install`.

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 336 tests, 70 skipped |
| `python3 -m unittest discover -s tests -p test_wrapper.py` | Passed: 59 tests. New cases: socket URL and invalid `unix://` values; every subset of controllers; unverifiable lists; unenforced budget present or enforced budget missing; device and secrets mounts in every unrestricted mode, offline and provider; proxy secrets mask and budgets; build secret with and without trust, for `--container-build` and for a missing image |
| `python3 -m unittest tests.test_image_pins` | Passed: 6 tests (transport, toolchain and workdir checks, with mutations) |
| `bash tests/run-runtime.sh --shared` | Passed: 158 tests, 28 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 71 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 26 tests, with `localhost/opencode-guard-toolchain:development` (`215f5ffc1023`) |
| `bash tests/run-runtime.sh --guard` | Passed: 20 tests, 1 skipped (the 305-second idle check) |
| `bash tests/run-runtime.sh --network` | Passed: 21 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 19 tests, including `test_opentui_renderer` and `test_tools_without_capabilities` under the new `/dev` and read-only `/dev/shm`. `test_runtime.py` always uses `localhost/opencode-cli:latest`, so that tag was assigned temporarily to the new image and removed afterwards |
| Runtime image `localhost/opencode-cli:adopt-ref-11` | Built with the wrapper's build arguments. Image `45ae34976eb9`. Debian sources `https://`, no `/tmp/apt-bootstrap-ca.pem`, `ca-certificates` installed, OpenCode `1.18.3`, OpenSpec `1.16.0`. `/workspace` is in the exported layer (root, 755, build time 08:23), and a `keep-id` container without `--workdir` at 08:24 leaves it unchanged |
| `bash -n opencode-container.sh`, `git diff --check`, `openspec validate adopt-lab-host-fixes --strict` | Passed, clean, valid |
| Parity table | SHA-256 `893682205ada6457060a60b3a7cacc48ec8fbc8c78db8422a38344846047cf86`, identical to claude-container and Codex |
| Operator `--container-setup` and session tests on the Rocky Linux 9 lab host, provider profile `opencode-zen` | Passed (operator-reported, 2026-11-12) |
| Operator `--container-setup` and session tests on the newer WSL host, provider profile `opencode-zen` | Passed (operator-reported, 2026-11-12) |
| Operator `--container-setup` and a session on this host | Pending |

Every restricted installation must rebuild and rerun setup or qualification.
The qualification identity, the shared code digests and the runtime image
identity all change.

## Adoption of `sandbox-ref-12`: 2026-11-12

Copied from `claude-container` tag `sandbox-ref-12` (commit `fd196c9`): `network/qualification_records.py`, `network/qualify.py`, `tests/test_qualification.py`, `tests/test_setup.py`.
The `tests/test_reference_copy.py` manifest moved to the tag.

The gate containers and the security-identity probe now pass `--workdir /`.
The shared runtime-build test pins `runtime_build: recipe`. OpenCode already
creates `/workspace` in its image, so no observed behavior changes. The
shared code digests change, so restricted installations rerun qualification.

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 337 tests, 70 skipped |
| `bash tests/run-runtime.sh --shared` | Passed: 159 tests, 28 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 71 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 27 tests |
| `bash tests/run-runtime.sh --guard` | Passed: 20 tests, 1 skipped (the 305-second idle check) |
| `bash tests/run-runtime.sh --network` | Passed: 21 tests |
| Runtime image used | `localhost/opencode-cli:adopt-ref-11` (`45ae34976eb9`), the current recipe |
| Operator `--container-setup` on the hosts in use | Pending |

## Engine-provided `/dev` for pseudo-terminals: 2026-11-12

Change `use-engine-dev-for-pseudo-terminals`, launcher only, as in the Claude
reference (claude-container `docs/validation.md`, same title) and Codex. No
shared file changes.

OpenCode and shell containers no longer mount their own `/dev` tmpfs or
`devpts`. The explicit `devpts` from `sandbox-ref-11` took the kernel
defaults `mode=600,ptmxmode=000`, so no process in a session could open a
pseudo-terminal ("out of pty devices"). The terminal itself attached,
because the engine allocates the console outside that `devpts`. The engine's
`devpts` is `mode=620,ptmxmode=666`. On Podman 5, `/dev` is now the engine's
writable tmpfs without `noexec`. OpenCode's `/tmp` was already executable for
OpenTUI. The requirement "Terminal-compatible device mounts" is replaced by
"Engine-provided device mounts allow pseudo-terminals".

| Check | Result |
| --- | --- |
| Image `localhost/opencode-cli:adopt-ref-11` (`45ae34976eb9`) with the previous `/dev` arguments | `pty.openpty()`: "out of pty devices" |
| `test_pseudo_terminals_and_device_masks` (new) with the previous launcher | Failed: "out of pty devices" |
| `test_pseudo_terminals_and_device_masks` with the fix | Passed |
| `tests/test_wrapper.py` | Passed: 59 tests. With the previous launcher, the updated assertions fail (15 failures) |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 338 tests, 71 skipped (the runtime tests are opt-in) |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 20 tests, including `test_opentui_renderer`, `test_tools_without_capabilities` and `test_pseudo_terminals_and_device_masks`. `test_runtime.py` always uses `localhost/opencode-cli:latest`, so that tag was assigned temporarily to `45ae34976eb9` and removed afterwards |
| Operator `--container-setup` on this host, the Rocky Linux 9 lab host and the newer WSL host | Passed (operator-reported, 2026-11-12) on all three hosts |

Qualification digests the launcher, so restricted installations rerun
`--container-setup`. The runtime image is unchanged.

## Adoption of `sandbox-ref-16` and the toolchain library (`adopt-sandbox-ref-16`): 2026-11-14

Copied from `claude-container` tag `sandbox-ref-16` (commit `1fa091e`):
`network/agent_profile.py`, `network/control.py`,
`network/qualification_records.py`, `setup/common.py`,
`tests/test_alignment.py`, `tests/test_qualification.py`,
`setup/toolchains.py`, `tests/test_toolchains.py`.
The `tests/test_reference_copy.py` manifest moved to the tag.

Wrapper port of the reference toolchain library (claude-container
`add-toolchain-library`, commit `e45957f`; Codex `adopt-sandbox-ref-14`):
- `--container-toolchain add|list|remove|verify`, dispatched before the
  network mode;
- `OPENCODE_CONTAINER_TOOLCHAINS`, parsed like the other boolean settings, and
  `OPENCODE_CONTAINER_TOOLCHAINS_DIR`;
- the library checked against the workspace and every writable state
  directory (the four shared OpenCode directories or the isolated
  `OPENCODE_CONTAINER_STATE_DIR`) before any image or container operation;
- the read-only `/toolchains` mount (`ro,nosuid,nodev`), with
  `--mount-target /toolchains` in restricted modes;
- default toolchain `PATH` entries appended after the image `PATH`.

Since `sandbox-ref-15`, toolchains cannot set `XDG_` variables, so they never
move OpenCode's state. The README has a "Toolchains" section with the
`AGENTS.md` instruction line; the example recipes are linked in
claude-container.

A first apply of this change, on `sandbox-ref-15`, was discarded before any
commit. A shared comment named OpenCode, and the agent-identifier scans
failed on it. The reference fixed it in `sandbox-ref-16`.

`tests/run-runtime.sh` mounts a private executable tmpfs at
`/sandbox-test-tmp` as `SANDBOX_TEST_TMPDIR`, and `tests/test_wrapper.py`
creates its fixtures there, as in the reference and Codex.

Fixture adaptations required by the new mount:
- `tests/test_wrapper.py`:
  - an exposed home stops on the library overlap, and passes with
    `OPENCODE_CONTAINER_TOOLCHAINS=0`;
  - bare wrapper copies without `setup/` omit the library;
  - the host-XDG test accepts that only the shared library follows
    `XDG_DATA_HOME`;
  - the isolated-state test accepts the library below the host home and a
    third volume;
  - the restricted fixture installs `setup/` and `Containerfile`.
- `tests/test_network_runtime.py`: the synthetic installation gains
  `setup/common.py`, `setup/toolchains.py` and `Containerfile`.

| Check | Result |
| --- | --- |
| New `tests/test_wrapper.py` cases with the previous launcher | Failed as intended (dispatch, mount, private creation, unsafe library including shared and isolated state, disabled mount, appended `PATH`, restricted `--mount-target`, home workspace overlap) |
| `python3 -m unittest tests.test_reference_copy tests.test_toolchains` (private tmpfs), including the agent-identifier scans | Passed |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 370 tests, 74 skipped |
| `bash tests/run-runtime.sh --shared` | Passed: 160 tests, 28 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 71 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 28 tests |
| `bash tests/run-runtime.sh --guard` | Passed: 20 tests, 1 skipped |
| `bash tests/run-runtime.sh --network` | Passed: 22 tests, including a toolchain added on the host during an offline session, usable without direct network |
| `bash tests/run-runtime.sh --wrapper` | Passed: 65 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 22 tests, including archive and image sources, a failing check, the read-only mount, the image's `node` and `python3` kept first, the wrapper's `XDG_DATA_HOME` kept, and the omitted mount |
| Five-wrapper parity table | Identical to claude-container's (`sandbox-ref-16`) |
| Operator `--container-setup` on this host, the Rocky Linux 9 lab host and the newer WSL host, `java -version` with the Temurin 21 toolchain, and `--container-toolchain verify java21` | Passed (operator-reported, 2026-11-14); `main` pushed |

Runtime image: setup image `d671ac84156f`, tagged `localhost/opencode-cli:latest`
only for the runs and untagged by name afterwards (its setup tags remain).
Qualification digests the launcher and `setup/toolchains.py`, so restricted
installations rerun `--container-setup`.

## Adoption of `sandbox-ref-17`: 2026-11-14

Copied from `claude-container` tag `sandbox-ref-17` (commit `a23f155`):
`setup/toolchains.py`, `tests/test_toolchains.py`.
The `tests/test_reference_copy.py` manifest moved to the tag.

`sandbox-ref-17` splits the protected toolchain variables into two groups:

- **Neutral:** the same in every wrapper, now including
  `DBUS_SESSION_BUS_ADDRESS`. `add` rejects them, and `launch-env` fails on
  them.
- **Profile:** OpenCode's own variables, which are `OPENCODE_CONTAINER_*`
  and the four credential variables. `add` rejects them. If another wrapper's
  toolchain in the shared index sets one, `launch-env` leaves it out of the
  session and prints one warning naming the toolchain.

The README "Protected variables" bullet now describes both groups. The
launcher reads only the standard output of `launch-env`, and the warnings go
to standard error. The launcher and the wrapper tests are therefore unchanged.

| Check | Result |
| --- | --- |
| `python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_toolchains` (private tmpfs) | Passed: 38 tests, 1 skipped |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 372 tests, 74 skipped |
| `bash tests/run-runtime.sh --shared` | Passed: 160 tests, 28 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 71 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 28 tests |
| `bash tests/run-runtime.sh --wrapper` | Passed: 65 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 22 tests |
| Five-wrapper parity table | Identical to claude-container's (`sandbox-ref-17`) |
| Operator `--container-setup` on this host, the Rocky Linux 9 lab host and the newer WSL host | Passed (operator-reported, 2026-11-14); `main` pushed |

Runtime image: setup image `d671ac84156f`. It was tagged
`localhost/opencode-cli:latest` only for the runs and untagged by name
afterwards; its setup tags remain. `setup/toolchains.py` is qualified code,
so restricted installations rerun `--container-setup`.

## Toolchain variables cannot override the session (`protect-session-env-from-toolchains`): 2026-11-14

Fixes finding H1 of the cross-wrapper review of 2026-11-14. The launcher
appended the toolchain variables after the protected `OPENCODE_DISABLE_*=1`
values and after the YOLO `OPENCODE_PERMISSION`, and Podman keeps the last
`--env` for a name. A default toolchain in the shared library, possibly
installed from another wrapper, could therefore re-enable optional traffic
in restricted modes, grant every approval without YOLO through
`OPENCODE_PERMISSION` or `OPENCODE_CONFIG_CONTENT`, or override a forwarded
provider variable.

The launcher now:
- leaves out a toolchain variable that starts with `OPENCODE_` or is listed
  in `ALL_PROFILE_NAMES`, with one warning per variable;
- adds the remaining toolchain variables before forwarding, so forwarded
  values, the protected values and YOLO come later and win. The toolchain
  `PATH` entry keeps its place after image resolution.

The new `test_toolchain_cannot_override_protected_variables` checks the
final value of each name in restricted provider mode with and without YOLO,
and in unrestricted mode with a forwarded `OPENAI_BASE_URL`. It fails on
`main` (the toolchain's `0` and URL win) and passes on the branch.

| Check | Result |
| --- | --- |
| `shellcheck opencode-container.sh` | Same two warnings as on `main` (SC2054, SC2154) |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 373 tests, 76 skipped |
| `bash tests/run-runtime.sh --wrapper` | Passed: 66 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 22 tests |

Runtime image: setup image `d671ac84156f`, tagged
`localhost/opencode-cli:latest` only for the runs and untagged by name
afterwards. No shared file changed, and qualification probes run without the
toolchain mount, so no requalification is needed.

## Adoption of `sandbox-ref-18`: 2026-11-15

Copied from `claude-container` tag `sandbox-ref-18` (commit `958465b`):
`network/agent_profile.py`, `setup/common.py`, `setup/toolchains.py`,
`tests/test_agent_profile.py`, `tests/test_alignment.py`, `tests/test_setup.py`,
`tests/test_toolchains.py`.
The `tests/test_reference_copy.py` manifest moved to the tag.

`sandbox-ref-18` adds the optional profile field `native.protected_env`, runs
the toolchain check in `/`, refuses an isolated state directory that overlaps
the workspace on managed launches, and makes the alignment test check the
launcher's code and its help text separately. The shared tests passed
without adapting an OpenCode fixture.

OpenCode changes, from the cross-wrapper review of 2026-11-14:

- **Agent variables:** `agent/profile.json` declares `OPENCODE_`,
  `ANTHROPIC_`, `OPENAI_`, `OPENROUTER_`, `GEMINI_`, `GOOGLE_API_KEY`,
  `GOOGLE_GENERATIVE_AI_API_KEY`, the five `AWS_` Bedrock variables,
  `AZURE_RESOURCE_NAME` and `AZURE_API_KEY`. `launch-env` now leaves them out
  with its own warning, including names the launcher filter does not cover,
  such as `ANTHROPIC_BASE_URL` (H1 follow-up).
- **Launcher filter kept:** the filter from `protect-session-env-from-toolchains`
  stays as a second layer. With the declaration, `launch-env` drops these
  variables first, so `test_toolchain_cannot_override_protected_variables`
  now expects the shared warning, and a new `launcher-filter` case removes
  `protected_env` from the installed profile to keep the launcher filter
  covered.
- **Name collisions (M2):** after a failed create without an ID, an existing
  container with the candidate name is a collision only when its session
  label differs. This session's own container stays pending, so the existing
  label recovery in cleanup removes it, and the wrapper returns the create
  status without retrying. An unreadable label is reported and not retried.

The fake engine in `tests/test_wrapper.py` now answers the name-label
inspection. The new tests (`test_toolchain_cannot_set_agent_variables`,
`test_owned_name_is_not_a_collision`) fail on `main` and pass on the branch.

| Check | Result |
| --- | --- |
| `shellcheck opencode-container.sh` | Same two warnings as on `main` (SC2054, SC2154) |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 379 tests, 76 skipped |
| `bash tests/run-runtime.sh --shared` | Passed: 161 tests, 28 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 72 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` (not in the tool's checklist; shared `setup/` modules are qualified code) | Passed: 28 tests |
| `bash tests/run-runtime.sh --wrapper` | Passed: 68 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 22 tests |
| Five-wrapper parity table | Identical to claude-container's (`sandbox-ref-18`) |
| Operator `--container-setup` on this host, the Rocky Linux 9 lab host and the newer WSL host | Passed (2026-11-15, reported by the operator after the push) |

Runtime image: setup image `d671ac84156f`, tagged
`localhost/opencode-cli:latest` only for the runs and untagged by name
afterwards. Shared qualified code changes, so restricted installations rerun
`--container-setup`.

## Adoption of `sandbox-ref-20`: 2026-11-16

`sandbox-container` is now the reference (it replaced `claude-container`).
Copied from `sandbox-container` tag `sandbox-ref-20` (commit `d4fd4ca`) with
`tools/propagate.py`: `network/README.md`, `network/agent_profile.py`,
`network/policy.py`, `network/qualification_records.py`, `network/qualify.py`,
`network/session.py`, `setup/common.py`, `setup/setup.py`, `setup/toolchains.py`,
`tests/sandbox_profile.py`, `tests/test_agent_profile.py`, `tests/test_alignment.py`,
`tests/test_guard.py`, `tests/test_qualification.py`, `tests/test_session.py`,
`tests/test_setup.py` and the fixture profiles in `tests/fixtures/`. The
`tests/test_reference_copy.py` manifest moved to the tag and names
`sandbox-container` as its sibling. Per-agent: `tests/test_setup_wrapper.py`
(copied from Claude), the lifetime notice measured with a monotonic clock
(`/proc/uptime`, since WSL2 steps the wall clock backwards) from just before
container creation plus a boundary test (failed with the old launcher),
documents pointing at `sandbox-container`, parity table fixed by hand.

Runtime image: setup image `d671ac84156f`
(`localhost/opencode-cli:setup-7604937c…`), tagged `localhost/opencode-cli:latest`
only for the runs and untagged by name afterwards; WSL2 6.6.87.2, Podman 4.9.3.

**Known shared defect:** in `--guard`,
`test_production_filter_and_landlock_on_real_rootless_kernel` fails with
`EROFS: read-only file system, mkdir '/opencode-home/.local'`. The shared
`tests/test_guard.py` mounts the writable home of the fixture profile
(`/fixture-home`) on the real image instead of the wrapper's home; OpenCode
writes to its home at startup, the other wrappers' version commands do not.
With `REAL_PROFILE.home` (temporary local change, reverted) the test passes. The
fix belongs to the reference and arrives with `sandbox-ref-21`.

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 397 tests, 74 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 66 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 28 tests |
| `bash tests/run-runtime.sh --guard` | 20 tests, 1 skipped: 1 failure, the shared defect above |
| `bash tests/run-runtime.sh --network` | Passed: 22 tests |
| `bash tests/run-runtime.sh --network-policy` | Passed: 15 tests |
| `bash tests/run-runtime.sh --network-feasibility` | Passed: 1 test |
| `bash tests/run-runtime.sh --wrapper` | Passed: 69 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 22 tests |
| `git diff --check`, `bash -n opencode-container.sh` | Passed |
| Operator `--container-setup` on the three hosts (`sandbox-ref-21`) | Passed (operator, 2026-11-16) |

## Adoption of `sandbox-ref-21`: 2026-11-16

Copied from `sandbox-container` tag `sandbox-ref-21` (commit `4b25eae`) with
`tools/propagate.py`: `tests/sandbox_profile.py`, `tests/test_guard.py`. The
`tests/test_reference_copy.py` manifest moved to the tag; parity table fixed by
hand. The shared guard runtime test now mounts the image's own native home
(`AGENT_HOME`) instead of the fixture profile's home. It failed here under `sandbox-ref-20` (`EROFS` on `/opencode-home/.local`).

Runtime image: `localhost/opencode-cli:setup-7604937c250c47628c5de0104612b917`; WSL2 6.6.87.2, Podman 4.9.3.

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 397 tests, 74 skipped |
| `bash tests/run-runtime.sh --guard` | Passed: 20 tests, 1 skipped |
| `git diff --check` | Passed |
| Operator `--container-setup` on the three hosts (`sandbox-ref-21`) | Passed (operator, 2026-11-16) |

Only shared test files changed: installations need no new setup for this tag.

## Adoption of `sandbox-ref-25`: 2026-11-18

Change `adopt-sandbox-ref-25`: full adoption of the shared launcher core, from
`sandbox-ref-21` straight to `sandbox-ref-25` (commit `6bed770`). Copied from
`sandbox-container` with `tools/propagate.py`: `network/README.md`,
`network/agent_profile.py`, `network/control.py`, `network/qualification_records.py`,
`network/qualify.py`, `setup/common.py`, `setup/launch.py`, `setup/setup.py`,
`tests/fixtures/agent/profile.json`, `tests/sandbox_profile.py`,
`tests/test_agent_profile.py`, `tests/test_alignment.py`, `tests/test_network_policy.py`,
`tests/test_qualification.py`, `tests/test_setup.py`, `launcher/core.sh`,
`tests/fake_podman.py`, `tests/fixtures/agent/launcher.sh`,
`tests/fixtures/shell-agent/launcher.sh`, `tests/test_launcher.py`. The
`tests/test_reference_copy.py` manifest moved to the tag and lists `launcher` as
a closed directory; the parity rows were copied from their repositories.

- **Launcher:** `opencode-container.sh` is the reference entry script with the
  wrapper name replaced; `opencode-wrapper` is deleted. `agent/launcher.sh` holds
  OpenCode's profile values, `AGENT_EXEC=/usr/local/bin/opencode`,
  `AGENT_EXEC_TMP=1`, one credential per policy profile, the fixed XDG bases
  (reserved), the five `OPENCODE_DISABLE_*=1` switches for restricted sessions,
  and five hooks: `agent_validate`, `agent_mounts`, `agent_environment`,
  `agent_approval_bypass` and `agent_help`. `agent/profile.json` declares
  `native.exec_tmp: true`.
- **Build (U3, U8):** images carry `build-inputs-hash`; images prepared before
  this change are refused as stale until rebuilt. `--container-build` without
  OpenCode arguments builds and exits.
- **Temporary storage (U7, L7):** `/tmp` and the shared-state home stay
  executable 512 MiB tmpfs mounts, `/var/tmp` is `noexec`, `/run` (32 MiB) is
  not writable by the session user.
- **Dropped:** the version-variable notices, the shim, the extra
  `io.opencode-container.*` labels, the credential notice (design decision 2)
  and OpenCode's own toolchain filter (contract: redundant with
  `setup/toolchains.py`).

Old tests gate (design decision 4): the `sandbox-ref-21` `tests/test_wrapper.py`
(69 cases) ran with its embedded fake engine against the new entry script and
core, with only its harness adapted (the fake answers the core's
`build-inputs-hash` label and its one-line socket query; synthetic installations
copy the core, the agent part and the build inputs; removal arguments and tmpfs
options are recorded in the old order). The first run found a defect in the
agent part (an unset `OPENCODE_CONTAINER_YOLO` read under `set -u`), fixed before
the classification. 31 cases then failed, each classified below. No lost
behavior: two candidates (the create warning and the create umask) were
classified as visible changes by the user (2026-11-18).

| Old case | Outcome | Maps to |
| --- | --- | --- |
| `test_application_status_survives_cleanup_failure` | visible change | wording; status preserved (U9 cleanup report "cleanup rm failed or timed out") |
| `test_budget_inspection_failures` | visible change | wording ("agent not started"); start still refused |
| `test_creation_signals` | visible change | the old internal `error` file; the core keeps create diagnostics in its private session directory |
| `test_deprecated_shim` | visible change | U2: `opencode-wrapper` removed (obsolete in the test map) |
| `test_device_and_secret_mounts_in_every_unrestricted_mode` | visible change | L7: `/run` without mode 1777, not writable by the session user |
| `test_exact_delegation_and_remapping` | visible change | phase 5 union (M6): `--unsetenv CONTAINER_CONNECTION` in every session |
| `test_extra_environment_names` | visible change | a name listed twice is passed twice, by name, with the same value |
| `test_help_and_arguments` | visible change | help text from the core |
| `test_help_documents_modes_migration_and_provider_limits` | visible change | U1: no migration text; hosts printed from the policy |
| `test_host_ca_trust_modes` | visible change | wording ("isolated configuration escapes state home"); refusal kept |
| `test_image_and_ignored_version_variables` | visible change | U2: version-variable notices removed |
| `test_image_inspection_and_build` | visible change | a failed image inspection exits 1 with a diagnostic instead of the engine status (user, 2026-11-17, Codex) |
| `test_labels_use_common_namespace` | visible change | phase 6: only the session ownership label (obsolete in the test map) |
| `test_maintenance_gates_every_build` | visible change | as `test_image_inspection_and_build` |
| `test_missing_mode_stops_before_engine_state_and_other_checks` | visible change | U1 provider default and its setup message |
| `test_mode_and_delegation_rejections_precede_engine` | visible change | phase 1-2 union: setup guidance before mode-specific settings |
| `test_modes` | visible change | U14: shell receives its arguments |
| `test_mount_paths_and_boundaries` (colon in the workspace) | visible change | phase 5: binds are validated by the core's bind builder after the read-only image check; no build or create |
| `test_names_failures_and_owned_records` (create warning) | visible change (user, 2026-11-18) | stderr of a successful create is not shown; it is printed when create fails |
| `test_offline_order_arguments_and_status` | visible change | U8 label inspection adds one image query; qualification check after the name listing, before create |
| `test_owned_name_is_not_a_collision` | visible change | wording: the create diagnostics are reported; no retry and no removal by name |
| `test_private_xdg_and_umask` (create umask) | visible change (user, 2026-11-18) | create runs with the caller's umask; the CID record lives in a private 0700 session directory |
| `test_provider_order_credentials_and_protected_values` | visible change | L7 `/run` |
| `test_restricted_credentials_match_the_agent_profile` | visible change | source inspection of the old launcher; `AGENT_CREDENTIALS` (U10) |
| `test_restricted_modes_reserve_network_variables` | visible change | wording ("which this session sets itself") |
| `test_session_names_the_effective_configuration_directory` | visible change | wording ("which this session sets itself") |
| `test_setup_entry_point_is_dedicated_and_help_takes_precedence` | visible change | help text from the core |
| `test_stubborn_sessions_and_control_failures_are_bounded` | visible change | U9 rewrite; wording |
| `test_tmpfs_and_named_environment` | visible change | L7 `/run` |
| `test_toolchain_cannot_override_protected_variables` (launcher filter) | visible change | contract: OpenCode's own toolchain filter is dropped; `setup/toolchains.py` protects the profile's names |
| `test_unselected_provider_forwards_nothing_and_notifies` | visible change | design decision 2: the credential notice is dropped; nothing is forwarded |

The other "to verify at adoption" cases passed against the core. The hook cases
are rewritten in the reduced `tests/test_wrapper.py` (14 tests).

Environment: WSL2 6.6.87.2, Podman server 4.9.3; image rebuilt through the
build-only path: `localhost/opencode-cli:latest` `4987c713b195`, OpenCode 1.18.3,
`build-inputs-hash` `b6c2cfc8a65472fc6afae0abd75b0bafaa772b605f2fc870167d98be28afbc88`;
guard toolchain tagged from the setup image of this host.

| Check | Result |
| --- | --- |
| `--container-build` alone (real engine, maintenance) | Passed: built, labeled, no session container |
| `python3 -m unittest tests.test_alignment tests.test_agent_profile tests.test_launcher` (disposable container) | Passed: 145 tests, 1 skipped |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 456 tests, 76 skipped |
| `bash tests/run-runtime.sh --wrapper` | Passed: 121 tests (`test_launcher.py`, `test_wrapper.py`) |
| `bash tests/run-runtime.sh --shared` | Passed: 288 tests, 29 skipped |
| `bash tests/run-runtime.sh --setup` | Passed: 67 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 29 tests |
| `bash tests/run-runtime.sh --network` | Passed: 22 tests |
| `bash tests/run-runtime.sh --guard` | Passed: 20 tests, 1 skipped |
| `bash tests/run-runtime.sh` (`test_runtime.py`, `image-smoke.sh`) | Passed: 23 tests |
| `git diff --check`, `bash -n` on the entry script, the agent part and the scripts | Passed |
| ShellCheck (warning) on `opencode-container.sh` and `agent/launcher.sh` | Passed |
| Operator `--container-setup` on this host, the Rocky Linux 9 lab host and the newer WSL host, then an OpenCode session in provider mode | Passed (operator, 2026-11-18) |

The installed and qualified code changes (entry script, core, agent part,
profile) and every runtime image needs the label: installations rerun
`--container-setup`.

## OpenCode 1.19.5 and OpenSpec 2.0.0 image pins (2026-11-18)

The change `pin-opencode-1-19-5` uses the newest stable npm releases at least
72 hours old at the 2026-11-18 freeze. OpenCode 1.19.6 had yet to meet that
threshold. OpenCode 2.x uses a different distribution and has a separate
migration plan. The base digest remains
`sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da`.

| Image | Image ID | OpenCode | OpenSpec |
| --- | --- | --- | --- |
| Baseline | `4987c713b195b28ad2facae12086fb23ef19fb83507da55d4d4ab97b9e969f44` | 1.18.3 | 1.16.0 |
| Updated | `d64a72cd560eb6b97472f61d0705b391a3ea5ca65d630b2f9d1149b19e4f430f` | 1.19.5 | 2.0.0 |

The maintenance build used HTTPS Debian sources and produced build-inputs hash
`5a57734ac0bd74841737351881fd121bb41b74f9ba9a123eb1d03ddb3fa3204d`.
The checked Linux x64 and x64-baseline binaries have SHA-256
`7df4e4136301f16589b0f30bf91a61380fca5f8ef22dd36570f5ebe1d4ec802c`.
Validation used WSL2 6.6.87.2 with Podman client 4.3.1, rootless server 4.9.3,
and Netavark.

### Provider metadata and CLI behavior

The bundled catalog was read from `GET /provider` on loopback with catalog
fetching disabled. Anthropic, OpenAI, OpenRouter, and Zen still list
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, and
`OPENCODE_API_KEY` respectively. The destination and forwarding tables still
match the four restricted profiles. Policy revision
`opencode-2026-11-18-v1` records this measurement.

`opencode debug config` and `opencode debug agent build` reported `read: ask`
and `bash: deny` from a disposable project configuration. Adding
`OPENCODE_PERMISSION={"*":"allow"}` placed the wildcard last and made the
effective rules `allow` for both. This matched 1.18.3. The 1.19.5 CLI accepted
`--auto` on the default interface and `run`, and rejected it with
`debug paths`. An actual `run --auto` attempted CONNECT to `api.openai.com`
through the loopback fixture proxy.

### Endpoint and optional-traffic measurements

Both image versions ran in containers with `--network=none`, fresh XDG state,
dummy keys, and a loopback logging proxy that rejected every request with HTTP
403. The measurements used `autoupdate: true` and `share: "auto"`. The
per-provider CONNECT targets were identical across versions and with all five
controls set or unset.

| Profile | Model | Provider host |
| --- | --- | --- |
| `anthropic-api` | `anthropic/claude-sonnet-4-5` | `api.anthropic.com` |
| `openai-api` | `openai/gpt-5` | `api.openai.com` |
| `openrouter-api` | `openrouter/openai/gpt-5` | `openrouter.ai` |
| `opencode-zen` | `opencode/gpt-5` | `opencode.ai` |

| Additional CONNECT traffic | 1.18.3 | 1.19.5 |
| --- | --- | --- |
| `run` with all five controls unset | `models.dev`, `opncd.ai`, `registry.npmjs.org` | `models.opencode.ai`, `registry.npmjs.org` |
| `run` with all five controls set | `registry.npmjs.org` | `registry.npmjs.org` |
| `models` with controls unset | `models.dev` | `models.opencode.ai` |
| `models` with controls set | None | None |
| Explicit `upgrade --method npm`, either setting | `registry.npmjs.org` | `registry.npmjs.org` |

The old sharing hostname and `OPENCODE_DISABLE_SHARE` are absent from the
checked 1.19.5 binaries. Session sharing ended in
[1.19.1](https://github.com/anomalyco/opencode/releases/tag/v1.19.1).
The binary and tagged sources retain the update, model fetch, built-in plugin,
and LSP download controls. The update control suppresses the availability
check. Since [1.19.0](https://github.com/anomalyco/opencode/releases/tag/v1.19.0),
installation of updates requires an explicit action. A denied explicit upgrade
in 1.19.5 printed `Couldn't check for updates` and returned 0, where 1.18.3
returned 1. The registry remains outside the four profiles. The catalog host
change concerns optional traffic and leaves the required destinations intact.

The unchanged-tree pin suite passed all six tests, and credential-free unit
discovery passed with 456 cases and 76 skips. The updated pin suite passed all
six tests. The reference ShellCheck run emitted the same 71 existing findings
before and after the changes (14 in the shared core and 32 and 25 in the
shared launcher fixtures).

### Acceptance checks

| Check | Result |
| --- | --- |
| Credential-free unit discovery on the updated image | Passed, 456 cases with 76 skips, matching the baseline |
| Host `tests.test_reference_copy` and `tests.test_alignment` | Passed all 22 tests with the reference checkout available |
| `bash tests/run-runtime.sh --wrapper` | Passed all 121 tests |
| `bash tests/run-runtime.sh --shared` | Passed, 288 cases with 29 skips |
| `bash tests/run-runtime.sh --setup` | Passed all 67 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed both tests |
| `bash tests/run-runtime.sh` | Passed all 23 tests, including image smoke and the OpenTUI renderer |
| `bash tests/run-runtime.sh --qualification` | Passed all 29 tests |
| `bash tests/run-runtime.sh --network` | Passed all 22 tests, including TLS binding, OpenTUI in both state modes, and a tool call through a synthetic API |
| `bash tests/run-runtime.sh --guard` | Passed, 20 cases with the opt-in 305-second idle case skipped |
| `--container-qualify` on a disposable offline installation | Returned `locally-qualified` for the updated image |
| Interactive OpenTUI with `--auto` in the qualified offline session | Displayed the welcome prompt and exited with status 0 |
| Offline OpenSpec planning round trip | `init --tools none`, `new change`, `validate --all --strict`, and `list --json` passed. The temporary change used `skip_specs: true` |
| `git diff --check` | Passed |
| `openspec validate pin-opencode-1-19-5 --strict` | Passed |

## Adoption of `sandbox-ref-28`: 2026-11-23

Change `adopt-sandbox-ref-28`, from `sandbox-ref-25` directly. It takes in
`sandbox-ref-26`, `sandbox-ref-27` and `sandbox-ref-28`:
- the process rlimit fallback and systemd-only cgroup delegation;
- the shared launcher files passing ShellCheck;
- Windows support on a Podman machine;
- the Windows setup guidance for agent wrappers.

Copied from `sandbox-container` tag `sandbox-ref-28` (commit `ba1ef14`):
- updated: `launcher/core.sh`, `network/README.md`, `network/agent_budgets.py`,
  `network/control.py`, `network/guard.c`, `network/proxy_hardening.py`,
  `network/qualification_probe.py`, `network/qualification_records.py`,
  `network/session.py`, `setup/common.py`, `setup/launch.py`, `setup/setup.py`,
  `setup/smoke.py`, `tests/fake_podman.py`, both fixture `launcher.sh`,
  `tests/test_alignment.py`, `tests/test_guard.py`, `tests/test_launcher.py`,
  `tests/test_qualification.py`, `tests/test_session.py` and
  `tests/test_setup.py`;
- added: the five `launcher/windows/` files, `tests/test_windows_bootstrap.py`,
  `tests/test_windows_enter.py` and `tests/windows/shim_tests.ps1`.

The `tests/test_reference_copy.py` manifest moved to the tag. The tool also
rewrote the Pi parity row, which stays on `sandbox-ref-25`; it was restored by
hand.

By hand, as `docs/propagation.md` says:
- `opencode-container.ps1` is a byte-for-byte copy of `sandbox-container.ps1`;
- `.gitattributes` was copied. The LF rewrite changed nothing: every tracked
  file was already LF in the index and the working tree;
- `agent/launcher.sh` already had the ShellCheck header of the reference agent
  part, so it did not change.

OpenCode's own tests changed where the shared behavior did, as in the other
wrappers:
- `tests/test_setup_wrapper.py` is the shared adapted file, byte for byte: the
  files were identical before. It adds a failing `systemctl`, the budget plan
  with the rlimit fallback and `cgroupfs`, and the case for setup without a
  launch service;
- `tests/test_runtime.py`: `cgroup()` and `test_effective_hardening_and_budgets`
  follow the delegated controllers and the process mechanism, with the launch
  notices, and `test_process_limit_enforced` uses a budget of 128 with 200
  children.

The README, `docs/setup.md` and `AGENTS.md` cover:
- the Windows entry for OpenCode, with the four API key methods through
  `$env:<KEY>` and keys stored with `opencode auth login`;
- OpenCode's native variables and the variables of
  `OPENCODE_CONTAINER_PROVIDER`, which reach a session from Windows only
  through `OPENCODE_CONTAINER_ENV_VARS`;
- the installer;
- host CA trust on Windows;
- the Windows limits, including Bitdefender;
- the `cgroupfs` budgets, the rlimit fallback and the guard as init;
- the setup changes.

**This runner.** WSL2 `6.18.58.1-microsoft-standard-WSL2`, Podman server
4.9.3, the `systemd` cgroup manager and controllers `[cpu memory pids]`.
- The engine had no `localhost/opencode-cli:latest`. Its
  `localhost/opencode-cli:setup-3450e309a6834139be0539695a028f98`
  (`cb50f94ee11b`) predates the OpenCode 1.19.5 pin (`build-inputs-hash`
  `b6c2cfc8...`, inputs `5a57734a...`). The adoption changes no build input.
- `localhost/opencode-cli:latest` `da65a1a29d9f` was rebuilt with
  `--container-build`, `build-inputs-hash` `5a57734a...`, OpenCode 1.19.5 and
  OpenSpec 2.0.0. The runner's network intercepts TLS, so the build used host
  CA trust with the session's CA bundle as the build secret.
- For the guard toolchain,
  `localhost/opencode-guard-toolchain:setup-3450e309a6834139be0539695a028f98`
  was also tagged `localhost/opencode-guard-toolchain:development`, the name
  that `--guard`, `--qualification` and `--network` use.

| Check | Result |
| --- | --- |
| `python3 -m unittest tests.test_reference_copy tests.test_alignment` (host Python, siblings present) | Passed: 26 tests, no skips |
| `bash tools/shellcheck.sh ../opencode-container`, `bash tools/powershell.sh ../opencode-container` (from `sandbox-container`) | Passed: no finding, 62 shim cases |
| `python3 -m unittest discover -s tests` (disposable container, private executable tmpfs) | Passed: 511 tests, 84 skipped. A first run, while the operator's Windows validation loaded the computer, failed two boundary attempts of the timing-sensitive shared `test_lifetime_notice_preserves_status`, which passed in `--wrapper`; the rerun on its own passed |
| `bash tests/run-runtime.sh --wrapper` | Passed: 125 tests, 1 skipped |
| `bash tests/run-runtime.sh --shared` | Passed: 303 tests, 35 skipped. A first run under the same load failed the shared signal test `test_int_and_hup_forwarding`, which passed in `--wrapper`; the rerun on its own passed |
| `bash tests/run-runtime.sh --setup` | Passed: 88 tests |
| `bash tests/run-runtime.sh --setup-runtime` | Passed: 2 tests |
| `bash tests/run-runtime.sh --qualification` | Passed: 31 tests |
| `bash tests/run-runtime.sh --guard` | Passed: 25 tests, 1 skipped (`--guard-idle`) |
| `bash tests/run-runtime.sh --network` | Passed: 22 tests |
| `bash tests/run-runtime.sh` (`test_runtime.py`) | Passed: 23 tests, including the budget checks above |
| `git diff --check` | Passed |

**Windows** (operator, 2026-11-23). Windows WSL 3.0.5.0, kernel 6.18.58.1-1,
Landlock ABI 7. The Podman Desktop machine `podman-machine-default` uses the
`cgroupfs` manager, with Ubuntu running. The checkouts were snapshots of this
branch and of `sandbox-container` in `C:\Work`.

| Step | Result |
| --- | --- |
| Setup from `opencode-container.ps1`: provider networking with the `openrouter` method, shared state, host CA trust with `/etc/ssl/certs/ca-certificates.crt`, permission bypass on, images refreshed | The plan printed `enforced agent budgets: none`, the `cgroupfs` notices and the process rlimit for the agent (512) and the proxy (128). Images built in the machine, `Sandbox qualification: locally-qualified`, `Sandbox: ready`. Setup said `Set $env:OPENROUTER_API_KEY = '...' in PowerShell before opencode-container.ps1`, with no distribution path |
| An OpenCode session with `$env:OPENROUTER_API_KEY` | Provider session with `openrouter-api`, OpenCode 1.19.5, model Flint (free) through OpenRouter. OpenCode ran `ls -la` on the project and read its file with the `read` tool. `$LASTEXITCODE` was 0 after `/exit` and 130 after Ctrl+C, the OpenTUI quit status already recorded on Linux. `podman ps -a` then listed no container of the session (operator) |
| `opencode-container.ps1 run "Say Hello"` | Answered through OpenRouter |
| Native variables: `$env:OPENCODE_CONFIG_CONTENT = '{}'`, then `--container-shell -c 'echo "${OPENCODE_CONFIG_CONTENT-unset}"'` | Printed `unset`; with `$env:OPENCODE_CONTAINER_ENV_VARS = 'OPENCODE_CONFIG_CONTENT'` it printed `{}` |
| `windows-validate.ps1 -Checkout C:\Work\opencode-container -Install -StopMachine`, Windows PowerShell 5.1 | 55 passed, 0 failed, 1 skipped (restricted mode without a prepared installation, because setup saved provider). Installer, user `PATH`, uninstall, stopped machine, a distribution started by WSL alone, the restart with Podman, "Offline qualification", "Offline session", "Redirected input" and "One engine for sessions and the machine" passed |
| The same without `-Install -StopMachine`, PowerShell 7.7.0 | 43 passed, 0 failed, 3 skipped |

Notes:

- **`registry.npmjs.org` is denied in provider sessions.** OpenCode installs
  `@opencode-ai/plugin` in the background and the proxy refuses it
  (`policy-denied`), as recorded on Linux. The sessions are unaffected.
- **An empty first answer.** The first answer of the session, from the
  preselected model `Nano Banana Pro Preview`, was empty (1.7 s); the prompt
  was repeated with Flint (free). The proxy denied no OpenRouter request, so
  it is a model or account matter.
- **The `transport-closed` diagnostic.** At session end, the
  `recent protected egress diagnostics` line with `transport-closed` is the
  behavior already recorded on Linux.
- **The machine keeps the method of the last setup** (`openrouter`).

The installed launcher core, setup and guard change, so installations rerun
`--container-setup`.

## Adoption of `sandbox-ref-36`: 2026-11-27

Change `adopt-sandbox-ref-36`, from `sandbox-ref-28` (`ba1ef14`) directly to
`sandbox-ref-36` (`ce2c9d2`). It takes in `sandbox-ref-29` through
`sandbox-ref-36` and explicitly excludes `add-read-only-dependency-mirror`
(whose code landed on `sandbox-container/main` after `sandbox-ref-36`):
- host Podman delegation is removed in every mode (`OPENCODE_CONTAINER_PODMAN=1`
  stops startup before engine queries with migration guidance) and replaced by a
  private, session-owned rootless Podman engine
  (`localhost/opencode-cli-engine:latest`) whenever the enabled toolchain
  library holds image toolchains;
- toolchains are provisioned from the shipped release catalog
  (`setup/toolchain-catalog/`) and host-side HTTPS archive downloads without
  maintenance consent, with read-only `.images` storage, idle-engine checks on
  image removal, Windows drive-path translation, and automatic re-verification
  during `--container-setup`;
- the process rlimit fallback is set inside each container by its first process
  (never `--ulimit nproc`), verified per container across agent, proxy and
  engine containers;
- nested systemd containers and explicit nested limits on eligible engines, and
  `io.containers.capabilities` (`SETUID,SETGID,SYS_CHROOT,CHOWN`) declared on
  the engine image;
- guarded terminal availability probing (`tests/guard_terminal_probe.py`) and
  runtime-test portability updates.

Copied from `sandbox-container` tag `sandbox-ref-36` (commit `ce2c9d2`):
- updated (29): `launcher/core.sh`, `launcher/windows/bootstrap.sh`,
  `launcher/windows/core.ps1`, `network/README.md`, `network/agent_budgets.py`,
  `network/agent_profile.py`, `network/proxy_hardening.py`,
  `network/qualification_probe.py`, `network/qualification_records.py`,
  `network/qualify.py`, `network/session.py`, `setup/common.py`,
  `setup/launch.py`, `setup/setup.py`, `setup/smoke.py`, `setup/toolchains.py`,
  `tests/fake_podman.py`, `tests/guard_runtime_fixture.py`,
  `tests/network_fixture.py`, `tests/test_alignment.py`, `tests/test_guard.py`,
  `tests/test_launcher.py`, `tests/test_network_feasibility.py`,
  `tests/test_qualification.py`, `tests/test_session.py`, `tests/test_setup.py`,
  `tests/test_toolchains.py`, `tests/test_windows_bootstrap.py`,
  `tests/windows/shim_tests.ps1`;
- added (17): the eight `launcher/engine/` files, `setup/engine.py`, the six
  `setup/toolchain-catalog/` files, `tests/guard_terminal_probe.py` and
  `tests/test_engine.py`;
- removed: none.

The `tests/test_reference_copy.py` manifest moved to `sandbox-ref-36`
(`ce2c9d28873838a4ac541da34edaf7d8b5264be4`, 92 entries). `opencode-container.ps1`,
`.gitattributes`, `Containerfile` (OpenCode `1.19.5`, OpenSpec `2.0.0`),
`.containerignore`, `agent/profile.json`, `agent/launcher.sh` and
`agent/policies/default.json` are unchanged.

OpenCode-specific updates:
- `tests/run-runtime.sh`: removed `OPENCODE_CONTAINER_PODMAN_SOCKET`, selecting
  the Unix socket from `CONTAINER_HOST` or the runtime directory; aligned
  `--shared` with `tests/test_alignment.py` by adding `test_engine`,
  `test_toolchains`, `test_windows_bootstrap`, `test_windows_enter` and
  `test_image_pins`;
- `tests/test_wrapper.py`: removed the synthetic
  `OPENCODE_CONTAINER_PODMAN_SOCKET` fixture, stale `OPENCODE_CONTAINER_PODMAN`
  entry, and duplicate `qualification-input` stub (now provided by
  `synthetic_install`), keeping all OpenCode hooks, provider sets, YOLO,
  integrations and policy checks;
- `tests/test_setup_wrapper.py` and `tests/test_setup_runtime.py`: removed host
  Podman delegation prompts and summary assertions, isolated `XDG_RUNTIME_DIR`
  in synthetic setup tests, asserted schema 3 preferences (`schema_version == 3`,
  `engine_image`, absent `podman` / `delegation_socket`), copied the CA fixture
  into native storage, routed prepared engine image lookups when present, and
  tracked disposable `setup-<release>` runtime, engine, toolchain and proxy tags;
- `tests/test_runtime.py`: removed `test_child_container_host_bind` and legacy
  delegation branches, updated `test_image_default_host_is_removed` and
  `test_containerized_caller_with_remapped_socket` to verify absent
  `CONTAINER_HOST`/`DOCKER_HOST`/host socket and exact
  `OPENCODE_CONTAINER_PODMAN=1` refusal, added
  `test_process_rlimit_counts_per_container`, and ported `SessionEngineTests`
  (6 cases covering workspace binds, caller ownership, read-only store, build/load,
  per-container rlimit, no-engine mode, concurrent isolation, cgroup delegation
  and nested systemd containers) while keeping OpenCode's version, YOLO,
  OpenTUI renderer and state/mount checks;
- `tests/test_network_runtime.py`: installed `setup/engine.py`, `engine.INPUTS`,
  `setup/toolchain-catalog/` and the derived engine seccomp profile; replaced
  delegation checks with exact `OPENCODE_CONTAINER_PODMAN=1` refusal across all
  modes; added `test_offline_session_engine_has_no_external_path`,
  `test_image_recipe_check_runs_without_network`, controller-aware agent/proxy
  budget checks, `test_proxy_starts_beside_containers_holding_more_than_its_budget`,
  bounded cleanup for interrupted fixtures, and `guard_terminal_probe.py` gating
  for guarded terminal cases (keeping pipe cases independently runnable and
  preserving OpenCode's four provider TLS binding checks and synthetic chat-API
  tool call);
- `README.md`, `AGENTS.md`, `docs/setup.md`, `docs/network-contract.md` and
  `openspec/specs/toolchain-library/spec.md` (`## Purpose`): replaced host
  Podman delegation docs with launch service, session container engine,
  container tests, shipped catalog, image recipes, Windows drive paths, schema 3
  migration and in-container process rlimit fallback.

### Working-session checks (2026-11-27)

Environment: guarded sandbox session (`CONTAINER_HOST=tcp://127.0.0.1:2375`,
rootless Linux `cgroupfs`, kernel `6.6.87.2-microsoft-standard-WSL2`), checkout
on DrvFS (`/mnt/d/`, mode `777`). Synthetic suites that require private
executable `0700` storage ran in a disposable offline `localhost/docgen:1.0.0`
container with private executable `tmpfs` (`SANDBOX_TEST_TMPDIR=/sandbox-test-tmp`).
Real OpenCode runtime images (`localhost/opencode-cli:latest`,
`localhost/opencode-guard-toolchain:development`), the engine base image,
`shellcheck`, `pwsh` and host Unix sockets (blocked with `EPERM` by the session
guard) are unavailable in this session.

| Check | Result |
| --- | --- |
| `python3 -B -m unittest tests.test_reference_copy tests.test_alignment -v` (host Python, git and sibling checkouts present) | Passed: 26 tests, 0 skips |
| `python3 -B -m unittest tests.test_wrapper -v` (disposable container, private executable `tmpfs`) | Passed: 14 tests |
| `python3 -B -m unittest tests.test_setup_wrapper -v` (disposable container, private executable `tmpfs`) | Passed: 9 tests |
| `python3 -B -m unittest tests.test_toolchains tests.test_engine -v` (disposable container, private executable `tmpfs`) | Passed: 87 tests |
| `python3 -B -m unittest discover -s tests -p 'test_*.py' -v` (disposable `localhost/docgen:1.0.0` container, private executable `tmpfs`) | 590 tests discovered: 497 passed, 90 opt-in real-engine/sibling skips (`test_runtime` 29, `test_network_runtime` 25, `test_guard` 24, `test_qualification` 7, `test_setup_runtime` 2, `test_network_feasibility` 1, `test_launcher` 1, `test_reference_copy` 1); 3 `test_alignment` harness-only failures/errors (`git` absent in `docgen:1.0.0` and temp-dir parent), all 21 `test_alignment` cases passed on host Python above |
| `bash -n` on all 21 tracked `*.sh` files | Passed |
| `python3 -B -m py_compile` on updated test modules | Passed |
| `git diff --check` | Passed |
| `openspec validate adopt-sandbox-ref-36 --strict` | Passed (0 errors, 0 warnings) |
| Disposable OpenSpec archive/spec-merge preview (`openspec archive --yes` + `openspec validate --specs` in temp copy) | Passed: `container-podman-access` retired, `session-container-engine` created with 20 requirements, launch-engine verification moved to `container-launcher`, OpenCode contracts preserved, 13/13 specs passed |
| `python3 -I ../sandbox-container/tools/propagate.py . sandbox-ref-28 sandbox-ref-36 --checklist` | Generated 13-entry checklist (`runtime`/`toolchain` images, engine build, 9 runner modes, Windows manual step) |
| `bash tests/run-runtime.sh --shared` (preflight check in guarded session) | Failed closed at preflight (exit 125, `socket: operation not permitted` under session guard; `localhost/opencode-cli:latest` absent in session engine) |
| `bash ../sandbox-container/tools/shellcheck.sh .`, `bash ../sandbox-container/tools/powershell.sh .` | Unavailable in session (`shellcheck` and `pwsh` not installed, no offline tool images in session engine) |
| Real-engine runner modes (`--shared`, `--setup`, `--setup-runtime`, `--qualification`, `--wrapper`, default, `--network-feasibility`, `--guard`, `--network`) | Unavailable in session (no `localhost/opencode-cli:latest`, no `localhost/opencode-guard-toolchain:development`, no host Unix Podman service) |
| Authenticated provider checks (`anthropic-api`, `openai-api`, `openrouter-api`, `opencode-zen`) | Not run in session (operator-only; prior `sandbox-ref-28` results remain in history) |
| Windows PowerShell 5.1 validation | Not run in session (Linux session; post-closure follow-up) |

### Follow-up after closure

- On WSL or the native Linux host, from `sandbox-container`:
  `bash tools/adoption-run.sh /mnt/d/Workspace/sandboxes/opencode-container sandbox-ref-28 sandbox-ref-36`: pending
  (prepare `localhost/opencode-cli-engine:latest` and record image IDs,
  `io.containers.capabilities`, runner suites, and any host-specific skips).
- On a Windows host, rerun `--container-setup` from PowerShell and run from
  `sandbox-container`:
  `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>` on Windows
  PowerShell 5.1: pending (verify saved-delegation refusal, library-image
  session with private engine, and interactive OpenTUI).
- Static ShellCheck and PSScriptAnalyzer/shim checks (`tools/shellcheck.sh` and
  `tools/powershell.sh` from `sandbox-container`): pending on host with tool
  images/binaries.
- Cross-repository parity table synchronization (`sandbox-container` and
  sibling wrappers): pending as separate parity step after closure.

The installed launcher core, setup, guard and engine recipe change, and setup
builds `localhost/opencode-cli-engine:latest` and migrates schema 1/2
preferences to schema 3, so existing installations must rerun
`--container-setup`.

## Adoption of `sandbox-ref-37` (`adopt-sandbox-ref-37`): 2026-11-30

Propagated from `sandbox-container` tag `sandbox-ref-37` (commit
`be3756828e78aef03770ad8ad9d273051bfe2311`) with `tools/propagate.py --apply`:
- modified (33): `launcher/core.sh`, `launcher/windows/core.ps1`,
  `network/.containerignore`, `network/Containerfile`, `network/README.md`,
  `network/control.py`, `network/guard.c`, `network/mux.py`,
  `network/policy.py`, `network/proxy.py`, `network/qualification_probe.py`,
  `network/qualification_proxy.py`, `network/qualification_records.py`,
  `network/qualify.py`, `network/relay.py`, `network/revisions.py`,
  `network/session.py`, `setup/common.py`, `setup/launch.py`, `setup/setup.py`,
  `setup/smoke.py`, `setup/toolchains.py`, `tests/mux_fault_boundary.py`,
  `tests/test_alignment.py`, `tests/test_guard.py`, `tests/test_launcher.py`,
  `tests/test_mux.py`, `tests/test_network_policy.py`,
  `tests/test_qualification.py`, `tests/test_session.py`, `tests/test_setup.py`,
  `tests/test_toolchains.py`, `tests/windows/shim_tests.ps1`;
- added (10): `network/mirror.py`, `network/mirror_cache.py`,
  `network/mirror_metadata.py`, `network/mirror_policy.py`,
  `network/mirror_settings.py`, `setup/mirrors.py`,
  `setup/mirror-catalog/al2023.json`, `setup/mirror-catalog/rocky9.json`,
  `tests/test_dependency_mirror.py`, `tests/test_mirror_profiles.py`;
- removed: none.

The `tests/test_reference_copy.py` manifest moved to `sandbox-ref-37`
(`be3756828e78aef03770ad8ad9d273051bfe2311`, 102 entries).
`opencode-container.ps1`, `.gitattributes`, `opencode-container.sh`,
`agent/profile.json` and `agent/policies/default.json` already matched
`sandbox-ref-37` / OpenCode's pinned `1.19.5` / `2.0.0` contract unchanged.

OpenCode-specific updates:
- `Containerfile` and `.containerignore`: copied `network/revisions.py` beside
  `network/relay.py` and `network/mux.py` into `/opt/sandbox-egress/` and
  admitted `!/network/revisions.py`.
- `agent/launcher.sh`: updated restricted-switch comment and help text to
  `Offline, mirror and provider sessions`.
- `tests/run-runtime.sh`: added `test_dependency_mirror` and
  `test_mirror_profiles` to `shared=(...)`.
- `tests/test_image_pins.py`: ported `BuildContextTests` validating `.`,
  `network` and `launcher/engine` build contexts and copied local Python
  imports, using OpenCode's leading-slash `.containerignore` mutations.
- `tests/test_runtime.py`: added `network/revisions.py` to `test_build_context`
  (asserting 5 context files instead of 4).
- `tests/test_wrapper.py`: updated `RestrictedTests.tail()` to strip
  `--mirror-only` / `--mirror-with-provider` after `RELAY`, added `run_mirror`
  coverage across OpenCode's restricted switches, XDG bases, native variables,
  no-provider-key and YOLO/shell checks, and verified `--container-mirror` /
  `Offline, mirror` in help output.
- `tests/test_setup_wrapper.py`: updated `answers()` for `mirror` mode, added
  saved `mirror` mode to `test_managed_real_wrapper_admits_saved_modes_and_preserves_network_overrides`
  (confirming empty `OPENCODE_CONTAINER_NETWORK` over saved `mirror` selects
  OpenCode's `provider` default requiring setup), and updated the invalid-mode
  assertion to `must be offline, mirror, provider, or unrestricted`.
- `tests/test_network_runtime.py`: copied `setup/mirrors.py` and
  `setup/mirror-catalog/` in `setUp()` and updated
  `test_readiness_binds_policy_guard_and_protocol` to mutate `mux=2` → `mux=1`
  for `MUX_PROTOCOL = 2`.
- `tests/test_setup_runtime.py`: updated `answers()` for `mirror` mode, updated
  expected guard revision to `abi3-seccomp-mux-v2`, and mutated
  `network/proxy.py` readiness by stripping ` tls={ENFORCEMENT}` with an
  explicit inequality check.
- `README.md`, `docs/setup.md`, `AGENTS.md`, `docs/network-contract.md`:
  documented `mirror` mode, `/mirror/` coexistence in `provider` mode,
  `--container-mirror`, `.sandbox-mirrors.json`, client settings, request
  visibility disclosure, `MUX_PROTOCOL=2` / `abi3-seccomp-mux-v2` refresh
  requirements, the five-file runtime build context and the updated OpenCode
  parity row.

### Working session (2026-11-30)

Guarded Linux/WSL2 working session (`CONTAINER_HOST=tcp://127.0.0.1:2375`,
rootless `cgroupfs`, kernel `6.6.87.2-microsoft-standard-WSL2`, host Python
`3.11.2`, drvfs `/mnt/d/`). Containerized private-storage suites ran as
non-root `--userns=keep-id` with private `0700` `tmpfs` (`SANDBOX_TEST_TMPDIR=/sandbox-test-tmp`)
inside offline `localhost/docgen:1.0.0` (Python `3.12.3`) and Rocky Linux 9
(`c7307cfbcff9`, Python `3.9.25`). No real credentials or model requests were
used.

| Check | Result |
| --- | --- |
| `bash -n` across all tracked `*.sh` files, `py_compile` on modified Python tests, `git diff --check`, `openspec validate adopt-sandbox-ref-37 --strict` | Passed (0 errors, 0 warnings) |
| Host Python `3.11.2`: 12 non-`0700`-tmpfs modules (`test_reference_copy`, `test_alignment` including `LineEndings`, `test_image_pins`, `test_agent_profile`, `test_network_policy`, `test_mux`, `test_tls_client_hello`, `test_tls_proxy`, `test_platform`, `test_network_feasibility`, `test_windows_bootstrap`, `test_windows_enter`) | Passed: 143 ran, 140 passed, 3 skipped (opt-in real-engine tests), 0 failed |
| Host Python `3.11.2` (with `npm`): `PYTHONPATH=tests python3 -B -m unittest tests.test_dependency_mirror -v` | Passed: 22 ran, 22 passed, 0 skipped, 0 failed (includes `test_npm_install_uses_rewritten_tarball_in_a_fresh_cache` and Python 3.9/timeout verification test) |
| `localhost/docgen:1.0.0` (Python `3.12.3`, private `0700` tmpfs): targeted `tests.test_wrapper` and `tests.test_setup_wrapper` | Passed: 14/14 (`test_wrapper`, including `mirror` mode) and 9/9 (`test_setup_wrapper`, including saved `mirror` mode) |
| `localhost/docgen:1.0.0` (Python `3.12.3`, private `0700` tmpfs): full unit discovery `python3 -B -m unittest discover -s tests -p 'test_*.py' -v` | 636 ran: 541 passed, 93 skipped (`test_runtime` 29, `test_network_runtime` 25, `test_guard` 24, `test_qualification` 8, `test_setup_runtime` 2, `test_network_feasibility` 1, `test_launcher` 1, `test_reference_copy` 1, `test_alignment` 1, `test_dependency_mirror` 1 `npm`-absent), 0 failures; the only 2 errors are `FileNotFoundError: 'git'` in `test_alignment.LineEndings` (both passed on host above) |
| Rocky Linux 9 (`c7307cfbcff9`, Python `3.9.25`, private `0700` tmpfs, `PYTHONPATH=/work/tests`): 15 host-runnable modules (`test_mirror_profiles`, `test_dependency_mirror.{RequestTests,UpstreamTests,VerifiedUpstreamTests,CacheTests}`, `test_setup`, `test_setup_wrapper`, `test_wrapper`, `test_toolchains`, `test_session`, `test_qualification`, `test_image_pins`, `test_platform`, `test_windows_bootstrap`, `test_windows_enter`, `test_engine`, `test_tls_client_hello`, `test_reference_copy`) | Passed: 341 ran, 332 passed, 9 skipped (8 opt-in real-engine + 1 sibling checkout), 0 failures, 0 errors (14/14 `test_mirror_profiles` + 20/20 host-runnable `test_dependency_mirror`; `ConfinedTransportTests` runs inside the Python 3.11+ Debian Bookworm runtime/proxy images and passed in `docgen:1.0.0` and host Python `3.11.2`) |
| `bash tests/run-runtime.sh --shared` / `--setup` / `--setup-runtime` / `--qualification` / `--wrapper` / default / `--network-policy` / `--mux` / `--guard` / `--network` | Unavailable in the working session (`localhost/opencode-cli:latest` and `localhost/opencode-guard-toolchain:development` absent from session image store, and host Unix Podman socket blocked by session guard); all modified runtime test modules compiled and discovered cleanly |
| `tools/shellcheck.sh .`, `tools/powershell.sh .` | Unavailable in the working session (pinned ShellCheck and PSScriptAnalyzer images absent offline); passed on `sandbox-container` at `sandbox-ref-37` (`be37568`) on Rocky Linux 9 |

Reference evidence for the byte-identical shared files at `sandbox-ref-37`
(`be37568`, recorded in `sandbox-container/docs/validation.md`):
- Native Rocky Linux 9 (`Python 3.9.25`, Podman `5.8.0`): `tools/shellcheck.sh .`
  OK, `tools/powershell.sh .` OK, `tools/mirror-validate.sh .` `22 passed, 0 failed, 0 skipped`.
- WSL: `tools/mirror-validate.sh .` `21 passed, 0 failed, 1 skipped`.
- Windows Podman Machine (PowerShell 7): `tools/mirror-validate.ps1` `23 passed, 0 failed, 1 skipped`.

### Follow-up after closure

- On WSL or the native Linux host (after refreshing `opencode-container --container-setup` images), from `sandbox-container`:
  - `bash tools/shellcheck.sh ../opencode-container` and `bash tools/powershell.sh ../opencode-container`: pending.
  - `bash tools/adoption-run.sh /mnt/d/Workspace/sandboxes/opencode-container sandbox-ref-36 sandbox-ref-37`: pending (including interactive OpenTUI PTY startup/quit).
  - `bash tools/mirror-validate.sh ../opencode-container`: pending.
- On a Windows host (after rerunning `.\opencode-container.ps1 --container-setup` with image refresh), from `sandbox-container`:
  - `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>` on Windows PowerShell 5.1: pending.
  - `.\tools\mirror-validate.ps1 -Checkout <the Windows checkout>` on Windows PowerShell 5.1 and PowerShell 7: pending.
- Cross-repository parity table synchronization across `sandbox-container` and sibling wrappers: pending after all wrappers adopt `sandbox-ref-37`.
- Operator-run authenticated checks for `openai-api` and `opencode-zen` profiles remain separately tracked as pending.

Existing installations must rerun `--container-setup` (with image refresh) so
the runtime image (`network/revisions.py`), egress/mirror proxy image
(`MUX_PROTOCOL=2`), static guard (`abi3-seccomp-mux-v2`) and local qualification
report match `sandbox-ref-37`.

## Adoption of `sandbox-ref-38`: 2026-11-30

Propagated 13 shared updates and four additions from `sandbox-container`
commit `8f5495a6a12b4698e106ebdf0103dafed30811a4`, with zero removals.
The manifest, tagged sibling check, thin PowerShell entry and `.gitattributes`
match the reference. OpenCode 1.19.5 and OpenSpec 2.0.0 remain the runtime pins.

The working session reached Windows Podman Machine over TCP. The rootless
engine ran Podman 6.2.0 with Netavark and `cgroupfs` on WSL2 kernel
`6.6.87.2-microsoft-standard-WSL2`. The client was Podman 4.3.1. Synthetic
suites requiring protected paths ran as UID 1000 on private executable
`0700` tmpfs storage. Host Python 3.11.2 handled Git-aware checks and the
transport suite with npm.

| Check | Working-session result |
| --- | --- |
| Reference copy, alignment and image pins | 34 passed on host Python 3.11.2. |
| Dependency mirror | 27 passed on host Python 3.11.2. Includes an npm install against the controlled mirror, approved Go checksum routing, local support and strict-ancestor responses, and unapproved module denial. |
| Mirror profiles and toolchains | 84 passed in Docgen on Python 3.12.3. Includes opt-in profiles, selection diagnostics, the generated client guide, and the operator's profile and note output. |
| Rocky Linux 9 compatibility | 31 passed with Python 3.9.25 across the mirror profile, request-policy and verified-upstream suites. Probes covered the module index and the checksum tree head over controlled HTTPS. |
| Documented Go profile and catalog commands | The tagged schema accepted the example and all five toolchain profile mappings matched the recipes. A disposable OpenCode installation listed the catalog, installed the four language profiles and the example Go profile, confirmed their opt-in status and removed the Go profile. |
| Proxy build context | A real Podman build using Docgen as the fixture base loaded the tagged proxy, mirror and policy modules. The build and import ran with networking disabled and the fixture image was removed. |
| Shared launcher | 115 passed across three independent Docgen test groups on Python 3.12.3. |
| Guided setup and wrapper suites | 117 ran in Docgen. There were 116 passes and one PTY completion timeout in the saved-default review test during the concurrent run. All nine setup-wrapper tests passed when rerun as their own suite, including the timed-out case. |
| Shared runtime and unit discovery | 266 ran in Docgen, with 177 passes and 89 opt-in skips. Covers transport, TLS, guard, policy, qualification, engine, Windows bootstrap and runtime discovery. |
| Official runner | `--shared`, `--setup`, `--setup-runtime` and `--qualification` stopped at the same-host Unix Podman socket, which this session cannot open. The OpenCode runtime, guard-toolchain and private engine images were also absent. Full setup activation, OpenTUI and live Go or provider checks need a prepared installation. |
| Static checks and lint | Syntax passed for 13 tracked Bash scripts, nine changed Python files compiled, and PowerShell scripts were ASCII with LF. The pinned ShellCheck and PSScriptAnalyzer images and local equivalents were unavailable. |
| OpenSpec | Strict validation of the change and `git diff --check` passed. The sync preview modified six requirements and retained all existing scenarios, including Windows setup without the checkout. All 14 canonical specs passed standard validation. The same 21 preexisting length warnings appeared in strict canonical validation. |

The tagged reference records a separate Windows Podman Machine run at
`c140b41`. The reference refreshed its installation, verified the Go
profile, completed an approved `go get` with `GOSUMDB=sum.golang.org` and
received HTTP `403` for an unapproved module. That evidence is for
`sandbox-container`.

### Follow-up after closure

- Refresh the prepared OpenCode images and qualification on WSL or native
  Linux. From `sandbox-container`, run
  `bash tools/adoption-run.sh ../opencode-container sandbox-ref-37 sandbox-ref-38`
  and `bash tools/mirror-validate.sh ../opencode-container`. Include Go
  checksum validation with the Go toolchain installed, the unapproved module
  case and provider CONNECT coexistence. Run the pinned lint tools where
  available.
- Refresh the Windows installation through guided setup. Run
  `.\tools\mirror-validate.ps1 -Checkout <Windows checkout>` with Windows
  PowerShell 5.1 and PowerShell 7, and the reference Windows launcher
  validator with Windows PowerShell 5.1. Record the Go, provider mirror and
  OpenTUI results when exercised.
- Propagate OpenCode's parity row after merge. Track any new defects from
  post-closure runs in separate changes.


## 2026-12-07 — Update shared `node:22-bookworm-slim` base digest

- **Change:** `update-node-22-bookworm-slim-base` (workspace root OpenSpec change)
- **Base image:** updated `Containerfile` `FROM` from `docker.io/library/node:22-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da` (Node.js 22.23.4) to `docker.io/library/node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb` (Node.js 22.23.5, multi-arch `linux/amd64` + `linux/arm64`, created `2026-11-24`). `OPENCODE_VERSION=2.4.4`, `OPENSPEC_VERSION=2.3.0`, and all shared `hull-core` files remain unchanged.
- **Checks executed:** `python3 -B -m unittest tests.test_image_pins tests.test_alignment tests.test_reference_copy` — **35/35 OK** (0 skipped, 0 failures).
- **Host build & runtime verification:** Operator rebuilt all Hull images on the host with the new base digest; active container runtime verified `node --version` = `v22.23.5` and `openspec --version` = `2.3.0`.

## Adoption of `hull-ref-6`: 2026-12-08

Copied from `hull-core` tag `hull-ref-6` (commit `77241a2`): `launcher/core.sh`, `launcher/macos/entry.py`, `launcher/windows/core.ps1`, `setup/common.py`, `tests/sandbox_profile.py`, `tests/test_alignment.py`, `tests/test_launcher.py`, `tests/test_macos_launcher.py`, `tests/test_setup.py`, `tests/windows/shim_tests.ps1`, `.github/scripts/package_release.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `tests/test_release_packaging.py`.
Added `VERSION` (`1.0.0`), `CHANGELOG.md` (`[1.0.0]`), `.github` to `CLOSED_DIRECTORIES` in `tests/test_reference_copy.py`, and synchronized `docs/network-contract.md` parity rows. The `tests/test_reference_copy.py` manifest moved to the tag.
Checklist map: `tools/test-areas.json sha256 98170a496ecc4c568f3e1e2a5c36f96191a4026201c12871f3e9c4d0c5cad569`.

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private> PYTHONPATH=tests python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile tests.test_image_pins tests.test_release_packaging` | Passed (64 ran, 1 skipped `test_protected_path_and_writable_overlap`) |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed |
| `git diff --check` | Passed |
| `bash ./hull-slate.sh --hull-version` | Passed (`hull-slate 1.0.0`) |
| `python3 -I -B .github/scripts/package_release.py --tag v1.0.0` + `sha256sum -c SHA256SUMS` | Passed |
| `bash tests/run-runtime.sh --setup-runtime`, `--qualification`, `--wrapper`, default, `--network` | Unavailable offline in session (no local runtime/toolchain images or network) |

Follow-up after closure:
- on WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-5 hull-ref-6`: pending
- copy the Darwin dispatch from the reference Bash entry into the wrapper Bash entry, then verify setup and launch on Apple Silicon with rootless `libkrun` using the `docs/macos.md` checklist: pending
- on a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1: pending

## Adoption of `hull-ref-13`: 2026-12-09

Copied from `hull-core` tag `hull-ref-13` (commit `48971b7`): `launcher/core.sh`, `launcher/macos/entry.py`, `launcher/windows/core.ps1`, `network/control.py`, `network/mirror.py`, `network/mirror_policy.py`, `network/proxy.py`, `network/qualification_records.py`, `network/session.py`, `setup/common.py`, `setup/launch.py`, `setup/mirrors.py`, `setup/toolchains.py`, `tests/fake_podman.py`, `tests/fixtures/agent/launcher.sh`, `tests/fixtures/agent/profile.json`, `tests/fixtures/shell-agent/launcher.sh`, `tests/fixtures/shell-agent/profile.json`, `tests/sandbox_profile.py`, `tests/test_alignment.py`, `tests/test_dependency_mirror.py`, `tests/test_launcher.py`, `tests/test_macos_launcher.py`, `tests/test_mirror_profiles.py`, `tests/test_network_policy.py`, `tests/test_release_packaging.py`, `tests/test_session.py`, `tests/test_setup.py`, `tests/test_tls_proxy.py`, `tests/test_toolchains.py`, `tests/windows/shim_tests.ps1`, `network/hull-fetch`, `setup/acl.py`, `setup/family-paths.json`, `setup/netlog.py`, `tests/fixtures/agent/help.txt`, `tests/fixtures/agent/help/acl.txt`, `tests/fixtures/agent/help/main.txt`, `tests/fixtures/agent/help/mirror.txt`, `tests/fixtures/agent/help/netlog.txt`, `tests/fixtures/agent/help/toolchain.txt`, `tests/fixtures/shell-agent/help.txt`, `tests/fixtures/shell-agent/help/acl.txt`, `tests/fixtures/shell-agent/help/main.txt`, `tests/fixtures/shell-agent/help/mirror.txt`, `tests/fixtures/shell-agent/help/netlog.txt`, `tests/fixtures/shell-agent/help/toolchain.txt`, `tests/test_acl.py`, `tests/test_netlog.py`. The `tests/test_reference_copy.py` manifest moved to the tag. Checklist map: `tools/test-areas.json sha256 1eb6b04bd0d60a1f72a7dbbddc6e905662c040f3b5a92f2ec66002c7365dbbd4`.

Wrapper-owned migrations: the verbatim `agent_help` `printf` text moved to LF/ASCII `agent/help.txt`, the hook was deleted and `help/` was re-rendered at `hull-ref-13`; `Containerfile` no longer installs `@fission-ai/openspec` (no `OPENSPEC_VERSION`, npm-only `NODE_EXTRA_CA_CERTS` export or build-time version check), and the image-pins, image-smoke and runtime suites now require `openspec` to be absent. `test_reference_copy.py` exempts the shared `setup/family-paths.json` family inventory from the identifier scan; `AGENTS.md` describes five hooks, static help and the image without OpenSpec. `docs/network-contract.md` parity rows for hull-core and OpenCode were refreshed by propagation; `.containerignore` still admits only the three relay modules that the recipe copies (`network/hull-fetch` is host-side).

| Check | Result |
| --- | --- |
| `HULL_TEST_TMPDIR=<private directory> python3 -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` | Passed: 61 ran, 60 passed, 1 skipped in 6.3 s. Private directory: `<workspace>/.ref13-private-tests` (0700, outside the checkout). |
| `python3 -I ../hull-core/tools/legacy-names.py .` | Passed (exit 0, no output). |
| Offline schema 3 recipe check (`python3 <workspace>/.release-ref13-logs/schema3-check.py`) | Passed: a schema 3 recipe with clean state is accepted, and a `.config/acli/cache` state path is refused naming the Rovo Dev owner; 17 family reserved paths loaded from the adopted `setup/family-paths.json`. |
| `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-13 --check` | Passed (exit 0) after re-rendering README, six guides and `help/` with the new `agent/help.txt`. |
| `git diff --check` | Passed (exit 0). |
| `bash -n` over all tracked `*.sh` files, including `hull-slate.sh`, `agent/launcher.sh` and `tests/run-runtime.sh` | Passed; no syntax errors. |
| `openspec validate adopt-hull-ref-13 --strict` | Passed (exit 0, no warnings) before archive. |
| `openspec archive adopt-hull-ref-13 --yes` | Passed: archived as `openspec/changes/archive/2026-12-09-adopt-hull-ref-13`; `+5`, `~7`, `-0` spec requirement updates. |
| `openspec validate --specs` (standard) | Passed: 15/15 specs valid. |
| `openspec validate --specs --strict` | 5 passed, 10 reported only pre-existing `Requirement text is very long (>500 characters)` warnings (15 items, exit 1). The same warning class is recorded in the `hull-ref-13` reference release; no warning was introduced by this adoption. |
| `python3 -m unittest tests.test_image_pins` | Passed: 9/9. |
| `python3 -m unittest tests.test_agent_profile` (credential-free OpenCode profile suite) | Passed: 26 ran, 25 passed, 1 skipped. |
| `python3 -m unittest tests.test_alignment` | Passed: 30/30. |
| `python3 -m unittest tests.test_reference_copy` | Passed: 5/5. |
| `python3 -m unittest tests.test_wrapper tests.test_setup_wrapper` (with `tests.test_image_pins` and `tests.test_agent_profile`: 61 ran) | 15 wrapper tests ran (2 passed, 13 failed); 11 setup-wrapper tests ran (10 passed, 1 failed). All 14 failures reproduce identically on unmodified `main` (verified in a detached worktree at `314d8cf`): this session cannot bind the synthetic `/proc/self/fd/<fd>/proxy.sock`, so restricted-mode cases fail, plus two stale expectations already present on `main`. Not change-caused. |
| Broader credential-free sweep (launcher, macOS launcher, setup, toolchains, ACL, netlog, mirror, policy, TLS, session, release packaging) | Interrupted by `SIGTERM` before a summary; no count is claimed as evidence. No new long suite was started after the interruption. |
| `bash tests/run-runtime.sh --setup-runtime`, `--qualification`, `--wrapper`, default, `--network` | Unavailable in this session, each exit 125: `Cannot connect to Podman ... dial unix /tmp/hull-runtime/podman/podman.sock: socket: operation not permitted`. The required `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` images are absent and `podman` cannot pull from `localhost`. Recorded as an environment limitation, not a change-caused failure. |

Reference evidence for the shared checks: `../hull-core/docs/validation.md`, release `hull-ref-13` / `prepare-hull-ref-13` (2026-12-09), records `git diff --check`, `tools/render_docs.py --check` and `tools/legacy-names.py` passing, the same checklist map digest, strict spec validation limited to pre-existing long-requirement warnings, and all runner modes unavailable for the missing images and `localhost` pull restriction. The annotated tag peels to `48971b7ecd5998328dcd66708fbf36cf75eba4d7`.

Follow-up after closure:

- on WSL or the native Linux host, from hull-core: bash tools/adoption-run.sh ../hull-slate hull-ref-12 hull-ref-13: pending
- copy the Darwin dispatch from the reference Bash entry into the wrapper Bash entry, then verify setup and launch on Apple Silicon with rootless libkrun using the docs/macos.md checklist: pending
- on a Windows host, from hull-core: .\tools\windows-validate.ps1 -Checkout <the Windows checkout>, on Windows PowerShell 5.1: pending
