## ADDED Requirements

### Requirement: Analyzer pin follows the powershell toolchain kit
The wrapper's shared CI workflow SHALL pin the PSScriptAnalyzer version and package hash of the reference check in `hull-core`, and that version SHALL equal the analyzer version that the `powershell` toolchain kit ships. The workflow SHALL be copied unchanged from the adopted reference tag; the reference's host unit test enforces both rules, so a new pin reaches this wrapper only through a new reference tag.

#### Scenario: Pins agree with the kit
- **WHEN** the wrapper adopts a reference tag
- **THEN** its `.github/workflows/ci.yml` names the same PSScriptAnalyzer version and package hash as the reference check at that tag
- **AND** the reference check, run on this checkout in a session with the kit's image registered, imports the pinned analyzer and checks the files

#### Scenario: Kit ships a different analyzer
- **WHEN** the `powershell` toolchain kit ships a PSScriptAnalyzer version other than the pin
- **THEN** the reference's host unit test fails naming both versions, and this wrapper keeps the adopted pin until it adopts a reference tag that changes it
