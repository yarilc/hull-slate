# Spec Delta

## ADDED Requirements

### Requirement: Bounded metadata rewrite concurrency and strict route/header parsing
`mirror.py` SHALL bound concurrent metadata index rewrites via a global semaphore (`MAX_CONCURRENT_REWRITES = 8`), combine duplicate `Cache-Control` and `Vary` response headers instead of dropping subsequent values, reject `.` and `..` module segments in `go_route()`, and require `/-/` in the path when classifying `.tgz` npm artifacts in `cache_key()`.

#### Scenario: Duplicate Cache-Control headers are preserved
- **WHEN** an upstream response sends two `Cache-Control` headers where the second carries `no-store`
- **THEN** `header_lines()` combines both values and `cacheable()` treats the response as non-cacheable

#### Scenario: Duplicate Vary headers are preserved
- **WHEN** an upstream response sends `Vary: Accept-Encoding` followed by a second `Vary: Cookie` (or `Vary: *`) header
- **THEN** `header_lines()` combines both values and `cacheable()` treats the response as non-cacheable

#### Scenario: Go sumdb lookup with dot-dot module segment is rejected
- **WHEN** a request targets `sumdb/sum.golang.org/lookup/..@v1.0.0`
- **THEN** `go_route()` rejects the request

## MODIFIED Requirements

### Requirement: Bounded mirror cache
The mirror SHALL persist complete HTTP 200 artifact responses in a bounded cross-session disk cache (default 2 GiB, 128 MiB max object, 4096 entries, 7-day TTL) safe for concurrent proxies, keyed by schema, profile, policy revision, CA digest, URL, and Accept. It SHALL clamp TTL by valid Cache-Control max-age/s-maxage, permit only Vary Accept-Encoding/Accept, exclude Maven -SNAPSHOT, web ACL, Range, and mutable indexes, support read-only reuse, and isolate qualification probes.

#### Scenario: Repeated artifact request
- **WHEN** the same permitted immutable artifact is requested again in the same session or a subsequent session under matching profile policy, upstream URL, `Accept` header, and CA bundle digest
- **THEN** a valid unexpired cache entry serves the same complete response headers and bytes without contacting the upstream and without bypassing request authorization

#### Scenario: Failed transfer or policy change
- **WHEN** a response is incomplete or cancelled, its cache entry has expired, the profile policy revision differs, or the active CA bundle digest differs
- **THEN** the entry is not returned as a successful download
- **AND** removing, expiring, or exceeding a cache entry does not bypass repository authorization

#### Scenario: Cache-Control max-age clamping and rejection
- **WHEN** an upstream artifact response sends `Cache-Control: public, max-age=3600` (or `s-maxage=600, max-age=3600`)
- **THEN** the mirror caches the complete artifact with its effective TTL clamped to `min(default_ttl, min(valid max-age/s-maxage values))`
- **AND** responses carrying `no-store`, `private`, `no-cache`, `must-revalidate`, `max-age=0`, `s-maxage=0`, or malformed non-integer `max-age`/`s-maxage` values are streamed without being cached

#### Scenario: Safe Vary handling with combined duplicate headers
- **WHEN** an upstream artifact response sends `Vary: Accept-Encoding` or `Vary: Accept, Accept-Encoding`
- **THEN** the mirror treats the response as cacheable because upstream requests always send `Accept-Encoding: identity` and `Accept` is part of the cache key
- **AND** responses carrying `Vary: *`, any other `Vary` header name (such as `Origin`, `Cookie`, or `Authorization`), or duplicate `Vary` headers where any value names an unsafe header are not cached

#### Scenario: Maven SNAPSHOT excluded while immutable Go module files cache
- **WHEN** a session requests a Maven `-SNAPSHOT` artifact (including timestamped files under a `-SNAPSHOT` version directory), a `/acl/...` web route, a `Range` or conditional request, or a mutable repository index (`repodata/*`, `maven-metadata.xml`, PyPI simple, npm packuments, Cargo `config.json`, Go `@v/list`, `@latest`, or `sumdb/*`)
- **THEN** the mirror never caches the response and always reaches the upstream
- **AND** immutable Go module files (`@v/<version>.info`, `@v/<version>.mod`, and `@v/<version>.zip`) are eligible for caching

#### Scenario: Concurrent proxy sessions share cache safely within capacity
- **WHEN** multiple egress proxy containers run concurrently against the same persistent mirror cache directory, including while older entries are evicted or a previous writer terminated mid-transfer
- **THEN** published entries appear atomically only after complete byte verification, active readers finish streaming safely across concurrent evictions, abandoned partial files are reclaimed without disrupting live writers, and disk usage and entry count remain bounded within the configured limits

#### Scenario: Read-only state mode reuses warm cache without writing
- **WHEN** `HULL_SLATE_READONLY_STATE=1` is set on a mirror- or provider-mode launch
- **THEN** an existing valid trusted mirror cache is mounted read-only (`/cache:ro`) so warm hits are served without updating timestamps, writing new entries, or running eviction
- **AND** if the persistent mirror cache directory does not exist, the launcher does not create it and the proxy uses its disposable per-session `/logs/cache` directory

#### Scenario: Qualification probes stay isolated from persistent cache
- **WHEN** a mirror or provider qualification probe runs (`--probe`)
- **THEN** the probe proxy never mounts or accesses the operator's persistent mirror cache directory and uses only its disposable per-session `/logs/cache` directory
