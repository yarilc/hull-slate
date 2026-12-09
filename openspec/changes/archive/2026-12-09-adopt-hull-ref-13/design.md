# Design

## Shared copy

`tools/propagate.py` owns the byte-identical copy from `hull-ref-12` to `hull-ref-13`. Wrapper-owned files are edited only where the new shared inventory makes them stale: the identifier scan excludes `setup/family-paths.json`, which deliberately names every family member, and `AGENTS.md` drops the removed hook and npm pin. The `.containerignore` allowlist is unchanged because the wrapper recipe still copies `network/relay.py`, `network/mux.py` and `network/revisions.py` only; `network/hull-fetch` runs on the host.

## Static help

The help templates in `hull-core` read `agent/help.txt`; the old `agent_help()` hook was the only source of OpenCode-specific help. Capturing its `printf` output produces the exact LF/ASCII text, so help stays byte-stable across Linux, macOS and Windows while no agent code runs during help. `render_docs.py --check` is the guard against drift.

## OpenSpec packaging

The base image's Node roots and the optional `build-ca` secret still bootstrap verified Debian HTTPS fetches and the OpenCode tarball download. With no npm install left, exporting `NODE_EXTRA_CA_CERTS` into the apt step has no purpose and is removed with the pin. The image-pins suite now fails on the presence of OpenSpec or any npm install; the image smoke script and runtime suite check `command -v openspec` fails. OpenSpec is supplied by the schema 3 `openspec-toolchain` recipe, whose state lives in the toolchain library rather than the session's shared home.

## Validation boundary

Credential-free host suites cover the copied inventory, help rendering, pins and wrapper dispatch. Live runner modes need the absent `localhost/hull-slate:latest` and `localhost/hull-slate-guard-toolchain:development` images and a same-host rootless Podman socket; the session cannot open that socket, so those modes are recorded as unavailable rather than as change-caused failures. Wrapper-suite failures that reproduce on `main` are likewise recorded as environment limitations.
