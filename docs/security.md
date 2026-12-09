<!-- Generated from hull-core docs/templates/security.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Security, Mounts & Budgets

This guide summarizes the filesystem, identity, hardening, resource-budget, and SELinux/AppArmor boundaries of `hull-slate`. For the formal network contract and measured evidence, see [docs/network-contract.md](network-contract.md) and [docs/validation.md](validation.md).

## Isolation Model

`hull-slate` separates four distinct controls:

1. **Filesystem isolation:** read-only container root filesystem; only the current workspace (or worktree parent) and selected private state directories are mounted writable.
2. **Network egress enforcement:** restricted modes (`offline`, `mirror`, and `provider`) run a protected static bootstrap applying Landlock ABI >= 3 filesystem rules, an additive seccomp filter, and private network, PID, and IPC namespaces. New Unix sockets, VSOCK, `io_uring`, and `pidfd_getfd` are blocked; only fixed-peer connected Unix pairs, pipes, and own loopback remain.
3. **No host Podman socket:** sessions never receive the host Podman API (`HULL_SLATE_PODMAN=1` is refused). Container tests use an isolated session engine with image toolchains ([docs/toolchains.md](toolchains.md#container-tests--session-container-engine)).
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

- **Shared state (default):** `~/.config/opencode` (override with `HULL_SLATE_CONFIG_DIR`) is mounted read/write at `/hull-home/.config/opencode`. Additional shared directories: `~/.local/share/opencode` (`/hull-home/.local/share/opencode`), `~/.cache/opencode` (`/hull-home/.cache/opencode`), `~/.local/state/opencode` (`/hull-home/.local/state/opencode`) — required to be caller-owned and private (`0700`).
- **Ephemeral home & tmpfs:** the rest of `/hull-home` is a 512 MiB ephemeral tmpfs; `/tmp` (512 MiB), `/run` (32 MiB), and `/var/tmp` (512 MiB) are bounded ephemeral tmpfs mounts. `/tmp` and the ephemeral home allow execution for native runtime components, while `/var/tmp` and `/run` remain `noexec`.
- **Application approval bypass:** `HULL_SLATE_YOLO` controls only `opencode`'s internal prompts and never relaxes container capabilities, mounts, resource budgets, or network restrictions.

- **Secrets mask:** every session mounts an empty read-only tmpfs at `/run/secrets`, preventing RHEL/Rocky `mounts.conf` subscription secrets from appearing inside the container.
- **Device & IPC mounts:** Podman provides `/dev` and `/dev/pts` (for interactive PTYs such as `script`/`tmux`) and an empty read-only `/dev/shm`. No full host home, SSH agent, desktop bus, or keyring is mounted.
- **Read-only state:** set `HULL_SLATE_READONLY_STATE=1` (`1`/`true`/`yes`) to mount existing configuration and shared directories read-only without creating anything.

### Optional isolated home

Set `HULL_SLATE_STATE_DIR` (with `HULL_SLATE_CONFIG_DIR` unset) to mount a dedicated writable private home at `/hull-home` instead of the shared host directories:

```bash
unset HULL_SLATE_CONFIG_DIR
HULL_SLATE_STATE_DIR="$HOME/.local/share/hull-slate/home" hull-slate
```

The isolated home must be caller-owned, private (`0700` on native storage and macOS `virtiofs`, or user-only Windows NTFS ACLs inside `%USERPROFILE%\.config\hull` on Windows; the wrapper never runs recursive `chmod` or silent ACL repair), free of escaping symlinks, and outside the workspace (and worktree parent). Unset `HULL_SLATE_STATE_DIR` to return to shared state; the dedicated directory stays on disk.

### Host persistence & explicit migration on Podman Machine hosts

On macOS and Windows Podman Machine hosts, user-owned state defaults to `${HOME}/.config/hull/` on the host (`~/.config/hull/` on macOS, `%USERPROFILE%\.config\hull\` on Windows): `<wrapper>/config/` (shared state), `<wrapper>/state/` (isolated home), `<wrapper>/preferences.json` (portable non-secret setup defaults), `shared/<relative>` (profile shared directories), `shared/.config/hull-toolchain-state/` (toolchain state), `shared/mirrors/` (mirror profiles), and `shared/toolchains/` (saved recipe JSONs). Managed releases, egress runtime sockets, container images, and extracted toolchain binaries/OCI stores remain on native Linux guest storage inside the machine.

The wrapper never copies or merges credentials automatically. To migrate legacy guest-local credentials into host storage, stop all sessions, copy only the desired files from inside the machine into `${HOME}/.config/hull/hull-slate/config/` (verifying `chmod 700` on macOS or user-only NTFS ACLs on Windows), and rerun `--hull-setup`.

## Project ACLs & Traffic Log

Project egress ACLs ([docs/mirrors.md](mirrors.md#project-egress-acls-mirror--provider-modes)) are the least-privilege alternative to `unrestricted` mode for a few read-only web locations:

- **Host-only grants:** ACLs live in a private host store outside every session-writable mount, keyed by the canonical project path; no workspace file can create or widen them, and a linked Git worktree only inherits its main repository's ACLs when that repository names the worktree back.
- **Read-only enforcement in the trusted proxy:** only bodyless `GET`/`HEAD` under an exact HTTPS host, port and segment-bounded prefix, with no query string; redirects must stay inside the active ACLs. Direct HTTPS from the session stays denied, and no TLS is intercepted.
- **Residual channel:** the approved host sees each path and its timing, and a path can carry data, for example `/<owner>/<repo>/<secret>`. The prefix bounds this channel to hosts you chose; it is documented, not removed.
- **Traffic log:** the trusted proxy records mirror, ACL and provider traffic in a log the session cannot write; paths appear only for allowed reads after normalization, and denial records keep only the destination, port, session and reason. Retained logs reveal the project's reading history on the host, so they stay private (`0600`) and bounded to 10 sessions per project.

## Hardening, Budgets & Lifetime

Every container in every network mode drops all Linux capabilities (`--cap-drop=all`) and enables `--security-opt=no-new-privileges`.

| Variable | Default | Accepted values |
| --- | --- | --- |
| `HULL_SLATE_MEMORY_LIMIT` | `6g` | Positive integer with unit `k`, `m`, or `g` |
| `HULL_SLATE_CPU_LIMIT` | `4` | Positive number of CPUs (up to 3 decimals) |
| `HULL_SLATE_PIDS_LIMIT` | `1024` | Positive integer up to `4194304` |
| `HULL_SLATE_RUN_TIMEOUT` | `0` (disabled) | Whole seconds of container lifetime |

- **Strict validation and qualification:** budgets must use an accepted value from the table. `--hull-setup` saves your chosen values. A restricted managed launch qualifies an exported override before starting the application when current evidence is missing.
- **Storage note:** memory/CPU/process budgets and tmpfs sizes do **not** limit workspace or persistent state disk growth.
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

- On SELinux-enabled engines, `--hull-setup` labels wrapper state directories and the toolchain library with `container_file_t:s0` after consent. Launches and `--hull-toolchain add` label newly created empty directories, private session directories, and staged `0400` CA bundle copies (never relabeling your host CA file or existing directories).
- An existing state directory or toolchain library missing a container label (for example after `restorecon -F`) stops startup with exact recovery steps (`--hull-setup` or `chcon -R -t container_file_t -l s0`, run inside `podman machine ssh` on macOS).
- **Untested enforcement:** tools stored in the toolchain library and nested `systemd` containers remain untested under enforcing SELinux or AppArmor; profile added tools on enforcing hosts.

## Included Tools & Image Pinning

The runtime image bundles Bash, the base image's Node.js/npm (no npm package is installed), Python 3, Bubblewrap (`bwrap`), the Podman client, Git, `rg`, `nano` (`EDITOR`/`VISUAL`), `jq`, and archive utilities, installed from verified HTTPS sources over a digest-pinned base image. Change pinned inputs only with `HULL_SLATE_MAINTENANCE=1` and rerun setup or qualification.
