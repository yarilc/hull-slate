# Spec Delta

## MODIFIED Requirements

### Requirement: Engine for sessions with library images
A session SHALL get a private container engine when the toolchain library is mounted and its image store holds at least one image. This SHALL apply in every network mode, to OpenCode and `--hull-shell` sessions alike. Otherwise the launcher SHALL create no engine, and `CONTAINER_HOST` and `DOCKER_HOST` SHALL be absent from the session.

#### Scenario: Library with an image
- **GIVEN** the operator added a toolchain with an image
- **WHEN** an offline session starts
- **THEN** the session has a running engine and `CONTAINER_HOST` names it

#### Scenario: Library without images
- **WHEN** a session starts and the library holds only file toolchains, or no toolchains
- **THEN** no engine container exists for it, and `CONTAINER_HOST` and `DOCKER_HOST` are absent

#### Scenario: Library mount disabled
- **WHEN** a session starts with `HULL_SLATE_TOOLCHAINS=0`
- **THEN** no engine container exists for it, even if the library holds images

#### Scenario: First image added during a session
- **GIVEN** a session started without an engine because the library held no image
- **WHEN** the operator adds the first image toolchain
- **THEN** that session still has no engine, and the next session started has one
