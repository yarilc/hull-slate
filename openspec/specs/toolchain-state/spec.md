# toolchain-state Specification

## Purpose

Lets toolchains in the operator library keep their own configuration and data between sessions, at the home paths the tools already use, without letting a recipe reach wrapper state or another toolchain's data.

## Requirements

### Requirement: Conflict errors are self-explanatory
The launch-time conflict error SHALL carry the wrapper prefix and SHALL give, for every conflict:
- the toolchain name, version and recipe snapshot path;
- the declared path, the owner of the conflicting path, and the host and container paths;
- why the conflict is refused;
- the remedies: fix and re-add the recipe, `--hull-toolchain remove <name>`, or a launch with `HULL_SLATE_TOOLCHAINS=0`;
- the `check` command and the documentation section.

#### Scenario: Operator reads the error
- **WHEN** a launch stops because of a state conflict
- **THEN** stderr names the toolchain and version, the declared path, the conflicting owner, both host and container paths, the reason, the three remedies, the `check` command and the `docs/toolchains.md` section
- **AND** stderr contains no shell error or Python traceback

### Requirement: Declared state avoids reserved paths
A declared state path SHALL NOT equal, contain, or lie inside `.config/hull-*`, `.agents`, `.cache`, `.npm`, the running wrapper's config, shared, `cache_dirs`, `scratch_dirs`, or `agent_mounts` home paths, any path in the family reserved-path table (including `cache_dirs` and `scratch_dirs`), or another installed toolchain's state path.

#### Scenario: Wrapper configuration directory
- **WHEN** a recipe declares `.config/hull-<product>/cache`
- **THEN** validation fails naming `.config/hull-*` as the reserved owner

#### Scenario: Reserved global skills path
- **WHEN** a recipe declares `.agents` or `.agents/skills` in `state`
- **THEN** validation fails naming `.agents` as reserved

#### Scenario: Another product's shared directory
- **WHEN** a recipe declares `.local/share/example-app` and the family table lists it as a sibling product's shared directory
- **THEN** validation fails naming the owning product and that directory

#### Scenario: Another product's cache or scratch directory
- **WHEN** a recipe declares a path listed in a family product's `cache_dirs` or `scratch_dirs`
- **THEN** validation fails naming the owning product and that directory

#### Scenario: Overlap with another toolchain
- **WHEN** toolchain `a` is installed with state `.config/tool` and a recipe for `b` declares `.config/tool/sub`
- **THEN** `add` fails naming `a`, its path and the declared path, and the library is unchanged

#### Scenario: Replacing the same toolchain
- **WHEN** a new version of toolchain `a` declares the same state paths as the installed `a`
- **THEN** the paths are not treated as a conflict

### Requirement: Family reserved-path table
The shared code SHALL list every family product's configuration directory, shared directories, `cache_dirs`, `scratch_dirs`, and possible `agent_mounts` destinations, including products that declare such paths. A reference test SHALL compare the table with every present sibling and fail on a difference, an unlisted sibling, or a stale adoption-pending entry.

#### Scenario: Wrapper adds a shared directory
- **WHEN** a sibling wrapper's profile gains a shared directory that the table does not list
- **THEN** the reference test fails, naming the product and the path

#### Scenario: Wrapper adds a cache or scratch directory
- **WHEN** a sibling wrapper's profile gains a `cache_dirs` or `scratch_dirs` entry that the table does not list
- **THEN** the reference test fails, naming the product and the path

#### Scenario: A sibling product's paths are reserved
- **WHEN** a schema 3 recipe from any wrapper declares a state path overlapping one of a sibling product's configuration, shared, cache, or mount paths
- **THEN** the recipe check fails naming the product and that path

#### Scenario: Unlisted sibling
- **WHEN** a Hull sibling with a valid profile is present beside the reference but absent from the table
- **THEN** the reference test fails naming that sibling and the table

#### Scenario: A product moves off the bundled OpenSpec release
- **WHEN** a product's manifest no longer pins the release that bundled OpenSpec and its checkout still declares `.config/openspec`
- **THEN** the reference test fails, naming the product and the path, because no adoption-pending entry covers it

#### Scenario: Sibling products transition off an earlier tag onto four-class storage paths
- **WHEN** a sibling product pins a tag after the recorded adoption tag and its checkout still declares a path that the table does not list for it
- **THEN** the reference test fails, naming the product and the path, because no adoption-pending entry covers it

#### Scenario: Adoption-pending entry follows the product's pin
- **WHEN** an adoption-pending entry names a product, a path kind, a path and a reference tag, and the product's checkout differs from the table only by that path
- **THEN** the reference test passes while the product's manifest pins that tag
- **AND** once the manifest pins another tag, the same difference fails the test, naming the product and the path

#### Scenario: Sibling checkout absent
- **WHEN** the reference test runs without a sibling checkout
- **THEN** it skips that product with a message and still checks the others

### Requirement: Isolated and read-only state modes
In isolated state mode, the launcher SHALL add no state mounts, because the isolated home already persists the paths. Each declared path inside the isolated home SHALL pass the isolated containment check. In read-only state mode, the launcher SHALL mount existing state directories read-only, SHALL skip missing ones without creating them, and SHALL NOT pass them to restricted preparation as writable.

#### Scenario: Isolated home
- **WHEN** `HULL_SLATE_STATE_DIR` is set and a toolchain declares `.config/openspec`
- **THEN** no extra mount is added, and data written there persists in the isolated home

#### Scenario: Escaping path in the isolated home
- **WHEN** `.config/openspec` in the isolated home is a symlink that resolves outside it
- **THEN** startup fails with a path-specific isolation error

#### Scenario: Read-only state with a missing directory
- **WHEN** `HULL_SLATE_READONLY_STATE=1` is set, one declared directory exists and another does not
- **THEN** the existing one is mounted read-only, the missing one is skipped, and the launch continues

### Requirement: Launch-time conflicts stop the session
Before the engine starts, the launcher SHALL check every declared state path against the running wrapper's configuration directory, shared directories and `agent_mounts` destinations, including optional mounts enabled for this launch. On any conflict, it SHALL stop the launch, create no state directory, and print one error listing every conflict.

#### Scenario: Conflict with a wrapper shared directory
- **WHEN** an installed toolchain declares `.config/openspec` and the running wrapper still lists `.config/openspec` in its shared directories
- **THEN** the launch stops before the engine starts, and no container is created

#### Scenario: Conflict with an optional hook mount
- **WHEN** an installed toolchain declares a path that an `agent_mounts` destination enabled for this launch contains
- **THEN** the launch stops with the same error

#### Scenario: Several conflicts
- **WHEN** two toolchains each conflict with a wrapper path
- **THEN** the error lists both conflicts, not only the first

### Requirement: Private host state directories
Each declared path SHALL be stored on the host at `<area>/<toolchain>/<path>`. `<area>` SHALL be `$HOME/.config/hull-toolchain-state`, or `<host_root>/shared/.config/hull-toolchain-state` when a host sandbox data directory is active. The launcher SHALL create missing directories privately and SHALL apply the ownership, access, privacy, symlink and SELinux label checks that apply to shared directories. Existing permissions SHALL NOT be repaired recursively.

#### Scenario: First launch with a state-declaring toolchain
- **WHEN** a shared-state session starts on native Linux and toolchain `openspec` declares `.config/openspec`
- **THEN** `~/.config/hull-toolchain-state/openspec/.config/openspec` exists with user-only permissions before the container starts

#### Scenario: Podman Machine host
- **WHEN** the same session starts through the macOS or Windows entry with `<host_root>` active
- **THEN** the directory is `<host_root>/shared/.config/hull-toolchain-state/openspec/.config/openspec`, and it survives recreation of the Podman machine

#### Scenario: Unsafe existing state directory
- **WHEN** an existing state directory is a symlink, belongs to another user or grants group or other access
- **THEN** startup fails before image operations with a prefixed error naming the directory

### Requirement: Recipes can be checked before publication
`--hull-toolchain check <recipe.json>` SHALL validate a recipe on the host without fetching sources, writing the library or starting a container. It SHALL apply the schema rules, the state path rules and the family reserved-path table, and when a library exists, it SHALL also check against the installed toolchains. It SHALL print every problem found and SHALL exit non-zero if there is any.

#### Scenario: Clean recipe
- **WHEN** a kit runs `check` on a valid schema 3 recipe whose state avoids every reserved path
- **THEN** the command exits 0 and prints the declared state paths

#### Scenario: Recipe that conflicts with one product
- **WHEN** `check` runs on a recipe that declares `.local/share/example-app`
- **THEN** it exits non-zero naming the owning product, even when run from another wrapper

#### Scenario: Nothing fetched
- **WHEN** `check` runs on a recipe with an unreachable archive URL
- **THEN** no network request is made, no library or lock is created, no container starts, and only the recipe content is judged

### Requirement: Recipes declare state paths
A schema 3 recipe SHALL be able to declare `state`: 1 to 16 distinct normalized home-relative directory paths strictly below `.config/`, `.local/share/`, or `.local/state/`, with no empty, `.`, or `..` segments, no leading `/`, and no colon, CR, LF, or NUL. Paths below `.cache/` SHALL be rejected with guidance to use `HULL_CACHE_DIR` (`/hull-cache`). Schema 1/2 and image-only recipes SHALL NOT declare `state`.

#### Scenario: Valid declaration
- **WHEN** a schema 3 recipe declares `state` as `.config/openspec`, `.local/share/openspec` and `.local/state/openspec`
- **THEN** validation accepts it

#### Scenario: Cache path rejected from persistent toolchain state
- **WHEN** a schema 3 recipe declares `.cache/tool` in `state`
- **THEN** validation fails naming `.cache/tool`, stating that `.cache/` is excluded from host persistent `state`, and directing caches to `HULL_CACHE_DIR` (`/hull-cache`)

#### Scenario: Path outside the allowed prefixes
- **WHEN** a recipe declares `.ssh/keys`, `.gitconfig`, `.config` or `/hull-home/.config/x`
- **THEN** validation fails naming the path and the allowed prefixes, before fetching anything

#### Scenario: Unsafe path shape
- **WHEN** a recipe declares `.config/a/../b`, `.config//b` or a path containing a colon
- **THEN** validation fails naming the path

#### Scenario: State in an older schema
- **WHEN** a schema 2 recipe declares `state`
- **THEN** validation fails, stating that `state` requires schema 3

### Requirement: Removing a toolchain keeps its state
`--hull-toolchain remove` and an `add` that replaces a toolchain SHALL NOT delete or change its host state directories. Documentation SHALL state where the data lives and how to delete it by hand.

#### Scenario: Remove and re-add
- **WHEN** an operator removes toolchain `openspec` and later adds it again
- **THEN** the next session finds the configuration it had before the removal

### Requirement: State mounted at native paths in shared mode
In shared state mode, every session SHALL mount each state directory of every installed toolchain read/write at `/hull-home/<path>`, so tools find their data without environment overrides. The mounts SHALL be fixed at launch. With `HULL_SLATE_TOOLCHAINS=0`, the session SHALL get no state mounts.

#### Scenario: Data persists across sessions
- **WHEN** a session writes `/hull-home/.config/openspec/config.json` through a toolchain that declares `.config/openspec`
- **THEN** the next session reads the same file

#### Scenario: Non-default toolchain
- **WHEN** a non-default toolchain declares state and the session uses it through its `env.sh`
- **THEN** its state directories are mounted as well

#### Scenario: Toolchain added during a session
- **WHEN** an operator adds a state-declaring toolchain while a session runs
- **THEN** that session gets no new mounts, and the next session does

#### Scenario: Library disabled
- **WHEN** a session starts with `HULL_SLATE_TOOLCHAINS=0`
- **THEN** no toolchain state directory is created or mounted
