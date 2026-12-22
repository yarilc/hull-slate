<!-- Generated from hull-core docs/templates/mirrors.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Dependency Mirrors & Host CA Trust

## Dependency Mirror (`mirror` & `provider` Modes)

In `mirror` mode (and alongside provider access in `provider` mode on agent wrappers), `hull-slate` exposes a read-only dependency mirror at `http://127.0.0.1:18081/mirror/`. The trusted egress service performs verified HTTPS reads (`GET`/`HEAD` only, stripping client credentials) to operator-approved upstream origins while keeping client checksum and signature checks intact. `offline` mode starts without this endpoint.

Every mirror-enabled session also runs the CONNECT frontend of the trusted egress proxy at `http://127.0.0.1:18080` and sets the uppercase and lowercase `HTTP_PROXY`/`HTTPS_PROXY` variables to it, with the loopback bypass `NO_PROXY=localhost,127.0.0.1,::1` that keeps the mirror routes and `hull-fetch` local. In `mirror` mode the frontend admits only the project's [tunnel grants](#tunnel-grants); every other CONNECT is denied with `policy-denied` and recorded in the [session traffic log](#session-traffic-log). A client that honors the proxy variables therefore gets a CONNECT denial instead of a name resolution failure.

### Managing mirror profiles

Profiles are stored privately in `${XDG_DATA_HOME:-~/.local/share}/hull-mirrors` on native Linux, or on the host in `${HOME}/.config/hull/shared/mirrors/` (`~/.config/hull/shared/mirrors/` on macOS, `%USERPROFILE%\.config\hull\shared\mirrors\` on Windows) when running through the macOS or Windows Podman Machine entry so installed profiles survive machine recreation across all wrappers. Manage them on the host with `--hull-mirror`:

```bash
hull-slate --hull-mirror add ~/mirrors/npm.json   # validate and install a profile file
hull-slate --hull-mirror list                     # list installed profiles
hull-slate --hull-mirror verify [npm]             # probe upstreams live (Python 3.9+)
hull-slate --hull-mirror remove npm               # remove a profile
```

- **File paths only:** `add` takes a profile JSON file path outside writable workspaces, worktree parents, and state directories (Windows drive paths `C:\...` are translated on Windows). Reviewed companion profiles for `npm`, `pypi`, `maven-central`, `crates-io`, `go`, `rocky9`, and `al2023` live in the standalone toolchain repositories (see [docs/toolchains.md](toolchains.md#standalone-toolchain-repositories)).
- **Live checks:** `verify` probes each configured upstream index (and Go `sumdb` `latest` tree head when declared) using the mirror's outbound address and TLS policy, reporting failures clearly on Python 3.9+.
- **Upgrading Hull:** shared mirror storage (`hull-mirrors`) is not guaranteed backward-compatible across Hull upgrades. Before upgrading Hull, list and remove installed mirror profiles (`hull-slate --hull-mirror list`, then `hull-slate --hull-mirror remove <name>`). After upgrading, reload each profile with `hull-slate --hull-mirror add <profile.json>`.

### Selecting profiles per session

At launch, the launcher snapshots the active profiles (changes during a running session do not affect it):
1. Installed profiles with `"default": true`.
2. Installed profiles requested by a workspace `.hull-mirrors.json` file (`{"profiles": ["npm", "pypi"]}`); uninstalled names warn and are skipped, while malformed files fail startup.
3. Installed profiles named in `registries` of eligible default toolchains (uninstalled ones are silently skipped).

### Supported ecosystems & client settings

| Ecosystem | Automatic session configuration | Notes |
| --- | --- | --- |
| RPM / DNF | Local `baseurl` routes (Rocky Linux 9, split-CDN AL2023) | Retains `gpgcheck=1` and metadata signature verification; reach from nested containers via `--network=host` |
| Maven | `MAVEN_ARGS` / `/opt/hull-egress/client/maven-settings.xml` | Mirrors plugins, artifacts, and checksums |
| PyPI | `PIP_INDEX_URL` | Supports split `artifact_bases` and preserves hashes |
| npm | `npm_config_registry` | Preserves integrity; disables automatic audit `POST` requests |
| Cargo | `cargo --config /opt/hull-egress/client/cargo.toml` | Sparse index with local crate downloads |
| Go | `GOPROXY` (and `GOSUMDB`) | Enforces segment-bounded `module_prefixes` and optional separate `sumdb` origin (`https://sum.golang.org/`) |

For the full profile JSON schema (including LAN `addresses` scopes, split `artifact_bases`, and Go `sumdb`), see [docs/setup.md](setup.md#dependency-mirror-profiles) and [docs/network-contract.md](network-contract.md).

### Trusted cross-session mirror cache

In `mirror` and `provider` modes, the trusted egress proxy caches complete, verified HTTP `200` immutable dependency artifacts across sessions, projects, and wrappers in `${XDG_CACHE_HOME:-~/.cache}/hull/mirror/` on native Linux guest storage (host shares such as `virtiofs`, `drvfs`, and `9p` are refused, and recreating a Podman Machine clears the cache cleanly):

- **Proxy-only isolation:** `${XDG_CACHE_HOME:-~/.cache}/hull/mirror/` is private (`0700`) and bind-mounted exclusively into the egress proxy container at `/cache` (`nosuid,nodev,noexec`); neither the agent container nor any session container engine can access it.
- **Bounds & concurrency:** single-file atomic entries with O(1) per-proxy memory, bounded by default to `2 GiB` total capacity, `128 MiB` per object, `4096` entries, and `7 days` maximum TTL, with non-blocking cross-process LRU eviction and dead-partial reclamation.
- **Keying & cacheability:** entries are keyed by schema version, profile name, canonical policy revision hash, active CA bundle SHA-256, upstream URL, and `Accept` header, so entries fetched under one policy or CA bundle are never served under another. Upstream `Cache-Control` `max-age`/`s-maxage` values clamp the TTL (while `no-store`, `private`, `no-cache`, `must-revalidate`, zero, or malformed values skip caching); `Vary` is permitted only for `Accept-Encoding` and `Accept`. Mutable repository indexes (`repodata/*`, `maven-metadata.xml`, PyPI simple, npm packuments, Cargo `config.json`, Go `@v/list`/`@latest`/`sumdb/*`), Maven `-SNAPSHOT` paths, `Range`/conditional requests, and `/acl/...` web routes are never cached; immutable Go `@v/<version>.{info,mod,zip}` files and release RPM, Maven, PyPI, npm, and Cargo artifacts are eligible.
- **Read-only state & qualification:** under `HULL_SLATE_READONLY_STATE=1`, the launcher never creates `~/.cache/hull/mirror/`; an existing valid cache is mounted read-only (`/cache:ro`) to serve warm hits without mutating disk, and an absent cache falls back to disposable per-session `/logs/cache`. Restricted qualification probes always use disposable `/logs/cache` and never read or write `~/.cache/hull/mirror/`.
- **Inspection & manual pruning:** run `hull-slate --hull-cache list` to see live, expired, and partial mirror cache usage alongside project caches, scratch, and retained traffic logs; run `hull-slate --hull-cache prune --mirror` (optionally with `--older-than <days>` or `--dry-run`) to reclaim cached objects under `.gc.lock` without disrupting active proxy writes.

## Project Egress ACLs (`mirror` & `provider` Modes)

Project ACLs come in two kinds:

- **Read ACLs** grant a session read-only access to exact web locations, such as the raw files of one GitHub repository, without opening the network. Each names an exact HTTPS host, an optional port and a path prefix; sessions read through it with bodyless `GET`/`HEAD` requests only.
- **Tunnel grants** open CONNECT tunnels to one exact host on port 443 through the trusted proxy, for ordinary clients such as `git clone https://...` or an API client. Every method, path and body passes end to end inside TLS: a tunnel grant is full access to that host. See [Tunnel grants](#tunnel-grants).

### Managing project ACLs

Run `--hull-acl` on the host, as the first argument, from the project directory:

```bash
hull-slate --hull-acl add github.com/<owner>/<repo>           # GitHub preset: raw files and archives
hull-slate --hull-acl add https://docs.example.org/v2/        # one HTTPS host and path prefix
hull-slate --hull-acl add --tunnel github.com                 # tunnel grant: full access to one host on port 443
hull-slate --hull-acl list                                    # ACLs of this project with their kinds, plus orphaned files
hull-slate --hull-acl remove <id>                             # remove one ACL of either kind by the ID list prints
```

- **Storage:** private files per project in `${XDG_DATA_HOME:-~/.local/share}/hull-acl` on native Linux, or in `${HOME}/.config/hull/shared/acl/` through the macOS and Windows entries. Files are keyed by the SHA-256 of the canonical project path and are never read from the workspace, so a session cannot widen the ACLs of a later launch. A linked Git worktree uses the ACLs of its main repository. The store must belong to you, deny group/other access and contain no symbolic links; unsafe paths are reported and never repaired.
- **Rules:** `https://<host>[:<port>]/<prefix>` with an exact DNS host and a normalized prefix that ends at a path segment (`/v2` and `/v2/` both grant `/v2/...`, never `/v2-beta/`). Wildcards, IP literals, plain HTTP, credentials, query strings, fragments, `.`/`..` segments and unsafe percent-encoding are refused. A project can hold up to 64 read ACLs and up to 64 tunnel grants.
- **GitHub preset:** `github.com/<owner>/<repo>` grants exactly `https://raw.githubusercontent.com/<owner>/<repo>/`, `https://github.com/<owner>/<repo>/archive/` and `https://codeload.github.com/<owner>/<repo>/`. No other GitHub page, API, release asset or write operation is granted. `add` prints the routes before storing the rule.
- **Activation:** ACLs of both kinds are active only in `mirror` mode and, on agent wrappers, next to provider access in `provider` mode. Each launch snapshots them and lists them after the mirror profiles, tunnel grants marked as full access; a change applies to the next launch. An `offline` launch prints how many ACLs of both kinds are inactive and opens no channel.
- **Moved projects:** ACLs stay with the old path; `list` reports such files as orphaned and never moves them.
- **Upgrading Hull:** shared project ACL storage (`hull-acl`) is not guaranteed backward-compatible across Hull upgrades. Before upgrading Hull, list and remove each project's ACLs from its project directory (`hull-slate --hull-acl list`, then `hull-slate --hull-acl remove <id>`). After upgrading, reload them with `hull-slate --hull-acl add <rule>`.

### Reading through an ACL in a session

```bash
hull-fetch https://raw.githubusercontent.com/<owner>/<repo>/main/README.md
hull-fetch https://github.com/<owner>/<repo>/archive/refs/heads/main.tar.gz --output main.tar.gz
```

`hull-fetch <https-url> [curl options]` rewrites an approved URL to the local route `http://127.0.0.1:18081/acl/<host>/<path>` and reads it with `curl`. The trusted egress service checks every request again, uses the same verified HTTPS, trusted DNS, address validation, header filtering and credential stripping as the dependency mirror, follows redirects only to another active ACL route without a query string, and caches nothing. A URL outside every read ACL fails with guidance to run `--hull-acl add` on the host; when its host has a tunnel grant, it fails instead with guidance to use the URL directly. Tools that open HTTPS themselves, such as plain `curl https://...` or an agent's web-fetch tool, get a CONNECT denial unless a tunnel grant names the host.

**Disclosure:** an approved host sees the paths a session reads and their timing, and can return any content. A request path can itself carry data to that host, so grant only hosts and prefixes you would let the session talk to.

### Tunnel grants

```bash
hull-slate --hull-acl add --tunnel github.com
```

A tunnel grant names one exact DNS hostname, normalized to lower case without a trailing dot: no scheme, path, port, wildcard, IP literal or credentials. It opens port 443 only. In the session, clients that honor the proxy variables reach `https://<host>/` directly, with every method, path and body, for example `git clone https://github.com/<owner>/<repo>`.

The tunnel uses the provider CONNECT enforcement unchanged: exact destination match, TLS ClientHello server-name binding (including a retried ClientHello), rejection of ECH and non-TLS clients, trusted DNS and connection-time address validation. A granted host that resolves to a private, loopback, link-local or metadata address is refused; no LAN exception applies. A direct socket to the host, without the proxy, still fails. Tunnel grants are stored in `tunnel/` of the ACL store, which Hull releases before tunnel grants ignore, so they have less access there and never more.

**Disclosure:** a tunnel grant gives the session a two-way channel to everything the host serves. Methods, paths and bodies inside the tunnel are not inspected, client credentials are not removed, and the host and the services it carries can receive session data, including an account named by a prompt injection on a multi-tenant host. `add`, `list` and the launch banner mark tunnel grants as full access, and the traffic log records every tunnel with its bytes.

### Finding the hosts a task needs

Exact hosts only: a service spread over several hosts, such as GitHub (`github.com`, `codeload.github.com` and others), needs one grant per host. Find them one launch at a time:

1. Run the task in a `mirror` session; the CONNECT frontend denies and records each host the task tries.
2. On the host, run `hull-slate --hull-netlog --denied` from the project directory. It groups the denials and prints `--hull-acl add --tunnel <host>` for each CONNECT denied by policy on port 443.
3. Add the grants you accept with `--hull-acl add --tunnel <host>`.
4. Start the next session, which takes the new grants.

`--denied` shows only what reached the proxy: a tool that fails without a record does not use the proxy variables, and Git over SSH or a port other than 443 cannot be granted.

## Session Traffic Log

In `mirror` and `provider` modes the trusted egress service records every mirror, ACL and provider request or tunnel of the session in a log the session cannot write. Each record holds the time, kind (`mirror`, `acl` or `connect`), profile or ACL ID, method, host, port, outcome, status, bytes in each direction, duration and a fixed reason code. A tunnel admitted by a tunnel grant carries that grant's ID. Paths appear only for allowed mirror and ACL reads, after normalization; headers, credentials, cookies, query strings, bodies and rejected input never do. A session log stops at 5 MiB with a truncation marker. At shutdown the launcher keeps the log of each project privately in the egress runtime directory (`netlog/`), the 10 most recent sessions per project.

```bash
hull-slate --hull-netlog                  # the running session of this project, else the latest retained log
hull-slate --hull-netlog --follow         # stream new records until the session ends or Ctrl-C
hull-slate --hull-netlog --session 2      # the second most recent retained log
hull-slate --hull-netlog --json           # raw JSON records
hull-slate --hull-netlog --denied         # denied destinations, grouped, with the tunnel grants that would admit them
```

`--denied` summarizes the denied records of the selected log (with `--session <n>` and `--json` as above; `--follow` is refused), grouped by kind, host and port with count, first and last time and reason codes. A CONNECT denied by policy for a valid host on port 443 shows `--hull-acl add --tunnel <host>`, or `granted` when the project's current tunnel grants already hold it. Every other group states why a tunnel grant cannot admit it: a port other than 443, an invalid or IP-literal authority, a private address, a TLS rejection, an unavailable upstream, or a mirror or read ACL route. The command changes no ACL.

`offline` and `unrestricted` sessions have no trusted proxy and produce no traffic log.

## Trusting a Host CA

Host CA trust is **disabled by default**. On corporate networks that inspect TLS with a custom CA, enable it in `--hull-setup` or for one launch:

```bash
HULL_SLATE_TRUST_HOST_CA=1 hull-slate
HULL_SLATE_TRUST_HOST_CA=1 HULL_SLATE_CA_BUNDLE=/path/to/ca.pem hull-slate
```

- `HULL_SLATE_TRUST_HOST_CA` accepts `1`, `true`, or `yes` to enable; `0`, `false`, `no`, or empty to disable (other values stop launch).
- When `HULL_SLATE_CA_BUNDLE` is unset, the wrapper selects the first existing system bundle among `/etc/ssl/certs/ca-certificates.crt` (Debian/Ubuntu) and `/etc/pki/tls/certs/ca-bundle.crt` (Fedora/RHEL) and stops if missing.
- **How it is mounted:** a private `0400` copy of the bundle is staged inside the session directory, removed on shutdown, and mounted read-only at `/hull-home/ca/bundle.pem` with `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, and `NODE_EXTRA_CA_CERTS` pointing to it. The image's base certificates stay intact and the host bundle file is never modified or relabeled.
- **Image builds & toolchains:** with host CA trust enabled, `--hull-build`, setup guard-toolchain builds, and `--hull-toolchain add` verify HTTPS downloads against the bundle (builds receive it only as a non-persisted `build-ca` secret, never baked into images).
- **Windows & macOS:** opt into host CA import when `--hull-setup` (or Windows `--hull-install`) prepares the dedicated `hull` Podman Machine — setup configures `--import-native-ca` (Podman 6.0+) before starting the machine and selects the imported guest bundle automatically (see [docs/windows.md](windows.md#trusting-a-host-ca-on-windows) and [docs/macos.md](macos.md)).
