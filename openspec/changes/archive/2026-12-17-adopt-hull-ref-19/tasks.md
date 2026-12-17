# Tasks

## 1. Adopt `hull-ref-19`

- [x] 1.1 Dry run and apply `python3 -I tools/propagate.py ../hull-slate hull-ref-18 hull-ref-19`; verify that the manifest pins `hull-ref-19` and that `render_docs.py --check --target ../hull-slate --tag hull-ref-19` exits 0.
- [x] 1.2 Insert the reference's store rebuild steps into `docs/setup.md`; verify that `migration_notes()` returns `[]`.
- [x] 1.3 Validate `adopt-hull-ref-19` with `--strict` and archive it with spec sync; verify that `openspec validate --specs --strict` reports nothing beyond the warnings of `main`.

## 2. Verify adoption in the working session

- [x] 2.1 Run the printed checklist (the unit triad, `legacy-names.py` and the runner-mode probes), the tagged `render_docs.py --check` and `git diff --check`.
- [ ] 2.2 Record the results, the checklist map digest, the reference citation and the pending follow-up in `docs/validation.md` under `Adoption of hull-ref-19`, then run and record the CI-equivalent packaging dry-run on the adoption commit.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-18 hull-ref-19`.
- On each host where this wrapper is installed: rerun `--hull-setup`, then open a session with a library image and confirm its engine runs on kernel overlay.
