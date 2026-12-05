# Tasks

## 1. Prepare and apply the reference adoption

- [x] 1.1 Resolve `sandbox-ref-59` in `sandbox-container`. If it is absent, prepare it once for both adoptions from the merged provider change at `26137fb`. Run the available tag-tier checks selected by `python3 -I tools/select-tests.py --tag sandbox-ref-58 26137fb` in full, record each result and unavailability reason in `docs/validation.md`, and update the reference parity row. Verify the annotated release tag contains the merged shared code and specs and record its full commit.
- [x] 1.2 Verify OpenCode's manifest and resolve the missing `sandbox-ref-38` alias to `8f5495a6a12b4698e106ebdf0103dafed30811a4` in a disposable reference clone named `sandbox-container`. Temporarily move this plan out of the clean target and use the clone's `tools/propagate.py` dry run, then `--apply`, with the absolute OpenCode checkout path and the two tags. Restore the plan after the commands, including on failure. Verify the expected 45 modifications, five additions, 12 catalog removals, new pin and local branch. Run `python3 -B -m unittest tests.test_reference_copy tests.test_alignment tests.test_agent_profile` with private workspace scratch storage.
- [x] 1.3 Add the Darwin dispatch to `opencode-container.sh` and verify both thin entries against the release. Review the 21 propagation review lines for affected wrapper-owned references. Move OpenCode-specific README material needed by the regenerated guides into `agent/readme-notes.md` and update `docs/setup.md` for desktop data, explicit library inputs and the new defaults. Confirm the README and six guides match `tools/render_docs.py --target . --tag sandbox-ref-59 --check`.

## 2. Enable provider selection and update runtime expectations

- [x] 2.1 Enable `prompt_for_provider` in OpenCode's `agent/profile.json`. Adapt `tests/test_setup_wrapper.py` to verify explicit first selection, saved and recovered defaults, OpenCode Zen's policy and credential guidance, the new budget defaults and failed activation preserving the previous release and settings. Verify each offered method maps to its existing protected policy with synthetic values. Run the setup wrapper and profile tests with private workspace scratch storage.
- [x] 2.2 Update the default hardening and budget cases in `tests/test_runtime.py`. Keep an explicit 512-task sandbox limit in the existing engine fallback case and verify the derived 460-task engine diagnostic and successful nested run. Exercise the updated assertions with the default runner when prerequisites are available.

## 3. Migrate the wrapper-owned runner

- [x] 3.1 Remove `--shared` from `tests/run-runtime.sh` and limit `--wrapper` to `tests/test_wrapper.py`. Copy the protected installation fixture inputs from `SHARED_CODE` and use the reference launcher test map to remove shared-only network tests. Preserve OpenCode policy, CLI tool and terminal cases. Verify the fixture inventory includes the new desktop files and check runner syntax.
- [x] 3.2 Use per-run names and scoped cleanup in the runtime and network suites. Stage CA inputs on native scratch storage with the same absolute path visible to the engine. Verify the affected engine, CA and cleanup cases with the applicable runner modes when available.

## 4. Verify the adoption in the working session

- [x] 4.1 Prepare `localhost/opencode-cli-engine:latest` from `launcher/engine` when the selected checklist requires it and the session has Podman and pinned inputs. Verify the resulting image identity and capability label, or record the unavailable prerequisite. Read the adopted checklist with `tools/propagate.py --checklist` and the verified reference refs. Run the five selected runner modes (`--setup-runtime`, `--qualification`, `--wrapper`, the default mode and `--network`) where supported. Record the command outcomes, unavailable checks, fixture-only reference evidence and map digest `f124dcd8048337ee3be59f9bd09a2c22206f56bb2c7fb809929868ab1091155b` in `docs/validation.md`. Update the OpenCode parity row and verify `git diff --check` and `openspec validate adopt-sandbox-ref-59 --strict`.

## Follow-up after closure

- On native Linux or WSL, run `bash tools/adoption-run.sh ../opencode-container sandbox-ref-38 sandbox-ref-59` from a reference checkout with the verified old pin and the prepared images.
- On Apple Silicon, verify the managed command, host-backed OpenCode configuration and XDG state, both sizing modes and manual replacement guidance. Register an image toolchain and measure 2 CPUs, 4 GiB and 921 tasks for the default private engine with delegated controllers.
- On Windows PowerShell 5.1, verify installation, both setup modes, the WSL CPU and memory display, host-backed preferences and `tools/windows-validate.ps1`.

## Workflow follow-up

- Synchronize the adoption deltas, archive the completed change and commit and merge it when requested. Update the parity record for the two adoptions through the reference propagation procedure.
