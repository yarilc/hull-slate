<!-- Generated from hull-core docs/templates/README.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# hull-slate

*Hardened Unprivileged Landlock Launcher for OpenCode.*

> `hull-slate` is an independent project and is not affiliated with or endorsed by Anomaly Innovations, Inc. or its affiliates. OpenCode is named only to identify the software this launcher runs.

`hull-slate` runs `opencode` (OpenCode) inside a read-only, rootless Podman container with restricted networking (Landlock + seccomp), local qualification, resource budgets, a shared host toolchain library, optional dependency mirroring, and a private container engine for container-based tests.

## Quick Start

Download and verify the latest release archive (`SHA256SUMS`) from GitHub Releases—or clone this repository—**outside** your project directories, then follow your platform below. Managed restricted launches qualify automatically when needed, so the first launch after a reboot can take longer.

### Linux / WSL

Prerequisites: rootless Podman, Python 3.9+, Bash, and GNU coreutils (see [docs/linux.md](docs/linux.md)).

```bash
# Make sure ~/.local/bin is on PATH (add this line to ~/.bashrc or ~/.zshrc)
export PATH="$HOME/.local/bin:$PATH"

# Run guided setup once from the checkout
cd /path/to/hull-slate
./hull-slate.sh --hull-setup

# Start a session from any project directory
cd /path/to/my-project
hull-slate
```

### macOS (Apple Silicon)

Install Podman via **Homebrew** rather than the desktop/app installer and ensure `~/.local/bin` is on your `PATH`. Stop `podman-machine-default` if it is running; `--hull-setup` automatically initializes and manages a dedicated rootless `hull` Podman Machine (4 CPUs, 8 GiB memory, 100 GiB disk, `/Users` and `/Volumes` mounted) and persists wrapper state, shared directories, mirror profiles, preferences, and toolchain recipes on the Mac under `~/.config/hull/` (see [docs/macos.md](docs/macos.md)):

```bash
brew update && brew install podman

# Add ~/.local/bin to ~/.zshrc (open a new terminal or export it now)
export PATH="$HOME/.local/bin:$PATH"

# Run guided setup once from a shared checkout on the Mac
cd /path/to/hull-slate
./hull-slate.sh --hull-setup

# Start a session from any shared project directory (starts/stops the machine automatically)
cd /path/to/my-project
hull-slate
```

Both setup modes ask for the Podman Machine's CPU count and memory. To change
either value on an existing machine, follow setup's manual removal guidance
and rerun setup. Removing the machine deletes its guest-resident data.

### Windows (PowerShell 5.1 / 7)

Prerequisites: `podman.exe` (Podman 6.0+ recommended for host CA import), WSL, and PowerShell script execution enabled (`RemoteSigned`). Stop `podman-machine-default` if it is running; `--hull-install` initializes and manages the shared dedicated `hull` Podman Machine automatically and persists wrapper state, shared directories, mirror profiles, preferences, and toolchain recipes on Windows under `%USERPROFILE%\.config\hull\` with user-only NTFS permissions (see [docs/windows.md](docs/windows.md)):

```powershell
# Install the managed command into %LOCALAPPDATA%\Programs\hull-slate and run setup
cd C:\Work\hull-slate
.\hull-slate.ps1 --hull-install

# Open a new PowerShell window, then start a session from any project folder
cd C:\Work\my-project
hull-slate
```

## Everyday Usage

| Task | Command |
| --- | --- |
| Start an interactive session in the current project | `hull-slate` |
| Run a command in the container shell | `hull-slate --hull-shell -c 'git status'` |
| Work inside a Git worktree (mounts parent directory) | `hull-slate --hull-git-worktree` |
| Add or list host toolchains | `hull-slate --hull-toolchain add <recipe.json>` / `list` |
| Add or list dependency mirror profiles | `hull-slate --hull-mirror add <profile.json>` / `list` |
| Run basic setup or refresh after an update | `hull-slate --hull-setup` (Windows: `.\hull-slate.ps1 --hull-install`) |
| Choose networking, paths and other setup options | `hull-slate --hull-advanced-setup` |
| Show the installed product version | `hull-slate --hull-version` |
| Show all options and environment variables | `hull-slate --hull-help` |

## Network Modes

| `HULL_SLATE_NETWORK` | Behavior |
| --- | --- |
| `provider` *(setup default)* | Restricted CONNECT proxy to the selected auth profile hosts + optional `/mirror/` |
| `offline` | No external network (`--network=none` + Landlock/seccomp guard); loopback only |
| `mirror` | Restricted read-only access to operator-approved dependency mirrors without provider access |
| `unrestricted` | Explicit ordinary runtime networking (same capability drop and resource budgets) |

Restricted modes never fall back to `unrestricted` automatically.

### Authentication & allowed provider hosts

| Method | How to authenticate | Allowed hosts |
| --- | --- | --- |
| `opencode` | `hull-slate auth login` | `ai-gateway.helicone.ai`, `ai-gateway.vercel.sh`, `api.302.ai`, `api.anthropic.com`, `api.cerebras.ai`, `api.cohere.com`, `api.deepinfra.com`, `api.deepseek.com`, `api.fireworks.ai`, `api.groq.com`, `api.llmgateway.io`, `api.minimax.io`, `api.mistral.ai`, `api.moonshot.ai`, `api.openai-compat.model-serving.eu01.onstackit.cloud`, `api.openai.com`, `api.scaleway.ai`, `api.together.xyz`, `api.tokenfactory.nebius.com`, `api.venice.ai`, `api.x.ai`, `api.z.ai`, `generativelanguage.googleapis.com`, `inference.baseten.co`, `inference.us-west.modal.direct`, `integrate.api.nvidia.com`, `oai.endpoints.kepler.ai.cloud.ovh.net`, `ollama.com`, `opencode.ai`, `openrouter.ai`, `router.huggingface.co`, `zenmux.ai` |

Remote inference sends prompts and selected context to the configured provider. Offline and mirror modes cannot reach a hosted model. See the [network contract](docs/network-contract.md#remote-inference-and-data-confidentiality).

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

## Guides

| Guide | What it covers |
| --- | --- |
| [Linux & WSL](docs/linux.md) | Rootless Podman prerequisites, `podman.socket` (with/without systemd), direct launches, troubleshooting |
| [macOS (Apple Silicon)](docs/macos.md) | Homebrew Podman, dedicated `hull` machine & auto start/stop, managed Mac command, verification |
| [Windows (PowerShell)](docs/windows.md) | Dedicated `hull` WSL machine & auto start/stop, `--hull-install` / uninstall, Host CA, toolchains, limits |
| [Toolchains & Container Tests](docs/toolchains.md) | Shared `/toolchains` library, the 9 standalone toolchain kits, custom recipes, session container engine & nested systemd |
| [Dependency Mirrors & Host CA](docs/mirrors.md) | `--hull-mirror` profiles, `.hull-mirrors.json`, LAN/public registries, corporate TLS proxy CA trust |
| [Security, Mounts & Budgets](docs/security.md) | Workspace & Git worktree mounts, shared vs isolated state, capability drop, memory/CPU/process budgets, SELinux/AppArmor |

**Contracts & maintainers:** [Setup reference](docs/setup.md) · [Network contract](docs/network-contract.md) · [Validation record](docs/validation.md)

Shared components and user guides adopted from `hull-core` `hull-ref-10`.
