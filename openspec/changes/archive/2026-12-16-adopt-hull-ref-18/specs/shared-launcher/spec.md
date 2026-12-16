# Spec Delta

## ADDED Requirements

### Requirement: Guest storage in the shared core
The core SHALL keep project cache keying (including linked Git worktrees, without running `git`), guest scratch setup, mount depth sorting and crash reconciliation in Bash and GNU coreutils. Every session SHALL export `HULL_CACHE_DIR=/hull-cache` and `HULL_SCRATCH_DIR=/hull-scratch`, and `--hull-help` SHALL list `HULL_SLATE_AGENTS_DIR` among the common variables.

#### Scenario: Project cache and scratch without host Python
- **WHEN** an unrestricted session with `HULL_SLATE_TOOLCHAINS=0` launches in a linked Git worktree on a host without Python 3
- **THEN** `launcher/core.sh` resolves the verified main repository path, computes the SHA-256 project cache key, reconciles orphaned scratch directories, and mounts `/hull-cache`, `/hull-scratch`, `/hull-home/.cache/opencode` and `/hull-home/.local/share/opencode/log` using only Bash and GNU coreutils

#### Scenario: Common storage variables and global skills opt-in
- **WHEN** an OpenCode session starts or `--hull-help` runs
- **THEN** the session exports `HULL_CACHE_DIR=/hull-cache` and `HULL_SCRATCH_DIR=/hull-scratch`
- **AND** `--hull-help` lists `HULL_SLATE_AGENTS_DIR` in the common variables section

## MODIFIED Requirements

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
