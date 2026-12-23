# Repository Guidelines

## Family workspace

<!-- family-workspace:start -->
The Hull repositories are developed as sibling checkouts in one workspace:
`hull-core` (the reference), the six wrappers and the ten toolchain kits. The
workspace root is not a Git repository: nothing kept there is versioned or
safe from cleanup.

- Family-wide OpenSpec changes and specs live in `hull-core/openspec/`, even
  when a change touches every wrapper or kit. The root `openspec/` only points
  there.
- Artifacts with historical or shared value that cannot be a spec or change of
  `hull-core` go to `hull-core/openspec/workspace-history/`, through a
  `hull-core` commit.
- Shared agent memory lives in `hull-core/openspec/workspace-history/memory/`.
  Read its `README.md` when a session starts. Record there, through a
  `hull-core` commit, what later sessions need and no repository records.
  Agents keep no harness-private memory. Keep every instruction and note
  for agents in `AGENTS.md` or in the shared memory.
- Pinned upstream inputs (agent CLIs, images, kit components, locked
  packages, GitHub Actions) change only to a release that the update
  admission policy admits: see "Updating pinned upstream inputs" in
  `hull-core/docs/propagation.md`.
- Session scratch (logs, check scripts, test temporary directories, disposable
  clones) goes under `.scratch/<topic>/` in the workspace root, never in a
  repository or in a new directory at the root, and is removed once its
  results are recorded.
- An agent that delegates checks to subagents gives each one a prepared script
  with its own scratch directory and log, and checks every report against its
  log.
- Write documentation in English, and talk with the user in Italian.
- On a pushing clone, explicitly enable the reviewed privacy hooks with
  `python3 -I .github/scripts/privacy.py hooks install`. If hooks are absent
  or use a custom path, run `python3 -I .github/scripts/privacy.py check --ref <ref>`
  for every proposed branch and tag. See `hull-core/docs/propagation.md` for
  activation, updates and manual integration.
- Commit and merge locally; push only when the user asks.
<!-- family-workspace:end -->

## Project Structure & Module Organization

- `hull-slate.sh` is the thin entry script shared by every wrapper: it only sources `launcher/core.sh` with `agent/launcher.sh`. The shared launcher core owns runtime policy: network mode admission, mounts, hardening, environment forwarding, legacy delegation refusal, private session container engine wiring (`launcher/engine/` and `setup/engine.py`), naming, labels and cleanup; restricted preparation, proxy lifecycle and restricted container arguments come from `network/session.py`. `agent/launcher.sh` holds OpenCode's profile data for the core (checked against `agent/profile.json` by `tests/test_alignment.py`), the fixed XDG bases, the restricted `OPENCODE_DISABLE_*` switches (`OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`) and six hooks: `agent_validate` (`HULL_SLATE_PROVIDER`, the `HULL_SLATE_SYSTEM_CONFIG` opt-in, YOLO with a host `OPENCODE_CONFIG_CONTENT`), `agent_mounts` (the read-only `/etc/opencode`; the shared core owns the read-only `HULL_SLATE_AGENTS_DIR` skills mount), `agent_environment` (v2 native variables, optional-traffic switches and the provider set in unrestricted mode), `agent_command_args` (`--standalone` on server-backed invocations), `agent_approval_bypass` (`OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}`). The old `agent_help` hook is gone: its verbatim text lives in `agent/help.txt` and is rendered into `help/` by `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-22`. Launcher behavior belongs in the core: change it in `hull-core` and adopt the new tag, never here.
- `hull-slate.ps1` is the thin Windows entry, identical in every wrapper under the wrapper's name: it runs the shared shim `launcher/windows/core.ps1`, which starts the managed installation inside a Podman machine's WSL distribution through `launcher/windows/bootstrap.sh`, and runs sessions and setup in the machine's systemd namespaces through `launcher/windows/enter.sh`. Windows supports every network mode that setup prepared, without host Podman delegation; every session gets its private container engine in the machine unless `HULL_SLATE_ENGINE=0`. See the README's Windows section. `launcher/windows/` is shared like `launcher/core.sh`.
- `agent/profile.json` and `agent/policies/default.json` hold every OpenCode-specific value used by the shared network code: identity, images, state layout and the unified `opencode` provider profile (32 fixed-host HTTPS providers; see `docs/providers.md`).
- `Containerfile` owns the generic image: the digest-pinned base, the common toolset and OpenCode (pinned by `OPENCODE_VERSION`, installed from official per-architecture GitHub Release tarballs verified against recorded SHA-256 checksums). OpenSpec is not bundled; it comes from the operator toolchain library. `.containerignore` is its default-deny build-context allowlist. The image contains no caller identity and its entrypoint is `opencode`.
- `tests/test_image_pins.py` rejects floating image inputs, a missing toolset package, a bundled OpenSpec and an OpenCode version that differs from the policy's `tested.cli`.
- `README.md` documents setup, usage and security; keep it synchronized with runtime behavior and trust the scripts when they disagree.
- `openspec/specs/` contains current behavior contracts; `openspec/changes/` holds active proposals and dated archives.
- `tests/` contains synthetic wrapper tests and opted-in real Podman checks; `docs/validation.md` records verification results and limitations.

## Shared and agent-specific files

`launcher/`, `network/`, `setup/` and the shared tests listed in `tests/test_alignment.py`
(`sandbox_profile.py`, `test_alignment.py`, `test_launcher.py`, `fake_podman.py`, `test_setup.py`, `test_agent_profile.py`, `test_network_policy.py`, `test_mux.py`,
`test_tls_client_hello.py`, `test_tls_proxy.py`, `test_platform.py`,
`test_qualification.py`, `test_guard.py`, `test_session.py`,
`test_network_feasibility.py`, `test_toolchains.py`, `test_engine.py`,
`test_dependency_mirror.py`, `test_mirror_profiles.py`,
`test_windows_bootstrap.py`, `test_windows_enter.py`, `test_macos_launcher.py`,
`guard_terminal_probe.py`,
`tests/windows/shim_tests.ps1` and their fixtures) are copied unchanged from
`hull-core` at tag `hull-ref-22`. Never edit them here, and never add
an agent identifier (`opencode`, `anthropic`, `openai`, `openrouter`) to them.
The shared `setup/toolchains.py` manages the operator toolchain library,
mounted read-only at `/toolchains`, and its read-only `.images` store.
`setup/mirrors.py` manages the shared operator dependency mirror library.
Add entries to either library from explicit recipe or profile paths.
`setup/engine.py` and `launcher/engine/` define the
private per-session container engine. The launcher owns
only their dispatch, mounts, lifecycle and environment. Fix a defect in
`hull-core` first, then copy the files again and update the manifest in
`tests/test_reference_copy.py`. OpenCode values come only from:
- `agent/`, the entry scripts (`hull-slate.sh`, and `hull-slate.ps1`, the same text in every wrapper under the wrapper's name), `Containerfile` and `.containerignore`;
- the per-agent tests: `test_wrapper.py`, `test_setup_wrapper.py`,
  `test_runtime.py`, `test_network_runtime.py`, `network_tls_fixture.py`,
  `test_setup_runtime.py`, `test_image_pins.py`, `test_reference_copy.py` and
  `run-runtime.sh`.

`tests/test_alignment.py` enforces the identifier scan and wrapper/profile
consistency; `tests/test_reference_copy.py` enforces byte identity with the tag.
New users run `bash ./hull-slate.sh --hull-setup`
(`docs/setup.md`).

## Build, Test, and Development Commands

Run static shell checks first:

```bash
bash -n hull-slate.sh agent/launcher.sh
bash ../hull-core/tools/shellcheck.sh .   # ShellCheck at warning level
bash ../hull-core/tools/powershell.sh .   # PSScriptAnalyzer and shim tests
```

Every tracked `*.sh` file, the shared `launcher/core.sh` and launcher fixtures
included, passes `tools/shellcheck.sh` of `hull-core` (pinned
ShellCheck, warning level). OpenCode's agent part `agent/launcher.sh` starts
with `# shellcheck shell=bash disable=SC2034,SC2154`, because the core reads its
data and defines the state its hooks read.

Every tracked `*.ps1` file passes `tools/powershell.sh` of `hull-core`
(pinned PSScriptAnalyzer, warning level), which also runs the shared shim tests
`tests/windows/shim_tests.ps1` against a fake `wsl.exe`. The thin entry and the
shim stay ASCII and run on Windows PowerShell 5.1 and PowerShell 7; Windows
PowerShell 5.1 itself is validated on a Windows host, as follow-up after
closure. Scripts keep LF line endings through `.gitattributes`.

Build the image with rootless Podman (builds through the wrapper need exact `HULL_SLATE_MAINTENANCE=1`):

```bash
podman build --tag localhost/hull-slate:latest --file Containerfile .
```

An unset `HULL_SLATE_NETWORK` selects `provider`, which needs the provider settings; a direct launch from a checkout sets `unrestricted` explicitly. Focused smoke test:

```bash
export HULL_SLATE_NETWORK=unrestricted
./hull-slate.sh --version
./hull-slate.sh
podman ps --all --filter label=io.hull-slate.session
```

The first command must print `opencode v<version>` with the `OPENCODE_VERSION` pin from `Containerfile`. Start and quit the second command interactively; `--version` does not initialize OpenTUI and cannot catch renderer failures. The final command must show no test-owned wrapper container; preserve any preexisting sessions. ShellCheck may be run through Podman when unavailable on the host.

## Coding Style & Naming Conventions

Use Bash with `set -euo pipefail`, quoted variables, and command arrays for user-controlled arguments. Follow the script's four-space indentation. Prefer small functions and actionable errors prefixed `hull-slate:`. Wrapper settings use the `HULL_SLATE_` prefix; never add generic names in OpenCode's own `OPENCODE_*` namespace. Labels use `io.hull-slate.*`. Write documentation, comments, help, and messages in English.

## Change workflow and validation environments

Validate and close work in the session where it is developed, whether it is
a planned change or a maintenance update. Checks on other hosts, a real
installation or with the operator belong to the follow-up after closure.

- **Two cycles:** the continuous cycle takes planned changes and maintenance
  updates to `main`. The periodic cycle publishes a product release when
  the user asks. Use `hull-core` `docs/release-cycles.md` to choose the kind
  of work and follow the steps for each cycle.
- **Before the change starts:** while exploring, proposing or designing, a
  spike may run on another environment to answer one specific question. The
  design records the question, the environment, the command and the result.
  A spike is never a task.
- **During the change:** run every check the session supports. A check the
  session cannot run, or one that fails because of the session's
  environment, is recorded in `docs/validation.md` as unavailable in the
  session, with its reason. It moves to the follow-up and does not block
  closure. A failure caused by the change is fixed in the change.
- **Choosing the checks:** in `hull-core`, a change runs what
  `python3 -I tools/select-tests.py` prints for its files, and its record
  keeps that output with its `map sha256`. A wrapper adoption runs the
  checklist that `tools/propagate.py` prints for it, which covers only the
  wrapper's own image, profile and tests; the reference's record is the
  evidence for the shared tests that use only the fixture profiles.
- **Parallel checks:** an agent that can start subagents runs independent
  checks in parallel on a faster model: separate runner modes, unit runs in
  different images, log summaries. It checks each report against the logs
  before recording it, and the record names the checks that shared an
  engine. A check that failed because of another suite on the same engine
  runs again alone, and the record names both results. An agent without
  subagents runs the checks itself, in parallel processes where the tools
  allow.
- **Test storage in a session:** `$HOME`, `/tmp` and `/var/tmp` are `noexec`
  there. Point `HULL_TEST_TMPDIR` at a new directory on the workspace
  mount, and remove it afterwards, or tests with stubs fail for the
  session's reasons.
- **After closure:** runs on other environments are follow-up verification:
  runner modes on WSL and on the macOS Podman Machine, `tools/adoption-run.sh`,
  `tools/windows-validate.ps1` on Windows PowerShell 5.1, sessions opened on
  another host, and operator checks with real accounts. `tasks.md` lists
  them as plain bullets under "Follow-up after closure", never as
  checkboxes. `docs/validation.md` lists them as pending, then their results.
  Host runner modes run once per product release, after its `vX.Y.Z` tags,
  at the reference tag every wrapper pins. Its runs cover the reference
  tags since the previous product release. Their host follow-ups resolve to
  the product release record. Fix defects through the continuous cycle.

`CLAUDE.md` imports this file for Claude Code and holds nothing else: edit
only `AGENTS.md`.

## Testing Guidelines

Run the suites through `tests/run-runtime.sh`, which uses private native Linux state in a disposable volume, the same absolute workspace mount and an executable `/tmp` (the fake engine of `test_wrapper.py` must be executable):

```bash
bash tests/run-runtime.sh --wrapper   # wrapper contracts, fake engine
bash tests/run-runtime.sh --setup     # shared setup suite
bash tests/run-runtime.sh --setup-runtime  # guided setup with real rootless Podman
bash tests/run-runtime.sh             # unrestricted runtime suite
bash tests/run-runtime.sh --network   # restricted modes, real rootless Podman
bash tests/run-runtime.sh --guard     # guard fixtures (toolchain image required)
```

Other modes: `--qualification`, `--network-feasibility`, `--network-policy`, `--mux`, `--guard-idle`. The tooling image defaults to the OpenCode image; `HULL_TEST_TOOLS_IMAGE` can select another image with Python 3.11+, Bash, GNU timeout, Git and Podman remote. Tests never import actual credentials.

Keep synthetic evidence separate from real acceptance in `docs/validation.md`. Check OpenTUI startup and quit interactively in a PTY in addition to version output, and inspect test-owned resources afterward. Temporary transcripts and Python caches are ignored by `.gitignore`; production build inputs remain governed solely by `.containerignore`.

## OpenSpec Workflow

For OpenSpec changes, keep proposal, delta specs, design, and tasks coherent. Proposal work changes planning artifacts only; implement through the apply workflow. Mark tasks complete after verification, synchronize delta specs into main specs, and archive completed changes under dated directories.

## Commit & Pull Request Guidelines

Use concise imperative subjects. Keep commits focused. PRs should explain behavior changes, list verification, identify security/mount changes, and update `README.md` when usage changes.

## Security & Configuration

### Required behavior

- Use rootless Podman only. Docker and Compose support are intentionally out of scope.
- Require host Podman and GNU coreutils timeout. Validate a complete Linux rootless launch response with boolean ServiceIsRemote before image operations. Accept local or explicit same-host absolute Unix endpoints; reject named/implicit remote/TCP/SSH contexts and slash-only paths.
- Host Podman delegation is removed in every mode. Exact `HULL_SLATE_PODMAN=1` stops every launch and build-only operation before engine queries with migration guidance pointing to image toolchains (`--hull-toolchain add`); other values and `HULL_SLATE_PODMAN_SOCKET` are ignored. No session ever receives a host Podman socket. Unless `HULL_SLATE_ENGINE=0`, the launcher starts a private, session-owned rootless Podman engine (`localhost/hull-slate-engine:latest`) for every session, sharing the session's network namespace, reachable only on `CONTAINER_HOST=tcp://127.0.0.1:2375` (`DOCKER_HOST` set to the same endpoint), mounting only the workspace (or worktree parent) and the read-only `.images` store, and declaring `SETUID,SETGID,SYS_CHROOT,CHOWN` in `io.containers.capabilities`. With `HULL_SLATE_TOOLCHAINS=0`, the engine still starts, without the library's `.images` store. With `HULL_SLATE_ENGINE=0`, no engine starts and both `CONTAINER_HOST` and `DOCKER_HOST` are unset.
- Preserve host security policy: no SELinux label disabling or automatic relabeling on session containers. Reject failed, incomplete, extra-record, or CR-containing engine responses, preserving trailing records and query status.
- Preserve the host workspace at the same absolute path inside the container (and session engine) so nested containers can bind it correctly.
- An unset or empty `HULL_SLATE_NETWORK` selects `provider`, which needs the provider settings or stops with setup guidance; explicit `mirror` serves read-only operator-approved dependency repositories over the confined loopback mirror without provider CONNECT (`provider` also serves active mirror profiles alongside CONNECT tunnels over multiplex protocol v2, `GUARD_REVISION` `abi3-seccomp-mux-v2`); never fall back to unrestricted networking after a restricted failure. Refuse exact `HULL_SLATE_PODMAN=1` in every mode. Every image build needs exact `HULL_SLATE_MAINTENANCE=1`. Restricted modes (`offline`, `mirror`, `provider`) never forward host proxy or CA variables, forward only the network profile's credential in `provider` mode (none in `offline` or `mirror`), and set the protected `OPENCODE_DISABLE_*` values after forwarding.
- Keep the root filesystem read-only. Only the workspace and OpenCode state directories are host-writable. `/etc/opencode` is a read-only agent mount only on exact `HULL_SLATE_SYSTEM_CONFIG=1`, and the shared core mounts `.agents` read-only only on exact `HULL_SLATE_AGENTS_DIR=1`; never mount `~/.claude` or another agent's state.
- Keep `native.exec_tmp: true` in the profile, so `/tmp` and the guest-scratch shared-state home stay executable: OpenTUI extracts a shared library there and loads it at startup.
- Keep `--cap-drop=all`, `no-new-privileges`, the pinned image inputs and by-name forwarding on every session container; never add `--privileged` or add a capability back. Only the separate session engine container applies the fixed reference exceptions in `launcher/core.sh` and `setup/engine.py`.
- Validate `HULL_SLATE_MEMORY_LIMIT` (4g), `HULL_SLATE_CPU_LIMIT` (2), `HULL_SLATE_PIDS_LIMIT` (512) and `HULL_SLATE_RUN_TIMEOUT` before engine queries with the reference rules and messages; request each budget only when the engine delegates its cgroup v2 controller (`Host.CgroupControllers`), announce unenforced ones, and never require host changes to delegate them. Reported controllers count as delegated only with the `systemd` cgroup manager (`Host.CgroupManager`): a rootless `cgroupfs` engine reports controllers but applies no limits, so it delegates none (`delegated()` in `network/agent_budgets.py`, mirrored in `launcher/core.sh`). The process budget alone falls back to a soft and hard process rlimit set by each container's first process (never `--ulimit nproc`) when the engine kernel (`Host.Kernel`) is Linux 5.14 or later, which counts it per container; the mechanism (`cgroup`, `rlimit` or `none`) is one rule in `network/agent_budgets.py` and `launcher/core.sh`, verified and qualified like a cgroup budget; inspect the created container and start it only when enforced budgets match and unenforced ones are absent; print the lifetime notice while keeping the client status.
- Refuse a workspace or worktree parent that physically is `/`, a system directory, `/tmp`, the physical home, a `/mnt/<letter>` drive root or a Windows system or profile folder on such a drive, before engine queries or state creation, unless exactly `HULL_SLATE_ALLOW_UNSAFE_WORKSPACE=1`, which warns.
- Do not replace existing containers. Names are `<sanitized-workspace-basename>-N`, where `N` is one greater than the highest existing suffix; reserve names atomically with `podman create`.
- One generic runtime image (`HULL_SLATE_IMAGE`, default `localhost/hull-slate:latest`), kept separate from the session engine image (`localhost/hull-slate-engine:latest`, prepared by guided setup); the numeric identity is set only at launch with `--userns=keep-id --user UID:GID`. Runtime images carry the `build-inputs-hash` label; a stale or unlabeled image is refused until `--hull-build` under maintenance.
- Sessions use `HOME=/hull-home` with XDG bases below it. By default it is a fresh executable per-session guest scratch directory with the three validated host OpenCode directories (`~/.config/opencode` or `HULL_SLATE_CONFIG_DIR`, `~/.local/share/opencode`, `~/.local/state/opencode`; host `XDG_*_HOME` does not relocate them) bound at fixed paths below it, `~/.cache/opencode` on the project's executable guest cache (`native.cache_dirs`) and `~/.local/share/opencode/log` on per-session guest scratch (`native.scratch_dirs`); a nonempty `HULL_SLATE_STATE_DIR` instead binds a private, validated, non-overlapping host directory as the persistent home and conflicts with `HULL_SLATE_CONFIG_DIR`.
- Forward environment variables by name only from the base allowlist, in `provider` and `unrestricted` modes the provider variable set selected with `HULL_SLATE_PROVIDER` (omitting `OPENAI_BASE_URL` in `provider` mode), and names in `HULL_SLATE_ENV_VARS`; never forward GitHub tokens or unselected providers' keys by default, and never introduce `--env-host`. Profile variable sets follow the pinned OpenCode version's provider metadata (`docs/providers.md`); re-read them when the version changes. From the Windows entry, the shared shim forwards only `HULL_SLATE_*` and the names in `HULL_SLATE_ENV_VARS`, so native and provider variables need that list there; document this, and never work around it in OpenCode's files.
- `HULL_SLATE_YOLO` accepts `1/true/yes` and `''/0/false/no` case-insensitively and rejects other values before engine queries. Enabled, it adds the literal `OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}` after forwarding, outside shell mode and the qualification probe, and refuses a host `OPENCODE_CONFIG_CONTENT`; disabled, it adds nothing. YOLO changes no mount, forwarding, engine or hardening policy.

### State and environment contracts

Privately create only missing OpenCode XDG config/data/state directories with a scoped umask; physically resolve and verify each caller-owned directory's read/write/traverse access and absence of group/other permissions before image operations. Never repair state with chmod/chown or copy credentials. Resolve nonstandard host homes and symlinked state directories physically, then bind each validated directory at its fixed path below `/hull-home`; isolated state follows the same validation and must not overlap the workspace. Guest cache and scratch directories bind below `/hull-home` but never shadow it. Reject destination conflicts. Keep opted-in integrations read-only and preserve physical absolute bind sources. Use explicit tmpfs mounts: exec `/tmp` 128 MiB and noexec `/var/tmp` 64 MiB, both nosuid/nodev mode 1777, and noexec `/run` 32 MiB that the session user cannot write; the shared-mode `/hull-home` is an executable per-session guest scratch directory, not a tmpfs; keep automatic read-only tmpfs provisioning, leave `/dev` and its `devpts` to the engine (an explicit `devpts` gets `ptmxmode=000`, so no pseudo-terminal can be opened), override `/dev/shm` with an empty read-only tmpfs, and mask `/run/secrets` with an empty read-only tmpfs. Never reintroduce `--read-only-tmpfs=false` or a writable `/dev/shm`. Verify actual flags and ephemeral lifetime at runtime.

Forward nonempty inherited variables by name from the base allowlist, the selected provider profile and the operator-listed names, keeping secret values out of generated engine-client arguments. Validate the YOLO, image and provider values and the listed names, and check opted-in integration directories, before engine queries. This does not hide values from engine inspection or container processes. Identity/path assignments remain explicit; image defaults or forwarded values must not leave `CONTAINER_HOST` or `DOCKER_HOST` set when no session container engine starts.

### Wrapper modes

The host must provide GNU coreutils `timeout` for bounded session cleanup. Use `--hull-help` for wrapper help without engine or state side effects; normal `--help` remains an OpenCode argument. `--hull-build` refreshes the image; with OpenCode arguments it then starts the session, without them it validates every setting, builds and exits. `--hull-shell` bypasses the OpenCode entrypoint and opens `/bin/bash` with the remaining arguments. `--hull-git-worktree` explicitly exposes the physical current directory's entire immediate parent read/write while retaining the original physical working directory and naming basename. Other OpenCode arguments keep their order and boundaries.

### Image inspection and build context

Keep the pinned versions in `Containerfile` (`OPENCODE_VERSION` with its per-architecture `OPENCODE_URL_*` and `OPENCODE_SHA256_*` values) and the base digest; change them only through the documented update procedure, re-reading the OpenCode provider metadata, active `OPENCODE_DISABLE_*` switches and v2 `permissions` merge behavior. `HULL_SLATE_IMAGE` overrides the image name; builds pass no build arguments. Only image-exists status 1 triggers an automatic build, and only under exact `HULL_SLATE_MAINTENANCE=1`; other engine/storage errors stop startup. Explicit refresh still performs all preflights first. Builds use the wrapper's physical recipe directory. The sole `.containerignore` defaults to denying all inputs and allows only root `Containerfile`, `.containerignore`, `network/relay.py`, `network/mux.py` and `network/revisions.py`. Update this allowlist deliberately for any future local COPY input; nested lookalikes, credentials, state and unrelated files must remain excluded.

### Session lifecycle

Names use the original physical workspace basename, sanitized, followed by an index above the highest running/stopped suffix. Parse at most nine digits in base ten (including `08`); ignore malformed/oversized suffixes. Reserve atomically with create and retry at most 20 confirmed collisions. Checked enumeration and collision errors stop startup. Never replace or remove another session to obtain a name. Private creation records and `io.hull-slate.session` identify owned full container IDs; stderr warnings must not become part of an ID. Never adopt or remove containers labeled with the earlier `io.opencode.*` prefix.

Stdin remains interactive for pipes/files as well as terminals; allocate a TTY only with terminal stdin and stdout. Preserve input/EOF for the attached client. Forward TERM/INT/HUP explicitly once and return 143/130/129. Preserve application exit statuses, including 125, and the first interruption status despite cleanup errors or repeated signals. Shutdown has one 20-second budget, including at most five seconds of application grace, bounded engine calls, interrupted-create reconciliation and local create/attach client termination/reaping. Repeated signals do not renew the deadline. Only verified owned IDs authorize removal.

Unresolved creation or removal is reported with an ID/session marker for manual engine inspection. Client cancellation does not prove engine request cancellation; engine loss or SIGKILL can leave residual resources. Use `podman ps --all --filter label=io.hull-slate.session` and the reported session label to inspect them; never indiscriminately remove other managed sessions.

### Known portability gaps

- Quoted volume arguments support spaces/commas; colon/CR/LF bind paths are explicitly rejected.
- On OpenCode `2.6.5`, `opencode-linux-x64.tar.gz` and `opencode-linux-x64-baseline.tar.gz` share the same SHA-256; compare both entries in upstream `SHA256SUMS` on future bumps before assuming baseline compatibility.
- With keep-id, a caller UID that already exists in the base image (for example 1000, `node`) shows that image user name; `USER` is still set from the host.
- HOME/XDG must be absolute. State storage must enforce private Unix ownership/modes; choose native Linux storage if WSL/DrvFS cannot enforce them.
- Host SELinux/AppArmor policy is never weakened on session containers; the session container engine and nested systemd containers are untested under enforcing SELinux or active AppArmor profiles.

The runtime recipe fetches Debian packages over verified HTTPS only; the host CA reaches builds only as the `build-ca` secret. The recipe creates `/workspace` in a build step: never declare a `WORKDIR` that no build step creates.
