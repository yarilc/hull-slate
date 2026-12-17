# Spec Delta

## ADDED Requirements

### Requirement: Old-format image store is refused
A store whose `overlay/.has-mount-program` marker reads `true` is old-format: an earlier Hull wrote it for fuse-overlayfs. `--hull-toolchain add`, `restore` and `verify` SHALL refuse an old-format store for a toolchain that lists images, before they fetch, store or check anything, with the store's name and setup's rebuild guidance. Toolchains without images and `remove` SHALL work as before. A store without that marker content SHALL NOT be refused.

#### Scenario: Add on an old-format store
- **GIVEN** the library's store marker reads `true`
- **WHEN** the operator runs `--hull-toolchain add` with a recipe that lists an image
- **THEN** the command fails with the rebuild guidance before fetching, and the library, its index and the store are unchanged

#### Scenario: File toolchain beside an old-format store
- **GIVEN** the library's store marker reads `true`
- **WHEN** the operator adds or verifies a toolchain that lists no image
- **THEN** the command proceeds as before and leaves the store unchanged

#### Scenario: Restore on an old-format store
- **GIVEN** the library's store marker reads `true`, and a saved recipe that lists an image is missing from the library
- **WHEN** the operator runs `--hull-toolchain restore`
- **THEN** that recipe fails with the rebuild guidance before it is fetched, independent saved recipes are still restored, and the command exits nonzero

#### Scenario: Verify on an old-format store
- **WHEN** the operator runs `--hull-toolchain verify` for a toolchain that lists an image, on a library whose store marker reads `true`
- **THEN** the command fails with the rebuild guidance and starts no check engine

#### Scenario: Remove from an old-format store
- **WHEN** the operator removes an image toolchain from a library whose store marker reads `true` and no session engine runs
- **THEN** the toolchain and the images no other toolchain lists are deleted, the index is regenerated, and the marker still reads `true`

#### Scenario: New store
- **WHEN** the library has no store yet, or its store marker reads `false`
- **THEN** the commands proceed as before

### Requirement: Restore reports local images lost with the machine
Before `--hull-toolchain restore` installs a saved recipe, it SHALL check that every local image the recipe lists exists, by its image ID, in the dedicated machine's rootless engine. A missing one SHALL fail that recipe before anything is fetched, naming the image and saying that a machine recreation loses local images: build the image again in the machine, for example with the kit that built it, and add the recipe that build writes. Independent saved recipes SHALL still be restored.

#### Scenario: Local image lost with the machine
- **GIVEN** the saved recipes of `db`, which lists a local image, and `solo`, which lists none, and a recreated machine whose engine lacks that image
- **WHEN** the operator runs `--hull-toolchain restore`
- **THEN** `db` fails naming its image ID and the rebuild step before any store or fetch operation, `solo` is restored, and the command exits nonzero

#### Scenario: Local image still present
- **WHEN** the machine's engine still has the saved recipe's local image under the recorded ID
- **THEN** `restore` installs the toolchain as before

### Requirement: Local images on machine hosts are documented
Documentation SHALL state that on macOS and Windows `--hull-toolchain add` looks up a local image in the dedicated Podman machine's rootless engine, so the image is built or loaded there, not on the host or in another machine. It SHALL state that a kit building such an image runs under the machine lease, and that recreating the machine loses local images, so their toolchains are built and added again instead of restored.

#### Scenario: Kit author reads where to build a local image
- **WHEN** an operator or a kit author reads `docs/toolchains.md`
- **THEN** it states that on macOS and Windows a local image must exist in the dedicated machine's rootless engine before `add`
- **AND** it links the machine lease sections of `docs/macos.md` and `docs/windows.md` for kits that build the image

#### Scenario: Missing local image on a machine host
- **WHEN** an operator on macOS or Windows reads the documentation after `add` reported that the host engine has no local image
- **THEN** it explains that the host engine there is the dedicated machine's engine, and that an image built in another machine must be built again in the dedicated one

#### Scenario: Machine recreated
- **WHEN** an operator reads the restore and local-image sections of `docs/toolchains.md` before recreating the machine
- **THEN** they state that `restore` cannot bring back a toolchain with a local image, and that its kit, or another build of the image, builds it in the new machine and writes the recipe to add

## MODIFIED Requirements

### Requirement: Read-only image store in the library
The library SHALL keep recipe images in one image store inside it, written only by `--hull-toolchain`. The command SHALL write the store through a helper container of the installed engine image, using the host's network and the host CA trust saved by setup. The helper, without a FUSE device, SHALL write the kernel overlay format. The store SHALL keep each image's registry digests. An image shared by several toolchains SHALL be stored once and kept until no toolchain lists it.

#### Scenario: Digests kept
- **WHEN** `add` pulls an image by the digest of a multi-platform index
- **THEN** both the index digest and the platform digest resolve to that image in a session engine

#### Scenario: Shared image
- **WHEN** two toolchains list the same image and one of them is removed
- **THEN** the image stays in the store until the other toolchain is removed too

#### Scenario: Helper container scope
- **WHEN** `add` writes the store
- **THEN** its helper container mounts only the store and, when host CA trust is enabled, the CA bundle, and no workspace, state or installation path

#### Scenario: Store in the kernel overlay format
- **WHEN** `add` stores an image whose layers delete or replace files of lower layers
- **THEN** the store's layers hold no `.wh.` whiteout files, its marker reads `false`, and a session engine lists the same files in a container of that image as the host engine does
