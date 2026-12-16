# Design

## Decisions

1. **Shared code stays byte-identical to `hull-ref-18`:**
   - `python3 -I tools/propagate.py --apply ../hull-slate hull-ref-17 hull-ref-18` creates `adopt-hull-ref-18` and does the following:
     - copies the shared files;
     - adds `setup/cache.py`, `tests/test_cache.py` and the fixture `help/cache.txt` files;
     - updates the manifest at commit `93259e4`;
     - re-renders the guides and help.
   - The tag already carries the corrected shared `tests/test_alignment.py` (see the reference record), so the triad runs against the final tag.
2. **OpenCode's cache and logs move to guest storage:**
   - `.cache/opencode` leaves `native.shared_dirs` and becomes the profile's only `native.cache_dirs` entry, with `exec: true`, because OpenCode extracts and runs its `opencode-pty` helper there.
     - The core binds it from the project- and state-scoped guest cache, so the helper stays warm across a project's sessions.
     - A different project cannot plant a binary in it.
   - `.local/share/opencode/log` becomes the profile's `native.scratch_dirs` entry. The core binds it from per-session guest scratch below the host data directory, so OpenCode's logs no longer accumulate on the host.
   - `.local/share/opencode` and `.local/state/opencode` stay shared directories with `private_shared_dirs: true`, and `.config/opencode` stays the configuration home. The values match the `hull-slate` entry of the tag's `setup/family-paths.json`.
   - `native.exec_tmp` stays `true`: `/tmp` (now 128 MiB) and the guest-scratch shared-state home stay executable for OpenTUI.
   - With `HULL_SLATE_STATE_DIR`, the core overlays `/hull-home/.cache` and `/hull-home/.npm` from the project's guest cache. It then mounts the deeper `.cache/opencode` and log binds after them, so neither lands in the state directory.
   - With `HULL_SLATE_READONLY_STATE`, the configuration, data and state directories are read-only. `.cache/opencode` then comes from per-session scratch, and an existing log directory still takes its writable scratch bind.
3. **The agent part loses its skills mount:**
   - `opencode_agents_dir` and its `ro` `.agents` entry in `agent_mounts` go.
   - Global skills come only from the core's opt-in. For the exact `HULL_SLATE_AGENTS_DIR=1`, the core does the following:
     - resolves `~/.agents` (or `<host_root>/shared/.agents` on Podman Machine hosts);
     - refuses a missing or inaccessible directory before any engine query, with `HULL_SLATE_AGENTS_DIR=1 requires an existing directory: <path>`;
     - mounts the directory `ro,nosuid,nodev`.
   - `agent_mounts` keeps only the read-only `/etc/opencode` for the exact `HULL_SLATE_SYSTEM_CONFIG=1`.
   - `agent/help.txt` drops the skills lines. The rendered `help/main.txt` lists `HULL_SLATE_AGENTS_DIR` once, among the common variables.
   - `migration_notes()` of `tools/propagate.py` returns `[]` after the change.
4. **Wrapper-owned guides and tests follow the migration:**
   - These files describe the core's read-only skills opt-in, OpenCode's executable guest cache, the per-session log scratch, the guest-scratch home and the new `tmpfs` sizes: `docs/opencode.md`, `docs/setup.md`, `AGENTS.md` and `docs/network-contract.md`.
   - `docs/setup.md` takes the reference's SELinux labeling paragraph and names `shared/.agents` as the optional read-only skills directory.
   - `tests/test_wrapper.py` covers the following:
     - the three host binds without `.cache/opencode`;
     - the executable `/hull-home/.cache/opencode` from the guest project cache;
     - the log bind from per-session scratch;
     - an executable guest-scratch `/hull-home` instead of the `tmpfs`;
     - `/tmp` at 128 MiB (`exec`) and `/var/tmp` at 64 MiB (`noexec`);
     - an isolated-state case whose cache and log binds stay off the state directory;
     - the core's `ro,nosuid,nodev` `.agents` mount and missing-directory message.

     Like the reference's tests, it also does the following:
     - points `XDG_CACHE_HOME` and `XDG_STATE_HOME` at a native temporary directory when its base lies on a host share;
     - ignores per-session scratch paths when it compares engine arguments;
     - clears both variables for the qualification probe, so its guest storage stays below the fixture home.
   - `tests/test_runtime.py` checks the following:
     - the three host directories;
     - no host cache;
     - an executable cache probe that stays warm across two sessions;
     - a per-session log directory and a non-`tmpfs` home;
     - an isolated cache probe absent from the state directory;
     - read-only state with a fresh cache and a writable log.
   - `tests/image-smoke.sh` expects 128 MiB for `/tmp` and 64 MiB for `/var/tmp`.
5. **Delta specs merge the reference changes into the wrapper's requirements:**
   - Each requirement that `storage-classes-foundation`, `trusted-mirror-cache` or `guest-storage-hygiene` touched is merged three ways:
     - base is the reference at `hull-ref-17`;
     - ours is this wrapper;
     - theirs is the reference at `hull-ref-18`.
   - Each conflict keeps the wrapper's wording and adds the reference's storage change. With `<host_root>` active, writable state mounts may also use the shared OpenCode directories under `<host_root>/shared`.
   - The OpenCode-specific requirements of `container-isolation`, `network-egress` and `shared-launcher` are edited by hand, and `Guest storage in the shared core` is added. Nothing is removed: the skills opt-in requirement stays, now with the core as owner.
   - The new `storage-classes` and `guest-cache-management` specs copy the reference's requirements.
     - `storage-classes` keeps the reference's `<P>` placeholder for the variable prefix, explained in its Purpose.
     - `windows-launcher` already defines the placeholder.
     - Elsewhere `<P>_` becomes `HULL_SLATE_`.
   - Delta specs start with `# Spec Delta`, as in this repository's earlier adoptions.
6. **Session-limited checks and packaging dry-run:**
   - `tests/run-runtime.sh` needs a Unix Podman socket. This session denies `AF_UNIX` sockets, so the runner modes are probed and recorded as unavailable. The reference's `hull-ref-18` record holds the shared fixture evidence.
   - `tests/test_wrapper.py` also runs in `localhost/docgen:1.0.0` with `HULL_TEST_TMPDIR` on the container's native root filesystem. There, the provider cases are not blocked by the session's `AF_UNIX` denial, and the qualification probe's guest storage is native. The wrapper's `main` at `hull-ref-17` runs the same way as the baseline.
   - Because shipped guides and help change, the CI-equivalent release packaging dry-run (`--verify-archives`) runs on the adoption commit.
