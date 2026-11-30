# Tasks

Run the checks supported by the current Podman Machine working session. Record actual results, skips and unavailable prerequisites in `docs/validation.md`. Use credential-free fixtures and private executable test storage.

## 1. Adopt and verify the tagged shared files

- [x] 1.1 Preserve the OpenSpec planning directory while preparing the clean OpenCode checkout. From `sandbox-container`, rerun `python3 -I tools/propagate.py ../opencode-container sandbox-ref-37 sandbox-ref-38`, then run it with `--apply` and restore the artifacts on the adoption branch. Verify 13 shared updates, four additions, zero removals and the manifest pin `8f5495a6a12b4698e106ebdf0103dafed30811a4`. Run `tests.test_reference_copy`, `tests.test_alignment` and `tests.test_image_pins`. Compare the thin PowerShell entry and `.gitattributes` with the tagged reference.
- [x] 1.2 Run the tagged `test_dependency_mirror`, `test_mirror_profiles` and `test_toolchains` suites. Cover local Go support and strict-ancestor responses, an approved checksum lookup through the separate origin, rejection of unapproved module data, valid and invalid `sumdb` configuration, the four opt-in catalog entries, workspace warnings versus silent toolchain suggestions, and the guide and operator output. Verify host-side probe behavior on the available Rocky Linux 9 Python 3.9 image and run async transport checks on Python 3.11 or later.

## 2. Align OpenCode operator documentation

- [x] 2.1 Update `docs/setup.md`, `README.md` and the relevant current-state contract prose for an operator-managed Go profile with narrow `module_prefixes` and a separate HTTPS `sumdb` origin. Document the four opt-in catalog entries, selection diagnostics, the updated toolchain guide and re-adding installed catalog recipes to refresh metadata. Cover the shared-library compatibility and Linux/Windows setup image refresh. Check the example profile against the tagged schema and compare the documented commands and catalog names with the tagged CLI.

## 3. Verify and record integration

- [x] 3.1 Run the supported `--shared`, `--setup`, `--setup-runtime` and `--qualification` checklist entries in `tests/run-runtime.sh`. Use the available host and private-storage unit and setup suites where the runner prerequisites are absent. Check Bash syntax, Python compilation, supported lint, `git diff --check`, strict OpenSpec validation and a projected sync that keeps all existing scenarios, including the Windows installed-copy scenario. Exercise dependency-mirror management and toolchain profile and note output with disposable state when supported.
- [x] 3.2 Record the tag, tested environments, counts, limitations and pending host checks in `docs/validation.md`. Align the reference and OpenCode rows in `docs/network-contract.md`. Verify the updated evidence against actual results and retain the other wrapper rows and prior OpenCode evidence.

## Follow-up after closure

- After preparing matching images on WSL or native Linux, run `bash tools/adoption-run.sh ../opencode-container sandbox-ref-37 sandbox-ref-38` and `bash tools/mirror-validate.sh ../opencode-container` from `sandbox-container`. With the Go toolchain available, verify a permitted `go get` retains `GOSUMDB=sum.golang.org`, a request for an unapproved module is denied, and provider CONNECT can coexist with the mirror.
- After refreshing OpenCode setup on Windows, run `.\tools\mirror-validate.ps1 -Checkout <Windows checkout>` from `sandbox-container` with Windows PowerShell 5.1 and PowerShell 7. Record the Go and provider mirror results, and run the host-specific Windows and pinned lint checks that were unavailable in the working session.
- After merge, propagate OpenCode's updated parity row through the established cross-repository workflow. Track any defect from a post-closure run in a separate change.
