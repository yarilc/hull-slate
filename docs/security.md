<!-- Generated from hull-core docs/templates/security.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Security, Mounts & Budgets

This guide summarizes the filesystem, identity, hardening, resource-budget, and SELinux/AppArmor boundaries of `hull-slate`. For the formal network contract and measured evidence, see [docs/network-contract.md](network-contract.md) and [docs/validation.md](validation.md).

## Isolation Model

`hull-slate` separates four distinct controls:

1. **Filesystem isolation:** read-only container root filesystem; only the current workspace (or worktree parent) and selected private state directories are mounted writable.
2. **Network egress enforcement:** restricted modes (`offline`, `mirror`, and `provider`) run a protected static bootstrap applying Landlock ABI >= 3 filesystem rules, an additive seccomp filter, and private network, PID, and IPC namespaces. New Unix sockets, VSOCK, `io_uring`, and `pidfd_getfd` are blocked; only fixed-peer connected Unix pairs, pipes, and own loopback remain.
3. **No host Podman socket:** sessions never receive the host Podman API (`HULL_SLATE_PODMAN=1` is refused). Every session has an isolated session engine for container tests, unless it is started with `HULL_SLATE_ENGINE=0`; a session with an engine sees the host's `/sys` read-only ([docs/toolchains.md](toolchains.md#container-tests--session-container-engine)).
4. **Internal application sandboxing (such as `bwrap`):** separate from outer container isolation; binary presence or exit status `0` alone does not prove an internal sandbox operation succeeded (see [docs/validation.md](validation.md)).

## Workspace & Git Worktrees

The container uses `--userns=keep-id` with your UID/GID so files created in the workspace keep caller ownership. By default, the current directory is mounted read/write at the exact same absolute path.

### Using `--hull-git-worktree`

When a Git worktree's shared metadata and sibling worktrees live in its parent directory, launch from the worktree root:

```bash
cd /path/to/root/main
hull-slate --hull-git-worktree
hull-slate --hull-git-worktree --hull-shell
```

- `/path/to/root` is mounted read/write at `/path/to/root`, while the session starts in `/path/to/root/main`.
- **Direct parent only:** the wrapper mounts the immediate parent of the physical current directory and does **not** search for a Git root (launching from `/path/to/root/main/src` mounts `/path/to/root/main`).
- **Scope & limits:** sibling worktrees and other files under `/path/to/root` become writable; Git metadata referenced outside that parent is not exposed; sensitive parents (such as `$HOME`) are refused.

## State, Identity & Mounts

- **Shared state (default):** `~/.config/opencode` (override with `HULL_SLATE_CONFIG_DIR`) is mounted read/write at `/hull-home/.config/opencode`. Additional shared directories: `~/.local/share/opencode` (`/hull-home/.local/share/opencode`), `~/.local/state/opencode` (`/hull-home/.local/state/opencode`) — required to be caller-owned and private (`0700`).
- **Ephemeral home, guest scratch & tmpfs:** in shared and read-only state modes, the rest of `/hull-home` is backed by a fresh per-session native Linux guest scratch directory (removed on exit and crash-reconciled); `/tmp` (128 MiB), `/run` (32 MiB), and `/var/tmp` (64 MiB) remain bounded RAM-backed `tmpfs` mounts. `/tmp` and the ephemeral home allow execution for native runtime components, while `/var/tmp` and `/run` remain `noexec`.
- **Profile guest cache directories:** `/hull-home/.cache/opencode` (`exec`) — isolated per project and state scope on native Linux guest storage (substituted with scratch under `HULL_SLATE_READONLY_STATE=1`).
- **Profile guest scratch directories:** `/hull-home/.local/share/opencode/log` (`noexec`) — ephemeral per-session native Linux guest scratch removed on exit.
- **Application approval bypass:** `HULL_SLATE_YOLO` controls only `opencode`'s internal prompts and never relaxes container capabilities, mounts, resource budgets, or network restrictions.

- **Secrets mask:** every session mounts an empty read-only tmpfs at `/run/secrets`, preventing RHEL/Rocky `mounts.conf` subscription secrets from appearing inside the container.
- **Device & IPC mounts:** Podman provides `/dev` and `/dev/pts` (for interactive PTYs such as `script`/`tmux`) and an empty read-only `/dev/shm`. No full host home, SSH agent, desktop bus, or keyring is mounted.
- **Read-only state:** set `HULL_SLATE_READONLY_STATE=1` (`1`/`true`/`yes`) to mount existing configuration and shared directories read-only without creating anything. In read-only state mode, `/hull-cache` and any declared profile `cache_dirs` substitute fresh per-session guest scratch instead of exposing or mutating the persistent project cache, missing child scratch mountpoints inside read-only parents are skipped cleanly with a notice, and the trusted mirror cache (`~/.cache/hull/mirror/`) is never created (mounted `/cache:ro` in the egress proxy only if it already exists and passes validation).
- **Global skills opt-in:** set exact `HULL_SLATE_AGENTS_DIR=1` to mount operator-managed global skills strictly read-only at `/hull-home/.agents:ro,nosuid,nodev` from `${HOME}/.config/hull/shared/.agents` on Podman Machine hosts or `$HOME/.agents` on native Linux. Any other value leaves it unmounted. When enabled, a missing, inaccessible, or Windows-sandbox-symlink source stops launch before any engine query without creating the directory.

### Four-class storage model & anti-cache-poisoning isolation

Every session separates storage into four explicit classes so host I/O stays minimal, RAM-backed `tmpfs` stays small, and agent-writable caches cannot poison unrelated projects:

| Class | Backing storage | Container mounts / env | Lifetime & isolation |
| --- | --- | --- | --- |
| **Persistent** | Host (`~/.config/hull/` on Podman Machine, native home on Linux) | Workspace, wrapper config/isolated home, shared dirs, toolchain state, read-only `/hull-home/.agents` | Survives session exit and VM recreation; protected host control dirs (`shared/acl/`, `shared/mirrors/`, `shared/toolchains/`, `shared/.agents`) stay excluded from writable state mounts |
| **Cache** | Native Linux guest (`${XDG_CACHE_HOME:-$HOME/.cache}/hull/projects/<project-hash>/<state-scope>/`, trusted proxy mirror cache `${XDG_CACHE_HOME:-$HOME/.cache}/hull/mirror/`, plus `~/.local/share/hull-toolchains/`) | `/toolchains` (`ro,nosuid,nodev`), `/hull-cache` (`HULL_CACHE_DIR=/hull-cache`, `rw,nosuid,nodev,noexec`), isolated `/hull-home/.cache` and `/hull-home/.npm` (`noexec`), optional profile `cache_dirs`; egress proxy only: `/cache` (`rw,nosuid,nodev,noexec`, or `ro` under `READONLY_STATE=1`) | Survives session exit; cleared on VM recreation; host shares (`virtiofs`, `drvfs`, `9p`, `vboxsf`, `fuse.osxfs`) are refused. Agent-writable caches are keyed by `sha256(canonical_project_path)` (verified linked Git worktrees resolve to their main repo without executing `git`) and state scope (`shared` vs `isolated-<sha256(state_dir)>`) so different projects and isolated profiles never share writable caches. The trusted mirror cache (`2 GiB` / `128 MiB` object / `4096` entries / `7d` TTL, keyed by profile revision and CA digest) is mounted exclusively in the egress proxy and is never accessible to the agent or session container engine |
| **Scratch** | Native Linux guest (`${XDG_STATE_HOME:-$HOME/.local/state}/hull/scratch/session.<token>/`) | `/hull-scratch` (`HULL_SCRATCH_DIR=/hull-scratch`, `rw,nosuid,nodev`), ephemeral `/hull-home` (shared/read-only modes), optional profile `scratch_dirs` (`noexec`), non-egress session staging | Private (`0700`) per session, removed on exit, and crash-reconciled on the next launch (reclaiming dead same-PID-namespace launchers while preserving live and foreign-namespace sessions). `/hull-scratch` permits executing ephemeral build/test binaries off the workspace (warning if its backing filesystem inherits `noexec`), while Landlock still denies Unix socket creation outside `tmpfs` |
| **Memory** | Kernel `tmpfs` | `/tmp` (`128m`), `/var/tmp` (`64m`, `noexec`), `/run` (`32m`, `noexec`), `/dev/shm` (`ro`), `/run/secrets` (`ro`) | Private per session, RAM-backed; `TMPDIR` remains on `/tmp` so tools needing Unix sockets stay inside Landlock's permitted `tmpfs` hierarchy |

Home and nested bind mounts are stably sorted by ascending container target depth before container creation so parent binds never shadow deeper cache, scratch, or state sub-mounts.

#### Guest storage inspection & manual pruning (`--hull-cache`)

Run `hull-slate --hull-cache list [--json]` to inspect read-only disk usage across all four Hull-managed guest buckets (`projects`, `mirror`, `scratch`, and the wrapper's retained `netlog`), and `hull-slate --hull-cache prune <targets...> [--older-than <days>] [--dry-run] [--json]` to reclaim space manually without touching Podman images, layers, or builder cache:

- **Launcher-only metadata outside container mounts:** writable sessions atomically record `0600` non-secret breadcrumbs outside every container mount (`hull/projects/<hash>/.project` and `hull/scratch/session.<token>/cache-ref`, omitted under `HULL_SLATE_READONLY_STATE=1`) so `--hull-cache` identifies project paths, age, deleted workspaces (`--orphaned`), and live sessions without exposing metadata to or trusting data from the container.
- **Fail-closed & active-session safety:** bare `--hull-cache prune` fails with usage guidance; every prune requires explicit target flags (`--project`, `--all-projects`, `--orphaned`, `--mirror`, `--scratch`, `--netlog`, `--all`) or `--older-than <days>`. Active sessions (live or foreign-PID-namespace `scratch` and their `cache-ref` project scopes), locked mirror `.partial-*` writes (coordinated via `.gc.lock`), and `netlog` `active/` pointers are always preserved.
- **Symlink, read-only cache, and SELinux safety:** `--hull-cache` refuses host shares (`virtiofs`, `drvfs`, `9p`, `vboxsf`, `fuse.osxfs`) and symlinked or non-private roots, never follows symlinks during accounting or `dir_fd` deletion, handles read-only tool caches (such as `0555`/`0444` Go module directories), and preserves top-level root directories (`hull/projects`, `hull/mirror`, `hull/scratch`, `netlog`) along with their `0700` permissions and SELinux labels.

### Optional isolated home

Set `HULL_SLATE_STATE_DIR` (with `HULL_SLATE_CONFIG_DIR` unset) to mount a dedicated writable private home at `/hull-home` instead of the shared host directories:

```bash
unset HULL_SLATE_CONFIG_DIR
HULL_SLATE_STATE_DIR="$HOME/.local/share/hull-slate/home" hull-slate
```

The isolated home must be caller-owned, private (`0700` on native storage and macOS `virtiofs`, or user-only Windows NTFS ACLs inside `%USERPROFILE%\.config\hull` on Windows; the wrapper never runs recursive `chmod` or silent ACL repair), free of escaping symlinks, and outside the workspace (and worktree parent). In writable isolated mode, the launcher overlays `/hull-home/.cache` and `/hull-home/.npm` with `noexec` project- and state-scoped guest cache directories so general caches stay off host storage. Unset `HULL_SLATE_STATE_DIR` to return to shared state; the dedicated directory stays on disk.

### Host persistence & explicit migration on Podman Machine hosts

On macOS and Windows Podman Machine hosts, user-owned persistent data defaults to `${HOME}/.config/hull/` on the host (`~/.config/hull/` on macOS, `%USERPROFILE%\.config\hull\` on Windows): `<wrapper>/config/` (shared state), `<wrapper>/state/` (isolated home), `<wrapper>/preferences.json` (portable non-secret setup defaults), `shared/<relative>` (profile shared directories), `shared/.config/hull-toolchain-state/` (toolchain state), `shared/mirrors/` (mirror profiles), `shared/acl/` (project ACLs), `shared/toolchains/` (saved recipe JSONs), and optional read-only `shared/.agents` (`HULL_SLATE_AGENTS_DIR=1`). Managed releases, egress runtime sockets, container images, extracted toolchain binaries/OCI stores, project-isolated guest caches (`~/.cache/hull/projects/`), the trusted proxy-only mirror cache (`~/.cache/hull/mirror/`), and per-session guest scratch (`~/.local/state/hull/scratch/`) remain on native Linux guest storage inside the machine (host shares are refused for guest cache and scratch roots).

The wrapper never copies or merges credentials automatically. To migrate legacy guest-local credentials into host storage, stop all sessions, copy only the desired files from inside the machine into `${HOME}/.config/hull/hull-slate/config/` (verifying `chmod 700` on macOS or user-only NTFS ACLs on Windows), and rerun `--hull-setup`.

## Project ACLs & Traffic Log

Project egress ACLs ([docs/mirrors.md](mirrors.md#project-egress-acls-mirror--provider-modes)) are the least-privilege alternative to `unrestricted` mode: read ACLs for a few read-only web locations, and tunnel grants for one exact host at a time:

- **Host-only grants:** ACLs live in a private host store outside every session-writable mount, keyed by the canonical project path; no workspace file can create or widen them, and a linked Git worktree only inherits its main repository's ACLs when that repository names the worktree back.
- **Read-only enforcement in the trusted proxy:** only bodyless `GET`/`HEAD` under an exact HTTPS host, port and segment-bounded prefix, with no query string; redirects must stay inside the active ACLs. Direct HTTPS from the session stays denied, and no TLS is intercepted.
- **Residual channel:** the approved host sees each path and its timing, and a path can carry data, for example `/<owner>/<repo>/<secret>`. The prefix bounds this channel to hosts you chose; it is documented, not removed.
- **Tunnel grants are full access to one host:** `--hull-acl add --tunnel <host>` lets the session open CONNECT tunnels to `<host>:443` through the trusted proxy, with the provider tunnel checks (exact destination, TLS server-name binding including a retried ClientHello, ECH and non-TLS rejection, trusted DNS, special-address denial, no LAN exception). It is a destination boundary only: the session gets a two-way channel to everything the host serves, methods, paths and bodies are not inspected, client credentials are not removed, and the host and the services it carries can receive session data. On a multi-tenant host such as `github.com` that includes any account, even one named by a prompt injection. Encrypted HTTP Host, shared services and domain fronting with a matching server name stay out of reach of the proxy, as for provider tunnels.
- **Mirror sessions run the CONNECT frontend:** every mirror-enabled session gets the proxy variables. Without tunnel grants the allowlist is empty, so each CONNECT is denied and recorded; offline sessions keep no external channel.
- **Traffic log:** the trusted proxy records mirror, ACL and provider traffic in a log the session cannot write; paths appear only for allowed reads after normalization, tunnels carry the ID of the tunnel grant that admitted them, and denial records keep only the destination, port, session and reason. Retained logs reveal the project's reading history on the host, so they stay private (`0600`) and bounded to 10 sessions per project. `--hull-netlog --denied` groups the denials and prints the tunnel grant commands that would admit them; it never adds a grant.

## Hardening, Budgets & Lifetime

Every container in every network mode drops all Linux capabilities (`--cap-drop=all`) and enables `--security-opt=no-new-privileges`.

| Variable | Default | Accepted values |
| --- | --- | --- |
| `HULL_SLATE_MEMORY_LIMIT` | `6g` | Positive integer with unit `k`, `m`, or `g` |
| `HULL_SLATE_CPU_LIMIT` | `4` | Positive number of CPUs (up to 3 decimals) |
| `HULL_SLATE_PIDS_LIMIT` | `1024` | Positive integer up to `4194304` |
| `HULL_SLATE_RUN_TIMEOUT` | `0` (disabled) | Whole seconds of container lifetime |

- **Strict validation and qualification:** budgets must use an accepted value from the table. `--hull-setup` saves your chosen values. A restricted managed launch qualifies an exported override before starting the application when current evidence is missing.
- **Storage note:** memory/CPU/process budgets and tmpfs sizes do **not** limit workspace, persistent state, or native guest cache/scratch disk growth.
- **Cgroup controller delegation:** the launcher inspects `podman info --format '{{.Host.CgroupControllers}}'` and `'{{.Host.CgroupManager}}'`. A budget whose controller is not delegated (or any cgroup budget under `cgroupfs`, such as Windows Podman Machine) is not requested and is announced with a notice. Delegated budgets are verified strictly on every launch, smoke check, and qualification (`memory.max`, `pids.max`, `cpu.max`).
- **Process rlimit fallback:** when the `pids` controller is unavailable and the engine runs kernel >= 5.14 (`podman info --format '{{.Host.Kernel}}'`), the container's first process sets a per-session process rlimit (`{ ulimit -u N 2>/dev/null || ulimit -p N; } && exec ...`) inside its own user namespace (never `--ulimit nproc`, which would count across all containers of the user). Usable process count is slightly below `N` because startup/init tasks count against it; the session cannot raise it; host `podman exec` probes are exempt; memory and CPU budgets have **no** fallback.
- **Lifetime expiration:** when `HULL_SLATE_RUN_TIMEOUT` expires, Podman stops the container, the wrapper prints `session lifetime limit reached`, cleans up owned resources within its shutdown budget, and returns the engine exit status.

## Sensitive Workspace Roots

Launch stops before any engine query if the physical workspace mount (or worktree parent) is:
- `/`, your physical home directory, `/home`, `/root`, `/etc`, `/usr`, `/var`, `/bin`, `/sbin`, `/lib`, `/lib64`, `/boot`, `/opt`, `/srv`, `/mnt`, `/media`, `/proc`, `/sys`, `/dev`, `/run`, `/tmp`, or a WSL drive root (`/mnt/c`, etc.);
- on WSL drive mounts (case-insensitive): `/mnt/<drive>/Users`, `/mnt/<drive>/Users/<name>`, its `Documents`, `OneDrive` (or `OneDrive - <org>`) and `OneDrive/Documents`, anything under `AppData`, `/mnt/<drive>/Windows`, `/mnt/<drive>/Program Files`, `/mnt/<drive>/Program Files (x86)`, or `/mnt/<drive>/ProgramData`.

Projects nested below those directories (such as `/mnt/c/Users/me/projects/app`) are accepted. Set exact `HULL_SLATE_ALLOW_UNSAFE_WORKSPACE=1` only to override this check with a warning (it relaxes nothing else).

## SELinux & AppArmor

Standard OCI seccomp, SELinux, and AppArmor policies stay in force; workspaces are never auto-relabeled (`:z` is never used).

- On SELinux-enabled engines, `--hull-setup` labels wrapper state directories, the toolchain library, existing toolchain state subdirectories (`<shared_dirs_base>/.config/hull-toolchain-state/*`), and any existing guest cache roots (`${XDG_CACHE_HOME:-$HOME/.cache}/hull/projects` and `${XDG_CACHE_HOME:-$HOME/.cache}/hull/mirror`) with `container_file_t:s0` after consent. Agent-exclusive guest scratch mounts (`/hull-scratch`, ephemeral `/hull-home`, profile `scratch_dirs`, and `READONLY_STATE=1` scratch caches) and qualification probe caches use private `:Z` labels, while shared project caches and the trusted mirror cache use `container_file_t:s0`. Launches and `--hull-toolchain add` label newly created empty directories, private session directories, and staged `0400` CA bundle copies (never relabeling your host CA file or existing directories).
- An existing state directory, project cache directory, trusted mirror cache directory, opted-in `.agents` directory, or toolchain library missing a container label (for example after `restorecon -F`) stops startup with exact recovery steps (`--hull-setup` or `chcon -R -t container_file_t -l s0`, run inside `podman machine ssh` on macOS).
- **Untested enforcement:** tools stored in the toolchain library and nested `systemd` containers remain untested under enforcing SELinux or AppArmor; profile added tools on enforcing hosts.

## Included Tools & Image Pinning

The runtime image bundles Bash, Node.js and npm from the base image, Python 3, Bubblewrap (`bwrap`), the Podman client, Git, `rg`, `nano`, `jq`, and archive utilities, installed from verified HTTPS sources over a digest-pinned base image. Every npm package or agent CLI that the image installs comes from pinned inputs, and every session sets `EDITOR` and `VISUAL` to `nano`. Change pinned inputs only with `HULL_SLATE_MAINTENANCE=1` and rerun setup or qualification.
