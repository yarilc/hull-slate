<!-- Generated from sandbox-container docs/templates/security.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Security, Mounts & Budgets

This guide summarizes the filesystem, identity, hardening, resource-budget, and SELinux/AppArmor boundaries of `opencode-container`. For the formal network contract and measured evidence, see [docs/network-contract.md](network-contract.md) and [docs/validation.md](validation.md).

## Isolation Model

`opencode-container` separates four distinct controls:

1. **Filesystem isolation:** read-only container root filesystem; only the current workspace (or worktree parent) and selected private state directories are mounted writable.
2. **Network egress enforcement:** restricted modes (`offline`, `mirror`, and `provider`) run a protected static bootstrap applying Landlock ABI >= 3 filesystem rules, an additive seccomp filter, and private network, PID, and IPC namespaces. New Unix sockets, VSOCK, `io_uring`, and `pidfd_getfd` are blocked; only fixed-peer connected Unix pairs, pipes, and own loopback remain.
3. **No host Podman socket:** sessions never receive the host Podman API (`OPENCODE_CONTAINER_PODMAN=1` is refused). Container tests use an isolated session engine with image toolchains ([docs/toolchains.md](toolchains.md#container-tests--session-container-engine)).
4. **Internal application sandboxing (such as `bwrap`):** separate from outer container isolation; binary presence or exit status `0` alone does not prove an internal sandbox operation succeeded (see [docs/validation.md](validation.md)).

## Workspace & Git Worktrees

The container uses `--userns=keep-id` with your UID/GID so files created in the workspace keep caller ownership. By default, the current directory is mounted read/write at the exact same absolute path.

### Using `--container-git-worktree`

When a Git worktree's shared metadata and sibling worktrees live in its parent directory, launch from the worktree root:

```bash
cd /path/to/root/main
opencode-container --container-git-worktree
opencode-container --container-git-worktree --container-shell
```

- `/path/to/root` is mounted read/write at `/path/to/root`, while the session starts in `/path/to/root/main`.
- **Direct parent only:** the wrapper mounts the immediate parent of the physical current directory and does **not** search for a Git root (launching from `/path/to/root/main/src` mounts `/path/to/root/main`).
- **Scope & limits:** sibling worktrees and other files under `/path/to/root` become writable; Git metadata referenced outside that parent is not exposed; sensitive parents (such as `$HOME`) are refused.

## State, Identity & Mounts

- **Shared state (default):** `~/.config/opencode` (override with `OPENCODE_CONTAINER_CONFIG_DIR`) is mounted read/write at `/opencode-home/.config/opencode`. Additional shared directories: `~/.local/share/opencode` (`/opencode-home/.local/share/opencode`), `~/.cache/opencode` (`/opencode-home/.cache/opencode`), `~/.local/state/opencode` (`/opencode-home/.local/state/opencode`) — required to be caller-owned and private (`0700`).
- **Ephemeral home & tmpfs:** the rest of `/opencode-home` is a 512 MiB ephemeral tmpfs; `/tmp` (512 MiB), `/run` (32 MiB), and `/var/tmp` (512 MiB) are bounded ephemeral tmpfs mounts. `/tmp` and the ephemeral home allow execution for native runtime components, while `/var/tmp` and `/run` remain `noexec`.
- **Application approval bypass:** `OPENCODE_CONTAINER_YOLO` controls only `opencode`'s internal prompts and never relaxes container capabilities, mounts, resource budgets, or network restrictions.

- **Secrets mask:** every session mounts an empty read-only tmpfs at `/run/secrets`, preventing RHEL/Rocky `mounts.conf` subscription secrets from appearing inside the container.
- **Device & IPC mounts:** Podman provides `/dev` and `/dev/pts` (for interactive PTYs such as `script`/`tmux`) and an empty read-only `/dev/shm`. No full host home, SSH agent, desktop bus, or keyring is mounted.
- **Read-only state:** set `OPENCODE_CONTAINER_READONLY_STATE=1` (`1`/`true`/`yes`) to mount existing configuration and shared directories read-only without creating anything.

### Optional isolated home

Set `OPENCODE_CONTAINER_STATE_DIR` (with `OPENCODE_CONTAINER_CONFIG_DIR` unset) to mount a dedicated writable private home at `/opencode-home` instead of the shared host directories:

```bash
unset OPENCODE_CONTAINER_CONFIG_DIR
OPENCODE_CONTAINER_STATE_DIR="$HOME/.local/share/opencode-container/home" opencode-container
```

The isolated home must be caller-owned, private (`0700` on native storage and macOS `virtiofs`, or user-only Windows NTFS ACLs inside `%USERPROFILE%\.config\sandboxes` on Windows; the wrapper never runs recursive `chmod` or silent ACL repair), free of escaping symlinks, and outside the workspace (and worktree parent). Unset `OPENCODE_CONTAINER_STATE_DIR` to return to shared state; the dedicated directory stays on disk.

### Host persistence & explicit migration on Podman Machine hosts

On macOS and Windows Podman Machine hosts, user-owned state defaults to `${HOME}/.config/sandboxes/` on the host (`~/.config/sandboxes/` on macOS, `%USERPROFILE%\.config\sandboxes\` on Windows): `<wrapper>/config/` (shared state), `<wrapper>/state/` (isolated home), `<wrapper>/preferences.json` (portable non-secret setup defaults), `shared/<relative>` (shared directories such as `.config/openspec`), `shared/mirrors/` (mirror profiles), and `shared/toolchains/` (saved recipe JSONs). Managed releases, egress runtime sockets, container images, and extracted toolchain binaries/OCI stores remain on native Linux guest storage inside the machine.

The wrapper never copies or merges credentials automatically. To migrate legacy guest-local credentials into host storage, stop all sessions, copy only the desired files from inside the machine into `${HOME}/.config/sandboxes/opencode-container/config/` (verifying `chmod 700` on macOS or user-only NTFS ACLs on Windows), and rerun `--container-setup`.

## Hardening, Budgets & Lifetime

Every container in every network mode drops all Linux capabilities (`--cap-drop=all`) and enables `--security-opt=no-new-privileges`.

| Variable | Default | Accepted values |
| --- | --- | --- |
| `OPENCODE_CONTAINER_MEMORY_LIMIT` | `6g` | Positive integer with unit `k`, `m`, or `g` |
| `OPENCODE_CONTAINER_CPU_LIMIT` | `4` | Positive number of CPUs (up to 3 decimals) |
| `OPENCODE_CONTAINER_PIDS_LIMIT` | `1024` | Positive integer up to `4194304` |
| `OPENCODE_CONTAINER_RUN_TIMEOUT` | `0` (disabled) | Whole seconds of container lifetime |

- **Strict validation and qualification:** budgets must use an accepted value from the table. `--container-setup` saves your chosen values. A restricted managed launch qualifies an exported override before starting the application when current evidence is missing.
- **Storage note:** memory/CPU/process budgets and tmpfs sizes do **not** limit workspace or persistent state disk growth.
- **Cgroup controller delegation:** the launcher inspects `podman info --format '{{.Host.CgroupControllers}}'` and `'{{.Host.CgroupManager}}'`. A budget whose controller is not delegated (or any cgroup budget under `cgroupfs`, such as Windows Podman Machine) is not requested and is announced with a notice. Delegated budgets are verified strictly on every launch, smoke check, and qualification (`memory.max`, `pids.max`, `cpu.max`).
- **Process rlimit fallback:** when the `pids` controller is unavailable and the engine runs kernel >= 5.14 (`podman info --format '{{.Host.Kernel}}'`), the container's first process sets a per-session process rlimit (`{ ulimit -u N 2>/dev/null || ulimit -p N; } && exec ...`) inside its own user namespace (never `--ulimit nproc`, which would count across all containers of the user). Usable process count is slightly below `N` because startup/init tasks count against it; the session cannot raise it; host `podman exec` probes are exempt; memory and CPU budgets have **no** fallback.
- **Lifetime expiration:** when `OPENCODE_CONTAINER_RUN_TIMEOUT` expires, Podman stops the container, the wrapper prints `session lifetime limit reached`, cleans up owned resources within its shutdown budget, and returns the engine exit status.

## Sensitive Workspace Roots

Launch stops before any engine query if the physical workspace mount (or worktree parent) is:
- `/`, your physical home directory, `/home`, `/root`, `/etc`, `/usr`, `/var`, `/bin`, `/sbin`, `/lib`, `/lib64`, `/boot`, `/opt`, `/srv`, `/mnt`, `/media`, `/proc`, `/sys`, `/dev`, `/run`, `/tmp`, or a WSL drive root (`/mnt/c`, etc.);
- on WSL drive mounts (case-insensitive): `/mnt/<drive>/Users`, `/mnt/<drive>/Users/<name>`, its `Documents`, `OneDrive` (or `OneDrive - <org>`) and `OneDrive/Documents`, anything under `AppData`, `/mnt/<drive>/Windows`, `/mnt/<drive>/Program Files`, `/mnt/<drive>/Program Files (x86)`, or `/mnt/<drive>/ProgramData`.

Projects nested below those directories (such as `/mnt/c/Users/me/projects/app`) are accepted. Set exact `OPENCODE_CONTAINER_ALLOW_UNSAFE_WORKSPACE=1` only to override this check with a warning (it relaxes nothing else).

## SELinux & AppArmor

Standard OCI seccomp, SELinux, and AppArmor policies stay in force; workspaces are never auto-relabeled (`:z` is never used).

- On SELinux-enabled engines, `--container-setup` labels wrapper state directories and the toolchain library with `container_file_t:s0` after consent. Launches and `--container-toolchain add` label newly created empty directories, private session directories, and staged `0400` CA bundle copies (never relabeling your host CA file or existing directories).
- An existing state directory or toolchain library missing a container label (for example after `restorecon -F`) stops startup with exact recovery steps (`--container-setup` or `chcon -R -t container_file_t -l s0`, run inside `podman machine ssh` on macOS).
- **Untested enforcement:** tools stored in the toolchain library and nested `systemd` containers remain untested under enforcing SELinux or AppArmor; profile added tools on enforcing hosts.

## Included Tools & Image Pinning

The runtime image bundles Bash, Node.js/npm with a pinned OpenSpec CLI, Python 3, Bubblewrap (`bwrap`), the Podman client, Git, `rg`, `nano` (`EDITOR`/`VISUAL`), `jq`, and archive utilities, installed from verified HTTPS sources over a digest-pinned base image. Change pinned inputs only with `OPENCODE_CONTAINER_MAINTENANCE=1` and rerun setup or qualification.
