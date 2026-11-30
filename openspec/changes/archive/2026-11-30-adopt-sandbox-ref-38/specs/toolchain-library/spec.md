# Spec Delta

## MODIFIED Requirements

### Requirement: Self-describing library for the agent

The library SHALL contain a generated `toolchains.md` and `index.json`, and each toolchain SHALL contain a manifest and an `env.sh`. `toolchains.md` SHALL state the usage rules: the toolchains are read-only, the agent must not install toolchains or system packages, and it should ask the operator for missing ones. It SHALL list each toolchain with its version, commands, environment, required toolchains, notes, `env.sh` usage and verified base, and each image with its exact reference and the command form that runs it through the session engine. The guide SHALL include declared mirror profile names and summarize client settings.

#### Scenario: One instruction is enough

- **WHEN** an agent is told only to read `/toolchains/toolchains.md`
- **THEN** that file gives it the installed toolchains and the exact command form `. /toolchains/<name>/env.sh && <command>`

#### Scenario: env.sh sets the toolchain environment

- **WHEN** a session runs `. /toolchains/<name>/env.sh`
- **THEN** that shell has the environment of each required toolchain, then the toolchain's own `PATH` entries first and its environment variables set

#### Scenario: Notes reach the agent

- **WHEN** a recipe has notes, such as setting `GOTMPDIR` under the workspace for `go test`
- **THEN** `toolchains.md` shows them in that toolchain's entry

#### Scenario: Images listed for the agent

- **WHEN** the library holds a toolchain with images
- **THEN** `toolchains.md` lists each image's pinned reference with an example `podman run` command, and states that images are available only in sessions with an engine

#### Scenario: Mirror client guidance reaches the agent

- **WHEN** an agent reads `/toolchains/toolchains.md` in a mirror-enabled session
- **THEN** the guide and installed toolchain entries identify the declared mirror profile names and client settings (such as `cargo --config /opt/sandbox-egress/client/cargo.toml` and automatic `GOPROXY`/`GOSUMDB`, `MAVEN_ARGS`, `PIP_INDEX_URL`, and `npm_config_registry`)

### Requirement: Release catalog of reviewed recipes

The protected release SHALL contain a shared catalog of reviewed recipes. `add <name>` (without `/` and not ending in `.json`) SHALL install that catalog recipe; other arguments SHALL be read as recipe files. Catalog recipes SHALL use only digest-pinned images and HTTPS archive URLs with SHA-256, and language recipes (`go`, `maven3.9`, `python3.13`, `node24`, `rust`) SHALL declare optional mirror profile names and mirror guidance notes. `list` SHALL show uninstalled catalog recipes.

#### Scenario: Toolchain by name

- **WHEN** the operator runs `--container-toolchain add java21`
- **THEN** the release's `java21` recipe is installed, with no recipe file and no environment variable

#### Scenario: Unknown name

- **WHEN** the operator runs `--container-toolchain add jav21`
- **THEN** the command fails naming the available catalog recipes, without fetching anything

#### Scenario: Installed copy without the checkout

- **WHEN** the Windows checkout was deleted after `--container-install` and the operator runs `opencode-container --container-toolchain add go`
- **THEN** the catalog recipe from the installation in the machine is installed

#### Scenario: Available recipes listed

- **WHEN** the operator runs `--container-toolchain list` with only `java21` installed
- **THEN** the output lists `java21` as installed and the other catalog recipes as available

#### Scenario: Language catalog recipes document mirror profiles

- **WHEN** the operator inspects or installs `go`, `maven3.9`, `python3.13`, `node24`, or `rust` from the release catalog
- **THEN** each recipe declares its matching optional mirror profile name in `registries` (`go`, `maven-central`, `pypi`, `npm`, `crates-io`) and carries up-to-date dependency mirror notes instead of claiming downloads require unrestricted networking

### Requirement: Recipes can name dependency mirror profiles

Schema 2 recipes SHALL accept an optional bounded `registries` array of profile names, including for image-only toolchains. The library SHALL expose the names as optional index metadata. After installation, `--container-toolchain add` SHALL print the declared mirror profile names and notes. An absent declaration SHALL be treated as empty. A recipe SHALL have no authority to define an upstream or select the network mode.

#### Scenario: Valid declaration and legacy recipe

- **WHEN** a schema 2 recipe names profiles or a recipe predates the field
- **THEN** the library installs it under the existing schema and offline check rules
- **AND** the index and operator guidance show the optional names when declared

#### Scenario: Destination supplied in a recipe

- **WHEN** a recipe specifies an upstream URL, credential or invalid name in `registries`
- **THEN** validation fails before fetching sources and the installed library is unchanged

#### Scenario: Default toolchain in a mirror-enabled session

- **WHEN** a default toolchain eligible for the session declares an installed profile
- **THEN** the launcher includes that profile in the session's launch-time selection
- **AND** an ineligible or non-default toolchain supplies no automatic activation

#### Scenario: Library disabled or offline

- **WHEN** the library is disabled or the session uses offline networking
- **THEN** recipes add no mirror profile or network access to that session

#### Scenario: Operator sees mirror guidance on add

- **WHEN** `--container-toolchain add` installs a recipe that declares `registries` or `notes`
- **THEN** the command prints the declared mirror profile names and each note after confirming installation
