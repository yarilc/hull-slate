# Changelog

All notable changes to `hull-slate` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
