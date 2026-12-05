# Tasks

## 1. Adopt and rename

- [x] 1.1 Declare the harness, apply `tools/propagate.py` from `sandbox-ref-59` to `hull-ref-1`, and rename the identity with the design's rules: `git mv` of the entry scripts, profile and launcher part, `identifiers`, docs, `AGENTS.md` and per-wrapper tests. Then re-render the guides from `hull-ref-1`. Verify with `python3 -I ../hull-core/tools/render_docs.py --target . --tag hull-ref-1 --check` and `bash -n hull-slate.sh agent/launcher.sh tests/run-runtime.sh`.
- [x] 1.2 Edit the Purpose sections that name old identifiers directly. Verify with `openspec validate --specs` and `openspec validate adopt-hull-ref-1 --strict`.

## 2. Verify the adoption in the working session

- [x] 2.1 Run the checklist from `tools/propagate.py --checklist`:
  - the unit triad;
  - the legacy-name check, which may report only main specs awaiting this change's deltas;
  - the runner modes where supported.

  Also run the per-wrapper synthetic suites on the host and the restricted wrapper and setup cases on Rocky Linux 9. Compare failures with `main`. Record the results, unavailable checks and follow-ups in `docs/validation.md`, and verify `git diff --check`.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate sandbox-ref-59 hull-ref-1`.
- On Apple Silicon and on Windows PowerShell 5.1, a first `--hull-setup` and a OpenCode session.

## Workflow follow-up

- Synchronize the deltas, then archive, commit and merge. Align the parity table across the six repositories (workspace change, task 4.6).
