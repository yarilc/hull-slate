# shared-launcher Specification

## Purpose

Defines how OpenCode's launcher is built from the shared Bash core of the `hull-core` reference and OpenCode's own agent part, so launcher behavior is specified, fixed and tested once for all wrappers.

## Requirements

### Requirement: Launcher runs on the shared core
`hull-slate.sh` SHALL be the thin entry script of the reference. It SHALL be identical to the reference's `hull-core.sh` after the wrapper name is replaced, and SHALL only source `launcher/core.sh` with `agent/launcher.sh` and its arguments. `launcher/core.sh` SHALL be a byte-identical copy from the adopted reference tag, recorded in the reference-copy manifest. OpenCode SHALL NOT keep launcher logic outside the core and its agent part.

#### Scenario: Core edited in this wrapper
- **WHEN** `launcher/core.sh` differs from the adopted reference tag
- **THEN** the reference-copy test fails naming the file

#### Scenario: Entry script compared with the reference
- **WHEN** `hull-slate.sh` is compared with the reference entry script after replacing the wrapper name
- **THEN** they are identical

### Requirement: OpenCode agent launcher part
`agent/launcher.sh` SHALL hold OpenCode's profile data for the core, consistent with `agent/profile.json` and `agent/policies/default.json`, declaring the single `opencode` policy profile. Its hooks SHALL be `agent_validate`, `agent_mounts` (`/etc/opencode` only), `agent_environment`, `agent_command_args` and `agent_approval_bypass`; the removed `agent_help` hook SHALL NOT return. OpenCode's static help text lives in `agent/help.txt`.

#### Scenario: Profile and launcher part disagree
- **WHEN** `agent/launcher.sh` and `agent/profile.json` or the default policy declare different values for the same property
- **THEN** the shared alignment test fails naming the property

#### Scenario: Credential entries
- **WHEN** the alignment test reads `AGENT_CREDENTIALS`
- **THEN** it lists `opencode=` (no single fixed credential variable, so no provider API key is reserved by another profile)

#### Scenario: Help documents the agent variables
- **WHEN** `--hull-help` runs without Podman
- **THEN** after the common variables it prints the LF/ASCII text of `agent/help.txt`, listing `HULL_SLATE_YOLO`, `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_SYSTEM_CONFIG`, authentication via `hull-slate auth login` or `HULL_SLATE_ENV_VARS`, a pointer to `docs/providers.md`, and the OpenCode v2 native and restricted environment variables, without running agent code
- **AND** `HULL_SLATE_AGENTS_DIR` appears once, among the common variables before `HULL_SLATE_YOLO`

#### Scenario: Leftover help hook
- **WHEN** `agent/launcher.sh` still defines `agent_help`
- **THEN** the shared alignment check fails and names `agent/help.txt` as the place for its text

#### Scenario: Storage directories match the profile
- **WHEN** the alignment test reads `AGENT_SHARED_DIRS`, `AGENT_CACHE_DIRS` and `AGENT_SCRATCH_DIRS`
- **THEN** they hold `.local/share/opencode` and `.local/state/opencode`, the executable `.cache/opencode`, and `.local/share/opencode/log`, matching `native.shared_dirs`, `native.cache_dirs` and `native.scratch_dirs` in `agent/profile.json` and the tag's `setup/family-paths.json`

#### Scenario: Skills opt-in left to the core
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` is set and the skills directory exists
- **THEN** `agent_mounts` returns no `.agents` mount, and the shared core mounts the directory at `/hull-home/.agents` with `ro,nosuid,nodev`

### Requirement: OpenCode XDG bases from the agent part
Every session SHALL receive `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` at `/hull-home/.config`, `/hull-home/.local/share`, `/hull-home/.cache` and `/hull-home/.local/state`. These names SHALL be reserved for `HULL_SLATE_ENV_VARS`.

#### Scenario: Fixed XDG bases
- **WHEN** a session starts with `XDG_CONFIG_HOME=/srv/config` on the host, or with `XDG_DATA_HOME` listed in `HULL_SLATE_ENV_VARS`
- **THEN** the session has the four XDG bases below `/hull-home`
- **AND** the forwarding list skips `XDG_DATA_HOME` with a notice

### Requirement: OpenCode restricted settings from the agent part
Offline, mirror, and provider sessions SHALL receive `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1` after toolchain and forwarded variables. Removed OpenCode v1 switches (`OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, and `OPENCODE_DISABLE_SHARE`) SHALL NOT be set by the launcher.

#### Scenario: Restricted settings win
- **WHEN** a toolchain sets `OPENCODE_DISABLE_AUTOUPDATE=0` or `HULL_SLATE_ENV_VARS` lists `OPENCODE_DISABLE_MODELS_FETCH` in an offline, mirror, or provider session
- **THEN** the session has `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`
- **AND** the forwarding list skips `OPENCODE_DISABLE_MODELS_FETCH` with a notice

### Requirement: OpenCode native variables from the agent part
Every session SHALL forward, by name when set, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, and `OPENCODE_SERVER_PASSWORD`. Unrestricted sessions SHALL also forward `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS`. Removed v1 names (`OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`) SHALL be omitted. No value SHALL appear in engine arguments.

#### Scenario: Native variables by name
- **WHEN** an unrestricted session starts with `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS` set on the host
- **THEN** each reaches the session by name and its value is absent from engine arguments
- **AND** in offline, mirror, or provider mode `OPENCODE_DISABLE_MODELS_FETCH` has the protected value `1`

### Requirement: OpenCode standalone server mode from the agent part
`agent_command_args` SHALL prepend `--standalone` for server-backed OpenCode launches so containers never spawn detached daemons or write shared `service.json` files. It SHALL omit `--standalone` when `--standalone` or `--server` is already supplied, or on subcommands that reject or disallow it.

#### Scenario: Server-backed launch receives standalone
- **WHEN** an OpenCode session launches the default TUI or a server-backed subcommand (such as `run`, `models`, `auth`, `session`, `debug agents`, `debug config`, `mcp list`, or `plugin list`) without `--standalone` or `--server`
- **THEN** the launcher prepends `--standalone` before the forwarded caller arguments in every network mode

#### Scenario: Explicit server or standalone flag preserved
- **WHEN** the caller passes `--standalone`, `--server <url>`, or `--server=<url>`
- **THEN** the launcher does not inject a second `--standalone`

#### Scenario: Local-only subcommand omits standalone
- **WHEN** the caller invokes `service`, `upgrade`, `update`, `uninstall`, `acp`, `pair`, `serve`, `machine`, bare `debug`/`mcp`/`plugin`, `debug paths`, `debug heap-dump`, `mcp add`, `plugin add`, or `plugin remove`
- **THEN** the launcher omits `--standalone` so OpenCode does not reject it

### Requirement: OpenCode launcher tests cover only OpenCode's part
OpenCode's launcher behavior (including leftover delegation refusal, session container engine wiring, dependency mirror wiring, and budgets) SHALL be tested by the shared `tests/test_launcher.py` and `tests/fake_podman.py`, copied unchanged from `hull-ref-37`. `tests/test_wrapper.py` SHALL test only OpenCode's hooks, agent data, credential rules per policy profile, shipped policy inventories, and OpenCode-specific option handling.

#### Scenario: Wrapper runtime tests
- **WHEN** `bash tests/run-runtime.sh --wrapper` runs
- **THEN** it runs both `tests/test_launcher.py` and `tests/test_wrapper.py` against this checkout

### Requirement: Launcher files pass ShellCheck
`launcher/core.sh`, `launcher/windows/bootstrap.sh`, the launcher fixtures and every `agent/launcher.sh` SHALL each pass ShellCheck alone, at warning level. Each SHALL declare its shell with a `shell=bash` directive. A suppressed finding SHALL concern only data and state the core shares with the agent part, or an indirectly assigned variable, and SHALL carry a comment naming the reason. The reference SHALL provide a check with a pinned ShellCheck version that runs on any checkout.

#### Scenario: Shared files checked alone
- **WHEN** the reference check runs on a reference or wrapper checkout at warning level
- **THEN** it reports no finding for `launcher/core.sh`, `launcher/windows/bootstrap.sh`, `tests/fixtures/agent/launcher.sh`, `tests/fixtures/shell-agent/launcher.sh` or `agent/launcher.sh`

#### Scenario: New finding in the core
- **WHEN** a change to `launcher/core.sh` introduces a ShellCheck warning
- **THEN** the reference check fails naming the file and line

#### Scenario: Lint-only edits keep behavior
- **WHEN** the directives and quoting are added
- **THEN** the shared launcher tests pass unchanged

### Requirement: Shared Windows shim and bootstrap
The shared launcher SHALL include the Windows shim `launcher/windows/core.ps1`, the installer scripts under `launcher/windows/` and the bootstrap `launcher/windows/bootstrap.sh`, copied byte for byte from the reference tag like the other shared files. None SHALL contain agent identifiers: the shim and the installer SHALL read the wrapper name, file name and variable prefix from `agent/profile.json`. Setup SHALL install the bootstrap in every release.

#### Scenario: Shim edited in a wrapper
- **WHEN** a wrapper's `launcher/windows/core.ps1` differs from the reference tag
- **THEN** the reference-copy test fails naming the file

#### Scenario: Agent-neutral shim
- **WHEN** the alignment test scans the shim and the bootstrap
- **THEN** neither contains the reference's name, prefix or other profile identifiers

#### Scenario: Agent-neutral installer
- **WHEN** the alignment test scans the installer scripts
- **THEN** none contains the reference's name, prefix or other profile identifiers, and each is ASCII

### Requirement: Thin PowerShell entry script
Each wrapper SHALL provide `<wrapper>-container.ps1` next to its Bash entry. It SHALL only set strict error handling and run the shared shim with its own directory, its arguments and whether it received pipeline input. The PowerShell entries of all wrappers SHALL be identical. Because propagation copies only shared directories, the adoption steps SHALL name the entry and the repository's `.gitattributes`.

#### Scenario: Comparing two wrappers
- **WHEN** the PowerShell entries of two wrappers are compared
- **THEN** they are byte-identical and contain no agent identifier

#### Scenario: Adopting the Windows entry
- **WHEN** a wrapper adopts the reference tag that introduces the shim
- **THEN** the propagation guide tells the operator to copy `<wrapper>-container.ps1` and `.gitattributes` from the reference

### Requirement: Scripts keep LF line endings in every repository
The reference and every wrapper SHALL carry a `.gitattributes` that checks out text files with LF line endings regardless of the user's `core.autocrlf` setting. A shared test SHALL fail when a tracked text file contains a carriage return.

#### Scenario: Clone with Git for Windows defaults
- **WHEN** a repository is cloned on Windows with `core.autocrlf=true`
- **THEN** the checked-out `.sh`, `.py` and `.ps1` files contain no carriage return

#### Scenario: Carriage return committed
- **WHEN** a tracked text file contains a carriage return
- **THEN** the shared test fails naming the file

### Requirement: PowerShell files pass PSScriptAnalyzer and logic tests
The shim and Windows entry SHALL pass PSScriptAnalyzer at warning level with a pinned analyzer version, and shim logic tests SHALL pass on PowerShell 7. The check SHALL run offline on any checkout, preferring `HULL_POWERSHELL_IMAGE`, then a registered `powershell` toolchain image, then the pinned container fallback, with `-RequiredVersion` enforced. Windows PowerShell 5.1 SHALL be validated on Windows and logged.

#### Scenario: New analyzer finding
- **WHEN** a change to the shim introduces a PSScriptAnalyzer warning
- **THEN** the reference check fails naming the file and line

#### Scenario: Shim logic regression
- **WHEN** a change breaks argument encoding, environment selection or a refusal rule
- **THEN** the shim logic tests fail without a Windows host

#### Scenario: Offline session with registered powershell toolchain
- **WHEN** the reference check runs in an offline session whose `/toolchains/index.json` registers a `powershell` image present in the session container engine
- **THEN** the check uses that image with `--pull=never --network=none`, verifies the exact pinned `PSScriptAnalyzer` version, and runs without network access or building `tools/powershell.Containerfile`

#### Scenario: Explicit HULL_POWERSHELL_IMAGE override missing locally
- **WHEN** `HULL_POWERSHELL_IMAGE` names an image that does not exist in `podman`
- **THEN** the reference check exits non-zero before attempting any network download or image build

#### Scenario: Toolchain image carries wrong PSScriptAnalyzer version
- **WHEN** the selected PowerShell image does not contain the exact pinned `PSScriptAnalyzer` version
- **THEN** `Import-Module PSScriptAnalyzer -RequiredVersion <pinned>` fails closed and the reference check exits non-zero

#### Scenario: Windows PowerShell 5.1 validation
- **WHEN** a reference tag changes the shim, the bootstrap or the Windows entry
- **THEN** the validation log records the Windows host check of that tag on Windows PowerShell 5.1

### Requirement: Shared bootstrap tests
The bootstrap SHALL be tested by shared Linux tests that run it with a fake `wslpath` and a fake managed command. They SHALL cover argument decoding, working-directory translation and refusals, the missing installation and the entry-directory overlap.

#### Scenario: Bootstrap regression
- **WHEN** a change to the bootstrap drops empty arguments
- **THEN** the shared bootstrap tests fail on Linux without Windows

### Requirement: Agent-neutral macOS launcher
The shared launcher SHALL include a macOS entry path and guest bootstrap sourced from the reference. Wrapper identity and forwarding rules SHALL come from the agent profile and shared contracts. Setup SHALL package every guest-side file required by the bootstrap in the protected release.

#### Scenario: Comparing reference and wrapper launchers
- **WHEN** a sibling adopts the macOS launcher from a reference tag
- **THEN** the shared files match the tag byte for byte and contain no agent identifiers
- **AND** the adoption checklist names the thin entry update and the macOS validation steps

#### Scenario: Subsequent launch from another project
- **WHEN** a managed macOS session launches from a different project after setup
- **THEN** the guest bootstrap and Linux launcher are loaded from the protected release

### Requirement: Static agent help text
This wrapper SHALL keep the help of its agent-specific variables as static LF/ASCII text in `agent/help.txt`. `tools/render_docs.py --tag hull-ref-13` SHALL render that text into `help/main.txt`, which the Linux, macOS and Windows entries print unchanged in `--hull-help`.

#### Scenario: Agent help on every platform
- **WHEN** a wrapper's `agent/help.txt` documents its agent-specific variables
- **THEN** all three entries print that text after the common variables in `--hull-help`

#### Scenario: Rendered help is stale
- **WHEN** `agent/help.txt` changes without rerunning `render_docs.py`
- **THEN** the `--check` render validation fails naming the stale help file

### Requirement: Analyzer pin follows the powershell toolchain kit
The wrapper's shared CI workflow SHALL pin the PSScriptAnalyzer version and package hash of the reference check in `hull-core`, and that version SHALL equal the analyzer version that the `powershell` toolchain kit ships. The workflow SHALL be copied unchanged from the adopted reference tag; the reference's host unit test enforces both rules, so a new pin reaches this wrapper only through a new reference tag.

#### Scenario: Pins agree with the kit
- **WHEN** the wrapper adopts a reference tag
- **THEN** its `.github/workflows/ci.yml` names the same PSScriptAnalyzer version and package hash as the reference check at that tag
- **AND** the reference check, run on this checkout in a session with the kit's image registered, imports the pinned analyzer and checks the files

#### Scenario: Kit ships a different analyzer
- **WHEN** the `powershell` toolchain kit ships a PSScriptAnalyzer version other than the pin
- **THEN** the reference's host unit test fails naming both versions, and this wrapper keeps the adopted pin until it adopts a reference tag that changes it

### Requirement: Guest storage in the shared core
The core SHALL keep project cache keying (including linked Git worktrees, without running `git`), guest scratch setup, mount depth sorting and crash reconciliation in Bash and GNU coreutils. Every session SHALL export `HULL_CACHE_DIR=/hull-cache` and `HULL_SCRATCH_DIR=/hull-scratch`, and `--hull-help` SHALL list `HULL_SLATE_AGENTS_DIR` among the common variables.

#### Scenario: Project cache and scratch without host Python
- **WHEN** an unrestricted session with `HULL_SLATE_TOOLCHAINS=0` launches in a linked Git worktree on a host without Python 3
- **THEN** `launcher/core.sh` resolves the verified main repository path, computes the SHA-256 project cache key, reconciles orphaned scratch directories, and mounts `/hull-cache`, `/hull-scratch`, `/hull-home/.cache/opencode` and `/hull-home/.local/share/opencode/log` using only Bash and GNU coreutils

#### Scenario: Common storage variables and global skills opt-in
- **WHEN** an OpenCode session starts or `--hull-help` runs
- **THEN** the session exports `HULL_CACHE_DIR=/hull-cache` and `HULL_SCRATCH_DIR=/hull-scratch`
- **AND** `--hull-help` lists `HULL_SLATE_AGENTS_DIR` in the common variables section
