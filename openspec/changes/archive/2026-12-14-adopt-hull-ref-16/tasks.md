# Tasks

## 1. Adopt the reference tag

- [x] 1.1 Dry run and apply `tools/propagate.py ../hull-slate hull-ref-15 hull-ref-16`, and review the plan.
  - Verify: the manifest pins `hull-ref-16` and its commit, and the six shared files match the tag.
- [x] 1.2 Replace the manual tag removal in `docs/setup.md` with the reference text, and bring over the abandoned-candidate sentence.
  - Verify: the guide no longer contains `only for a tag that no setup.json names`, and contains `Wrappers share images.` once.
- [x] 1.3 Create this change with the delta specs of the applicable reference changes. Validate it strictly and archive it to synchronize the main specs.
  - Verify: `container-setup` and `shared-launcher` validate strictly, with only warnings that were already on `main`.

## 2. Verify the adoption in the working session

- [x] 2.1 Run the propagation checklist:
  - the reference-copy, alignment and agent-profile unit triad;
  - `tools/legacy-names.py`;
  - `--setup-runtime` and `--wrapper`;
  - the tagged render check;
  - `git diff --check`;
  - the reference PowerShell check on this checkout;
  - the CI-equivalent packaging dry-run on the adoption commit.
- [x] 2.2 Record every command, result, checklist-map digest, reference evidence and pending follow-up in `docs/validation.md`, under "Adoption of `hull-ref-16`".

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh ../hull-slate hull-ref-15 hull-ref-16`.
- After setup runs again from this checkout, check that the recorded proxy and toolchain images carry the new release's `setup-<release>` tag. Also check that the guide's listing prints no tag that a `setup.json` names or records.
