<!-- Generated from hull-core docs/templates/toolchains.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Toolchains & Container Tests

`hull-slate` mounts a host-managed toolchain library read-only (`nosuid,nodev`) at `/toolchains` in every session, shared across all wrappers. Toolchains add compilers, runtimes, or container images without rebuilding the runtime image, opening the network, or granting host Podman access.

- **Location:** `${XDG_DATA_HOME:-~/.local/share}/hull-toolchains` (override with `HULL_SLATE_TOOLCHAINS_DIR`). Must stay outside workspaces, state directories, and installations. On macOS and Windows Podman Machine hosts, extracted binaries and the `.images/` OCI store stay on this fast native Linux storage inside the machine, while normalized recipe JSON snapshots are automatically persisted on the host under `${HOME}/.config/hull/shared/toolchains/` (`~/.config/hull/shared/toolchains/` on macOS, `%USERPROFILE%\.config\hull\shared\toolchains\` on Windows) so toolchains can be restored after machine recreation.
- **Disable for one launch:** `HULL_SLATE_TOOLCHAINS=0`.
- **Live updates:** toolchains added or removed on the host appear in running sessions without restarting. This includes images, the first image toolchain too, because every session's [container engine](#container-tests--session-container-engine) reads the library's image store. [Toolchain state](#toolchain-state) is mounted only from the next session on.

## Managing the Library

Run host commands with `--hull-toolchain` as the first argument:

```bash
hull-slate --hull-toolchain check ~/recipes/x.json # validate a recipe offline, fetching nothing
hull-slate --hull-toolchain add ~/recipes/x.json   # install or replace a recipe
hull-slate --hull-toolchain list                   # show installed toolchains
hull-slate --hull-toolchain remove java21          # remove a toolchain
hull-slate --hull-toolchain verify [java21]        # re-check against current runtime image
hull-slate --hull-toolchain restore [java21]       # rebuild missing toolchains from host-saved recipes
```

- **Recipe check for kit authors:** `check <recipe.json>` validates a recipe on the host without fetching sources, creating or locking the library, or starting a container. It applies the schema rules, the [state path rules](#toolchain-state) and the family reserved-path table, which lists the configuration directory, shared directories, guest cache/scratch directories and mounts of every Hull product, so a conflict with any product surfaces from any wrapper. When a library exists it also checks against the installed toolchains. It prints every problem and exits non-zero on any; on success it prints the declared state paths. `add` runs the same check before fetching anything. Toolchain kits run `check` on every recipe they generate, before publishing it.
- **Host recipe snapshots & restore:** when running through the macOS or Windows Podman Machine entry, successful `add` saves a normalized recipe (schema 2, or schema 3 with its `state`) to `${HOME}/.config/hull/shared/toolchains/<name>.json` and `remove` deletes it. After recreating the machine, `--hull-setup` offers interactively to restore missing saved toolchains, or you can run `--hull-toolchain restore [<name>]` anytime (dependencies in `requires` are installed in topological order; recipes pointing at deleted local archives are reported individually without blocking unrelated recipes). A recipe with a local image cannot be restored after the machine is recreated, because the image lived only in the machine: `restore` reports it before fetching anything, and the image must be built again (see [Local images on macOS and Windows](#local-images-on-macos-and-windows)). Once the rebuilt toolchains are added, run `restore` again for the toolchains that require them. Until every wrapper on the host has adopted the release with toolchain state, a wrapper on an older tag refuses schema 3 recipes at `add`, and its `--hull-toolchain restore`, including the restore that setup offers after the machine is recreated, refuses the whole snapshot directory while it holds a schema 3 snapshot (`schema must be 1 or 2`). Adopt the release in every wrapper before recreating a machine, or run `restore` from an adopted wrapper.

- **Outside-workspace rule:** keep recipe JSON files outside project directories (for example in `~/recipes` or a standalone toolchain repository). `add` refuses any recipe inside the current directory (its parent when worktree scope is saved) or state directories before fetching anything. Local archives pinned by SHA-256 inside a recipe are not subject to this restriction.
- **Fetching & verification:** `add` prints each digest-pinned image or HTTPS archive URL before fetching and requires no `HULL_SLATE_MAINTENANCE=1` (because every source is pinned by digest or SHA-256 and `add` never builds images). Archive downloads allow HTTPS only (including redirects), honor host CA trust when enabled, verify SHA-256 before extraction, reject path traversal / absolute paths / device nodes / escaping links, clear setuid/setgid bits, and reject overlapping files across sources.
- **Offline check & atomic updates:** changes take a library lock, run the recipe's `check` command offline inside the runtime image with session hardening, record the verified base image digest, and publish atomically. After `--hull-setup` updates the runtime image, setup re-verifies toolchains whose verified base changed; failed checks stay visible under `/toolchains` but lose default `PATH` entries until `verify` passes.
- **Upgrading Hull:** shared toolchain storage (`hull-toolchains` and host-saved recipe snapshots) is not guaranteed backward-compatible across Hull upgrades. Before upgrading Hull, list and remove installed toolchains (`hull-slate --hull-toolchain list`, then `hull-slate --hull-toolchain remove <name>`); on macOS and Windows `remove` also deletes the matching host-saved recipe snapshot, while persistent [toolchain state](#toolchain-state) stays intact. After upgrading, add each toolchain again with `hull-slate --hull-toolchain add <recipe.json>`. The first release that runs the session engine on kernel overlay cannot use an image store written by an earlier release, which stored layers for fuse-overlayfs: setup deletes such a store when no toolchain lists an image, and otherwise stops with the steps to rebuild it (see the [setup guide](setup.md)). Until then, `add`, `restore` and `verify` refuse image toolchains, and session engines run without the library's images.

## Standalone Toolchain Repositories

Ready-to-use, versioned, dual-architecture (`x86_64` and `aarch64`) toolchain recipes, image build scripts, and companion dependency mirror profiles live in dedicated toolchain kit repositories. Each kit publishes its versions as GitHub Releases with `.tar.gz` and `.zip` source archives, `SHA256SUMS` and build provenance attestations; download a release, verify it as the kit's README describes, and build from the extracted archive:

| Repository | Toolchains / images | Companion mirror profiles | Releases |
| --- | --- | --- | --- |
| [`go-toolchain`](https://github.com/yarilc/go-toolchain) | Go toolchain (`go`) | Go proxy / `sumdb` template | [Releases](https://github.com/yarilc/go-toolchain/releases) |
| [`jvm-toolchain`](https://github.com/yarilc/jvm-toolchain) | Eclipse Temurin JDK 21 (`java21`) and Apache Maven 3.9 (`maven3.9`) | `maven-central` | [Releases](https://github.com/yarilc/jvm-toolchain/releases) |
| [`python-toolchain`](https://github.com/yarilc/python-toolchain) | Standalone Python 3.13 (`python3.13`) | `pypi` | [Releases](https://github.com/yarilc/python-toolchain/releases) |
| [`rust-toolchain`](https://github.com/yarilc/rust-toolchain) | Rust toolchain with musl target + `rust-lld` (`rust`) | `crates-io` | [Releases](https://github.com/yarilc/rust-toolchain/releases) |
| [`node-toolchain`](https://github.com/yarilc/node-toolchain) | Node.js 24 (`node24`) | `npm` | [Releases](https://github.com/yarilc/node-toolchain/releases) |
| [`rocky9-systemd-toolchain`](https://github.com/yarilc/rocky9-systemd-toolchain) | Rocky Linux 9 systemd target image | `rocky9` (`x86_64`, `aarch64`) | [Releases](https://github.com/yarilc/rocky9-systemd-toolchain/releases) |
| [`al2023-systemd-toolchain`](https://github.com/yarilc/al2023-systemd-toolchain) | Amazon Linux 2023 systemd target image | `al2023` (`x86_64`, `aarch64`) | [Releases](https://github.com/yarilc/al2023-systemd-toolchain/releases) |
| [`docgen-toolchain`](https://github.com/yarilc/docgen-toolchain) | Document generation container image (`docgen`) | — | [Releases](https://github.com/yarilc/docgen-toolchain/releases) |
| [`openspec-toolchain`](https://github.com/yarilc/openspec-toolchain) | OpenSpec CLI (`openspec`) with its own pinned Node.js, outside `PATH`; a default toolchain with [state](#toolchain-state) for `.config/openspec` and `.local/share/openspec`, and `OPENSPEC_NO_UPDATE_CHECK=1`, `OPENSPEC_TELEMETRY=0`, `OPENSPEC_SKILLS_SCOPE=project` and `OPENSPEC_NO_COMPLETIONS=1`; skills go into the project because the session home does not persist. The kit builds the OpenSpec bundle locally. | — | [Releases](https://github.com/yarilc/openspec-toolchain/releases) |
| [`powershell-toolchain`](https://github.com/yarilc/powershell-toolchain) | PowerShell 7.6 LTS + `PSScriptAnalyzer` container image (`powershell`) | — | [Releases](https://github.com/yarilc/powershell-toolchain/releases) |

## Using Toolchains in a Session

The library generates `/toolchains/toolchains.md` (human/agent guide with usage rules, commands, mirror profile names, notes, and image examples) and `/toolchains/index.json`.

- **Default toolchains (`default: true`)** are appended **after** the runtime image's `PATH`, so they never shadow the image's own `node` or `python3`. Two default toolchains cannot share a command or variable name.
- **Any toolchain** (including non-default versions or toolchains added while the session is running) runs with:

```bash
. /toolchains/<name>/env.sh && <command>
```

## Writing Custom Recipes

Recipe fields (schema 2; schema 3 is schema 2 plus `state`):

| Key | Meaning |
| --- | --- |
| `schema`, `name`, `version` | `2` or `3`; `[a-z0-9][a-z0-9._-]*`; free version string |
| `sources` | 1–16 file sources extracted in order (optional when `images` is present) |
| `images` | 1–16 container images for the session container engine |
| `registries` | Optional mirror profile names auto-activated for eligible default toolchains |
| `path` | Relative directories added to `PATH` (default `["bin"]`) |
| `env` | `{"toolchain": "<relative path>"}` or `{"value": "<literal>"}` |
| `requires` | Other toolchains loaded first |
| `notes` | Short usage notes printed on `add` and included in `toolchains.md` |
| `check` | Command run offline in the runtime image before acceptance |
| `default` | `true` adds entries to new sessions automatically |
| `state` | Schema 3 only: 1–16 home paths whose content persists between sessions ([Toolchain State](#toolchain-state)) |

Supported `sources` forms:

| Kind | Keys |
| --- | --- |
| OCI image | `{"image": "<ref>@sha256:<digest>", "path": "/abs/dir", "target": "rel/dir"}` |
| HTTPS archive | `{"url": "https://...", "sha256": "<hex>", "path": "member/dir", "target": "rel/dir"}` |
| Local archive | `{"archive": "/abs/file.tar.xz", "sha256": "<hex>", "path": "member/dir", "target": "rel/dir"}` |

Archives also support `strip_components` in place of `path`. Schema 1 single-`source` recipes remain accepted. A wrapper rejects a schema it does not support, naming it, instead of ignoring fields it does not know: wrappers released before toolchain state refuse schema 3 recipes at `add`. Recipes cannot set protected session variables (`PATH`, `HOME`, `LD_*`, `XDG_*`, `HULL_*`, proxy/CA vars, `DBUS_SESSION_BUS_ADDRESS`, or wrapper-protected variables). Point tool caches at `HULL_CACHE_DIR` (`/hull-cache`, guest cache isolated per project and state scope, `noexec`) and executable build/test scratch at `HULL_SCRATCH_DIR` (`/hull-scratch`, per-session guest scratch), or declare durable configuration paths that must survive VM recreation as [state](#toolchain-state). For dependency downloads in restricted sessions, see [docs/mirrors.md](mirrors.md).

### Image recipes

Each entry in `images` is either a digest-pinned registry reference (`"<ref>@sha256:<digest>"`) or a local host image pinned by full ID (`{"local": "sha256:<64-hex>", "name": "localhost/<name>[:tag]"}`, inspectable via `podman image inspect --format '{{.Id}}' <image>`):

```json
{
  "schema": 2,
  "name": "postgres16",
  "version": "16.4",
  "default": false,
  "images": ["docker.io/library/postgres@sha256:<digest>"],
  "check": ["podman", "run", "--rm", "--network=none", "docker.io/library/postgres@sha256:<digest>", "postgres", "--version"]
}
```

- Image-only recipes omit `sources`, `path`, and `env` and set `"default": false`.
- Images live in `.images` inside the library (shared across toolchains without duplication, keeping index and platform digests) and are checked offline against a temporary session engine.
- Removing an image toolchain (or replacing one that drops an image) requires that no session engine reads the image store. Every open session of any Hull wrapper has such an engine, unless it was started with `HULL_SLATE_ENGINE=0` or `HULL_SLATE_TOOLCHAINS=0`, so close those sessions first: until then the command names them, deletes nothing and leaves the library unchanged. Use `--hull-toolchain remove` so subordinate-ID layers are cleaned up properly (manual removal requires `podman unshare rm -rf`).

#### Local images on macOS and Windows

On macOS and Windows, `--hull-toolchain add` runs inside the dedicated `hull` machine. It looks for a recipe's local image in that machine's rootless engine, which its errors call the host engine.

- **Where the image must be:** build or load the image in `hull`. An image in another Podman machine, such as `podman-machine-default`, or on the Mac or Windows itself, is not visible there, and `add` stops with `The host engine has no local image sha256:...`.
- **Recovery:** build the image again in `hull`, which rewrites the recipe with the new image ID, then run `add` again.
- **Machine recreated:** recreating `hull`, for example for the one-time image store rebuild in the [setup guide](setup.md), loses its local images, while the saved recipe still names the old image ID, so `restore` cannot bring the toolchain back. Build the image again in the new machine, for example with the kit that built it, and add the recipe that build writes with `hull-slate --hull-toolchain add <recipe.json>`.
- **Kits that build the image:** because `hull` is stopped while no session uses it, a kit that builds the image starts and stops the machine through the machine lease, exactly as the wrappers do. See [Machine lease for host tools](macos.md#machine-lease-for-host-tools) on macOS and [Machine lease for host tools](windows.md#machine-lease-for-host-tools) on Windows.

## Toolchain State

A schema 3 recipe can declare `state`: home-relative directories whose content persists between sessions. Each one is mounted at its native path below `/hull-home`, so the tool finds its configuration and data where it always does, without environment overrides:

```json
{
  "schema": 3,
  "name": "openspec",
  "version": "2.3.0",
  "default": true,
  "sources": ["..."],
  "env": {
    "OPENSPEC_NO_COMPLETIONS": {"value": "1"},
    "OPENSPEC_NO_UPDATE_CHECK": {"value": "1"},
    "OPENSPEC_SKILLS_SCOPE": {"value": "project"},
    "OPENSPEC_TELEMETRY": {"value": "0"}
  },
  "state": [".config/openspec", ".local/share/openspec"],
  "check": ["openspec", "--version"]
}
```

- **Allowed paths:** 1–16 distinct, normalized paths strictly below `.config/`, `.local/share/`, or `.local/state/`, with no empty, `.` or `..` segment, no leading `/`, and no colon or control character. Paths below `.cache/` are excluded from host persistent `state` — place caches under `HULL_CACHE_DIR` (`/hull-cache`) instead. One path may not lie inside another of the same recipe. Image-only recipes declare no state.
- **Reserved paths:** a state path must not equal, contain or lie inside `.config/hull-*`, `.agents`, `.cache`, `.npm`, the running wrapper's configuration directory, shared directories, guest `cache_dirs`, `scratch_dirs` or `agent_mounts` destinations, any path of the family reserved-path table, or the state of another installed toolchain, default or not. A new version of the same toolchain may declare the same paths.
- **Host layout:** each path is stored at `<area>/<toolchain>/<path>`. On native Linux `<area>` is `~/.config/hull-toolchain-state`; on macOS and Windows Podman Machine hosts it is `${HOME}/.config/hull/shared/.config/hull-toolchain-state` (`~/.config/hull/shared/...` on macOS, `%USERPROFILE%\.config\hull\shared\...` on Windows), so state survives recreation of the machine. The launcher creates missing directories privately (mode `0700`) and refuses existing ones that are symbolic links, belong to another user or grant group or other access; it never repairs permissions. On SELinux engines `--hull-setup` labels existing toolchain state directories with consent, and launches label only the directories they create.
- **State modes:**
  - **Shared state (default):** every declared path of every installed toolchain, default or not, is mounted read/write, so `. /toolchains/<name>/env.sh` finds its state too.
  - **Isolated state (`HULL_SLATE_STATE_DIR`):** no extra mount; the isolated home already persists the paths. A path that resolves outside the isolated home stops the launch.
  - **Read-only state (`HULL_SLATE_READONLY_STATE=1`):** existing state directories are mounted read-only; missing ones are skipped, never created.
  - **`HULL_SLATE_TOOLCHAINS=0`:** no state directory is created or mounted.
- **Toolchains added during a session:** the mounts are fixed at launch. A toolchain added while a session runs gets its state mounts from the next session on, in the same way as default `PATH` entries.
- **Retention and manual deletion:** `--hull-toolchain remove` and an `add` that replaces a toolchain never delete or change state data. Delete it by hand when no session runs, for example `rm -rf ~/.config/hull-toolchain-state/<toolchain>` on native Linux.
- **Sensitivity:** state is writable from every session. Treat it like the wrapper's shared state: a recipe chooses these paths, and only the operator runs `add`, which prints them.

### Toolchain state conflicts

`check` and `add` refuse a recipe whose state overlaps a reserved path. At launch, the launcher also checks every installed toolchain's state against the running wrapper's own paths, including `agent_mounts` destinations that an optional setting enables for this launch. A conflict stops the launch before the engine starts and before any state directory is created. The error lists every conflict: the toolchain, its version and recipe, the declared path, the owner of the conflicting path, and the host and container paths.

A toolchain must never share a home path with the wrapper: one mount would hide the other, and the toolchain would read or change wrapper state. Remedies:

1. Fix the state paths in the recipe, validate it with `hull-slate --hull-toolchain check <recipe.json>`, and add it again with `--hull-toolchain add`.
2. Remove the toolchain with `hull-slate --hull-toolchain remove <name>`. Its state data stays on the host.
3. Start without the library for one launch with `HULL_SLATE_TOOLCHAINS=0`.

## Container Tests & Session Container Engine

Sessions never receive the host Podman socket (`HULL_SLATE_PODMAN=1` is refused). Instead, by default every session receives a **private, rootless Podman engine** reachable at `CONTAINER_HOST=tcp://127.0.0.1:2375` (also exported as `DOCKER_HOST` for tools such as Testcontainers), in every network mode and in `--hull-shell` sessions too. The engine reads the library's images from its read-only image store, so an image toolchain added while a session runs, the first one included, is available in that session at once. The launch creates an empty image store when the library has none.

- **Without the library:** with `HULL_SLATE_TOOLCHAINS=0`, or while the library's image store is in the old fuse-overlayfs format (see "Upgrading Hull" above), the engine still starts, without the library's images. `podman build`, `podman load` and, in `unrestricted` sessions, `podman pull` work on the engine's session storage.
- **Without an engine:** `HULL_SLATE_ENGINE=0` (or `false`, `no`) starts a session without one, for example for short one-off commands. Such a session has no `CONTAINER_HOST` or `DOCKER_HOST`, does not wait for the engine's startup, runs beside no engine container with the hardening exceptions below, and does not see the host's `/sys`. A restricted session without an engine needs no engine qualification.

```bash
hull-slate --hull-toolchain add ~/recipes/postgres16.json
hull-slate --hull-shell -c 'podman run --rm --network=none docker.io/library/postgres@sha256:<digest> postgres --version'
```

- **Network & isolation:** the engine owns the session's network namespace (`--network=none` in `offline`, confined mirror/proxy in `mirror`/`provider`, normal network in `unrestricted`). In restricted modes the engine pulls nothing. Nested containers see only bind mounts inside the workspace (files created by nested root belong to your host user), the library's read-only image store, and private process/hostname views. Two sessions never share an engine.
- **Storage lifecycle:** the launcher starts the engine before the session and removes the engine and its ephemeral storage on exit or signal (a subsequent launch cleans up remnants of a `SIGKILL`'d session).
- **Storage driver:** nested containers and image builds run on the kernel's overlay file system, with no FUSE mount program, over the engine's session storage and the library's read-only image store. A nested container started with `--userns=keep-id` takes about 1.5 s longer to start than one in the default user namespace (about 60 ms, measured on a macOS Podman Machine); prefer the default user namespace when a test starts many short containers.
- **Budgets:** the engine and all its nested containers share the session's CPU limit. The agent has the same limit, and the two containers get equal CPU weights, which matter when both are busy. The engine gets the session's memory limit minus 2 GiB, with a preferred minimum of 512 MiB capped at the session's memory limit. Its task limit is 90% of the session's task limit rounded down, with a minimum of 128 tasks even if the session limit is lower. The launcher warns when a minimum changes the calculated memory or task limit.
- **Exec sessions:** the engine cleans up a finished exec session 15 seconds after it ends. Until then each exec holds two engine tasks, so a sustained rate of N execs per second holds about 30 × N tasks.
- **Nested task limits:** nested containers have no task limit of their own. The engine's task limit bounds them together, so one container that keeps forking can use all of it, and the engine's API can then stop answering. To limit one container, start it with `--pids-limit=<n>`, which works where the engine has the `pids` controller (see "Explicit nested limits" below).
- **Hardening exceptions:** only the engine container relaxes the standard container policy, strictly as nested rootless Podman requires: `SETUID`, `SETGID`, `SYS_CHROOT` (with `no-new-privileges` kept on), an initial root-in-userns cgroup-delegation step holding `CHOWN` only until it hands off the cgroup subtree (afterwards `CHOWN` stays unreachable in the bounding set), the TUN device, unmasked procfs, SELinux labeling disabled (`label = false` in engine `containers.conf`), a derived seccomp profile adding `sethostname` and `setdomainname`, `io.containers.capabilities` declaring those four capabilities, and `--userns=keep-id:uid=1000,gid=1000` (needs 65,535 contiguous subordinate IDs).
- **Host `/sys` visibility:** because the session joins the engine's network namespace, rootless Podman bind-mounts the host's `/sys` read-only into the session (so `/sys/class/net` lists host interface metadata, while `/proc/net/dev` and the network namespace itself remain loopback-only).

The default session limits of 4 CPUs, 6 GiB, and 1024 tasks yield 4 CPUs,
4 GiB, and 921 tasks for the engine. A session configured with 8 CPUs,
12 GiB, and 2048 tasks gives its engine 8 CPUs, 10 GiB, and 1843 tasks.
The host must delegate the corresponding controller for each cgroup limit.
When the task limit uses the process rlimit fallback, the engine's first
process sets the derived limit for the engine and its descendants.

### Systemd containers and nested limits

On an eligible engine (private cgroup namespace with read-write `nsdelegate` cgroup v2 root owned by the user namespace root — true on native Linux with the `systemd` cgroup manager and on Windows Podman Machine `cgroupfs`), nested containers get their own cgroups and can run `systemd` as PID 1 (for example to test Ansible roles):

```bash
podman run --detach --name target --systemd=always docker.io/rockylinux/rockylinux@sha256:<digest>
podman exec target timeout 120 sh -c 'until systemctl is-system-running | grep -qE "^(running|degraded)$"; do sleep 1; done'
podman exec target systemd-run --unit=probe --property=Type=oneshot /bin/true
```

Use the polling loop rather than `systemctl is-system-running --wait` when the init image lacks D-Bus.

- **Explicit nested limits:** `--memory` and `--pids-limit` on nested containers work for every controller delegated to the rootless engine (`memory` and `pids` on native Linux with `systemd`; none on Windows Podman Machine `cgroupfs`, where explicit nested limits fail and systemd unit settings such as `MemoryMax=` or `TasksMax=` have no effect).
- **Protected outer budgets:** the engine's root cgroup limit files stay unwritable from both the engine and nested containers.
- **Ineligible hosts (for example cgroup v1):** launch prints a notice that systemd containers and explicit nested limits are unavailable and continues without them.

## SELinux & AppArmor

On SELinux hosts, `--hull-setup` labels the toolchain library with `container_file_t:s0`, and `--hull-toolchain add` or a launch that creates a new library labels it while empty. `add`, `verify`, and session launches refuse an existing unlabeled library with setup and `chcon` guidance rather than relabeling it; `list`, `remove`, and `verify` never create a missing library. **SELinux and AppArmor enforcement remain untested** for binaries stored in the toolchain library and for nested `systemd` containers — profile any added tools yourself on enforcing hosts (see [docs/security.md](security.md#selinux--apparmor)).
