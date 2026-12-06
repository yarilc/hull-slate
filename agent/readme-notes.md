## OpenCode session notes

Server-backed `opencode` launches automatically receive `--standalone` so each
container runs an in-process server without spawning a detached background
daemon or sharing `service.json` across concurrent containers (explicit
`--standalone` or `--server` flags, and local-only subcommands that reject
`--standalone`, are passed unchanged). Inside `--hull-shell`, pass `--standalone`
explicitly if you invoke `opencode` multiple times with different environment
variables.

`~/.claude` is never mounted. OpenCode can use `~/.agents` and `/etc/opencode`
as optional read-only integrations. Set `HULL_SLATE_AGENTS_DIR=1` or
`HULL_SLATE_SYSTEM_CONFIG=1` to enable the corresponding mount.
With a desktop Podman Machine, the guest supplies these paths. A missing
opted-in directory stops the launch.

Provider and unrestricted sessions can forward one provider's API-key variables
by name with `HULL_SLATE_PROVIDER` (default `none`; `OPENAI_BASE_URL` is
forwarded only in `unrestricted` mode, and `offline`/`mirror` modes forward no
provider variable). See [docs/providers.md](docs/providers.md) for the complete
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
HTTPS providers; see [docs/providers.md](docs/providers.md)). Credentials saved
by `hull-slate auth login` live in the selected OpenCode data directory.

When running OpenSpec inside a shared-state session, install skills with
`openspec init --scope project` (global `~/.agents/skills/` lives on the
ephemeral `/hull-home` tmpfs).

With `HULL_SLATE_READONLY_STATE=1`, all four OpenCode XDG directories are
mounted read-only: OpenCode 2.4.4 requires writable `~/.local/share/opencode`
for `log/opencode.log` (even for `--version`) and writable `~/.cache/opencode`
on the first `shell` tool execution to extract the bundled `opencode-pty`
helper (`bin/opencode-pty/...`; once populated, a read-only cache succeeds). Use
`HULL_SLATE_READONLY_STATE=1` for read-only `--hull-shell` inspection, or use an
isolated writable `HULL_SLATE_STATE_DIR` for OpenCode runs.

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
