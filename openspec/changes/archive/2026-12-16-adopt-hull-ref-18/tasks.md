# Tasks

## 1. Adopt `hull-ref-18` and migrate storage

- [x] 1.1 Dry run and apply `python3 -I tools/propagate.py ../hull-slate hull-ref-17 hull-ref-18`; verify the manifest pins `hull-ref-18` and the rendered files pass `render_docs.py --check --target ../hull-slate --tag hull-ref-18`.
- [x] 1.2 Migrate OpenCode's storage and update the wrapper's files:
  - In `agent/profile.json`, move `.cache/opencode` to `native.cache_dirs` (`exec: true`) and add `native.scratch_dirs` (`.local/share/opencode/log`).
  - In `agent/launcher.sh`, declare `AGENT_SHARED_DIRS=(.local/share/opencode .local/state/opencode)`, `AGENT_CACHE_DIRS=(.cache/opencode:exec)` and `AGENT_SCRATCH_DIRS=(.local/share/opencode/log)`.
  - Remove `opencode_agents_dir` and its `agent_mounts` entry, and the `HULL_SLATE_AGENTS_DIR` lines from `agent/help.txt`.
  - Re-render the docs and help.
  - Update `docs/setup.md`, `docs/opencode.md`, `AGENTS.md`, `docs/network-contract.md`, `tests/test_wrapper.py`, `tests/test_runtime.py` and `tests/image-smoke.sh`.
  - Verify `migration_notes()` returns `[]` and `bash -n agent/launcher.sh` exits 0.
- [x] 1.3 Validate `adopt-hull-ref-18` with `--strict` and archive it with spec sync; verify `openspec validate --specs --strict` reports no new warnings.

## 2. Verify adoption in the working session

- [x] 2.1 Run the following checks:
  - the printed checklist: the unit triad, `legacy-names.py` and the runner-mode probes;
  - `tests.test_wrapper` on the host and in Docgen, against the `hull-ref-17` baseline;
  - `tests.test_setup_wrapper`;
  - the tagged `render_docs.py --check`;
  - `git diff --check`.
- [x] 2.2 Record the results, checklist map digest, reference citation and pending follow-up in `docs/validation.md` under `Adoption of hull-ref-18`, then run and record the CI-equivalent packaging dry-run on the adoption commit.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-17 hull-ref-18`.
- On a real host, open a shared-state, an isolated-state and a read-only-state OpenCode session, and confirm the following:
  - `/hull-cache` and `/hull-scratch`;
  - the executable guest-scratch `/hull-home`;
  - an executable `.cache/opencode` that stays warm per project;
  - per-session logs;
  - `HULL_SLATE_AGENTS_DIR=1` read-only;
  - OpenTUI startup from the 128 MiB `/tmp`;
  - `--hull-cache list`.
