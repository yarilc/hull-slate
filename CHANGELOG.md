# Changelog

All notable changes to `hull-slate` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
