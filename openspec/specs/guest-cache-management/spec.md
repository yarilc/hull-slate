# guest-cache-management Specification

## Purpose

Lets operators inspect disk usage and manually prune Hull-managed native Linux guest storage (`projects`, `mirror`, orphaned `scratch`, and retained `netlog`) safely without affecting live sessions or container images.

## Requirements

### Requirement: Host cache management command dispatch
Every wrapper SHALL accept `--hull-cache` as its first argument to invoke the shared host guest-storage management command without starting a session or container. Passing `--hull-cache` in any later position SHALL fail with usage guidance. Subcommands SHALL be `list`, `prune`, and `help` (or `--help`), and invalid invocations SHALL exit non-zero naming `--hull-cache` usage and `help`.

#### Scenario: Management command runs only as first argument
- **WHEN** the operator invokes `<wrapper> --hull-shell --hull-cache list`
- **THEN** the launcher exits non-zero stating that `--hull-cache` must be the first argument and starts no session

#### Scenario: Unknown subcommand reports usage pointing to help
- **WHEN** the operator invokes `<wrapper> --hull-cache bogus`
- **THEN** the command exits non-zero with its usage line referencing `help`

#### Scenario: Command runs in the guest on macOS and Windows
- **WHEN** the operator invokes `<wrapper> --hull-cache list` through the macOS or Windows Podman Machine entry from a shared project directory
- **THEN** the entry acquires the machine lease, runs `--hull-cache list` against the native Linux guest storage inside the dedicated machine, prints the guest usage report, and releases the lease on exit

### Requirement: Read-only guest storage usage listing
`--hull-cache list [--json]` SHALL report disk usage across all four Hull-managed guest buckets: project caches (`hull/projects`), trusted mirror cache (`hull/mirror`), guest scratch (`hull/scratch`), and the invoking wrapper's retained `netlog`. It SHALL identify the current project, active sessions, orphaned projects whose recorded workspace no longer exists, and total bytes, without creating or mutating any file or directory.

#### Scenario: Human-readable listing shows all four buckets and totals
- **WHEN** guest storage contains project caches (including the current project, an active project, and an orphaned project whose workspace was deleted), trusted mirror entries, an orphaned scratch directory, and retained `netlog` files, and the operator runs `--hull-cache list`
- **THEN** the output reports per-bucket usage and totals, marks the current, active, and orphaned project states, reports live and expired mirror counts with configured bounds, reports live vs orphaned scratch sessions, and reports retained `netlog` count and bytes
- **AND** no directories, metadata files, or lock files are created or modified

#### Scenario: Machine-readable JSON output
- **WHEN** the operator runs `--hull-cache list --json`
- **THEN** stdout contains one valid JSON object with schema version `1`, the current project key, structured `projects`, `mirror`, `scratch`, and `netlog` records, and grand total bytes

#### Scenario: Empty or absent guest storage succeeds cleanly
- **WHEN** none of the four Hull guest storage roots exist yet and the operator runs `--hull-cache list` or `--hull-cache list --json`
- **THEN** the command exits 0 reporting zero usage across all buckets without creating any missing root directory

### Requirement: Explicit-target manual pruning
`--hull-cache prune` SHALL run only manually and require at least one target (`--project`, `--all-projects`, `--orphaned`, `--mirror`, `--scratch`, `--netlog`, `--all`) or `--older-than <days>` (positive integer days, defaulting to `--all-projects` alone). Bare `prune` and contradictory target combinations SHALL fail closed. `--dry-run` SHALL preview removals without mutating storage, `--json` SHALL emit a structured summary, and pruning SHALL never invoke `podman` or remove container images.

#### Scenario: Bare prune fails closed
- **WHEN** the operator runs `--hull-cache prune` without any target selector or `--older-than`
- **THEN** the command exits non-zero with usage guidance mentioning `help` and deletes nothing

#### Scenario: Contradictory target flags refused
- **WHEN** the operator runs `--hull-cache prune --all --project` or `--hull-cache prune --older-than 0`
- **THEN** the command exits non-zero with an error message before touching any storage

#### Scenario: Dry-run reports eligible removals without mutating storage
- **WHEN** the operator runs `--hull-cache prune --all --dry-run` (or with `--json`)
- **THEN** the command exits 0, lists every eligible target and estimated reclaimed bytes, and leaves all project caches, mirror entries, scratch directories, and retained logs intact on disk

#### Scenario: Targeted project, orphan, and age-based pruning
- **WHEN** the operator runs `--hull-cache prune --project`, `--hull-cache prune --orphaned`, or `--hull-cache prune --older-than 30`
- **THEN** `--project` removes only the current project's inactive cache scopes, `--orphaned` removes only inactive project caches whose recorded `.project` workspace path no longer exists (preserving caches with missing metadata), and `--older-than 30` removes only inactive project caches unused for more than 30 days

#### Scenario: Mirror, scratch, and netlog pruning respect explicit scoping and age
- **WHEN** the operator runs `--hull-cache prune --mirror`, `--hull-cache prune --mirror --older-than 7`, `--hull-cache prune --scratch`, or `--hull-cache prune --netlog` (optionally scoped with `--project` or `--older-than <days>`)
- **THEN** `--mirror` removes all cached mirror objects (or only expired/corrupt/unlocked partials and entries older than 7 days when `--older-than 7` is given), `--scratch` removes only dead same-namespace orphaned scratch directories, and `--netlog` removes only retained `*.jsonl` logs matching any `--project`/`--older-than` filter without touching Podman images or layers

### Requirement: Active-session and concurrency protection during pruning
Pruning SHALL never delete storage in use by a live session. It SHALL skip any `hull/scratch/session.*` directory whose `owner` names a live launcher in the same PID namespace or belongs to a foreign PID namespace, skip any `hull/projects/<hash>/<scope>` referenced by a live or foreign-namespace session's `cache-ref`, coordinate `hull/mirror` pruning through `.gc.lock` without unlinking `flock`-held `.partial-*` files, and preserve `netlog` `active/` pointers and live session logs.

#### Scenario: Active project cache is skipped during prune
- **WHEN** session A is actively running in project A (with a live `owner` and `cache-ref` in `hull/scratch/session.<token>/`) and the operator runs `--hull-cache prune --project` or `--hull-cache prune --all`
- **THEN** project A's active cache scope and session A's scratch directory are skipped and reported as active
- **AND** inactive caches of other projects (under `--all`) are still pruned cleanly

#### Scenario: Foreign-namespace session scratch and cache references are preserved
- **WHEN** a `hull/scratch/session.<token>` directory records an `owner` from a different PID namespace
- **THEN** `--hull-cache prune --scratch` and `--hull-cache prune --all` leave that scratch directory and any project/scope named in its `cache-ref` untouched

#### Scenario: Mirror prune coordinates with active proxy writes
- **WHEN** an active egress proxy holds a `flock` on a `.partial-*` file or holds `.gc.lock` inside `hull/mirror` during `--hull-cache prune --mirror`
- **THEN** pruning does not unlink the locked `.partial-*` file, respects `.gc.lock` (failing with an actionable busy message if the lock cannot be acquired), and leaves concurrent proxy reads/writes intact

#### Scenario: Active netlog pointers and live session logs are preserved
- **WHEN** a mirror or provider session is running with an active pointer under `netlog/<project-hash>/active/` and the operator runs `--hull-cache prune --netlog`
- **THEN** retained historical `*.jsonl` files are removed while the `active/` directory, active pointer file, and live session log remain intact

### Requirement: Native guest storage, symlink, and root-label safety
Before inspecting or pruning `hull/projects`, `hull/mirror`, or `hull/scratch`, `--hull-cache` SHALL verify native Linux guest storage (refusing host shares `virtiofs`, `drvfs`, `9p`, `vboxsf`, `fuse.osxfs`) and that existing roots are caller-owned, private (`0700`), and symlink-free. Accounting and deletion SHALL never follow symlinks, SHALL unlink cache symlinks without touching targets, and SHALL preserve top-level roots and SELinux labels.

#### Scenario: Host-share cache or scratch root is refused
- **WHEN** `XDG_CACHE_HOME` or `XDG_STATE_HOME` resolves onto a host share (`virtiofs`, `drvfs`, `9p`, `vboxsf`, or `fuse.osxfs`) and the operator runs `--hull-cache list` or `--hull-cache prune --all`
- **THEN** the command fails with status 1 naming the non-native path and deletes nothing

#### Scenario: Symlink inside project cache never escapes deletion or accounting
- **WHEN** an agent-writable project cache directory contains a symbolic link pointing to a file or directory outside the cache (such as a workspace or host config file) and the operator runs `--hull-cache list` and `--hull-cache prune --project`
- **THEN** `list` does not follow the symlink for size accounting
- **AND** `prune` removes the symlink itself without deleting or modifying the symlink target

#### Scenario: Symlinked or non-private managed root is refused
- **WHEN** `~/.cache/hull`, `~/.cache/hull/projects`, `~/.cache/hull/mirror`, or `~/.local/state/hull/scratch` is a symbolic link or grants group/other permissions
- **THEN** `--hull-cache` fails with status 1 naming the unsafe path without repairing permissions or deleting anything

#### Scenario: Pruning preserves managed root directories and SELinux labels
- **WHEN** `--hull-cache prune --all` removes all inactive project caches, mirror entries, orphaned scratch, and retained logs
- **THEN** the existing top-level directories `hull/projects`, `hull/mirror`, `hull/scratch`, and `netlog` remain in place with their `0700` mode and existing SELinux labels intact
