# Spec Delta

## MODIFIED Requirements

### Requirement: OpenCode agent launcher part
`agent/launcher.sh` SHALL hold OpenCode's profile data for the core, consistent with `agent/profile.json` and `agent/policies/default.json`, declaring the single `opencode` policy profile. Its hooks SHALL be `agent_validate`, `agent_mounts`, `agent_environment`, `agent_command_args` and `agent_approval_bypass`; the removed `agent_help` hook SHALL NOT return. OpenCode's static help text lives in `agent/help.txt`.

#### Scenario: Profile and launcher part disagree
- **WHEN** `agent/launcher.sh` and `agent/profile.json` or the default policy declare different values for the same property
- **THEN** the shared alignment test fails naming the property

#### Scenario: Credential entries
- **WHEN** the alignment test reads `AGENT_CREDENTIALS`
- **THEN** it lists `opencode=` (no single fixed credential variable, so no provider API key is reserved by another profile)

#### Scenario: Help documents the agent variables
- **WHEN** `--hull-help` runs without Podman
- **THEN** after the common variables it prints the LF/ASCII text of `agent/help.txt`, listing `HULL_SLATE_YOLO`, `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, authentication via `hull-slate auth login` or `HULL_SLATE_ENV_VARS`, a pointer to `docs/providers.md`, and the OpenCode v2 native and restricted environment variables, without running agent code

#### Scenario: Leftover help hook
- **WHEN** `agent/launcher.sh` still defines `agent_help`
- **THEN** the shared alignment check fails and names `agent/help.txt` as the place for its text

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

## ADDED Requirements

### Requirement: Static agent help text
This wrapper SHALL keep the help of its agent-specific variables as static LF/ASCII text in `agent/help.txt`. `tools/render_docs.py --tag hull-ref-13` SHALL render that text into `help/main.txt`, which the Linux, macOS and Windows entries print unchanged in `--hull-help`.

#### Scenario: Agent help on every platform
- **WHEN** a wrapper's `agent/help.txt` documents its agent-specific variables
- **THEN** all three entries print that text after the common variables in `--hull-help`

#### Scenario: Rendered help is stale
- **WHEN** `agent/help.txt` changes without rerunning `render_docs.py`
- **THEN** the `--check` render validation fails naming the stale help file
