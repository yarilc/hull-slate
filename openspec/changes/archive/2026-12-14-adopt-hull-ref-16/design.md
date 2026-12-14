# Design

## Decisions

1. **Shared code stays byte-identical to the tag.**
   - `python3 -I tools/propagate.py ../hull-slate hull-ref-15 hull-ref-16 --apply` creates `adopt-hull-ref-16` and copies the six shared files, the manifest and the rendered documents.
   - No shared file is edited here: a defect goes to `hull-core` first.

2. **The guide copies the reference text.**
   - The wrapper's `docs/setup.md` takes the reference's paragraphs unchanged, from "Wrappers share images." through the untag warning, plus the abandoned-candidate sentence.
   - The text names no product. The glob `~/.local/lib/hull-*` covers every wrapper's default root, so one listing protects the images of all wrappers on the engine.
   - The plan's `migration:` line for `docs/setup.md` disappears once the old rule is gone.

3. **Delta specs come from the reference.**
   - The two `container-setup` requirements are copied verbatim. They name no wrapper value.
   - The `shared-launcher` requirement is adapted. This wrapper carries the pin in its shared CI workflow, and the reference's host unit test enforces it, so the requirement states that.
   - Capabilities marked `[not in target]` are left out.

4. **Session-limited checks are recorded, not treated as defects.**
   - `localhost/hull-slate:latest` is absent and Podman cannot pull from `localhost`, so the runner modes exit 125 here.
   - The reference's `hull-ref-16` release record holds the shared tests that use the fixture profiles.

## Spikes

None. The propagation dry run listed the shared files, the documents and the migration step.
