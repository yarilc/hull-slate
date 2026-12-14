# Tasks

## 1. Adopt `hull-ref-17`

- [x] 1.1 Dry run and apply `python3 -I tools/propagate.py ../hull-slate hull-ref-16 hull-ref-17`; verify manifest pins `hull-ref-17` (`6d60f4a`) and shared files match the tag.
- [x] 1.2 Apply both `docs/setup.md` migrations (`Each wrapper owns its setup image IDs.` and the shared-store upgrade reset checklist with `hull-slate` commands); verify `migration_notes()` returns `[]`.
- [x] 1.3 Validate `adopt-hull-ref-17` with `--strict` and archive with spec sync into `openspec/specs/container-setup/spec.md`.

## 2. Verify adoption in the working session

- [x] 2.1 Run the printed checklist (unit triad, `legacy-names.py`, `--setup-runtime`, `--wrapper`), tagged `render_docs.py --check`, `git diff --check`, and the CI-equivalent packaging dry-run.
- [x] 2.2 Record results, checklist map digest, reference citation, and pending follow-up in `docs/validation.md` under `Adoption of hull-ref-17`.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-16 hull-ref-17`.
