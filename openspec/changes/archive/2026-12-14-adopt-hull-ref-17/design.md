# Design

## Decisions

1. **Shared code stays byte-identical to `hull-ref-17`:**
   - `python3 -I tools/propagate.py ../hull-slate hull-ref-16 hull-ref-17 --apply` creates `adopt-hull-ref-17`, copies `setup/setup.py` and `tests/test_setup.py`, updates the manifest, and re-renders `README.md`, `docs/mirrors.md`, and `docs/toolchains.md`.
2. **Wrapper-owned `docs/setup.md` carries both migrations:**
   - Replaces `"Wrappers share images."` with `"Each wrapper owns its setup image IDs."` so `migration_notes()` clears.
   - Adds the consolidated shared-store upgrade reset checklist naming `hull-slate --hull-toolchain`, `hull-slate --hull-mirror`, and `hull-slate --hull-acl` while noting that wrapper credentials and persistent toolchain state stay intact.
3. **Delta specs mirror `hull-core`'s `container-setup` requirements:**
   - Copies the exact updated `Manual tag removal keeps in-use images` requirement and adds `Per-wrapper setup image identity` and `Upgrade documentation covers shared-store reset`.
4. **Session-limited checks and packaging dry-run:**
   - `localhost/hull-slate:latest` is absent in this session, so runner modes exit 125 and are recorded honestly; the reference's `hull-ref-17` record holds shared fixture and real-Podman evidence.
   - Because shipped guides change, the CI-equivalent release packaging dry-run (`--verify-archives`) runs on the adoption commit.
