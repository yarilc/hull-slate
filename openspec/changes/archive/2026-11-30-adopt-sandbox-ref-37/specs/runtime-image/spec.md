# Spec Delta

## MODIFIED Requirements

### Requirement: Default-deny build context
The effective Podman build context MUST allow only the root `Containerfile`, the root `.containerignore`, `network/relay.py`, `network/mux.py` and `network/revisions.py`. The image SHALL copy those three network files to `/opt/sandbox-egress/` and SHALL NOT contain the guard, which is mounted from the protected installation at launch. Unknown files, nested lookalikes, repository metadata, local state, and credentials MUST be excluded.

#### Scenario: Probe context contents
- **WHEN** a disposable build context includes unknown root files, nested recipe names, and synthetic credentials
- **THEN** a build that copies the whole context sees only the five allowed files, and attempts to consume any unlisted input fail

### Requirement: Restricted sessions use an immutable runtime image identity
Offline, mirror and provider launches SHALL resolve the selected runtime image to its immutable image ID before preparation and SHALL create the agent container from that ID. An unresolvable or malformed identity SHALL stop startup. Unrestricted launches MAY keep using the image name.

#### Scenario: Image tag moves during a launch
- **WHEN** the selected tag is rebuilt after a restricted launch has resolved its identity
- **THEN** the session and its qualification check use the resolved ID, not the moved tag

#### Scenario: Identity cannot be resolved
- **WHEN** image inspection fails or returns a malformed ID in a restricted mode
- **THEN** startup fails before agent execution

### Requirement: Proxy image acquisition requires maintenance and a digest
Mirror and provider modes SHALL use the immutable egress proxy image named by `OPENCODE_CONTAINER_EGRESS_IMAGE`. An absent proxy image SHALL be pulled only with exact `OPENCODE_CONTAINER_MAINTENANCE=1` and only when the reference is pinned by digest. Otherwise startup SHALL fail with maintenance guidance before agent execution.

#### Scenario: Proxy image absent without authorization
- **WHEN** the proxy image is absent and maintenance is not authorized or the reference has no digest
- **THEN** startup fails without pulling and names the required operator action
