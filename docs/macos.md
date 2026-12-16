<!-- Generated from hull-core docs/templates/macos.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# macOS Guide (Apple Silicon)

`hull-slate` on macOS runs the qualified Linux launcher inside a shared, dedicated rootless Apple Silicon Podman Machine named `hull` (validated with the **libkrun** provider). For a quick start, see [README.md](../README.md).

## Prerequisites

- **Apple Silicon Mac** with OpenSSH (`/usr/bin/ssh`) and Python 3.9+.
- **Podman CLI installed via Homebrew** — we strongly recommend Homebrew rather than the desktop/app installer, which has shown machine and volume issues in testing:

```bash
brew update && brew install podman
```

- **No conflicting Podman Machine running:** Podman allows only one running Podman Machine at a time. If `podman-machine-default` (or another machine) is running, setup and launches stop and ask you to run `podman machine stop <name>` first — the wrapper never stops an unrelated machine silently.
- **Guest requirements** (provided by the standard rootless Podman Machine image): native Linux `aarch64`, rootless Podman with a user runtime directory, a verified guest-local Unix Podman service for basic setup, Python 3.9+, Bash, and GNU coreutils.

## Dedicated Podman Machine (`hull`)

You do **not** need to edit `~/.config/containers/containers.conf` or run `podman machine init` by hand. The first sandbox wrapper that runs `--hull-setup` (or `--hull-advanced-setup`) initializes the shared rootless `hull` machine automatically and persists its configuration in `~/.config/hull/machine.json`:

- **Defaults:** 4 CPUs, 8 GiB memory (capped safely on lower-memory Macs), 100 GiB disk, `/Users:/Users` and `/Volumes:/Volumes` volume shares (plus `~/.config/hull` if `$HOME` lies outside `/Users` and `/Volumes`), and optional native macOS CA import (`--import-native-ca`, Podman 6.0+) when you opt into host CA trust during setup.
- **Automatic start and stop across wrappers:** the first sandbox wrapper launched starts the `hull` machine, concurrent sessions across any sandbox wrapper share the running machine, and the last active wrapper to exit stops it automatically. Session tracking uses kernel-released file locks under `~/.local/state/hull`, so an abruptly terminated terminal does not leave the machine stuck running.
- **Restricted startup after a reboot:** the managed command qualifies the new Linux boot inside the guest before opening the session. That first launch can take longer and shows qualification progress.
- **CPU and memory:** both setup modes ask for the shared machine's CPU and memory before asking for the limits of an individual sandbox. Accept the inspected values to use the existing machine. Choosing a different CPU or memory value ends setup with instructions for stopping and manually removing the machine. Removal deletes guest-resident releases, images, and extracted toolchain binaries. Rerun setup after removal and enter the new values to create the replacement.
- **Disk, volumes, and CA import:** run `--hull-advanced-setup` while the machine is idle to choose disk size or extra volumes. A disk or mount change on `libkrun` requires confirmation before setup recreates the machine. CA import changes apply in place. The [recovery instructions](#host-persistence-confighull-vs-guest-storage) explain which host data can be reused.
- **Lost machine recovery:** if the `hull` machine is deleted or reset, ordinary launches stop and ask you to rerun `--hull-setup`. Setup recreates the machine from `~/.config/hull/machine.json`, seeds wrapper defaults from `~/.config/hull/hull-slate/preferences.json`, reuses your host configuration/state/mirror profiles directly, and offers interactively to restore missing saved toolchains from `~/.config/hull/shared/toolchains/` (or run `hull-slate --hull-toolchain restore` anytime).

### Host persistence (`~/.config/hull/`) vs. guest storage

User-owned configuration and state persist on the Mac under `~/.config/hull/` (caller-owned, mode `0700`, verified over the `virtiofs` share on every launch):

- `~/.config/hull/machine.json` — shared dedicated Podman Machine settings.
- `~/.config/hull/hull-slate/config/` — wrapper shared configuration, credentials, and history (default shared state).
- `~/.config/hull/hull-slate/state/` — wrapper isolated application home (default when isolated state is selected).
- `~/.config/hull/hull-slate/preferences.json` — portable non-secret setup defaults (`schema_version: 1`).
- `~/.config/hull/shared/<relative>` — cross-wrapper shared directories that a wrapper profile declares.
- `~/.config/hull/shared/.config/hull-toolchain-state/` — persistent [toolchain state](toolchains.md#toolchain-state), kept when a toolchain is removed.
- `~/.config/hull/shared/mirrors/` — operator dependency mirror profiles shared across wrappers.
- `~/.config/hull/shared/acl/` — read-only project egress ACLs shared across wrappers.
- `~/.config/hull/shared/toolchains/` — normalized toolchain recipe snapshots (schema 2, or 3 with `state`) for recovery (`--hull-toolchain restore`).
- `~/.config/hull/shared/.agents/` — optional operator-managed global skills directory, mounted strictly read-only at `/hull-home/.agents` only when exact `HULL_SLATE_AGENTS_DIR=1` is set (excluded from writable state mounts and never auto-created).

Guest-executed binaries, caches, scratch, and engine-internal storage stay on fast native Linux storage inside the machine (host `virtiofs` mounts are refused for guest cache and scratch roots): `~/.local/lib/hull-slate` (releases, static guard, `setup.json`, qualification reports), `~/.local/bin/hull-slate`, egress runtime sockets, container images, `~/.local/share/hull-toolchains` (extracted binaries and `.images/` OCI store), `${XDG_CACHE_HOME:-~/.cache}/hull/projects/` (project- and state-scoped `noexec` caches mounted at `/hull-cache`, isolated `/hull-home/.cache` and `/hull-home/.npm`, and profile `cache_dirs`), `${XDG_CACHE_HOME:-~/.cache}/hull/mirror/` (proxy-only trusted cross-session dependency mirror cache, never mounted in the agent), and `${XDG_STATE_HOME:-~/.local/state}/hull/scratch/` (per-session scratch mounted at `/hull-scratch` and ephemeral `/hull-home`, removed on exit and crash-reconciled). Use `hull-slate --hull-cache list` and `hull-slate --hull-cache prune <targets...>` from any shared project directory to inspect or manually reclaim guest caches, orphaned scratch, and retained traffic logs without touching container images. Recreating the `hull` machine clears guest caches and scratch cleanly while host persistent state under `~/.config/hull/` survives. Workspaces remain strictly excluded from `~/.config/hull/`, and each wrapper's state mounts stay isolated from `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/acl/`, `shared/toolchains/`, `shared/.agents`, and other wrappers.

### Mount visibility & permissions

- **VM vs container visibility:** the machine shares `/Users` and `/Volumes` (plus any extra volumes added in `--hull-advanced-setup` with matching absolute host and guest paths) so the launcher can reach project directories under them; each sandbox **container** still mounts **only** the current project directory (or its immediate parent with `--hull-git-worktree`).
- **Group-write prohibition:** the operator needs read/write access through each workspace share, **but the Mac directories used as mount roots must have group write disabled**. The launcher also rejects group or other write access on the machine SSH identity, machine configuration, `~/.config/hull`, `~/.local/state/hull`, local trust state, and their parent directories.
- **Checkout & worktree layout:** keep the `hull-slate` checkout outside the entire writable project scope (and outside the project parent when using `--hull-git-worktree`). Share the parent directory containing both a Git worktree and its shared Git metadata in the same machine mount.

### Machine lease for host tools

A program that runs on the Mac and needs the `hull` machine outside a sandbox session, such as a toolchain kit that builds a local image with `podman machine ssh`, joins the same lease as the wrappers. The lease is a stable interface for such tools: a later change to it breaks them, so it changes only together with this description.

- **Location:** `~/.local/state/hull/machines/<machine>/` and its `sessions/` directory, keyed by machine name (`hull` by default) and shared by every wrapper. Both directories are yours with mode `0700`. Their ancestors belong to you or root and are not group- or world-writable, and none of them is a symlink.
- **Files:** `lifecycle.lock`, a private regular file (`0600`), serializes start and stop. Each user of the machine holds its own `sessions/<pid>-<random hex>.lock`, created exclusively with mode `0600`. Any `*.lock` file in `sessions/` counts.
- **Locks:**
  - Take an exclusive `flock` on `lifecycle.lock` only to start or stop the machine, never while you use it: wrappers wait for it without a timeout.
  - Hold an exclusive `flock` (`LOCK_EX | LOCK_NB`) on your session file for as long as you use the machine.
  - A session file that another process can lock is stale, and any participant may remove it while holding the lifecycle lock.
- **Joining:**
  1. Lock `lifecycle.lock`.
  2. Run `podman machine list --format json`, stripping a trailing `*` (the default connection mark) from each `Name`.
     - If another machine has `Running` or `Starting` set, stop with an error that names it and asks to stop it. Never stop it yourself.
     - If the machine is missing, stop with an error that points to `--hull-setup`.
  3. Create and lock your session file.
  4. Run `podman machine start <machine>` when it is not running. "already running" is not an error.
  5. Release the lifecycle lock.
- **Leaving**, also after a failure or an interrupt:
  1. Lock `lifecycle.lock`.
  2. Remove and unlock your session file.
  3. Remove the stale session files. When no session file is still locked, run `podman machine stop <machine>`. "already stopped" and "not running" are not errors; report other failures as a warning.
  4. Release the lifecycle lock.
- **Podman commands:** run every `podman machine` command with standard input closed (`/dev/null`) and without `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `DOCKER_HOST`. With a terminal on standard input, `podman machine start` can wait for an answer about the default connection.
- **Effect:**
  - While your session file is locked, a wrapper that exits leaves the machine running, and setup refuses to change its CA import or recreate it.
  - If your program is killed, the kernel releases its lock, and the next wrapper or tool to leave stops the machine.

## Add `~/.local/bin` to `~/.zshrc`

Guided setup installs the managed Mac command at `~/.local/bin/hull-slate` and never edits shell startup files. Add `~/.local/bin` to `~/.zshrc` (the default macOS shell) before running setup so the command works immediately afterwards:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
export PATH="$HOME/.local/bin:$PATH"
```

## Setup, Updates & Managed Mac Command

Run setup from a shared checkout on the Mac (the entry initializes and starts `hull` automatically, then stops it on exit if no other wrapper session is active):

```bash
cd /path/to/hull-slate
./hull-slate.sh --hull-setup
```

Basic setup asks for machine CPUs and memory and whether to import macOS host CA certificates into the machine. It applies `--import-native-ca` before boot when selected, uses the imported guest bundle automatically, and resolves Linux installation paths. For disk size, extra volumes, networking, state, or other advanced settings, run `./hull-slate.sh --hull-advanced-setup` from the same checkout.

When guest setup succeeds, the macOS entry installs:
- a private copy of the setup inputs at `~/.local/lib/hull-slate/releases/<id>`, selected by `~/.local/lib/hull-slate/current`;
- the managed command `~/.local/bin/hull-slate`, which runs that copy.

A declined or failed setup leaves the Mac unchanged, and an unrelated file at `~/.local/bin/hull-slate` stops setup until you move it away.

Start sessions from any shared project directory:

```bash
cd /path/to/my-project
hull-slate
hull-slate --hull-shell -c 'git status'
```

- **Checkout independence:** `~/.local/bin/hull-slate` keeps working even if the checkout moves or is deleted. You can also invoke a checkout's `./hull-slate.sh` by absolute path.
- **Reconfiguring:** run `hull-slate --hull-advanced-setup` to choose machine or guest settings from the installed copy.
- **Updating:** pull a newer checkout and run `./hull-slate.sh --hull-setup` from it to update both the guest release and the Mac copy.
- **Removing the Mac command:** delete `~/.local/bin/hull-slate` and `~/.local/lib/hull-slate`. The shared `hull` machine and its guest installation stay until removed manually (`podman machine rm hull`).

## Help on the Mac

`hull-slate --hull-help` prints the macOS part (the dedicated machine, `HULL_SLATE_MACOS_MACHINE`, `HULL_SLATE_MACOS_INSTALL_DIR` and both setup commands) followed by the common wrapper help, and `hull-slate --hull-toolchain help` (likewise `--hull-mirror`, `--hull-acl`, `--hull-netlog` and `--hull-cache`, with `help` or `--help`) prints that command's detailed help. Help comes from the checkout or the installed Mac copy, needs no Podman, running machine or installed release, and creates no state. A bare `--help` is not wrapper help: like any other argument it reaches the session command, so `hull-slate --help` shows the application's own help (and needs the machine like any session).

## Machine Selection & Host Keys

| Variable | Meaning |
| --- | --- |
| `HULL_SLATE_MACOS_MACHINE` | Local Podman Machine name (default: `hull`) |
| `HULL_SLATE_MACOS_INSTALL_DIR` | Absolute native guest installation path (default: `~/.local/lib/hull-slate`) |

Initial setup enrolls the selected machine's SSH host key in `~/.local/state/hull-slate/macos/known_hosts`, and every subsequent launch verifies it. When setup creates or recreates the dedicated machine, it clears stale entries for that machine automatically; if you recreate a machine manually outside setup, verify the new machine's identity and remove the old entry from `~/.local/state/hull-slate/macos/known_hosts` before rerunning `--hull-setup`.

## Verification Checklist

When validating a macOS `libkrun` host, verify:

1. `--hull-setup` initializes `hull` (4 CPU / 8 GiB / 100 GiB, `/Users` + `/Volumes`, `~/.config/hull/machine.json`, managed command at `~/.local/bin/hull-slate`), refuses to proceed while `podman-machine-default` is running, and launches sessions from a moved or separate project directory.
2. Concurrent wrapper sessions share one running `hull` machine, the last exiting session stops it, and an abruptly killed session does not block shutdown.
3. Both setup modes accept the current machine sizing. A different CPU or memory value makes setup print manual replacement instructions and exit. CA import applies in place and advanced setup confirms before recreating for disk or mount changes.
4. Piped stdin/stdout commands, interactive terminal resize, Ctrl+C interrupt handling, and `--hull-git-worktree` writes with clean shutdown.
5. `offline` and `mirror` qualification, an approved mirror read, a denied write/traversal request, ARM64 toolchains, and nested `systemd` checks (see [docs/toolchains.md](toolchains.md), [docs/setup.md](setup.md), and [docs/validation.md](validation.md)).
6. Four-class storage behavior: `virtiofs` refusal for guest cache/scratch overrides, warm `/hull-cache` reuse within one project (isolated from other projects) and proxy-only `~/.cache/hull/mirror/` reuse across sessions (both reset cleanly on VM recreation), executable `/hull-scratch` removed on exit, reduced `tmpfs` caps (128/64/32 MiB), read-only `HULL_SLATE_AGENTS_DIR=1` from `~/.config/hull/shared/.agents`, and guest storage inspection/pruning with `--hull-cache list` and `--hull-cache prune`.
