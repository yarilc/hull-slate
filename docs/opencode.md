# OpenCode Session Notes

Server-backed `opencode` launches automatically receive `--standalone` so each
container runs an in-process server without spawning a detached background
daemon or sharing `service.json` across concurrent containers (explicit
`--standalone` or `--server` flags, and local-only subcommands that reject
`--standalone`, are passed unchanged). Inside `--hull-shell`, pass `--standalone`
explicitly if you invoke `opencode` multiple times with different environment
variables.

`~/.claude` is never mounted. OpenCode can use global skills and
`/etc/opencode` as optional read-only integrations. Exact
`HULL_SLATE_AGENTS_DIR=1` makes the shared core mount `~/.agents` (with a
desktop Podman Machine, `shared/.agents` under the host sandbox root) read-only
at `/hull-home/.agents`. Exact `HULL_SLATE_SYSTEM_CONFIG=1` mounts
`/etc/opencode` read-only; with a desktop Podman Machine, the guest supplies
that path. A missing opted-in directory stops the launch.

OpenCode's configuration (`~/.config/opencode` or `HULL_SLATE_CONFIG_DIR`),
data (`~/.local/share/opencode`) and state (`~/.local/state/opencode`) stay in
private host directories. `~/.cache/opencode`, where OpenCode extracts its
bundled `opencode-pty` helper, is an executable guest cache directory: the
shared core backs it with the project's native Linux guest cache for the
current state scope, so OpenCode extracts the helper again on the first `shell`
tool run in each project. The host `~/.cache/opencode` is no longer mounted
and stays on disk until you remove it. `~/.local/share/opencode/log` is
per-session guest scratch, so OpenCode's log files end with the session. The
rest of the shared-state `/hull-home` is an executable per-session guest scratch
directory.

Provider and unrestricted sessions can forward one provider's API-key variables
by name with `HULL_SLATE_PROVIDER` (default `none`; `OPENAI_BASE_URL` is
forwarded only in `unrestricted` mode, and `offline`/`mirror` modes forward no
provider variable). See [docs/providers.md](providers.md) for the complete
list of all 32 providers enabled by the unified `opencode` profile, their HTTPS
hosts, and their credential variables. You can also store credentials for any
supported provider with `hull-slate auth login` (saved in the mounted OpenCode
data directory) or forward variables explicitly with `HULL_SLATE_ENV_VARS`.

On Linux and macOS, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`,
`OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, and
`OPENCODE_SERVER_PASSWORD` are forwarded by name when set (unrestricted sessions
also forward `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, and
`OPENCODE_DISABLE_FREE_MODELS`). From the Windows entry (`hull-slate.ps1`),
those native variables, the active `OPENCODE_DISABLE_*` controls, and provider
variables reach a session only when listed in `HULL_SLATE_ENV_VARS`, and path
values must be Linux distribution paths.

`HULL_SLATE_YOLO` sets
`OPENCODE_CONFIG_CONTENT='{"permissions":[{"action":"*","resource":"*","effect":"allow"}]}'`
outside shell mode and refuses a nonempty host `OPENCODE_CONFIG_CONTENT`.
Terminal preferences live in `~/.config/opencode/cli.json`.

Managed restricted sessions use the single `opencode` profile (32 fixed-host
HTTPS providers; see [docs/providers.md](providers.md)). Credentials saved
by `hull-slate auth login` live in the selected OpenCode data directory.

When running OpenSpec inside a shared-state session, install skills with
`openspec init --scope project` (global `~/.agents/skills/` is read-only with
`HULL_SLATE_AGENTS_DIR=1` and otherwise lands in the ephemeral guest-scratch
`/hull-home`).

With `HULL_SLATE_READONLY_STATE=1`, the configuration, data and state
directories are mounted read-only. `~/.cache/opencode` is then a fresh
per-session scratch directory instead of the project's guest cache, and
`~/.local/share/opencode/log` stays per-session scratch, so `log/opencode.log`
and the `opencode-pty` extraction (`bin/opencode-pty/...`) need no writable
host state. OpenCode also keeps sessions and saved credentials below
`~/.local/share/opencode`, so use `HULL_SLATE_READONLY_STATE=1` for read-only
`--hull-shell` inspection, or an isolated writable `HULL_SLATE_STATE_DIR` for
OpenCode runs.

Plugin downloads need unrestricted networking. If OpenCode hangs at startup
in a restricted session, check for `plugin` entries in `opencode.json` or a
`package.json` in the configuration directory. The session diagnostics can
show whether `registry.npmjs.org:443` was denied. To keep the plugin setup and
installed packages in their own state, launch with:

```bash
HULL_SLATE_NETWORK=unrestricted \
HULL_SLATE_STATE_DIR="$HOME/.local/state/hull-slate-plugins" \
  hull-slate
```

Authenticate separately in each isolated state. Plugins run with OpenCode's
authority and unrestricted networking.

## Updating pinned image inputs

Move a pin only to a release that the family update admission policy admits
(`hull-core` `docs/propagation.md`, "Updating pinned upstream inputs").

1. Read the release notes since the pinned version, and the release's
   `SHA256SUMS`. Compare its `opencode-linux-x64` and
   `opencode-linux-x64-baseline` entries.
2. Record `OPENCODE_VERSION`, both `OPENCODE_URL_*` values and both
   `OPENCODE_SHA256_*` values, or a new base digest, in `Containerfile`.
3. Read the provider metadata (`https://models.opencode.ai/api.json`) again and
   compare it with [the provider table](providers.md), `agent/launcher.sh` and
   `agent/policies/default.json`. Check the `OPENCODE_DISABLE_*` switches, the
   subcommands that accept `--standalone`, and the `permissions` merge that
   `HULL_SLATE_YOLO` uses.
4. Update `tested.cli` in `agent/policies/default.json` to the same version
   (`tests/test_image_pins.py` checks it).
5. Rebuild with `HULL_SLATE_MAINTENANCE=1 hull-slate --hull-build`, check
   `opencode --version`, and rerun `--hull-setup`, because the runtime image
   identity changes.
6. Record the tested versions and results with the date in
   `docs/validation.md`.

OpenCode migrates its database in the data directory forward only. Back up
`~/.local/share/opencode` before the first session of a new version if you may
return to the previous one.
