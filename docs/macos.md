<!-- Generated from sandbox-container docs/templates/macos.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# macOS Guide (Apple Silicon)

`opencode-container` on macOS runs the qualified Linux launcher inside a shared, dedicated rootless Apple Silicon Podman Machine named `sandboxes` (validated with the **libkrun** provider). For a quick start, see [README.md](../README.md).

## Prerequisites

- **Apple Silicon Mac** with OpenSSH (`/usr/bin/ssh`) and Python 3.9+.
- **Podman CLI installed via Homebrew** — we strongly recommend Homebrew rather than the desktop/app installer, which has shown machine and volume issues in testing:

```bash
brew update && brew install podman
```

- **No conflicting Podman Machine running:** Podman allows only one running Podman Machine at a time. If `podman-machine-default` (or another machine) is running, setup and launches stop and ask you to run `podman machine stop <name>` first — the wrapper never stops an unrelated machine silently.
- **Guest requirements** (provided by the standard rootless Podman Machine image): native Linux `aarch64`, rootless Podman with a user runtime directory, a verified guest-local Unix Podman service for basic setup, Python 3.9+, Bash, and GNU coreutils.

## Dedicated Podman Machine (`sandboxes`)

You do **not** need to edit `~/.config/containers/containers.conf` or run `podman machine init` by hand. The first sandbox wrapper that runs `--container-setup` (or `--container-advanced-setup`) initializes the shared rootless `sandboxes` machine automatically and persists its configuration in `~/.config/sandboxes/machine.json`:

- **Defaults:** 4 CPUs, 8 GiB memory (capped safely on lower-memory Macs), 100 GiB disk, `/Users:/Users` and `/Volumes:/Volumes` volume shares (plus `~/.config/sandboxes` if `$HOME` lies outside `/Users` and `/Volumes`), and optional native macOS CA import (`--import-native-ca`, Podman 6.0+) when you opt into host CA trust during setup.
- **Automatic start and stop across wrappers:** the first sandbox wrapper launched starts the `sandboxes` machine, concurrent sessions across any sandbox wrapper share the running machine, and the last active wrapper to exit stops it automatically. Session tracking uses kernel-released file locks under `~/.local/state/sandboxes`, so an abruptly terminated terminal does not leave the machine stuck running.
- **Restricted startup after a reboot:** the managed command qualifies the new Linux boot inside the guest before opening the session. That first launch can take longer and shows qualification progress.
- **CPU and memory:** both setup modes ask for the shared machine's CPU and memory before asking for the limits of an individual sandbox. Accept the inspected values to use the existing machine. Choosing a different CPU or memory value ends setup with instructions for stopping and manually removing the machine. Removal deletes guest-resident releases, images, and extracted toolchain binaries. Rerun setup after removal and enter the new values to create the replacement.
- **Disk, volumes, and CA import:** run `--container-advanced-setup` while the machine is idle to choose disk size or extra volumes. A disk or mount change on `libkrun` requires confirmation before setup recreates the machine. CA import changes apply in place. The [recovery instructions](#host-persistence-configsandboxes-vs-guest-storage) explain which host data can be reused.
- **Lost machine recovery:** if the `sandboxes` machine is deleted or reset, ordinary launches stop and ask you to rerun `--container-setup`. Setup recreates the machine from `~/.config/sandboxes/machine.json`, seeds wrapper defaults from `~/.config/sandboxes/opencode-container/preferences.json`, reuses your host configuration/state/mirror profiles directly, and offers interactively to restore missing saved toolchains from `~/.config/sandboxes/shared/toolchains/` (or run `opencode-container --container-toolchain restore` anytime).

### Host persistence (`~/.config/sandboxes/`) vs. guest storage

User-owned configuration and state persist on the Mac under `~/.config/sandboxes/` (caller-owned, mode `0700`, verified over the `virtiofs` share on every launch):

- `~/.config/sandboxes/machine.json` — shared dedicated Podman Machine settings.
- `~/.config/sandboxes/opencode-container/config/` — wrapper shared configuration, credentials, and history (default shared state).
- `~/.config/sandboxes/opencode-container/state/` — wrapper isolated application home (default when isolated state is selected).
- `~/.config/sandboxes/opencode-container/preferences.json` — portable non-secret setup defaults (`schema_version: 1`).
- `~/.config/sandboxes/shared/<relative>` — cross-wrapper shared directories (such as `.config/openspec`).
- `~/.config/sandboxes/shared/mirrors/` — operator dependency mirror profiles shared across wrappers.
- `~/.config/sandboxes/shared/toolchains/` — normalized schema-2 toolchain recipe snapshots for recovery (`--container-toolchain restore`).

Guest-executed binaries and engine-internal storage stay on fast native Linux storage inside the machine: `~/.local/lib/opencode-container` (releases, static guard, `setup.json`, qualification reports), `~/.local/bin/opencode-container`, egress runtime sockets, container images, and `~/.local/share/sandbox-toolchains` (extracted binaries and `.images/` OCI store). Workspaces remain strictly excluded from `~/.config/sandboxes/`, and each wrapper's state mounts stay isolated from `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, and other wrappers.

### Mount visibility & permissions

- **VM vs container visibility:** the machine shares `/Users` and `/Volumes` (plus any extra volumes added in `--container-advanced-setup` with matching absolute host and guest paths) so the launcher can reach project directories under them; each sandbox **container** still mounts **only** the current project directory (or its immediate parent with `--container-git-worktree`).
- **Group-write prohibition:** the operator needs read/write access through each workspace share, **but the Mac directories used as mount roots must have group write disabled**. The launcher also rejects group or other write access on the machine SSH identity, machine configuration, `~/.config/sandboxes`, `~/.local/state/sandboxes`, local trust state, and their parent directories.
- **Checkout & worktree layout:** keep the `opencode-container` checkout outside the entire writable project scope (and outside the project parent when using `--container-git-worktree`). Share the parent directory containing both a Git worktree and its shared Git metadata in the same machine mount.

## Add `~/.local/bin` to `~/.zshrc`

Guided setup installs the managed Mac command at `~/.local/bin/opencode-container` and never edits shell startup files. Add `~/.local/bin` to `~/.zshrc` (the default macOS shell) before running setup so the command works immediately afterwards:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
export PATH="$HOME/.local/bin:$PATH"
```

## Setup, Updates & Managed Mac Command

Run setup from a shared checkout on the Mac (the entry initializes and starts `sandboxes` automatically, then stops it on exit if no other wrapper session is active):

```bash
cd /path/to/opencode-container
./opencode-container.sh --container-setup
```

Basic setup asks for machine CPUs and memory and whether to import macOS host CA certificates into the machine. It applies `--import-native-ca` before boot when selected, uses the imported guest bundle automatically, and resolves Linux installation paths. For disk size, extra volumes, networking, state, or other advanced settings, run `./opencode-container.sh --container-advanced-setup` from the same checkout.

When guest setup succeeds, the macOS entry installs:
- a private copy of the setup inputs at `~/.local/lib/opencode-container/releases/<id>`, selected by `~/.local/lib/opencode-container/current`;
- the managed command `~/.local/bin/opencode-container`, which runs that copy.

A declined or failed setup leaves the Mac unchanged, and an unrelated file at `~/.local/bin/opencode-container` stops setup until you move it away.

Start sessions from any shared project directory:

```bash
cd /path/to/my-project
opencode-container
opencode-container --container-shell -c 'git status'
```

- **Checkout independence:** `~/.local/bin/opencode-container` keeps working even if the checkout moves or is deleted. You can also invoke a checkout's `./opencode-container.sh` by absolute path.
- **Reconfiguring:** run `opencode-container --container-advanced-setup` to choose machine or guest settings from the installed copy.
- **Updating:** pull a newer checkout and run `./opencode-container.sh --container-setup` from it to update both the guest release and the Mac copy.
- **Removing the Mac command:** delete `~/.local/bin/opencode-container` and `~/.local/lib/opencode-container`. The shared `sandboxes` machine and its guest installation stay until removed manually (`podman machine rm sandboxes`).

## Machine Selection & Host Keys

| Variable | Meaning |
| --- | --- |
| `OPENCODE_CONTAINER_MACOS_MACHINE` | Local Podman Machine name (default: `sandboxes`) |
| `OPENCODE_CONTAINER_MACOS_INSTALL_DIR` | Absolute native guest installation path (default: `~/.local/lib/opencode-container`) |

Initial setup enrolls the selected machine's SSH host key in `~/.local/state/opencode-container/macos/known_hosts`, and every subsequent launch verifies it. When setup creates or recreates the dedicated machine, it clears stale entries for that machine automatically; if you recreate a machine manually outside setup, verify the new machine's identity and remove the old entry from `~/.local/state/opencode-container/macos/known_hosts` before rerunning `--container-setup`.

## Verification Checklist

When validating a macOS `libkrun` host, verify:

1. `--container-setup` initializes `sandboxes` (4 CPU / 8 GiB / 100 GiB, `/Users` + `/Volumes`, `~/.config/sandboxes/machine.json`, managed command at `~/.local/bin/opencode-container`), refuses to proceed while `podman-machine-default` is running, and launches sessions from a moved or separate project directory.
2. Concurrent wrapper sessions share one running `sandboxes` machine, the last exiting session stops it, and an abruptly killed session does not block shutdown.
3. Both setup modes accept the current machine sizing. A different CPU or memory value makes setup print manual replacement instructions and exit. CA import applies in place and advanced setup confirms before recreating for disk or mount changes.
4. Piped stdin/stdout commands, interactive terminal resize, Ctrl+C interrupt handling, and `--container-git-worktree` writes with clean shutdown.
5. `offline` and `mirror` qualification, an approved mirror read, a denied write/traversal request, ARM64 toolchains, and nested `systemd` checks (see [docs/toolchains.md](toolchains.md), [docs/setup.md](setup.md), and [docs/validation.md](validation.md)).
