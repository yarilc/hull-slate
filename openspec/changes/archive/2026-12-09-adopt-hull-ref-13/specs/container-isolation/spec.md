# Spec Delta

## ADDED Requirements

### Requirement: Ephemeral home disables image copy-up
When a session mounts an ephemeral home tmpfs in shared-state or read-only-state mode, the mount SHALL disable image copy-up (`notmpcopyup`) so the ephemeral home starts empty and never inherits files, caches, or root-owned directories from the image layer below nested state mounts.

#### Scenario: Ephemeral home does not copy image-layer files
- **WHEN** a session starts in shared-state or read-only-state mode with an ephemeral home tmpfs and a nested mount below `$AGENT_HOME` (such as `$AGENT_HOME/.config/<dir>`)
- **THEN** the ephemeral home tmpfs is mounted with `notmpcopyup` and starts without image-layer content
- **AND** the runtime creates intermediate mount-point directories traversable by the non-root caller so the nested mount remains accessible
