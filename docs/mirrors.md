<!-- Generated from sandbox-container docs/templates/mirrors.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Dependency Mirrors & Host CA Trust

## Dependency Mirror (`mirror` & `provider` Modes)

In `mirror` mode (and alongside provider access in `provider` mode on agent wrappers), `opencode-container` exposes a read-only dependency mirror at `http://127.0.0.1:18081/mirror/`. The trusted egress service performs verified HTTPS reads (`GET`/`HEAD` only, stripping client credentials) to operator-approved upstream origins while keeping client checksum and signature checks intact. `offline` mode starts without this endpoint.

### Managing mirror profiles

Profiles are stored privately in `${XDG_DATA_HOME:-~/.local/share}/sandbox-mirrors` on native Linux, or on the host in `${HOME}/.config/sandboxes/shared/mirrors/` (`~/.config/sandboxes/shared/mirrors/` on macOS, `%USERPROFILE%\.config\sandboxes\shared\mirrors\` on Windows) when running through the macOS or Windows Podman Machine entry so installed profiles survive machine recreation across all wrappers. Manage them on the host with `--container-mirror`:

```bash
opencode-container --container-mirror add ~/mirrors/npm.json   # validate and install a profile file
opencode-container --container-mirror list                     # list installed profiles
opencode-container --container-mirror verify [npm]             # probe upstreams live (Python 3.9+)
opencode-container --container-mirror remove npm               # remove a profile
```

- **File paths only:** `add` takes a profile JSON file path outside writable workspaces, worktree parents, and state directories (Windows drive paths `C:\...` are translated on Windows). Reviewed companion profiles for `npm`, `pypi`, `maven-central`, `crates-io`, `go`, `rocky9`, and `al2023` live in the standalone toolchain repositories (see [docs/toolchains.md](toolchains.md#standalone-toolchain-repositories)).
- **Live checks:** `verify` probes each configured upstream index (and Go `sumdb` `latest` tree head when declared) using the mirror's outbound address and TLS policy, reporting failures clearly on Python 3.9+.

### Selecting profiles per session

At launch, the launcher snapshots the active profiles (changes during a running session do not affect it):
1. Installed profiles with `"default": true`.
2. Installed profiles requested by a workspace `.sandbox-mirrors.json` file (`{"profiles": ["npm", "pypi"]}`); uninstalled names warn and are skipped, while malformed files fail startup.
3. Installed profiles named in `registries` of eligible default toolchains (uninstalled ones are silently skipped).

### Supported ecosystems & client settings

| Ecosystem | Automatic session configuration | Notes |
| --- | --- | --- |
| RPM / DNF | Local `baseurl` routes (Rocky Linux 9, split-CDN AL2023) | Retains `gpgcheck=1` and metadata signature verification; reach from nested containers via `--network=host` |
| Maven | `MAVEN_ARGS` / `/opt/sandbox-egress/client/maven-settings.xml` | Mirrors plugins, artifacts, and checksums |
| PyPI | `PIP_INDEX_URL` | Supports split `artifact_bases` and preserves hashes |
| npm | `npm_config_registry` | Preserves integrity; disables automatic audit `POST` requests |
| Cargo | `cargo --config /opt/sandbox-egress/client/cargo.toml` | Sparse index with local crate downloads |
| Go | `GOPROXY` (and `GOSUMDB`) | Enforces segment-bounded `module_prefixes` and optional separate `sumdb` origin (`https://sum.golang.org/`) |

For the full profile JSON schema (including LAN `addresses` scopes, split `artifact_bases`, and Go `sumdb`), see [docs/setup.md](setup.md#dependency-mirror-profiles) and [docs/network-contract.md](network-contract.md).

## Trusting a Host CA

Host CA trust is **disabled by default**. On corporate networks that inspect TLS with a custom CA, enable it in `--container-setup` or for one launch:

```bash
OPENCODE_CONTAINER_TRUST_HOST_CA=1 opencode-container
OPENCODE_CONTAINER_TRUST_HOST_CA=1 OPENCODE_CONTAINER_CA_BUNDLE=/path/to/ca.pem opencode-container
```

- `OPENCODE_CONTAINER_TRUST_HOST_CA` accepts `1`, `true`, or `yes` to enable; `0`, `false`, `no`, or empty to disable (other values stop launch).
- When `OPENCODE_CONTAINER_CA_BUNDLE` is unset, the wrapper selects the first existing system bundle among `/etc/ssl/certs/ca-certificates.crt` (Debian/Ubuntu) and `/etc/pki/tls/certs/ca-bundle.crt` (Fedora/RHEL) and stops if missing.
- **How it is mounted:** a private `0400` copy of the bundle is staged inside the session directory, removed on shutdown, and mounted read-only at `/opencode-home/ca/bundle.pem` with `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, and `NODE_EXTRA_CA_CERTS` pointing to it. The image's base certificates stay intact and the host bundle file is never modified or relabeled.
- **Image builds & toolchains:** with host CA trust enabled, `--container-build`, setup guard-toolchain builds, and `--container-toolchain add` verify HTTPS downloads against the bundle (builds receive it only as a non-persisted `build-ca` secret, never baked into images).
- **Windows & macOS:** opt into host CA import when `--container-setup` (or Windows `--container-install`) prepares the dedicated `sandboxes` Podman Machine — setup configures `--import-native-ca` (Podman 6.0+) before starting the machine and selects the imported guest bundle automatically (see [docs/windows.md](windows.md#trusting-a-host-ca-on-windows) and [docs/macos.md](macos.md)).
