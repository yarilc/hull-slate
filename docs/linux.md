<!-- Generated from sandbox-container docs/templates/linux.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Linux & WSL Guide

This guide covers Linux and WSL prerequisites, the rootless Podman launch service, direct checkout launches, and session options for `opencode-container`. For a quick start, see [README.md](../README.md).

## Prerequisites

Run setup and sessions as the non-root Linux/WSL account that will use `opencode-container`. Install:

- **Rootless Podman** with subordinate UID/GID ranges (`/etc/subuid`, `/etc/subgid`), `newuidmap`/`newgidmap`, and a supported rootless networking backend — see the [Podman installation instructions](https://podman.io/docs/installation) and [rootless setup guide](https://github.com/containers/podman/blob/main/docs/tutorials/rootless_tutorial.md).
- **Python 3.9+**, **Bash**, and **GNU coreutils** (including GNU `timeout` with kill-after support).

Verify that rootless Podman works as your normal user:

```bash
podman info --format '{{.Host.Security.Rootless}}'
podman run --rm docker.io/library/alpine:latest id
```

The first command must print `true` and the second must start a container (appearing as `root` inside the container is normal for rootless Podman).

## Add `~/.local/bin` to `PATH`

Guided setup installs the managed command at `~/.local/bin/opencode-container` and never edits shell startup files. Add `~/.local/bin` to your shell profile (`~/.bashrc`, `~/.zshrc`, or `~/.profile`) before running setup:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

## Enable the Launch Service (`podman.socket`)

Restricted modes (`offline`, `mirror`, and `provider`) require a verified same-host rootless Unix Podman service (Netavark/Podman server >= 4.9). Unrestricted local sessions need no API service. **No session ever receives the host Podman socket** — the service is used only by the host launcher.

Every launch verifies that the engine is Linux and rootless. Explicit same-host `unix://` `CONTAINER_HOST` endpoints are supported (absolute socket paths beyond `/`); named `CONTAINER_CONNECTION` contexts, TCP/SSH endpoints, and rootful engines are refused.

### With a systemd user session

Guided setup can enable this for you after confirmation, or you can enable it manually:

```bash
systemctl --user enable --now podman.socket
systemctl --user status podman.socket --no-pager
```

An inactive `podman.service` between requests is normal (socket activation starts it on demand). To keep user services available after logout, optionally run `sudo loginctl enable-linger "$(id -un)"`.

### Without systemd (foreground service)

If your host or WSL distribution has no working `systemd --user` session, create a private `0700` runtime directory and run the API service in a dedicated terminal (do not create the `.sock` file with `touch`):

```bash
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
if [ ! -d "$XDG_RUNTIME_DIR" ]; then
    sudo install -d -m 0700 -o "$(id -u)" -g "$(id -g)" "$XDG_RUNTIME_DIR"
fi
install -d -m 0700 "$XDG_RUNTIME_DIR/podman"
podman system service --time=0 "unix://$XDG_RUNTIME_DIR/podman/podman.sock"
```

Leave that terminal open and export the same `XDG_RUNTIME_DIR` in terminals where you run `opencode-container`. Repeat after reboot because `/run` is temporary.

### Verify the launch service

```bash
podman_socket="${CONTAINER_HOST#unix://}"
podman_socket="${podman_socket:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/podman/podman.sock}"
test -S "$podman_socket" && echo "Socket exists"
podman --remote --url "unix://$podman_socket" info --format '{{.Host.Security.Rootless}}'
```

Continue only if the socket exists and the command prints `true`. See the [Podman API service documentation](https://docs.podman.io/en/latest/markdown/podman-system-service.1.html) if it fails.

## Protected Installation & Direct Launches

Restricted launches require a protected native Linux installation outside every writable workspace, worktree parent, and state directory (caller- or root-owned, denying group/other writes; `/tmp` and Windows-mounted drvfs paths are unsuitable). Running `./opencode-container.sh --container-setup` prepares this installation, compiles the static Landlock/seccomp guard, runs local qualification, and installs `~/.local/bin/opencode-container`. See [docs/setup.md](setup.md) for setup details and rollback behavior.

The managed command runs qualification when it needs a new report, for example after a reboot. Use `--container-qualify` to run the fixed checks for diagnostics or to prepare a report for a manual installation.

With `OPENCODE_CONTAINER_NETWORK` unset or empty, a direct invocation of `opencode-container.sh` exits with setup guidance before querying Podman or creating state; use the managed command `opencode-container` created by `--container-setup` for everyday launches.

Operators who want an explicit direct launch from a checkout can select `unrestricted` networking (image builds still require separate maintenance consent with `OPENCODE_CONTAINER_MAINTENANCE=1`; mode selection alone does not establish restricted readiness):

```bash
OPENCODE_CONTAINER_NETWORK=unrestricted OPENCODE_CONTAINER_MAINTENANCE=1 ./opencode-container.sh --container-build
OPENCODE_CONTAINER_NETWORK=unrestricted ./opencode-container.sh
```

Direct `offline`, `mirror`, or `provider` launches require a protected installation outside writable workspaces and a current local qualification report (`--container-qualify`).

## Arguments, Environment & Image Builds

- **Arguments & I/O:** arguments that are not `--container-*` flags pass unchanged to `opencode`. Stdin is forwarded, a TTY is allocated only when stdin and stdout are terminals, and the wrapper returns the session's exit status. `--container-help` works without Podman.
- **Forwarded variables:** sessions receive `USER`, `EDITOR=nano`, `VISUAL=nano`, and by name `TERM`, `COLORTERM`, `LANG`, and `LC_ALL` when set. Unrestricted sessions also receive `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY` and `CONTAINER_NAME`.
- **Extra variables:** set `OPENCODE_CONTAINER_ENV_VARS` to a whitespace-separated list of host variable names to forward by name (never by value). Invalid names stop launch; reserved launcher/proxy/CA names are skipped with a notice.
- **Image builds:** `--container-build` builds from the `Containerfile` beside the physical wrapper script using only `.containerignore`-admitted inputs and requires `OPENCODE_CONTAINER_MAINTENANCE=1`. Each built image records a `build-inputs-hash` label; launches refuse stale images and print the rebuild command. Running `--container-build` alone validates settings, builds, and exits without starting a session.
