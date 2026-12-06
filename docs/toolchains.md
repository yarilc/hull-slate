<!-- Generated from hull-core docs/templates/toolchains.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Toolchains & Container Tests

`hull-slate` mounts a host-managed toolchain library read-only (`nosuid,nodev`) at `/toolchains` in every session, shared across all wrappers. Toolchains add compilers, runtimes, or container images without rebuilding the runtime image, opening the network, or granting host Podman access.

- **Location:** `${XDG_DATA_HOME:-~/.local/share}/hull-toolchains` (override with `HULL_SLATE_TOOLCHAINS_DIR`). Must stay outside workspaces, state directories, and installations. On macOS and Windows Podman Machine hosts, extracted binaries and the `.images/` OCI store stay on this fast native Linux storage inside the machine, while normalized recipe JSON snapshots are automatically persisted on the host under `${HOME}/.config/hull/shared/toolchains/` (`~/.config/hull/shared/toolchains/` on macOS, `%USERPROFILE%\.config\hull\shared\toolchains\` on Windows) so toolchains can be restored after machine recreation.
- **Disable for one launch:** `HULL_SLATE_TOOLCHAINS=0`.
- **Live updates:** toolchains added or removed on the host appear in running sessions without restarting (the first image toolchain requires a new session so a session container engine starts).

## Managing the Library

Run host commands with `--hull-toolchain` as the first argument:

```bash
hull-slate --hull-toolchain add ~/recipes/x.json   # install or replace a recipe
hull-slate --hull-toolchain list                   # show installed toolchains
hull-slate --hull-toolchain remove java21          # remove a toolchain
hull-slate --hull-toolchain verify [java21]        # re-check against current runtime image
hull-slate --hull-toolchain restore [java21]       # rebuild missing toolchains from host-saved recipes
```

- **Host recipe snapshots & restore:** when running through the macOS or Windows Podman Machine entry, successful `add` saves a normalized schema-2 recipe to `${HOME}/.config/hull/shared/toolchains/<name>.json` and `remove` deletes it. After recreating the machine, `--hull-setup` offers interactively to restore missing saved toolchains, or you can run `--hull-toolchain restore [<name>]` anytime (dependencies in `requires` are installed in topological order; recipes pointing at deleted local archives are reported individually without blocking unrelated recipes).

- **Outside-workspace rule:** keep recipe JSON files outside project directories (for example in `~/recipes` or a standalone toolchain repository). `add` refuses any recipe inside the current directory (its parent when worktree scope is saved) or state directories before fetching anything. Local archives pinned by SHA-256 inside a recipe are not subject to this restriction.
- **Fetching & verification:** `add` prints each digest-pinned image or HTTPS archive URL before fetching and requires no `HULL_SLATE_MAINTENANCE=1` (because every source is pinned by digest or SHA-256 and `add` never builds images). Archive downloads allow HTTPS only (including redirects), honor host CA trust when enabled, verify SHA-256 before extraction, reject path traversal / absolute paths / device nodes / escaping links, clear setuid/setgid bits, and reject overlapping files across sources.
- **Offline check & atomic updates:** changes take a library lock, run the recipe's `check` command offline inside the runtime image with session hardening, record the verified base image digest, and publish atomically. After `--hull-setup` updates the runtime image, setup re-verifies toolchains whose verified base changed; failed checks stay visible under `/toolchains` but lose default `PATH` entries until `verify` passes.

## Standalone Toolchain Repositories

Ready-to-use, versioned, dual-architecture (`x86_64` and `aarch64`) toolchain recipes, image build scripts, and companion dependency mirror profiles live in nine dedicated repositories:

| Repository | Toolchains / images | Companion mirror profiles |
| --- | --- | --- |
| [`go-toolchain`](https://github.com/yarilc/go-toolchain) | Go toolchain (`go`) | Go proxy / `sumdb` template |
| [`jvm-toolchain`](https://github.com/yarilc/jvm-toolchain) | Eclipse Temurin JDK 21 (`java21`) and Apache Maven 3.9 (`maven3.9`) | `maven-central` |
| [`python-toolchain`](https://github.com/yarilc/python-toolchain) | Standalone Python 3.13 (`python3.13`) | `pypi` |
| [`rust-toolchain`](https://github.com/yarilc/rust-toolchain) | Rust toolchain with musl target + `rust-lld` (`rust`) | `crates-io` |
| [`node-toolchain`](https://github.com/yarilc/node-toolchain) | Node.js 24 (`node24`) | `npm` |
| [`rocky9-systemd-toolchain`](https://github.com/yarilc/rocky9-systemd-toolchain) | Rocky Linux 9 systemd target image | `rocky9` (`x86_64`, `aarch64`) |
| [`al2023-systemd-toolchain`](https://github.com/yarilc/al2023-systemd-toolchain) | Amazon Linux 2023 systemd target image | `al2023` (`x86_64`, `aarch64`) |
| [`ubuntu-24.04-systemd-toolchain`](https://github.com/yarilc/ubuntu-24.04-systemd-toolchain) | Ubuntu 24.04 systemd target image | — |
| [`docgen-toolchain`](https://github.com/yarilc/docgen-toolchain) | Document generation container image (`docgen`) | — |

## Using Toolchains in a Session

The library generates `/toolchains/toolchains.md` (human/agent guide with usage rules, commands, mirror profile names, notes, and image examples) and `/toolchains/index.json`.

- **Default toolchains (`default: true`)** are appended **after** the runtime image's `PATH`, so they never shadow the image's own `node` or `python3`. Two default toolchains cannot share a command or variable name.
- **Any toolchain** (including non-default versions or toolchains added while the session is running) runs with:

```bash
. /toolchains/<name>/env.sh && <command>
```

## Writing Custom Recipes

Schema 2 recipe fields:

| Key | Meaning |
| --- | --- |
| `schema`, `name`, `version` | `2`; `[a-z0-9][a-z0-9._-]*`; free version string |
| `sources` | 1–16 file sources extracted in order (optional when `images` is present) |
| `images` | 1–16 container images for the session container engine |
| `registries` | Optional mirror profile names auto-activated for eligible default toolchains |
| `path` | Relative directories added to `PATH` (default `["bin"]`) |
| `env` | `{"toolchain": "<relative path>"}` or `{"value": "<literal>"}` |
| `requires` | Other toolchains loaded first |
| `notes` | Short usage notes printed on `add` and included in `toolchains.md` |
| `check` | Command run offline in the runtime image before acceptance |
| `default` | `true` adds entries to new sessions automatically |

Supported `sources` forms:

| Kind | Keys |
| --- | --- |
| OCI image | `{"image": "<ref>@sha256:<digest>", "path": "/abs/dir", "target": "rel/dir"}` |
| HTTPS archive | `{"url": "https://...", "sha256": "<hex>", "path": "member/dir", "target": "rel/dir"}` |
| Local archive | `{"archive": "/abs/file.tar.xz", "sha256": "<hex>", "path": "member/dir", "target": "rel/dir"}` |

Archives also support `strip_components` in place of `path`. Schema 1 single-`source` recipes remain accepted. Recipes cannot set protected session variables (`PATH`, `HOME`, `LD_*`, `XDG_*`, `HULL_*`, proxy/CA vars, `DBUS_SESSION_BUS_ADDRESS`, or wrapper-protected variables). Point tool caches at `/tmp` with literal values (`/hull-home` is ephemeral or read-only in shared mode, and `/tmp` is `noexec` unless `exec_tmp` is enabled). For dependency downloads in restricted sessions, see [docs/mirrors.md](mirrors.md).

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
- Removing an image toolchain (or replacing one that drops an image) requires no session engine to be running; use `--hull-toolchain remove` so subordinate-ID layers are cleaned up properly (manual removal requires `podman unshare rm -rf`).

#### Local images on macOS and Windows

On macOS and Windows, `--hull-toolchain add` runs inside the dedicated `hull` machine. It looks for a recipe's local image in that machine's rootless engine, which its errors call the host engine.

- **Where the image must be:** build or load the image in `hull`. An image in another Podman machine, such as `podman-machine-default`, or on the Mac or Windows itself, is not visible there, and `add` stops with `The host engine has no local image sha256:...`.
- **Recovery:** build the image again in `hull`, which rewrites the recipe with the new image ID, then run `add` again.
- **Kits that build the image:** because `hull` is stopped while no session uses it, a kit that builds the image starts and stops the machine through the machine lease, exactly as the wrappers do. See [Machine lease for host tools](macos.md#machine-lease-for-host-tools) on macOS and [Machine lease for host tools](windows.md#machine-lease-for-host-tools) on Windows.

## Container Tests & Session Container Engine

Sessions never receive the host Podman socket (`HULL_SLATE_PODMAN=1` is refused). Instead, whenever the toolchain library holds at least one image, every session receives a **private, rootless Podman engine** reachable at `CONTAINER_HOST=tcp://127.0.0.1:2375` (also exported as `DOCKER_HOST` for tools such as Testcontainers). Without library images (or with `HULL_SLATE_TOOLCHAINS=0`), no engine starts and both variables stay unset.

```bash
hull-slate --hull-toolchain add ~/recipes/postgres16.json
hull-slate --hull-shell -c 'podman run --rm --network=none docker.io/library/postgres@sha256:<digest> postgres --version'
```

- **Network & isolation:** the engine owns the session's network namespace (`--network=none` in `offline`, confined mirror/proxy in `mirror`/`provider`, normal network in `unrestricted`). In restricted modes the engine pulls nothing. Nested containers see only bind mounts inside the workspace (files created by nested root belong to your host user), the library's read-only image store, and private process/hostname views. Two sessions never share an engine.
- **Storage lifecycle:** the launcher starts the engine before the session and removes the engine and its ephemeral storage on exit or signal (a subsequent launch cleans up remnants of a `SIGKILL`'d session).
- **Budgets:** the engine and all its nested containers share a budget derived from the session's configured limits. Subtract 2 CPUs and 2 GiB and round 90% of the task limit down. CPU and memory have preferred minima of 1 CPU and 512 MiB, each capped at the corresponding session limit. The engine has a minimum of 128 tasks, even if the session limit is lower. The launcher prints a warning when a minimum changes a calculated value.
- **Hardening exceptions:** only the engine container relaxes the standard container policy, strictly as nested rootless Podman requires: `SETUID`, `SETGID`, `SYS_CHROOT` (with `no-new-privileges` kept on), an initial root-in-userns cgroup-delegation step holding `CHOWN` only until it hands off the cgroup subtree (afterwards `CHOWN` stays unreachable in the bounding set), FUSE and TUN devices, unmasked procfs, SELinux labeling disabled (`label = false` in engine `containers.conf`), a derived seccomp profile adding `sethostname` and `setdomainname`, `io.containers.capabilities` declaring those four capabilities, and `--userns=keep-id:uid=1000,gid=1000` (needs 65,535 contiguous subordinate IDs).
- **Host `/sys` visibility:** because the session joins the engine's network namespace, rootless Podman bind-mounts the host's `/sys` read-only into the session (so `/sys/class/net` lists host interface metadata, while `/proc/net/dev` and the network namespace itself remain loopback-only).

The default session limits of 4 CPUs, 6 GiB, and 1024 tasks yield 2 CPUs,
4 GiB, and 921 tasks for the engine. A session configured with 8 CPUs,
12 GiB, and 2048 tasks gives its engine 6 CPUs, 10 GiB, and 1843 tasks.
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
