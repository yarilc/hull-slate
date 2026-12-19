# Tasks

## 1. Adopt `hull-ref-20`

- [x] 1.1 Dry run and apply `python3 -I tools/propagate.py ../hull-slate hull-ref-19 hull-ref-20`; verify that the manifest pins `hull-ref-20` and that `render_docs.py --check --target ../hull-slate --tag hull-ref-20` exits 0.
- [x] 1.2 Review the two `AGENTS.md` lines that name `.github/scripts/privacy.py`; verify that `migration_notes()` returns `[]`.
- [x] 1.3 Validate `adopt-hull-ref-20` with `--strict` and archive it with spec sync; verify that `openspec validate --specs --strict` reports nothing beyond the warnings of `main`.

## 2. Verify adoption in the working session

- [ ] 2.1 Run the printed checklist (the unit triad, `legacy-names.py` and the runner modes), the tagged `render_docs.py --check` and `git diff --check`.
- [ ] 2.2 Record the results, the checklist map digest, the reference citation and the pending follow-up in `docs/validation.md` under `Adoption of hull-ref-20`, then run and record the CI-equivalent packaging dry-run on the adoption commit.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-19 hull-ref-20`.
- On each host where this wrapper is installed: rerun `--hull-setup`, because the proxy, engine and guard images change.
