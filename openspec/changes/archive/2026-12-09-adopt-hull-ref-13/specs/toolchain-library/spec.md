# Spec Delta

## ADDED Requirements

### Requirement: Schema 3 recipes
Recipes SHALL accept `"schema": 3`, which allows everything schema 2 allows plus the `state` declaration used by toolchain state. Schema 1 and 2 recipes SHALL stay valid and unchanged. A recipe with a schema this wrapper does not support SHALL be rejected, naming the schema, without ignoring unknown fields.

#### Scenario: Runtime and bundle in one toolchain
- **WHEN** a schema 3 recipe lists a pinned Node.js archive placed at `node/` and a local bundle archive providing `bin/openspec`, with `path` `["bin"]`
- **THEN** `add` installs both into one root, the session gets `openspec` but not `node` on `PATH`, and the check runs `openspec --version` offline

#### Scenario: Unknown schema
- **WHEN** a recipe declares `"schema": 4`
- **THEN** `add` and `check` fail naming the schema, and the library is unchanged

### Requirement: Add applies the recipe check first
`add` SHALL run the validation of `--hull-toolchain check` before pulling, downloading or copying any source, and SHALL print each declared state path after installation. The macOS and Windows entries SHALL forward `check` in the same way as the other subcommands.

#### Scenario: Add refuses a state conflict before fetching
- **WHEN** `add` receives a recipe whose state overlaps a reserved path
- **THEN** it fails with the same report as `check`, before any pull or download, and the library is unchanged

#### Scenario: Check from a Podman Machine host
- **WHEN** the operator runs `--hull-toolchain check <recipe.json>` through the macOS or Windows entry
- **THEN** the entry forwards the command, translating a Windows drive path as it does for `add`, and prints the same report
