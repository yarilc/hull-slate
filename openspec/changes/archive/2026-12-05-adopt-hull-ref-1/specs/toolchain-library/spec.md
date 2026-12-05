# Spec Delta

## MODIFIED Requirements

### Requirement: Shared operator-managed library
The toolchain library SHALL be one host directory shared by all wrappers, `${XDG_DATA_HOME:-$HOME/.local/share}/hull-toolchains` unless `HULL_SLATE_TOOLCHAINS_DIR` names another absolute path. It SHALL be caller-owned and private (`0700`), and SHALL NOT be, contain or lie inside the workspace, a state directory or the installation. Only the operator's `--hull-toolchain` command SHALL change it.

#### Scenario: Default location
- **WHEN** neither `XDG_DATA_HOME` nor `HULL_SLATE_TOOLCHAINS_DIR` is set
- **THEN** the library is `$HOME/.local/share/hull-toolchains` for every wrapper

#### Scenario: Unsafe library rejected
- **WHEN** the library is group- or world-accessible, owned by another user, or overlaps the workspace, a state directory or the installation
- **THEN** the session launch fails before any container or image operation, naming the library path
- **AND** the toolchain command fails the same way for an unsafe mode or owner, or an overlap with the installation or a state directory

### Requirement: Toolchain command on the host
`--hull-toolchain` SHALL be used alone with `add <recipe.json>`, `list`, `remove <name>`, `verify [<name>]` or `restore [<name>]` on the host without starting a session. `add` SHALL treat its argument as a recipe file path, pull missing digest-pinned images, download archive URLs without maintenance consent, copy local images from the host engine, print each fetched or copied source, and never build an image. Changes SHALL be locked and atomic.

#### Scenario: Pull without maintenance
- **WHEN** `add` needs to pull a digest-pinned image and `HULL_SLATE_MAINTENANCE` is unset
- **THEN** the command pulls the image, names it in its output, and installs the toolchain

#### Scenario: Fetch failure
- **WHEN** a pull or a download fails
- **THEN** `add` fails naming the image or URL, and the library is unchanged

#### Scenario: Concurrent changes
- **WHEN** two `--hull-toolchain` commands change the library at the same time
- **THEN** they run one after the other and the index lists the result of both

#### Scenario: Replace and remove
- **WHEN** `add` installs a name that already exists, or `remove` deletes one
- **THEN** the old directory is replaced or removed only after the new state is complete, and the index is regenerated

#### Scenario: Required toolchains
- **WHEN** a recipe requires a toolchain that is not installed, or `remove` targets a toolchain that another one requires
- **THEN** the command fails naming the missing or dependent toolchain, and the library is unchanged

#### Scenario: Recipe image pulled into the store
- **WHEN** `add` installs a recipe that lists a digest-pinned image
- **THEN** the command pulls it into the library's image store without any maintenance setting, and names it in its output

#### Scenario: List shows installed toolchains only
- **WHEN** the operator runs `--hull-toolchain list`
- **THEN** the output shows the library path and only installed toolchains (or states that no toolchains are installed), without querying the engine or listing bundled catalog entries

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
- **THEN** the guide and installed toolchain entries identify the declared mirror profile names and client settings (such as `cargo --config /opt/hull-egress/client/cargo.toml` and automatic `GOPROXY`/`GOSUMDB`, `MAVEN_ARGS`, `PIP_INDEX_URL`, and `npm_config_registry`)

### Requirement: Read-only session mount with live updates
Every session SHALL mount the library at `/toolchains` read-only with `nosuid` and `nodev`, unless `HULL_SLATE_TOOLCHAINS=0` is set. The launcher SHALL create the library privately when it is missing. A toolchain added or removed on the host SHALL become visible to running sessions without a restart. The mount SHALL add no network, IPC or socket access.

#### Scenario: Toolchain added during a session
- **WHEN** the operator adds a toolchain while a provider-mode session is running
- **THEN** the session can run its check command through `env.sh` without a restart, under the same network restrictions

#### Scenario: Library is read-only for the agent
- **WHEN** a process in the session tries to create, change or remove a file under `/toolchains`
- **THEN** the operation fails

#### Scenario: Mount disabled
- **WHEN** `HULL_SLATE_TOOLCHAINS=0` is set
- **THEN** the session has no `/toolchains` mount and no toolchain environment

### Requirement: Session variables are protected from toolchains
A toolchain SHALL NOT set a variable that the session or a wrapper owns. Profile variables are the running wrapper's prefix, configuration, approval-bypass and credential variables, and the agent variables its profile declares; every other protected variable is neutral and the same in every wrapper. `add` SHALL reject both. `launch-env` SHALL fail on a neutral variable in the index, and SHALL leave a profile variable out of the session with one warning naming the toolchain and the variable.

#### Scenario: Other session variables stay protected
- **WHEN** a recipe sets `HOME`, `PATH`, an `LD_` variable, a proxy or CA variable, the profile's configuration variable, or a variable with the wrapper's or the `HULL_` prefix
- **THEN** `add` fails naming the variable as protected

#### Scenario: Agent variable in a recipe
- **WHEN** a recipe sets a variable that the profile declares as an agent variable, or one that starts with a declared agent prefix, for example `OPENCODE_PERMISSION` or `OPENAI_BASE_URL` in OpenCode
- **THEN** `add` fails naming the variable as protected, and the library is unchanged

#### Scenario: XDG variable in a recipe
- **WHEN** a recipe sets `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, `XDG_RUNTIME_DIR` or another `XDG_` variable
- **THEN** `add` fails naming the variable as protected, and the library is unchanged

#### Scenario: Bus variable in a recipe
- **WHEN** a recipe sets `DBUS_SESSION_BUS_ADDRESS`
- **THEN** `add` fails naming the variable as protected in every wrapper, and the library is unchanged

#### Scenario: XDG variable in an existing index
- **WHEN** the library index lists a default toolchain with an `XDG_` variable
- **THEN** `launch-env` fails with an invalid-environment error, and the session does not start with that variable

#### Scenario: Another wrapper's variable in the shared index
- **WHEN** the shared index lists a default toolchain that sets a variable protected only by the current wrapper's profile, for example its credential or an agent variable, because another wrapper installed it
- **THEN** `launch-env` succeeds without that variable, still emits the toolchain's `PATH` entries and other variables, and prints one warning naming the toolchain and the variable

#### Scenario: Wrapper state location kept
- **WHEN** a wrapper places its state with XDG variables, and default toolchains are installed
- **THEN** new sessions keep the wrapper's XDG values

### Requirement: OpenCode variables are protected from toolchains
The launcher SHALL leave out of every session a default toolchain variable whose name starts with `OPENCODE_` or is one of the provider variables the launcher knows, and SHALL print one warning naming the variable. Toolchain variables SHALL never take precedence over forwarded variables or the wrapper's protected values.

#### Scenario: Toolchain grants approvals without YOLO
- **WHEN** a default toolchain in the index sets `OPENCODE_PERMISSION` or `OPENCODE_CONFIG_CONTENT`, and YOLO is off
- **THEN** the session does not receive the variable, and the launcher prints one warning naming it

#### Scenario: Toolchain redirects a provider
- **WHEN** a default toolchain sets `OPENAI_BASE_URL` or another provider variable
- **THEN** the session does not receive the toolchain's value, and the launcher prints one warning naming the variable

#### Scenario: Other toolchain variables kept
- **WHEN** a default toolchain sets `JAVA_HOME` and an `OPENCODE_` variable
- **THEN** the session receives `JAVA_HOME` and the toolchain's `PATH` entries

#### Scenario: Forwarded value wins over a toolchain
- **WHEN** a default toolchain sets a variable that the operator also forwards with `HULL_SLATE_ENV_VARS`
- **THEN** the session receives the operator's value

### Requirement: Operator recipes outside writable mounts
`add` SHALL refuse a recipe file inside a writable mount that a session started from the current directory would have: the workspace, widened to its parent by the saved worktree scope, and the state directories. The refusal SHALL name the recipe and happen before any fetch. Catalog recipes and local archive files SHALL NOT be subject to this check, because the release protects the former and the recipe pins the latter.

#### Scenario: Recipe written in the workspace
- **WHEN** the operator runs `--hull-toolchain add tools/java.json` from a project directory that contains that file
- **THEN** `add` fails naming the recipe as inside the workspace, fetches nothing, and the library is unchanged

#### Scenario: Recipe kept by the operator
- **WHEN** the recipe is in `~/recipes` and the operator runs `add ~/recipes/java.json` from a project directory
- **THEN** `add` proceeds

#### Scenario: Saved worktree scope
- **WHEN** setup saved the worktree scope and the recipe is in a sibling of the current project
- **THEN** `add` refuses it, because sessions started from the project mount the parent

#### Scenario: Local archive in the workspace
- **WHEN** a recipe kept outside the workspace names a local archive inside it
- **THEN** `add` accepts the archive if its SHA-256 matches the recipe

### Requirement: Read-only image store in the library
The library SHALL keep recipe images in one image store inside it, written only by `--hull-toolchain`. The command SHALL write the store through a helper container of the installed engine image, using the host's network and the host CA trust saved by setup. The store SHALL keep each image's registry digests. An image shared by several toolchains SHALL be stored once and kept until no toolchain lists it.

#### Scenario: Digests kept
- **WHEN** `add` pulls an image by the digest of a multi-platform index
- **THEN** both the index digest and the platform digest resolve to that image in a session engine

#### Scenario: Shared image
- **WHEN** two toolchains list the same image and one of them is removed
- **THEN** the image stays in the store until the other toolchain is removed too

#### Scenario: Helper container scope
- **WHEN** `add` writes the store
- **THEN** its helper container mounts only the store and, when host CA trust is enabled, the CA bundle, and no workspace, state or installation path

### Requirement: Windows drive paths from the Windows entry
When the toolchain command runs from the Windows entry, `add` SHALL translate a recipe path or a local archive path written as a Windows drive path to its drive mount in the machine distribution. It SHALL refuse UNC paths, paths inside a WSL distribution and drives the distribution does not mount, before any fetch.

#### Scenario: Recipe path from PowerShell
- **WHEN** the operator runs `hull-slate --hull-toolchain add C:\Work\recipes\java.json` from PowerShell
- **THEN** `add` reads `/mnt/c/Work/recipes/java.json` in the machine

#### Scenario: Windows archive path in a recipe
- **WHEN** a recipe added from the Windows entry names the local archive `C:\Downloads\node.tar.xz`
- **THEN** `add` reads `/mnt/c/Downloads/node.tar.xz`

#### Scenario: Network share
- **WHEN** the recipe path is `\\server\share\java.json`
- **THEN** `add` fails naming network paths as unsupported, and the library is unchanged

### Requirement: Windows library location is documented
Documentation SHALL state that on Windows and macOS extracted toolchain binaries and the toolchain OCI image store live inside the Podman machine's native Linux storage (shared by all wrappers in that machine), while validated recipe JSON snapshots persist on the host under `${HOME}/.config/hull/shared/toolchains/` (`%USERPROFILE%\.config\hull\shared\toolchains\` on Windows) for restoration via `--hull-toolchain restore` or the post-setup prompt.

#### Scenario: Operator reads the Windows documentation
- **WHEN** an operator reads `docs/windows.md` or `docs/toolchains.md` (linked from `README.md`)
- **THEN** it states that extracted toolchains and their OCI image store live on native Linux storage inside the machine, while recipe snapshots persist under `%USERPROFILE%\.config\hull\shared\toolchains\` and can be restored after machine recreation with `--hull-toolchain restore` or the post-setup prompt

### Requirement: Recipes can name dependency mirror profiles
Schema 2 recipes SHALL accept an optional bounded `registries` array of profile names, including for image-only toolchains. The library SHALL expose the names as optional index metadata. After installation, `--hull-toolchain add` SHALL print the declared mirror profile names and notes. An absent declaration SHALL be treated as empty. A recipe SHALL have no authority to define an upstream or select the network mode.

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
- **WHEN** `--hull-toolchain add` installs a recipe that declares `registries` or `notes`
- **THEN** the command prints the declared mirror profile names and each note after confirming installation

### Requirement: Toolchain commands respect SELinux labels
On engines with SELinux enabled, `--hull-toolchain add` SHALL give a newly created library directory the shared container label (`container_file_t:s0`) while empty and remove it if labeling fails. When an existing library lacks a container-accessible label, `add` and `verify` SHALL stop before any fetch or container operation without relabeling it, giving setup and `chcon` guidance. `list`, `remove` and `verify` SHALL NOT create a missing library directory.

#### Scenario: New library created by add on an SELinux engine
- **WHEN** the engine reports SELinux enabled and `--hull-toolchain add` targets a library directory that does not exist yet
- **THEN** `add` creates the private directory, gives the empty directory the shared container label before writing or extracting files, and proceeds with installation and verification
- **AND** if labeling fails, `add` removes the empty directory and exits non-zero with the `chcon` error before any fetch or container call

#### Scenario: Existing unlabeled library refused by add and verify
- **WHEN** the engine reports SELinux enabled and an existing toolchain library has neither the shared container label nor a fixed filesystem context
- **THEN** `add` and `verify` exit non-zero before any image pull, download or container check, name the library path, and direct the operator to rerun setup or run `chcon -R -t container_file_t -l s0`
- **AND** neither command relabels or modifies the existing directory

#### Scenario: Existing labeled or fixed-context library accepted
- **WHEN** the engine reports SELinux enabled and the existing toolchain library already has `container_file_t` at `s0` or lies on a filesystem mounted with a fixed `context=` option
- **THEN** `add` and `verify` apply no label change and proceed as normal

#### Scenario: Read-only and removal commands do not create a missing library
- **WHEN** the toolchain library directory does not exist and the operator runs `--hull-toolchain list`, `remove <name>`, or `verify`
- **THEN** none of those commands creates the directory
- **AND** `list` reports no installed toolchains without querying the engine, `remove` fails naming the missing toolchain, and `verify` reports no installed toolchain to verify (or fails naming the missing toolchain)

#### Scenario: Engine without SELinux skips library labeling
- **WHEN** the engine reports SELinux disabled
- **THEN** `add` and `verify` query or change no SELinux labels and behave as before

### Requirement: Host-persisted toolchain recipes and restore
When a host sandbox data directory is active, `--hull-toolchain add` SHALL atomically save a normalized schema-2 recipe JSON to `<host_root>/shared/toolchains/<name>.json` after publication, and `remove` SHALL delete it. `--hull-toolchain restore [<name>]` SHALL install missing saved recipes in topological dependency order through the verified `add` pipeline without modifying already-installed toolchains.

#### Scenario: Recipe snapshot saved on add and removed on remove
- **WHEN** the operator runs `--hull-toolchain add` through the macOS or Windows entry and installation succeeds
- **THEN** a normalized regular non-symlink recipe file is written atomically to `<host_root>/shared/toolchains/<name>.json`
- **AND** a later `--hull-toolchain remove <name>` deletes `<host_root>/shared/toolchains/<name>.json`

#### Scenario: Failed add leaves host recipe store unchanged
- **WHEN** `--hull-toolchain add` fails validation, checksum verification, or the runtime image check
- **THEN** no recipe file is written or overwritten under `<host_root>/shared/toolchains/`

#### Scenario: Restore all saved recipes in dependency order
- **WHEN** the Podman Machine is recreated so the guest library is empty, `<host_root>/shared/toolchains/` contains recipes where toolchain `b` requires `a`, and the operator runs `--hull-toolchain restore`
- **THEN** `restore` installs `a` before `b` through the verified `add` pipeline, reports each result, and skips any toolchain already installed in the guest library

#### Scenario: Restore a single named recipe with its required dependency
- **WHEN** the operator runs `--hull-toolchain restore b` where `b` requires `a`, neither is installed, and both recipes exist in `<host_root>/shared/toolchains/`
- **THEN** `restore` installs `a` first and then `b` without installing unrelated saved recipes

#### Scenario: Missing local archive during restore
- **WHEN** a saved recipe references a local archive file that no longer exists on disk and the operator runs `--hull-toolchain restore`
- **THEN** `restore` reports the missing local archive for that toolchain, continues restoring unrelated independent saved recipes, leaves failed recipes uncorrupted, and exits non-zero

#### Scenario: Untrusted or malformed saved recipe rejected
- **WHEN** a file under `<host_root>/shared/toolchains/` is a symlink, has a filename mismatching its `name`, or fails recipe schema validation
- **THEN** `restore` fails naming the offending recipe before fetching or executing any sources
