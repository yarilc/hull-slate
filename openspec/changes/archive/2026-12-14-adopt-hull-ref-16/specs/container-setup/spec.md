## ADDED Requirements

### Requirement: Release tags on reused images
Setup SHALL tag every image that a candidate release uses with that release's `setup-<release>` tag, under the profile's image name for the image's kind, whether it built or reused the image. This covers the runtime, engine and proxy images, and the toolchain image when the candidate compiles the guard with it. Setup SHALL keep the image's other tags, and these tags SHALL belong to the candidate like the tags of the images it builds.

#### Scenario: Reused proxy image
- **WHEN** setup reuses the previous release's proxy image for a mirror or provider candidate
- **THEN** the image gains the candidate's `<proxy image>:setup-<release>` tag and keeps its earlier tags, including the tags of other wrappers
- **AND** the setup output reports the prepared proxy image tag

#### Scenario: Existing toolchain image compiles the guard
- **WHEN** setup compiles the guard of a restricted candidate with an existing toolchain image
- **THEN** the image gains the candidate's `<toolchain image>:setup-<release>` tag and keeps its earlier tags
- **AND** the setup output reports the prepared toolchain image tag

#### Scenario: Guard binary reused
- **WHEN** setup copies the previous release's guard because its sources are unchanged
- **THEN** it neither runs nor tags a toolchain image for the candidate

#### Scenario: Candidate with reused images is not activated
- **WHEN** setup fails, is cancelled or is interrupted after it tagged reused proxy or toolchain images for its candidate
- **THEN** it removes those candidate tags together with the others it created, and the images keep their earlier tags

### Requirement: Manual tag removal keeps in-use images
The setup guide SHALL describe a manual removal of earlier `setup-*` tags that keeps every tag a release names and every tag of an image a release records by ID. It SHALL consider every release of every installation root, of every wrapper that uses the same Podman engine. The guide SHALL explain that wrappers share an image when its build inputs are identical.

#### Scenario: Proxy image shared by two wrappers
- **WHEN** releases of two wrappers record the same proxy image ID, and only tags created by earlier releases name that image
- **THEN** the guide's commands list none of that image's tags for removal

#### Scenario: Runtime tag named by a release
- **WHEN** a release's preferences name a runtime image tag
- **THEN** the guide's commands do not list that tag for removal

#### Scenario: Tag of an abandoned run
- **WHEN** a `setup-*` tag names an image that no release names or records
- **THEN** the guide's commands list that tag as removable, and removing it does not delete the image

#### Scenario: Another wrapper's tag in the container list
- **WHEN** an operator sees the egress or engine container of a session listed under another wrapper's tag
- **THEN** the guide explains the shared image and shows how to read the image ID of each container
