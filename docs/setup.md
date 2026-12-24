# Interactive sandbox setup

The durable contract is [container-setup](../openspec/specs/container-setup/spec.md).
It is copied unchanged from `hull-core` at tag `hull-ref-23`
(`setup/`); OpenCode values come from `agent/profile.json`. The archived change
`openspec/changes/archive/<date>-add-container-setup/` retains the design, tasks
and delta specifications.

Setup is the mandatory first step for new users. Run
`bash ./hull-slate.sh --hull-setup` from a reviewed checkout,
as the non-root Linux/WSL user who will use the sandbox. On desktop, follow
the [macOS guide](macos.md) or the [Windows guide](windows.md). Podman and its
rootless dependencies must already be installed. Host Python 3, Bash and GNU coreutils
are also required. Setup needs terminal stdin/stdout; redirected answers and
combinations with launch flags or OpenCode arguments are rejected. Help is always
available through `--hull-help` without loading preferences or using Podman.

## Choices and preparation

Basic setup uses provider networking and asks you to choose `anthropic`,
`openai`, `openrouter` or `opencode-zen`. The first run requires an explicit
choice. On rerun or after desktop recovery, Enter keeps a compatible saved
method. Setup records it when the release activates and prints credential
guidance for that provider.

Advanced setup prompts cover network access (`provider`, `mirror`, `offline`, or
`unrestricted`), the API-key authentication method for online
use, shared/fresh isolated state, permission bypass, worktree scope,
host CA trust, installation/command paths and the Podman endpoint. The methods
`anthropic`, `openai`, `openrouter` and `opencode-zen` select the protected
profiles `anthropic-api`, `openai-api`, `openrouter-api` and `opencode-zen`
from the packaged policy. Setup never asks for the key itself. First-run advanced setup
defaults to provider mode with the `anthropic` method, shared state,
ordinary OpenCode permissions, current workspace only and CA trust off.
Accept defaults with Enter; invalid choices are requested again. Existing saved
choices are offered for review on rerun, including a previously selected offline
or mirror mode. The managed launcher applies the saved network choice. A direct
invocation with `HULL_SLATE_NETWORK` unset or empty selects `provider`;
without a protected installation or the saved provider settings it stops with
setup guidance before engine queries or state creation. Setup is never started
automatically. An explicit empty network override on a managed invocation also
selects `provider`, never the saved mode; remove the override to use the saved
choice. Offline and mirror modes cannot reach any model provider.

Offline, mirror and provider networking need a same-host Unix
Podman service. Before the advanced network question, setup checks whether a service answers at `CONTAINER_HOST`, at the saved endpoint
or at the default endpoint. It also checks whether a usable systemd user manager
(`systemctl --user show-environment`) could start the user `podman.socket`.

In a Podman machine distribution on WSL both checks succeed only inside the
PID and mount namespaces of the machine's systemd, where the Windows entry runs
setup ([Desktop Podman Machine setup](#desktop-podman-machine-setup)). In a plain
`wsl.exe` shell of that distribution neither succeeds. When neither check
succeeds, advanced setup offers only unrestricted networking:

- it explains why, and asks `Continue with unrestricted networking?`, which
  defaults to no;
- it saves the local engine as the launch endpoint;
- it skips the endpoint question.

A saved offline or provider mode is never changed silently: setup states that
it cannot be kept and asks for the same confirmation. Declining ends setup
without changes. To keep a restricted mode, make a service available first,
then rerun setup:

- start a foreground `podman system service` with a private runtime directory;
- or set `CONTAINER_HOST` to the `unix://` endpoint of an existing same-host
  service.

Both setup modes ask for the agent budgets. Advanced setup also asks for the session lifetime:
`Agent memory limit` (default `6g`), `Agent CPU limit` (default `4`),
`Agent process limit` (default `1024`) and `Session lifetime in seconds, 0
disables` (default `0`). Invalid answers are explained and asked again; `0`,
`-1`, `max` and unitless memory are rejected, so a budget cannot be disabled.
The setup plan lists the values. They are saved in schema 3 preferences and
supplied by the managed launcher as `HULL_SLATE_MEMORY_LIMIT`,
`HULL_SLATE_CPU_LIMIT`, `HULL_SLATE_PIDS_LIMIT` and
`HULL_SLATE_RUN_TIMEOUT` unless those are exported. Smoke and
qualification use the saved values. To change a budget, rerun setup; an
exported different value makes restricted launches stop until
`--hull-qualify` is run with the same environment. Preferences saved by an
earlier release are upgraded: schema 1 gets the default budgets proposed, and
schema 1 and 2 lose the removed host Podman delegation settings. Saved
preferences that still enable delegation stop every managed launch with
guidance to rerun setup, which states that delegation was removed and that
image toolchains replace it, and saves the preferences without it.

Setup smoke, qualification and optional login run in a private temporary
workspace, never in the directory from which setup was started. Ordinary
launches refuse sensitive workspace roots such as `/`, your home, system
directories and WSL drive roots unless exact
`HULL_SLATE_ALLOW_UNSAFE_WORKSPACE=1` is set.

Operators can still invoke a manually prepared wrapper with explicit `offline`,
`mirror`, `provider` or `unrestricted` mode. All existing prerequisites, protected paths,
qualification and authority checks apply. Image maintenance additionally
requires exact `HULL_SLATE_MAINTENANCE=1`; that consent alone does not select
a mode. Help and standalone setup/qualification retain their own dispatch checks.
Standalone `--hull-qualify` qualifies the same default mode when no mode
is set and can run only fixed controls, never a supplied application command.

An unset or empty `HULL_SLATE_NETWORK` selects `provider`, OpenCode's
default. Without a protected installation or the saved provider settings, the
launch stops with setup guidance; managed launchers supply the saved mode and
settings. Install the updated protected wrapper through setup, or update and
requalify a manual restricted installation: changing the entry script, the
shared launcher core `launcher/core.sh` or the agent part `agent/launcher.sh`
invalidates the old qualification identity. Activation and last-working-release
rollback are unchanged.

Provider mode authorizes CONNECT hostname/address and requires matching SNI in
the initial TLS ClientHello, and in the retried ClientHello after a TLS 1.3
HelloRetryRequest, before forwarding client bytes. TLS 1.2 renegotiation is
encrypted and not inspected. It preserves
end-to-end certificate verification. ECH (including GREASE), missing/malformed or
different names and inspection timeout/overflow fail closed. Encrypted HTTP
Host/authority, shared-service routing and provider forwarding remain opaque;
this does not guarantee exclusive access to your provider account. Allowed
services can still receive session data.

The setup plan names the provider profile used for remote inference.
For the destinations allowed by each profile, see the README. Scripts that drive
the setup prompts should omit the former provider acknowledgement answer.
Both setup commands reuse the first mirror acknowledgement in the protected
installation. Approved dependency upstreams can observe request paths and timing.

The candidate image and protected release must both implement
`tls-clienthello-sni-v2`, multiplex protocol `2` (`MUX_PROTOCOL=2`) and guard
revision `abi3-seccomp-mux-v2`; missing/old enforcement identity fails readiness before
agent startup and candidate activation. Deploy matching code, guard, runtime
image (including `network/revisions.py`) and egress/mirror proxy image together.
Setup includes `network/.containerignore` in proxy image reuse inputs so
build-context filter changes rebuild the proxy image automatically.
Unsupported clients require a supported non-ECH configuration; failures never
trigger unchecked tunneling. A rollback to a historical release also removes
this guarantee; use offline mode if the stronger boundary is required until a
compatible candidate passes. Existing maintenance consent and rollback remain
in force.

Restricted modes require a native x86_64 or aarch64 Linux engine, including
WSL2 and the Apple Silicon Podman Machine guest, usable Landlock ABI >= 3,
rootless same-host Unix Netavark/Podman >= 4.9 and standard OCI seccomp.
Setup verifies platform support and runs local qualification. There are no exact kernel pins or server upper
bounds. Enabled SELinux/AppArmor is permitted without guaranteeing compatibility;
denials stop preparation while policies stay active. Setup diagnoses missing
Podman, UID/GID mappings/helpers, runtime directories and unsupported engines.
Fix those host prerequisites separately. Setup never installs host packages,
uses sudo, edits subordinate-ID mappings, enables lingering, changes WSL init,
disables security policy or silently selects unrestricted networking.

When the verified engine reports SELinux enabled
(`podman info --format '{{.Host.Security.SELinuxEnabled}}'`), the plan lists each
planned state directory, the toolchain library, existing toolchain state
subdirectories under `<shared_dirs_base>/.config/hull-toolchain-state`, and any
existing guest cache roots (`${XDG_CACHE_HOME:-$HOME/.cache}/hull/projects` and
`${XDG_CACHE_HOME:-$HOME/.cache}/hull/mirror`)
that confined containers cannot use yet:
`label for container use (SELinux, container_file_t:s0, recursive): <path>`.
A directory needs no label when it already has the shared container label or
lies on a filesystem mounted with a fixed `context=` option, such as the Podman
machine's host share on a Mac. Applying the basic plan or approving the advanced plan covers the listed labels. After preparing the state directories, setup creates a missing
library, labels each listed directory with `chcon -R -t container_file_t -l s0`
and reports `Labeled for container use (SELinux): <path>` among the persistent
preparation effects. Per-session guest scratch mounts (`/hull-scratch`, ephemeral
home, profile `scratch_dirs`, and `READONLY_STATE=1` scratch caches) use private
`:Z` labels at launch without touching host state, while shared project caches
and the trusted proxy-only mirror cache use `container_file_t:s0`. A failing `chcon` stops setup with its error. Setup also
labels its disposable smoke workspace, which it removes afterwards, and stages
any opted-in host CA bundle as a private `0400` copy in a labeled temporary
directory for `build-ca` image build secrets without relabeling the operator's
CA file. It never lists or labels an operator workspace, and host-sandbox control
directories (`machine.json`, `preferences.json`, `shared/mirrors/`, `shared/acl/`,
`shared/toolchains/`, and `shared/.agents`) remain excluded from writable state
mounts. `container_file_t` is a customizable
type in the targeted policy, so a plain `restorecon` keeps the labels. Rerun
setup after `restorecon -F` or a forced relabel of the operating system has
reset them; launches stop with that guidance until then. Setup diagnoses missing

Every agent container, in every mode, and every provider proxy drops all
capabilities and enables no-new-privileges. Setup smoke verifies zero capability
sets, no-new-privileges and the effective agent `memory.max`, `pids.max` and
`cpu.max` in every mode. Provider proxies additionally receive 256 MiB and 128
processes.
Setup adapts to the cgroup v2 controllers the rootless engine delegates
(`podman info --format '{{.Host.CgroupControllers}}'`). Reported controllers
count as delegated only with the `systemd` cgroup manager
(`{{.Host.CgroupManager}}`): a rootless `cgroupfs` engine, such as a Podman
machine on WSL, reports every controller and applies none, so the plan prints
`enforced agent budgets: none` and names the `cgroupfs` manager. A budget whose
controller is not delegated is not enforced: the setup plan, the smoke and every
launch name it, and setup continues without asking. Without `pids`, the process
budget falls back to a per-session process rlimit at the saved value, set by
the session's first process, when the engine kernel
(`podman info --format '{{.Host.Kernel}}'`) is Linux 5.14 or later. The plan then prints
`agent process budget enforced through the process rlimit (1024 tasks of the session user, threads included)`,
and the smoke compares the effective `Max processes` with the saved budget. On
older or unrecognized kernels the plan line names the reason the fallback was
not applied. Enforced budgets are still verified exactly, unenforced ones must
be absent, and the enforced set and the process-budget mechanism are bound into
restricted qualification. Without memory or process budgets an agent can
exhaust host memory or processes for your user; without a CPU budget it can
saturate every CPU. Provider proxy process budgets use the same fallback.
The installed wrapper verifies the effective limits and proxy hardening before
its smoke agent starts. An ignored delegated limit or an incompatible image
makes setup incomplete and preserves the previous working release. Setup never
adds privileges, changes host security policy or removes limits to proceed.

Before activation, setup runs `--hull-qualify` against its protected
candidate using fixed disposable IP/IPC/TLS controls and no real credentials.
Only a complete passing result is published atomically under the release's
private `qualification/` directory. A failed or interrupted candidate keeps the
previous release selected. Authentication remains a separate status.

Existing managed installations must rerun setup. Manually prepared installations
can invoke `--hull-qualify` alone with their existing explicit environment
configuration; this command never starts an ordinary OpenCode session or grants
maintenance. Help and unrestricted launches do not require a report.

Operator toolchains are mounted read-only at `/toolchains`. Install one with
`--hull-toolchain add <recipe.json>` from a
[standalone toolchain repository](toolchains.md#standalone-toolchain-repositories)
or an operator-owned location. The command pulls digest-pinned images and
downloads SHA-256-pinned HTTPS archives. Building images requires
`HULL_SLATE_MAINTENANCE=1`.
After it selects a new release, setup reruns the check of each installed
toolchain verified on another base image, with the new runtime image, and
prints `Re-verifying toolchains checked on another base image`; a failed check
is reported without failing setup, and that toolchain keeps its previous
verified base until `verify` succeeds.

For the provider idle-channel fix, rerun setup from the updated reviewed checkout
and explicitly approve maintenance and image refresh so both the runtime and
proxy images contain the same updated multiplex receiver. Install the matching
protected release and let normal qualification regenerate reports for its changed
code and immutable image identities; an old report must not be copied or reused.
The guard ABI and mux wire version remain unchanged. Relaunch existing sessions:
their preconnected channel cannot be repaired after closure. The optional
`bash tests/run-runtime.sh --guard-idle` check documented in `network/README.md`
verifies reuse after a real 305-second pause without authentication. Rollback
uses the retained last-working release and its normal qualification checks;
the previous receiver still has the five-minute inactivity defect.

Reports bind kernel/boot, ABI, engine/backend/security artifacts, protected code,
immutable images, selected policy/profile, CA trust and hardening. Relevant changes
require requalification. Unobservable active LSM policy state forces a new gate
each ordinary launch rather than unsafe reuse. Missing/stale/unsafe reports and
unavailable required controls block launch; permissions are not repaired.
Setup distinguishes `locally-qualified` from an exact `release-measured` record.
Local success is not a claim about every native distribution, LSM or auth flow.

For restricted launch, setup verifies the selected
same-host rootless Unix service. `default` derives the socket from the current
`XDG_RUNTIME_DIR` (or `/run/user/<uid>`) on every invocation; an explicit
`unix:///absolute/socket` is retained literally. `local` is available for
unrestricted launch. When a restricted mode is chosen and
the saved endpoint is `local`, setup proposes `default` instead. TCP/SSH, named
contexts and implicitly
remote engines remain unsupported. Bind/build paths must exist at their real
absolute paths on that same Linux host, including when running from a container.

When available, setup can run `systemctl --user enable --now podman.socket`
after separate confirmation. This persistent user-service change gives no
session access to the socket. Without a working user manager, setup
prints foreground `podman system service --time=0` instructions and stays
incomplete until an endpoint is verified. It does not leave a background daemon
or repair an administrator-owned `/run` directory. A service enabled before
later cancellation is reported and retained, since other clients may use it.

Review the settings and image plan before approving preparation. A separate
refresh question allows rebuilding prepared images/guard. Builds and pulls are
host maintenance: their network traffic, including build-time package downloads,
is outside runtime egress filtering even when the chosen session mode is offline.
Consent grants exact maintenance authorization only to these preparation
commands. It is not saved or enabled for subsequent ordinary launches.

Every mode needs a runtime image; restricted modes also need the static guard
and its digest manifest. Mirror and provider modes additionally need the
immutable egress/mirror proxy image and private egress runtime directory, and
provider mode needs its selected policy. Setup reuses inspected
artifacts when suitable (rebuilding the proxy image whenever its recipe,
`network/.containerignore` or copied modules change) and prepares missing ones
from the existing recipes.
It builds a new runtime image by running the installed release's
`hull-slate.sh --hull-build` alone with the candidate tag and the
scoped maintenance authorization, so the image carries the `build-inputs-hash`
label that launches check; a reused image with a stale or missing label makes
the smoke check stop with the stale-image message, and a rerun with refresh
rebuilds it through the wrapper.
Compiler tools are installed only in the pinned toolchain image. Compilation
uses that immutable image without networking. Failed recipe/package acquisition
does not change pins automatically; resolve the reported maintenance stage and
rerun. Unrestricted mode skips the guard/toolchain/proxy, and offline skips the
provider proxy/authentication.

Every mode also gets the session container engine image
(`localhost/hull-slate-engine:latest`), which every session runs unless
`HULL_SLATE_ENGINE=0`. Setup builds it from
`launcher/engine/Containerfile` on a digest-pinned `quay.io/podman/stable`
`-immutable` tag, with no network access in the build, and tags it
`localhost/hull-slate-engine:setup-<release>`. It reuses the previous engine
image when the engine inputs (the Containerfile, its configuration and
entrypoint) are unchanged and no refresh was requested. On every run, setup
also derives the engine's seccomp profile from the engine host's default
profile (`podman info --format '{{.Host.Security.SECCOMPProfilePath}}'`): the
only change is that `sethostname` and `setdomainname` are always allowed, so
nested containers get their own host name. The profile is written to
`launcher/engine/seccomp.json` in the release, and its SHA-256 is saved with
the engine image ID in schema 3 preferences; a changed host default therefore
gives a new profile and a new qualification identity.

## Dependency mirror profiles

Manage read-only dependency mirror profiles on the host before starting
`mirror` or `provider` sessions (`--hull-mirror` must be the first
argument):

```bash
hull-slate --hull-mirror list
hull-slate --hull-mirror add ~/mirrors/company.json
hull-slate --hull-mirror verify company
hull-slate --hull-mirror remove company
```

The shared profile library is
`${XDG_DATA_HOME:-$HOME/.local/share}/hull-mirrors` on native Linux and
`shared/mirrors` under the verified desktop host sandbox root. Supply an
explicit profile JSON path from a protected location. Reviewed profiles live
in the [standalone toolchain repositories](toolchains.md#standalone-toolchain-repositories).

Refresh installations adopting `hull-ref-23` with
`hull-slate --hull-advanced-setup` on Linux, WSL or macOS, or
`hull-slate.ps1 --hull-advanced-setup` on Windows. To refresh the managed
Windows command from a checkout, run `.\hull-slate.ps1 --hull-install`.
Approve the prepared image refresh so the installed release and proxy image
use the new mirror code and setup qualifies them together. Older releases
such as `hull-ref-37` reject Go profiles with `sumdb`. Refresh the other
wrappers that use this library before installing a profile with that field.

An operator file uses JSON with `schema` set to `1`, a `name`, a `revision`,
a Boolean `default` and an `upstreams` array. Each upstream has an `id`, an
`ecosystem` (`rpm`, `maven`, `pypi`, `npm`, `cargo`, `go`) and an HTTPS
`base_url` directory prefix. A LAN repository also lists its approved IP
`addresses`. A Go upstream names its approved `module_prefixes` and can
declare a separate `sumdb` origin with an HTTPS `base_url` and optional LAN
`addresses`. A split repository can also list `artifact_bases`. Each entry
names one HTTPS `base_url` and can declare its own LAN `addresses`. On native Linux and
standalone WSL, keep these files in native protected storage outside the
workspace and state mounts, including the parent workspace when worktree scope
is selected. Through the Windows entry, operator profile files may also live on
a local Windows drive outside the workspace, widened worktree, state and
Windows entry directories. The desktop entry stores the installed library
under the verified host sandbox root. A profile contains only
routing information.

In a mirror-enabled session (`mirror` or `provider` mode), installed profiles
marked as defaults are selected in name order. A project can select other
installed profiles in `.hull-mirrors.json` at its workspace root. The file
contains a single `profiles` array. Selections from the file follow its array
order, with matching default toolchain declarations (`registries`) appended in
toolchain name order. The launcher keeps the first occurrence of each name
and reports the active revisions. An uninstalled profile requested in
`.hull-mirrors.json` produces a warning. An uninstalled profile suggested
only by a toolchain is omitted silently. Edits apply to subsequent sessions.
`offline` sessions never activate mirror profiles.

For DNF, configure a scenario repository with `baseurl` pointing to the active
local mirror URL (`http://127.0.0.1:18081/mirror/<profile>/<upstream>/`) and
`gpgcheck=1`. Set `gpgkey` to the distribution or operator signing key already
trusted inside the target. Enable `repo_gpgcheck=1` for repositories that
publish signed metadata. A nested Podman container or build step joins this
session's network namespace with `--network=host` and uses its already
registered images with `--pull=never`; `--network=none` blocks mirror access.
For a split RPM repository, append the entire upstream base path to the mirror
URL so relative RPM paths remain inside the approved local upstream route.

The standalone toolchain repositories include profiles for Rocky Linux,
Amazon Linux, Maven Central, PyPI, npm and crates.io. Install each desired
profile by path with `--hull-mirror add <profile.json>` and verify by name
with `--hull-mirror verify <name>`. Re-add a toolchain using its explicit
recipe path to refresh its `registries` and notes. The generated
`/toolchains/toolchains.md` includes the client guidance.

The launcher generates client settings for active ecosystems.

- **Maven:** sets `MAVEN_ARGS` to `--settings /opt/hull-egress/client/maven-settings.xml`.
- **PyPI:** sets `PIP_INDEX_URL` to the local `/simple/` route while preserving hashes and compatibility metadata.
- **npm:** sets `npm_config_registry` and suppresses automatic audit POST requests.
- **Cargo:** generates `/opt/hull-egress/client/cargo.toml` (`cargo --config /opt/hull-egress/client/cargo.toml fetch`) replacing crates.io with the approved sparse index.
- **Go:** sets `GOPROXY` to the approved mirror route and keeps
  `GOSUMDB=sum.golang.org` enabled.

### Public Go proxy and checksum database

Use an operator profile to choose the approved Go module prefixes. For the
public Go proxy, set `sumdb.base_url` to `https://sum.golang.org/`. The mirror
responds locally with HTTP `200` on
`/sumdb/sum.golang.org/supported` and uses verified HTTPS to reach the
configured checksum origin for approved routes. Verification probes both
origins and checks the UTF-8 tree head at `latest`. A Go proxy that serves
the checksum protocol itself can omit `sumdb`.

During module discovery, a strict path-segment ancestor of an approved
module gets a local HTTP `404` for `@v/list` or `@latest`. This lets Go
continue resolving the approved child module. Artifact and checksum lookups
still require a matching module prefix.

Save the following example as a protected `~/mirrors/go.json` outside
session-writable mounts. The `go` name matches the shipped Go recipe.

```json
{
  "schema": 1,
  "name": "go",
  "revision": "1",
  "default": false,
  "upstreams": [
    {
      "id": "goproxy",
      "ecosystem": "go",
      "base_url": "https://proxy.golang.org/",
      "module_prefixes": ["golang.org/x/text"],
      "probe_path": "golang.org/x/text/@v/list",
      "sumdb": {
        "base_url": "https://sum.golang.org/"
      }
    }
  ]
}
```

```bash
hull-slate --hull-mirror add ~/mirrors/go.json
hull-slate --hull-mirror verify go
```

Select the installed profile in `.hull-mirrors.json` with
`{"profiles":["go"]}` or use the suggestion from an eligible default Go toolchain.

## Managed installation and launch

Default paths:

- Installation: `$HOME/.local/lib/hull-slate` on native Linux storage.
- Command: `$HOME/.local/bin/hull-slate`.
- Egress state: `$HOME/.local/state/hull-slate-egress`.
- Optional fresh isolated home: `$HOME/.local/share/hull-slate/home`.

Source may be on a Windows mount; installation, private state and executable
guard output need permission-enforcing native storage with protected ancestors.
Setup copies an explicit input manifest, never a whole checkout or credentials.
Every manifest input must have LF line endings. Bash cannot run a script with
CRLF line endings. Setup refuses an input that contains a carriage return,
names the file, and creates no release. The repository's `.gitattributes`
keeps scripts LF even when Git for Windows has `core.autocrlf=true`. However, a
clone made before that file existed keeps its CRLF working files. In such a
checkout without local changes, rewrite the files with LF:

```bash
git rm -r -q --cached . && git reset --hard
```

Cloning the repository again works too. `git add --renormalize .` does not
help: it fixes the index, not the working files.
Group/other-writable ancestors, unsafe existing modes and paths overlapping the
writable workspace/worktree/state are rejected without recursive repairs.
An existing safe flat manual installation can coexist with managed releases.
An absent installation directory is created with mode `0700`. An existing
caller-owned `0755` installation root is accepted without changing its mode:
installation code requires write protection, while credential/state directories
and managed releases retain their private permission checks. Invalid ownership
or inaccessible existing roots are diagnosed before maintenance confirmation.

Each `releases/<id>/` contains its runtime/setup/build inputs and private
versioned `setup.json`. `current` selects the active release. Setup holds
`.setup.lock` during preparation/activation and publishes the pointer only after
the candidate smoke check passes. A failed candidate is removed; the last
working release and credential state are preserved. Concurrent setup fails with
a busy message. Remove a stale empty `.setup.lock` only after confirming that
no setup process is active. An unrelated command file or reserved-path symlink
is never overwritten.

Use the absolute completion command, or add its directory to PATH yourself:

```bash
cd /path/to/my-project
"$HOME/.local/bin/hull-slate"
"$HOME/.local/bin/hull-slate" --hull-shell
"$HOME/.local/bin/hull-slate" --hull-setup
```

Setup does not edit shell startup files. If the command directory is absent from
PATH, the plan and completion output
show a shell-quoted `export PATH=/absolute/command/directory:"$PATH"` command and
suggest adding that line to the appropriate shell startup file for persistence.
The managed command loads validated
non-secret JSON and execs the installed wrapper; preferences are never sourced
as shell code. It preserves current directory, stdin, arguments, terminal and
exit/signal handling. Settings provide defaults only for variables absent from
the environment. Explicit values, including empty values, take precedence and
must pass normal validation. A nonempty `HULL_SLATE_CONFIG_DIR` conflicts with an
isolated home; unset it deliberately rather than expecting setup to discard it.

The installation and command remain outside writable mounts on every managed
launch, including unrestricted mode. A future worktree parent containing them
is rejected with relocation guidance. Rerun setup to change saved workspace
scope, or invoke the installed wrapper directly for per-invocation choices.
The invoked command's own path is checked as well as the configured path,
including relative invocation, copied dispatchers and symlink aliases. A command
or alias inside the effective writable workspace/state is rejected before launch.
When setup changes the managed command path, it retires the previous owned
command after publishing the new one. A retirement/publication failure restores
the previous activation and leaves the previous command intact. The plan names
the command to be retired; unrelated files are never removed.

Existing dispatchers from before this path-check protocol are upgraded
atomically by setup. Such a dispatcher can still request help/setup, but normal
launch against the new helper fails closed until the upgrade. Run setup from the
updated checkout to install both matching components; no image refresh is needed.
Direct `hull-slate.sh` retains its existing environment-based behavior and
does not load a global configuration. Managed help bypasses preferences and
Python, including when preferences are corrupt. Setup rerun uses saved choices;
to repair invalid JSON, first review/restore the affected file or use a reviewed
checkout and a different installation root.

Rerunning from the installed command reconfigures that installed source version.
To install updated source, run setup from the reviewed updated checkout and
select the same installation root. Runtime images use distinct candidate tags;
proxy, engine and toolchain references are immutable IDs. An explicitly
authorized ordinary `--hull-build` still operates on the selected named runtime
image and is separate from setup's release transaction.

Shared host stores are not guaranteed backward-compatible across Hull upgrades.
All Hull wrappers on a host share the toolchain library (`hull-toolchains` and
host-saved recipe snapshots on macOS/Windows), dependency mirror profiles
(`hull-mirrors`), and project egress ACLs (`hull-acl`). Before upgrading Hull to
a new version, remove existing entries from each shared store; after upgrading,
reload them:

```bash
# Before upgrading Hull:
hull-slate --hull-toolchain list
hull-slate --hull-toolchain remove <name>
hull-slate --hull-mirror list
hull-slate --hull-mirror remove <name>
# In each project directory that defines ACLs:
hull-slate --hull-acl list
hull-slate --hull-acl remove <id>

# After upgrading Hull (run setup from the reviewed updated checkout):
hull-slate --hull-toolchain add <recipe.json>
hull-slate --hull-mirror add <profile.json>
# In each project directory that needs ACLs:
hull-slate --hull-acl add <rule>
```

On macOS and Windows, `--hull-toolchain remove <name>` also deletes the
matching host-saved recipe snapshot under `~/.config/hull/shared/toolchains/`.
Removing entries from these stores never touches wrapper credentials, project
files, or persistent toolchain state (`~/.config/hull-toolchain-state/` on
Linux/WSL, or `~/.config/hull/shared/.config/hull-toolchain-state/` on macOS and
Windows).

The first release whose session engine runs nested containers on the kernel's
overlay file system needs the toolchain image store rebuilt once. Earlier
releases wrote the store's layers for fuse-overlayfs, which containers/storage
records as `true` in `.images/storage/overlay/.has-mount-program` inside the
library. Before it prepares anything, setup checks that marker:

- With no installed toolchain listing an image, setup lists the deletion of the
  old store in its plan and deletes it after your consent, once no session
  engine uses it. The next image toolchain you add creates the store again.
- On macOS and Windows, with image toolchains installed, setup stops. Close the
  wrapper sessions, remove the dedicated machine (`podman machine stop hull`,
  then `podman machine rm hull` for the default machine name), and rerun setup:
  it recreates the machine and offers to restore the toolchains saved on the
  host. Everything inside the machine can be recreated this way, except local
  images: setup names the toolchains that use one, and the restore reports
  them. Build each of those images again in the new machine, for example with
  the kit that built it, and add the recipe that build writes with
  `--hull-toolchain add <recipe.json>`; then run `--hull-toolchain restore`
  again for the toolchains that require them.
- On native Linux, with image toolchains installed, setup stops and names them.
  Remove them with `--hull-toolchain remove <name>`, which the installed release
  still runs, rerun setup, and add them again with
  `--hull-toolchain add <recipe.json>`.

Until the store is rebuilt, `--hull-toolchain add`, `restore` and `verify`
refuse image toolchains, and sessions start their container engine without
the library's image store and warn. Rolling back to an earlier release keeps
working, because its engine reads the new store; its toolchain command marks
the store `true` again, though, so moving forward afterwards needs the rebuild
once more.

The previous release is retained. For rollback, stop setup updates, take the
same installation lock, inspect the previous release and its `setup.json`, then
atomically replace `current` with a symlink to that release. Alternatively run
the prior manual wrapper with its explicit environment. Never delete state to
roll back. Automatic pruning is not provided. A setup that does not activate
its candidate, because it failed, was cancelled or was interrupted, removes the
`setup-<release>` tags it created for that candidate (runtime, engine, proxy,
toolchain), including the tags it added to images it reused. It keeps every
other name of those images, and reports an image left without a name with
`podman image rm <id>`. Enabled user sockets and other
persistent effects remain and are reported; setup does not remove shared
engine resources or undo service enablement automatically.

Each wrapper owns its setup image IDs. Setup labels the proxy, engine and
guard toolchain images it builds with `io.hull.product=<wrapper>`, so different
wrappers on the same Podman engine get distinct immutable image IDs while
Podman still shares their underlying filesystem layers on disk. Multiple
releases of the same wrapper can still share an image ID when build inputs are
unchanged, and pre-migration installations built before this label existed may
still share an unlabeled image ID across wrappers until setup reruns (causing
`podman ps` to display another wrapper's tag for those older containers). Setup
records these images by immutable ID, so a launch always uses the image its
release recorded. To inspect the immutable image ID of each running container
and every tag naming an image:

```bash
podman ps --format '{{.Names}}  {{.ImageID}}'
podman image inspect --format '{{.RepoTags}}' <id>
```

Tags of older releases, of earlier runs that ended before the cleanup rule
above, or of killed runs can remain. Setup does not remove them on its own,
because an image may be in use by any installation root of any wrapper on the
same Podman engine. A `setup-*` tag can be removed by hand only when no release
names it and no release records its image ID, in every installation root of
every wrapper that uses that engine. Run the commands below where the
installations and their images are: on Linux and WSL as the user who ran setup,
and on macOS and Windows inside the machine (`podman machine ssh hull`). The
glob covers the default installation roots, `~/.local/lib/<wrapper>`; add
`<root>/releases/*/setup.json` for every other root, which the `installation=`
line of its managed command names. The commands change nothing: they print the
tags that can be removed, and stop when they find no release.

```bash
(
  files=(~/.local/lib/hull-*/releases/*/setup.json)   # add the other roots here
  [[ -f ${files[0]} ]] || { echo 'No setup.json found: run this where setup installed the wrappers.' >&2; exit 1; }
  keep=$(grep -hoE '"(image|image_id|proxy_image|engine_image|toolchain_image)": "[^"]+"' "${files[@]}" \
      | cut -d'"' -f4 | sed 's/^sha256://')
  podman images --format '{{.Repository}}:{{.Tag}}' | grep ':setup-' | while read -r tag; do
      id=$(podman image inspect --format '{{.Id}}' "$tag") && [[ -n $id ]] || continue
      grep -qxF -e "$tag" -e "${id#sha256:}" <<<"$keep" || printf '%s\n' "$tag"
  done
)
```

Remove each printed tag with `podman untag <tag> <tag>`. Untagging removes only
that name: an image left without names stays until `podman image rm <id>` or a
prune deletes it. Do not remove an image by ID with `podman image rm --force`,
which deletes it for every release or pre-migration installation that records it.

If rolling back across a command-path or dispatcher-protocol change, restore
the matching command/configuration as well; changing only `current` does not
recreate a retired command or adapt an older launch helper's interface.

## Desktop Podman Machine setup

The [Apple Silicon guide](macos.md) and the [Windows guide](windows.md) cover
host prerequisites and lifecycle. Both desktop entries use the dedicated
`hull` Podman Machine by default. On Windows,
`.\hull-slate.ps1 --hull-install` installs the entry on the
user PATH and runs setup. Use `--hull-advanced-setup` to choose another
network mode, isolated state or other installation settings.

Both setup modes ask for the machine's CPU and memory on macOS, with
defaults of 4 CPUs and 8 GiB subject to host capacity. Choosing different
values for an existing machine ends setup with instructions for manual
replacement. On Windows both modes display WSL's online CPU count and
total memory. The [WSL capacity instructions](windows.md#dedicated-podman-machine-hull)
show how to adjust them. The agent's limits are configured separately.

The active installation remains on native guest storage. The verified host
sandbox root holds `hull-slate/config`, `hull-slate/state`,
`hull-slate/preferences.json`, the shared mirror profiles and
toolchain recipe snapshots, and the optional global skills directory
`shared/.agents`, mounted read-only only with exact `HULL_SLATE_AGENTS_DIR=1`. A recreated machine can recover these defaults
and offer to restore the missing toolchains. OpenCode credentials are
stored with the application data or supplied by the operator at launch.
On Windows the selected API-key methods are forwarded by name. Add native
OpenCode variables and unrestricted provider variables to
`HULL_SLATE_ENV_VARS` when you need to forward them through the
Windows entry.

Host CA import and the Linux guest trust bundle are covered in the
[macOS guide](macos.md) and [Windows guide](windows.md). On SELinux, the
qualification probe stages a private labeled read-only CA copy and records
the digest it reads. Setup removes the staged copy when the check finishes.

## Readiness and authentication

Setup smoke-checks the actual installed wrapper with the selected state, network
and CA settings, without credentials in its environment or a model request. It
checks the OpenCode executable and that `HULL_SLATE_CONFIG_DIR` names a
writable configuration directory in the session; restricted smoke also exercises enforced Unix
socket denial, direct egress denial, own-loopback/pair compatibility and, for
provider mode, the confined proxy deny path. ABI query success alone is not
accepted. Failure prevents activation and returns nonzero.

Completion distinguishes:

| Result | Meaning |
| --- | --- |
| `Sandbox: ready`, authentication pending | Installation/smoke passed; login/key configuration still needs user action. Setup returns zero. |
| `Sandbox: ready`, authentication not applicable | Offline or mirror sandbox is usable without provider authentication. |
| setup incomplete | A prerequisite/preparation/smoke step failed. Setup returns nonzero and leaves the last activated release selected. |

OpenCode's four profiles use API keys, so setup always finishes provider mode
with `Authentication pending` and names the variable to supply
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` or
`OPENCODE_API_KEY`). Setup does not collect or save a key, and makes no model
request. Provider launches forward only the key of the saved profile, by name;
supply it through your normal private secret mechanism when launching. A key
stored with `opencode auth login` in the OpenCode data directory also works,
because the profile restricts hosts, not credential sources. Browser-callback
and OAuth logins are unsupported: no port is published.

In unrestricted mode, setup prints the shared hint that environment-key
forwarding is the provider mechanism. For OpenCode, unrestricted launches can
also forward provider variables with `HULL_SLATE_PROVIDER` (see the
README).

The wrapper reclassifies Podman 4.3's successful `Should restart: false` message
as informational (`INFO[...]` or `level=info`), preserving its timestamp and
message. All other stderr bytes, including actual restart-check errors, remain
unchanged; interactive prompts do not wait for a newline. The host-side adapter
is installed by setup and its owned process shares the wrapper shutdown budget.
Legacy direct unrestricted installations lacking host Python or the adapter keep
their original Podman diagnostics instead of gaining a Python prerequisite.

## Verification

Synthetic tests use fake engines, PTYs and disposable native state:

```bash
python3 -m unittest discover -s tests -p test_setup.py -v
bash tests/run-runtime.sh --setup       # container-provided Python/native storage
bash tests/run-runtime.sh --setup-runtime  # opt-in real rootless setup acceptance
bash tests/run-runtime.sh --qualification  # installed-path gate and report checks
```

Runtime checks use existing prepared images, disposable installation/state and
an existing same-host service; they do not enable user services or access real
credentials. Real systemd activation and optional real login require a user to
accept their respective setup prompts. Record unexercised variants as unavailable
in `docs/validation.md` and retain the optional status of a real API-key request.

The `container-setup` requirement coverage is:

| Requirement | Verification |
| --- | --- |
| Dedicated interactive setup invocation | PTY early-dispatch, mixed-argument/pipeline rejection and help precedence tests |
| Workflow questionnaire with explicit defaults | Default/retry/conflict PTY checks; saved-choice rerun; real provider/offline/unrestricted paths |
| Setup without a launch service offers only unrestricted networking | Probe order and user-manager unit tests; confirmed, declined and saved-offline questionnaires; real-wrapper PTY run with a failing `systemctl` |
| Optional authority requires deliberate selection | Questionnaire without delegation; separate service confirmation; saved worktree/TTY checks |
| Saved delegation preferences are migrated | Schema 2 preferences with delegation migrated by setup with a notice; managed launches refused until then |
| Setup re-verifies the toolchain library | Setup reruns checks for toolchains verified on a different base and reports failures without blocking setup |
| Installed host prerequisites only | Missing command, unsupported context/platform and strict failed/malformed engine-response tests |
| User-scoped Podman service preparation | Synthetic accepted/declined/unavailable systemd and exact-endpoint tests; real existing-service reuse |
| Reviewed setup mutations and maintenance | Declined plan has no filesystem/image mutation; scoped maintenance/environment tests |
| Protected complete installation | Native manifest copy from Windows checkout; path/ancestor/overlap/state/privacy checks |
| Installation inputs with carriage returns are refused | CRLF manifest input refused before a release exists, with the LF re-checkout command |
| Mode-specific image and guard preparation | Inspection/recipe pin/build failure/guard preflight tests; real compilation and provider/mirror/offline/unrestricted smoke |
| Self-contained image build contexts | `BuildContextTests` in `tests/test_image_pins.py` across `.`, `network/`, and `launcher/engine/`; proxy image reuse invalidation on `network/.containerignore` changes |
| Persistent non-secret managed launch preferences | Schema/privacy/secret rejection, empty overrides, argv/stdin/cwd/TTY/status/signal and future-mount tests |
| Credential-preserving authentication assistance | Synthetic direct-terminal login success/failure/cancellation and absent-key cases; real login separately opt-in |
| Verified readiness with separate authentication status | Actual installed guard, proxy deny path, CA off/on, version/shell and explicit pending/not-applicable results |
| Repeatable setup with owned recovery | Lock/publication/interruption/container cleanup tests; real rerun and failed-candidate rollback |

Adversarial regression checks additionally cover managed-command relocation,
retirement failure/rollback, legacy dispatcher upgrade and writable aliases.
Timeout checks include an already-exited group leader and a descendant that
closes pipes on TERM while continuing to run. Tests use a separate Linux
subreaper to collect their own orphaned descendants without leaving zombies.
