# Proposal

## Why

`hull-core` released `hull-ref-18` (merge commit `93259e4`). Since `hull-ref-17`, it completed the four-class storage program:

- `storage-classes-foundation` separates session storage into four classes:
  - `persistent` (host);
  - `cache` (native Linux guest, isolated per canonical project and state scope, at `/hull-cache`, `HULL_CACHE_DIR`);
  - `scratch` (native Linux guest, per session and crash-reconciled, at `/hull-scratch`, `HULL_SCRATCH_DIR`, and the ephemeral `/hull-home`);
  - bounded `memory` `tmpfs` (`/tmp` 128 MiB, `/var/tmp` 64 MiB, `/run` 32 MiB).

  It also adds the profile fields `native.cache_dirs` and `native.scratch_dirs`, the isolated-mode `.cache` and `.npm` guest overlays, and the centralized read-only `<P>_AGENTS_DIR=1` opt-in.
- `trusted-mirror-cache` puts the egress proxy cache on native Linux guest storage, mounted only in the proxy container.
- `guest-storage-hygiene` adds `--hull-cache list|prune` (`setup/cache.py`) and launcher-only cache metadata outside container mounts.

`tools/propagate.py` reports three OpenCode migrations, because the tag's family path table lists `hull-slate` with:

- the shared directories `.local/share/opencode` and `.local/state/opencode`;
- the executable guest cache directory `.cache/opencode`;
- the guest scratch directory `.local/share/opencode/log`;
- no `agent_mounts` destination.

OpenCode's host `~/.cache/opencode` share, its own read-only `.agents` mount in `agent_mounts`, and its 512 MiB executable home `tmpfs` are those migrations:

- The core now owns `/hull-home/.agents` (read-only, opt-in).
- The core refuses an agent mount at that destination.
- The ephemeral home moves to guest scratch.

## What Changes

- Adopt `hull-ref-18` from `hull-ref-17` with `tools/propagate.py`. It does the following:
  - copies the shared files;
  - adds `setup/cache.py`, `tests/test_cache.py` and the fixture `help/cache.txt` files;
  - updates `tests/test_reference_copy.py`;
  - re-renders `README.md`, `docs/{linux,macos,windows,mirrors,security,toolchains}.md` and `help/{main,cache}.txt`.
- **BREAKING:** Move `.cache/opencode` from `native.shared_dirs` to `native.cache_dirs` (`exec: true`) and add `native.scratch_dirs` (`.local/share/opencode/log`) in `agent/profile.json`.
  - Mirror both in `agent/launcher.sh`: `AGENT_SHARED_DIRS=(.local/share/opencode .local/state/opencode)`, `AGENT_CACHE_DIRS=(.cache/opencode:exec)` and `AGENT_SCRATCH_DIRS=(.local/share/opencode/log)`.
  - The host `~/.cache/opencode` is no longer mounted. The extracted `opencode-pty` helper lives in the project's executable guest cache, and OpenCode's logs live in per-session guest scratch.
- **BREAKING:** Remove `opencode_agents_dir` and its `.agents` mount from `agent_mounts()`, and the `HULL_SLATE_AGENTS_DIR` lines from `agent/help.txt`.
  - The core mounts global skills `ro,nosuid,nodev` only for the exact `HULL_SLATE_AGENTS_DIR=1`, and lists the variable among the common variables.
  - `agent_mounts()` keeps only the `/etc/opencode` opt-in.
- Update the wrapper-owned guides:
  - `docs/setup.md`: the reference's SELinux labeling paragraph and the optional read-only `shared/.agents`;
  - `docs/opencode.md`: OpenCode's guest cache, log scratch and read-only state notes;
  - `AGENTS.md` and `docs/network-contract.md`.
- Update the tests:
  - `tests/test_wrapper.py`:
    - no host `.cache/opencode` bind;
    - the executable guest cache and the log scratch in shared and isolated state;
    - the guest-scratch home in place of the home `tmpfs`;
    - 128 and 64 MiB `/tmp` and `/var/tmp`;
    - the core's `ro,nosuid,nodev` `.agents` mount and missing-directory message;
    - guest storage kept off host shares, as the reference's test does.
  - `tests/test_runtime.py`:
    - three host directories;
    - an executable guest cache that stays warm across sessions;
    - a per-session log scratch;
    - an isolated cache outside the state directory;
    - read-only state with a fresh cache.
  - `tests/image-smoke.sh`: the 128 and 64 MiB `tmpfs` capacities.
- Sync the wrapper specifications with the reference, update `container-isolation`, `network-egress` and `shared-launcher` for OpenCode's storage, and add the `storage-classes` and `guest-cache-management` capabilities.

## Capabilities

### New Capabilities

- `storage-classes`: covers the following:
  - the four storage classes;
  - project- and state-scoped guest cache;
  - per-session guest scratch with crash reconciliation;
  - profile guest cache and scratch directories;
  - the read-only global skills opt-in;
  - the trusted mirror cache;
  - launcher-only cache metadata.
- `guest-cache-management`: the `--hull-cache list|prune` host command.

### Modified Capabilities

- `container-isolation`:
  - `Ephemeral home disables image copy-up` and `Launch inputs on SELinux hosts` follow the reference.
  - These requirements follow OpenCode's storage: `Private persistent state preflight`, `Consistent effective HOME and XDG layout`, `Physical bind paths and integration boundaries`, `Explicit ephemeral storage`, `Optional integrations require exact opt-in`, `Isolated persistent state option`, `Engine-provided device mounts allow pseudo-terminals` and `Read-only persistent state`.
- `container-setup`: `Protected complete installation`, `Setup labels wrapper-owned directories on SELinux hosts` and `Persistent non-secret managed launch preferences` follow the reference.
- `dependency-mirror`:
  - `Bounded mirror cache` follows the reference.
  - `Bounded metadata rewrite concurrency and strict route/header parsing` is added.
- `macos-launcher`: `Protected managed installation in the guest`, `Workspace mapping and entry protection`, `Host data directory handoff on macOS` and `Local machine selection` follow the reference.
- `network-egress`:
  - `Single protected agent profile` lists the new profile fields with OpenCode's values.
  - `Qualification preflight resolves host-backed state and guest storage` is added.
- `shared-launcher`:
  - `OpenCode agent launcher part` reflects the centralized `HULL_SLATE_AGENTS_DIR`, `cache_dirs`, `scratch_dirs` and the remaining `HULL_SLATE_SYSTEM_CONFIG` mount.
  - `Guest storage in the shared core` is added.
- `windows-launcher`: `Host-verified Windows NTFS sandbox data directory` and `Windows management command help` follow the reference.

## Impact

- **Changed by tag:**
  - the shared `launcher/`, `network/`, `setup/` and test files listed by the propagation plan;
  - `tests/test_reference_copy.py`;
  - the rendered guides and help;
  - the new `setup/cache.py`, `tests/test_cache.py` and fixture `help/cache.txt` files.
- **Changed locally:** `agent/profile.json`, `agent/launcher.sh`, `agent/help.txt`, `AGENTS.md`, `docs/setup.md`, `docs/opencode.md`, `docs/network-contract.md`, `docs/validation.md`, `tests/test_wrapper.py`, `tests/test_runtime.py`, `tests/image-smoke.sh` and `openspec/specs/`.
- Effects on existing users:
  - **OpenCode cache:** it is rebuilt once per project in guest storage. The host `~/.cache/opencode` stays untouched but is no longer used.
  - **OpenCode logs:** they no longer persist after the session.
  - **Global skills:** these users keep setting `HULL_SLATE_AGENTS_DIR=1`. A missing directory now fails with the core's `requires an existing directory` message.
- **Home and `tmpfs`:**
  - Sessions keep the executable ephemeral home on per-session guest scratch instead of RAM.
  - `/tmp` stays executable for OpenTUI, but shrinks to 128 MiB.
  - `/var/tmp` shrinks to 64 MiB.
