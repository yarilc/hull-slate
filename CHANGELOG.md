# Changelog

All notable changes to `hull-slate` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Tunnel grants.** `--hull-acl add --tunnel <host>` stores a project grant
  that lets mirror and provider sessions open CONNECT tunnels to one DNS host
  on port 443. Each project can hold up to 64 read ACLs and up to 64 tunnel
  grants. A grant gives full access to that host. Methods, paths, bodies and
  client credentials pass through the tunnel, and the host can receive session
  data. The command prints this before it stores the grant. Special and private
  addresses stay refused, and the proxy binds the TLS server name to the
  grant's host. `list` and `remove` cover both kinds, and the traffic log names
  the grant of each tunnel. See `docs/mirrors.md`.
- **`--hull-netlog --denied`** groups the denials of a session log by kind,
  host and port. For each CONNECT to port 443 that policy refused, it prints
  the `--hull-acl add --tunnel` command without running it, and it marks
  hosts that the project's grants already hold. Other denials name the reason
  a grant cannot help.
- **`HULL_SLATE_ENGINE`.** `0`, `false` or `no` starts a session without its
  container engine: no `CONTAINER_HOST` or `DOCKER_HOST`, no engine container
  and no read-only host `/sys`. A restricted session without an engine needs no
  engine qualification. Engine errors now name this setting. See
  `docs/toolchains.md`.

### Changed

- Adopt shared reference `hull-ref-23` (previously `hull-ref-22`), which
  brings the shared runtime cases, engine updates and documentation
  changes in this section.
- Adopt shared reference `hull-ref-21` (previously `hull-ref-20`), which
  brings the shared ACL, netlog, engine and mirror changes in this section.
- **Session engine CPU budget.** The private engine gets the same CPU limit
  as the agent, with a default of 4 CPUs.
- **Session engine exec cleanup.** The private engine releases the two tasks
  held by a finished API exec session after 15 seconds instead of 300.
- **Container engine in every session.** Every session starts its private
  container engine, in every network mode and whether or not the toolchain
  library holds images, so the first image toolchain added during a session is
  available in it at once. The launch creates an empty image store when the
  library has none. Every session now waits for the engine's startup, runs
  beside the engine container with its documented hardening exceptions, and
  sees the host's `/sys` read-only. Setup's smoke session starts the engine
  too. `--hull-toolchain remove` still waits for engines that read the image
  store, which now means every open session of any Hull wrapper, and its
  message says so.
- **`HULL_SLATE_TOOLCHAINS=0` keeps the engine.** **Breaking:** a session
  without the library now still has an engine, without the library's images.
  Use `HULL_SLATE_ENGINE=0` for a session without an engine.
- **Mirror sessions run the CONNECT frontend.** Every mirror-enabled session
  sets `HTTP_PROXY`/`HTTPS_PROXY` (both cases) to `http://127.0.0.1:18080`
  with the loopback bypass, so a client that honors them gets a recorded
  CONNECT denial instead of a name resolution failure. In `mirror` mode only
  the project's tunnel grants are admitted. Mirror qualification now checks
  the frontend: a denied authority, then a fixture tunnel with matching and
  mismatched server names. Mirror installations requalify on their next
  launch.
- Pin OpenCode `2.6.5` from the official GitHub release archives, admitted at
  the 2026-12-21 update check (previously `2.4.4`). The provider hosts and the
  policy revision are unchanged. For sessions, the upstream changes include:
  - Claude models above 432k tokens of context are capped at `432,000`, and
    GPT models used with a direct OpenAI API key are capped too. Set `limit.context`
    or disable the `opencode.provider.claude-context-caps` and
    `opencode.provider.openai-context-caps` plugins to opt out.
  - Shell commands of the agent run with `TERM=dumb`, `NO_COLOR=1`, `cat` as
    pager and Git prompts and editors disabled. Inline variables override them.
  - Configuration that OpenCode Console sends for a workspace (model, default
    agent, compaction and others) applies by itself. User and project
    configuration override it.
  - The database migrates forward only. Back up `~/.local/share/opencode` first
    if you may return to an earlier version.
  - Upstream now requires SSE4.2 and POPCNT on x64 CPUs.

### Fixed

- **Session engine in the setup guide.** `docs/setup.md` states that every
  session runs the container engine unless `HULL_SLATE_ENGINE=0`, and that
  sessions on an image store not yet rebuilt start their engine without the
  library's images, instead of without an engine.
- `hull-slate -p <prompt>`, the short form of `--prompt` since OpenCode `2.4.5`,
  gets `--standalone` also when the prompt is a single word that names a
  subcommand, such as `serve`.
- **Nested task limits.** The engine's `containers.conf` no longer sets the
  `pids_limit` that the engine ignored. `docs/toolchains.md` states that nested
  containers have no default task limit, and how to limit one of them.
- **Image tools in the security guide.** `docs/security.md` no longer says
  that the image installs no npm package, which was false for agents
  installed with npm. It says that every npm package or agent CLI an image
  installs comes from pinned inputs, and that every session sets `EDITOR`
  and `VISUAL` to `nano`.

## [1.2.0]

### Added

- **Storage classes.** Sessions get two native Linux guest stores. `/hull-cache`
  (`HULL_CACHE_DIR`) is a per-project cache, kept across sessions and separate
  for each project and state scope. `/hull-scratch` (`HULL_SCRATCH_DIR`) is an
  executable scratch directory removed when the session ends. Both are cleared
  when a Podman Machine is recreated. The ephemeral home moves from `tmpfs` to
  guest scratch, and `/tmp`, `/var/tmp` and `/run` are capped at 128, 64 and
  32 MiB. Exact `HULL_SLATE_AGENTS_DIR=1` mounts the operator's global skills
  read-only at `/hull-home/.agents`. See `docs/security.md`.
- **Trusted mirror cache.** The dependency mirror keeps a cache across
  sessions, projects and wrappers in `~/.cache/hull/mirror/` on the guest,
  mounted only into the egress proxy. Entries are bound to the policy revision
  and the CA bundle, and mutable repository indexes stay uncached. The defaults
  are 2 GiB, 128 MiB per object, 4096 entries and 7 days. With
  `HULL_SLATE_READONLY_STATE=1` an existing cache is mounted read-only. See
  `docs/mirrors.md`.
- **`--hull-cache`** shows and prunes the guest stores: `list [--json]` and
  `prune` with `--project`, `--all-projects`, `--orphaned`, `--mirror`,
  `--scratch`, `--netlog`, `--all`, `--older-than <days>` and `--dry-run`.
  It skips the caches of live sessions and never touches Podman images.
  `--hull-cache help` prints its help.

### Changed

- Adopt shared reference `hull-ref-20` (previously `hull-ref-15`), which
  brings the shared storage, cache, setup and image changes in this section.
- **Toolchain state (breaking).** A schema 3 recipe can no longer declare
  `state` below `.cache/`; only `.config/`, `.local/share/` and
  `.local/state/` remain. `--hull-toolchain check` and `add` refuse such a
  recipe. See `docs/toolchains.md`.
- Move the runtime base to Node.js 24.24.0 (`node:24-bookworm-slim`,
  Debian 12.15), supported until 2028-04-30 (previously Node.js 22.24.0 on
  `node:22-bookworm-slim`, supported until 2027-04-30), with the reference
  change `migrate-hull-runtime-node24`. The image carries the glibc fix of
  DLA 4975-1. Rerun `--hull-setup` after the update, because the image
  identity changes.
- Pin the guard compiler image to Alpine Linux 3.25.1 with gcc 15.2.0-r9,
  musl-dev 1.2.6-r7 and binutils 2.45.1-r1 (previously Alpine 3.20, out of
  support since 2026-04-01, with gcc 13.2.1). Setup builds the guard again.
- Pin the egress proxy base to the 2026-12-19 rebuild of
  `python:3.11-slim-bookworm` (`239247b4474b`, Python 3.11.18), which carries
  the glibc fix of DLA 4975-1 (previously `94a8fee35252`).
- Pin the session engine to Podman 6.2.1 (`quay.io/podman/stable:v6.2.1-immutable`,
  previously 6.2.0).
- The toolchains guide points to each kit's GitHub Releases for verified
  archives, and no longer lists a nonexistent Ubuntu kit.
- **Session engine on kernel overlay (breaking for image toolchains).** The session engine and the toolchain store helper run nested containers and image builds on the kernel's overlay file system instead of fuse-overlayfs, and no longer get the FUSE device; the engine's hardening exceptions and its qualification follow. Two parallel systemd test targets ran 2.8 times faster in the measurements. An image store written by an earlier release must be rebuilt once: setup deletes it when no toolchain lists an image, and otherwise stops with the steps for macOS and Windows (recreate the machine and restore) or native Linux (remove, rerun setup, add). Until then, `--hull-toolchain add`, `restore` and `verify` refuse image toolchains, and sessions start without an engine. Nested containers started with `--userns=keep-id` take about 1.5 s longer to start. See `docs/setup.md`.
- On macOS and Windows, the guidance for an image store written by an earlier release also names the toolchains with local images, which the restore after the machine recreation cannot bring back, with their rebuild: build the image again in the new machine, for example with its kit, and add the recipe that build writes. `--hull-toolchain restore` reports a saved recipe whose local image is missing from the machine before it fetches anything, instead of failing after the download with a step that cannot work. See `docs/setup.md` and `docs/toolchains.md`.
- Documented in `docs/setup.md`, `docs/toolchains.md`, and `docs/mirrors.md` (via `docs/templates/`) that shared host stores (`hull-toolchains` and host-saved recipe snapshots, `hull-mirrors`, and `hull-acl`) are not guaranteed backward-compatible across Hull upgrades, with pre-upgrade removal and post-upgrade reload instructions using `--hull-toolchain`, `--hull-mirror`, and `--hull-acl` while preserving wrapper credentials and persistent toolchain state.
- Setup labels every session engine, egress proxy, and guard toolchain image it builds with `io.hull.product=<wrapper>` and requires a matching product label before reusing an existing image. Different wrappers on the same Podman engine therefore get distinct immutable image IDs while sharing filesystem layers on disk, so `podman ps` lists each session under its own wrapper's tags and rerunning `--hull-advanced-setup` without refresh migrates off pre-existing unlabeled shared images.
- Setup tags a reused proxy image, and an existing toolchain image that compiles the guard, with the release's `setup-<release>` tag, as it already did for the runtime and engine images. The tags of a release now name every image it uses, and a setup that does not activate its candidate removes these tags too.

### Fixed

- The setup guide's manual removal of old `setup-*` tags no longer untags images that installations still use. The proxy, engine and toolchain images are shared by every wrapper whose build inputs are identical, and setup records them by ID, which the previous steps did not check. The new commands keep every tag that a release names or whose image ID a release records, in every installation root of every wrapper on the same engine, and only print the removable tags. The guide also explains why `podman ps` can show another wrapper's tag for the egress and engine containers.

## [1.1.0]

### Added

- Adopt shared reference `hull-ref-15` with project egress ACLs (`--hull-acl`,
  `hull-fetch`), the per-project traffic log (`--hull-netlog`) and persistent
  state for schema 3 toolchains. Use `--hull-toolchain check <recipe.json>` to
  validate a recipe offline.

### Changed

- Update the shared runtime base to Node.js 22.24.0, which includes security fixes.
  Rebuild the runtime image under maintenance to use the updated base.
- **OpenSpec migration (breaking).** The runtime image drops the bundled CLI
  and sessions stop mounting the host's `~/.config/openspec`. Register the
  recipe from the [standalone OpenSpec kit](https://github.com/yarilc/openspec-toolchain)
  with `hull-slate --hull-toolchain add <recipe.json>`. Copy the contents of your
  existing configuration manually into `openspec/.config/openspec/` under
  `~/.config/hull-toolchain-state/` on Linux and WSL or under
  `.config/hull/shared/.config/hull-toolchain-state/` in your desktop home on
  macOS and Windows. See [toolchain state](docs/toolchains.md#toolchain-state).

### Fixed

- `--hull-netlog --follow` emits the selected session's final complete records
  once, in order, even when retention moves the log between reads.
- Release archives include the [OpenCode guide](docs/opencode.md) and validate
  local document paths and headings in both formats. The setup reference links
  to the [Desktop Podman Machine setup](docs/setup.md#desktop-podman-machine-setup)
  section for macOS and Windows.

## [1.0.0] - 2026-12-07

### Added

- Initial `1.0.0` release of `hull-slate`, the Hardened Unprivileged Landlock Launcher for OpenCode (`OPENCODE_VERSION=2.4.4`).
- Enforced `offline`, `mirror`, and `provider` (`opencode`, 32 fixed-host HTTPS providers) egress confinement with Landlock ABI-3 + additive seccomp guard, multiplexed CONNECT proxy, and local qualification (`--hull-qualify`).
- Guided interactive setup (`--hull-setup`, `--hull-advanced-setup`) across Linux/WSL, Apple Silicon macOS (dedicated `hull` Podman Machine), and Windows (`--hull-install` / `--hull-uninstall`).
- Shared host toolchain library (`--hull-toolchain`), private session container engine (`localhost/hull-slate-engine:latest`) with nested systemd support, dependency mirrors (`--hull-mirror`), resource budgets, and opt-in host CA trust.
- Product version file (`VERSION`) and `--hull-version` across Linux/WSL, macOS, and Windows without starting Podman, WSL, or the Podman Machine.
- Shared GitHub Actions CI (`ci.yml`) and release automation (`release.yml`) adopted from `hull-core` tag `hull-ref-6`.

### Changed

- Pinned base runtime image to `docker.io/library/node:22-bookworm-slim` (Node.js 22.23.5 multi-arch) with OpenSpec CLI `2.3.0`.
