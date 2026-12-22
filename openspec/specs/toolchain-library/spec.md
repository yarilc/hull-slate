# toolchain-library Specification

## Purpose

Let the operator supply extra file toolchains and pinned container images to agent sessions from a host library shared by all wrappers, read-only and without host Podman delegation, network changes or session restarts (running image toolchains through the private session container engine).

## Requirements

### Requirement: Shared operator-managed library
The toolchain library SHALL be one host directory shared by all wrappers, `${XDG_DATA_HOME:-$HOME/.local/share}/hull-toolchains` unless `HULL_SLATE_TOOLCHAINS_DIR` names another absolute path. It SHALL be caller-owned and private (`0700`), and SHALL NOT be, contain or lie inside the workspace, a state directory or the installation. Only the operator's `--hull-toolchain` command SHALL change it.

#### Scenario: Default location
- **WHEN** neither `XDG_DATA_HOME` nor `HULL_SLATE_TOOLCHAINS_DIR` is set
- **THEN** the library is `$HOME/.local/share/hull-toolchains` for every wrapper

#### Scenario: Unsafe library rejected
- **WHEN** the library is group- or world-accessible, owned by another user, or overlaps the workspace, a state directory or the installation
- **THEN** the session launch fails before any container or image operation, naming the library path
- **AND** the toolchain command fails the same way for an unsafe mode or owner, or an overlap with the installation or a state directory

### Requirement: Relocatable toolchains from pinned sources
A toolchain SHALL be described by a recipe with a name, a version, file sources, images, relative `PATH` entries, environment variables, required toolchains, notes for the agent, a check command and a default flag, and SHALL have at least one file source or one image. Each source SHALL be a subpath of an OCI image referenced by `@sha256:` digest, an HTTPS archive URL with its SHA-256, or a local archive file with its SHA-256. Sources SHALL be extracted in order into one toolchain root, each optionally limited to one subtree and placed at a relative directory of the root. An environment value SHALL be a path relative to the toolchain root or a literal. Names SHALL match `[a-z0-9][a-z0-9._-]{0,63}`. Recipes with the previous single-source schema SHALL remain valid.

#### Scenario: Image source without digest
- **WHEN** a recipe names an image by tag only
- **THEN** `add` fails without pulling or changing the library

#### Scenario: Archive checksum mismatch
- **WHEN** the SHA-256 of a downloaded or local archive differs from the recipe
- **THEN** `add` fails before extracting it, and the library is unchanged

#### Scenario: Unsafe archive content
- **WHEN** the source contains absolute paths, parent traversal, device nodes or links that resolve outside the toolchain root
- **THEN** `add` fails and the library is unchanged

#### Scenario: Literal environment value
- **WHEN** a recipe sets `GOCACHE` to the literal `/tmp/go-build` and `JAVA_HOME` to the toolchain root
- **THEN** `env.sh` exports `/tmp/go-build` and `/toolchains/<name>` respectively
- **AND** a value containing a newline or a NUL character is rejected

#### Scenario: Extracted permissions
- **WHEN** a toolchain is installed
- **THEN** its files belong to the caller, keep their executable bits, and have no setuid or setgid bit

#### Scenario: Several sources in one toolchain
- **WHEN** a recipe lists the compiler, package manager and standard library archives of one Rust release, each limited to its component subtree
- **THEN** `add` extracts them into one toolchain root and runs the check on the merged tree

#### Scenario: Two sources provide the same file
- **WHEN** two sources of one recipe would both create the same file in the toolchain root
- **THEN** `add` fails naming the file, and the library is unchanged

#### Scenario: Previous single-source recipe
- **WHEN** an operator adds a recipe written for the previous schema, with one `source` object and a local archive path
- **THEN** `add` installs it as before

#### Scenario: Image-only recipe
- **WHEN** an operator adds a recipe with one digest-pinned image and no file sources
- **THEN** `add` installs it as a toolchain without a toolchain root, `PATH` entries or environment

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

### Requirement: Verified against the runtime image
Before accepting a toolchain, `add` SHALL run the recipe's check command with the toolchain's `env.sh` in the wrapper's runtime image, without network, with the session's identity and hardening, and with the working directory set to `/`, and SHALL fail if it fails. The manifest SHALL record the digest-pinned base image named by the installed `Containerfile`. For a recipe with images, the check SHALL run the same way with `CONTAINER_HOST` naming a temporary engine configured like a session's, without network, whose image store includes the new images. `verify` SHALL rerun the check and update that record.

#### Scenario: Incompatible toolchain
- **WHEN** the check command fails in the runtime image, for example because the toolchain needs a newer C library
- **THEN** `add` fails, shows the command output, and the library is unchanged

#### Scenario: Verified base recorded
- **WHEN** `add` succeeds
- **THEN** the manifest names the base image digest from the installed `Containerfile` and the verification date

#### Scenario: Check on a host with a domain UID
- **WHEN** `add` or `verify` runs as a caller whose UID cannot be used for an engine-side chown under `--userns=keep-id`, with a runtime image whose `WORKDIR` is missing from its layers
- **THEN** the check container starts in `/`, and the engine creates no working directory

#### Scenario: Image check without network
- **WHEN** `add` installs a recipe whose check command runs its image by digest through `podman run`
- **THEN** the check runs in the runtime image against a temporary engine without network, and `add` fails, leaving the library unchanged, if the image cannot run offline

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
- **THEN** `toolchains.md` lists each image's pinned reference with an example `podman run` command, states that every session has a container engine unless the operator started it without one, in which case `CONTAINER_HOST` is unset, and states that images added during a session are available at once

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

### Requirement: Default toolchain environment for new sessions
A new session SHALL receive, appended after the runtime image's `PATH`, the `PATH` entries of every default toolchain whose verified base matches the installed `Containerfile`, and its environment variables. Default entries SHALL NOT shadow commands of the runtime image. A toolchain verified on another base SHALL get no default environment, and the launcher SHALL print one warning naming it and `verify`.

#### Scenario: Default toolchain on PATH
- **WHEN** a default toolchain verified for the current base is installed and a session starts
- **THEN** its commands run by name and its environment variables are set

#### Scenario: Default toolchain does not replace the agent's runtime
- **WHEN** a default Node.js or Python toolchain is installed and a session starts
- **THEN** `node` and `python3` still resolve to the runtime image's versions, and the toolchain's versions are used through `env.sh` or by their full path

#### Scenario: Base changed since verification
- **WHEN** the installed `Containerfile` names a base different from a toolchain's verified base
- **THEN** that toolchain stays visible under `/toolchains` but gets no default environment, and the launcher warns once naming it and `verify`

### Requirement: Default toolchains do not conflict
`add` SHALL reject a default toolchain whose commands or environment variable names overlap with another default toolchain. A non-default toolchain SHALL be usable only through its `env.sh` or full paths.

#### Scenario: Conflicting defaults
- **WHEN** `add` installs a second default toolchain that also provides `java` or sets `JAVA_HOME`
- **THEN** it fails and names the conflicting toolchain; the recipe can set `default: false` and the toolchain is then used through `env.sh`

### Requirement: Untested security modules are documented
Documentation SHALL state that on SELinux hosts setup gives the toolchain library the shared container label, that the tools in the library were not tested with SELinux or AppArmor enforcement, and that tools must be profiled by the operator on such hosts.

#### Scenario: Operator reads the toolchain documentation
- **WHEN** an operator reads `docs/toolchains.md` or `docs/security.md` (linked from `README.md`)
- **THEN** it states that setup labels the library on SELinux hosts and that SELinux and AppArmor enforcement remain untested for the tools the library holds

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

### Requirement: Agent variables are declared in the profile
The agent profile SHALL be able to declare the variables and variable prefixes that the agent reads, as an optional list. The profile loader SHALL reject an entry that is not a valid variable name or prefix, a duplicate, or an entry that names a neutral protected variable. A profile without the list SHALL keep the previous protection.

#### Scenario: Valid declaration
- **WHEN** a profile declares `OPENCODE_` and `AZURE_API_KEY`
- **THEN** the profile loads, and both are profile variables for the toolchain library

#### Scenario: Invalid declaration
- **WHEN** a profile declares an entry with a lowercase name, a space, a duplicate, or `PATH`
- **THEN** the profile loader fails naming the field

### Requirement: Archive downloads by the toolchain command
`add` SHALL download an archive source named by URL itself, only over HTTPS with certificate verification, following redirects only to HTTPS URLs. It SHALL trust the host CA bundle saved by setup when host CA trust is enabled, and the system trust otherwise. It SHALL verify the SHA-256 before extracting anything and SHALL keep no downloaded file after the command ends.

#### Scenario: Catalog recipe with archive URLs
- **WHEN** the operator adds a standalone recipe file whose sources are HTTPS archive URLs, without any local archive file or maintenance environment variable
- **THEN** `add` downloads and verifies the archives, installs the toolchain, and leaves no downloaded file behind

#### Scenario: Plain HTTP URL
- **WHEN** a recipe names an `http://` archive URL
- **THEN** `add` fails before any download, and the library is unchanged

#### Scenario: Redirect to plain HTTP
- **WHEN** the HTTPS server redirects the download to an `http://` URL
- **THEN** `add` fails without following it, and the library is unchanged

#### Scenario: Network that re-signs TLS
- **WHEN** setup saved a host CA bundle and the network re-signs TLS with that CA
- **THEN** the download verifies the server certificate against that bundle and succeeds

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

### Requirement: Image entries in recipes
Each image a recipe lists SHALL be an OCI reference pinned by `@sha256:` digest, or a local image named by its full image ID. The image ID SHALL be a `sha256:` value of 64 hexadecimal digits, together with the name the image gets in the store. A recipe without file sources SHALL declare no `PATH` entries, environment variables or default flag.

#### Scenario: Image named by tag only
- **WHEN** a recipe lists `docker.io/library/postgres:16` without a digest
- **THEN** `add` fails without pulling, and the library is unchanged

#### Scenario: Local image by ID
- **WHEN** a recipe lists a local image by its full image ID and a `localhost/` name
- **THEN** `add` copies that exact image from the host engine into the store under that name

#### Scenario: Local image missing or changed
- **WHEN** the host engine has no image with the recipe's image ID
- **THEN** `add` fails naming the ID, and the library is unchanged

#### Scenario: Image-only recipe with environment
- **WHEN** a recipe without file sources declares `PATH` entries, environment variables or `default: true`
- **THEN** `add` fails naming the field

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

### Requirement: Image removal waits for idle engines
`remove`, or an `add` that replaces a toolchain, SHALL delete images from the store only while no session engine reads it. Otherwise it SHALL fail, naming those sessions and stating that every open session of any Hull wrapper reads the store unless it was started without an engine or without the library, so they must all be closed first. The library SHALL stay unchanged. A change that deletes no image SHALL proceed while engines run.

#### Scenario: Remove while a session engine runs
- **WHEN** the operator removes an image toolchain while a session with an engine that reads the store is running
- **THEN** the command fails naming that session, states that every open session must be closed before images can be deleted, and states that the library is unchanged
- **AND** the toolchain and its images remain

#### Scenario: Remove with no engine running
- **WHEN** the operator removes an image toolchain and no session engine is running
- **THEN** the toolchain and the images no other toolchain lists are deleted, and the index is regenerated

#### Scenario: Engines that do not read the store
- **WHEN** the operator removes an image toolchain and the only open sessions were started with `HULL_SLATE_ENGINE=0` or `HULL_SLATE_TOOLCHAINS=0`
- **THEN** the toolchain and the images no other toolchain lists are deleted, and the index is regenerated

#### Scenario: Add while a session engine runs
- **WHEN** the operator adds a new image toolchain while sessions with engines run
- **THEN** the command succeeds, and the running engines can use the new images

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
