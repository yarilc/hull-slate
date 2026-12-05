# Design

## Context

See the workspace change `rename-to-hull` (decisions D2, D3 and D7) and the `hull-core` change of the same name, archived on 2026-12-05 (decisions D1, D4, D5 and D8). `hull-ref-1` is `e4a84058fdcea5df4059d3fb49b1bbb5c6efb9dd`.

## Goals / Non-Goals

**Goals:** adopt `hull-ref-1` and rename this wrapper's identity in one reviewable change, with the shared files byte-identical to the release.

**Non-Goals:** behavior changes; OpenCode's own names; history (archived changes, `docs/validation.md`, parity history cells).

## Decisions

- **Harness first, on the adoption branch.** `propagate.py` renders the guides with the target's profile. `hull-ref-1` validation requires `harness` once a profile declares authentication methods, so a first commit on the adoption branch declares `OpenCode` and `the OpenCode project`. The tool then applies the release on top, and the identity rename follows.
- **Scripted rename.** The `hull-core` D1 map, plus the wrapper's own names, is applied to the current-state files, except the shared files of the manifest, `openspec/` and history. The extra rules are `localhost/opencode-cli` (with `-engine`), `localhost/opencode-egress`, `opencode-egress`, `localhost/opencode-guard-toolchain` and `/opencode-home`. `opencode-ai` and the `opencode.ai` host and archived change names stay.
- **Display name.** `display_name` stays `OpenCode`, because setup prompts use it to describe the agent.
- **Spec deltas.** The renamed requirements are MODIFIED blocks. These return through REMOVED plus ADDED, as in `hull-core`, because their name or a scenario title changes: "Host data directory handoff on macOS", "Entry directory stays outside the writable mounts". The Purpose sections that name old identifiers are edited directly.
- **Out of these specs.** The reference's provider question is already enabled here, so the change only renames its names. The rule that gives old option names no meaning is specified in `hull-core`.

## Risks / Trade-offs

- [Host sessions cannot open `AF_UNIX` sockets] → Restricted wrapper cases run in an offline Rocky Linux 9 container with a named non-root user, as for the earlier adoptions.
- [Images are absent] → The runner modes are recorded as unavailable and move to the follow-up.
