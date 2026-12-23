# egress-traffic-log Specification

## Purpose

Let the operator inspect, live and after the fact, the network traffic that a
restricted session generates through the trusted proxy.

## Requirements

### Requirement: Bounded per-project log retention
Each session log SHALL be limited to 5 MiB and SHALL end with a truncation marker when the limit is reached. On shutdown the launcher SHALL move the log into private per-project host state, keeping the 10 most recent session logs. A failure to retain the log SHALL warn and SHALL NOT change the session exit status.

#### Scenario: Retention limit
- **WHEN** an eleventh session of a project ends
- **THEN** the oldest retained log of that project is removed

#### Scenario: Size limit
- **WHEN** a session generates more than 5 MiB of records
- **THEN** recording stops with a truncation marker and the session continues

### Requirement: Denied destination summary
`--hull-netlog --denied` SHALL summarize the denied records of the log the command selects, with `--session <n>` and `--json` as for the record view and `--follow` refused. Groups SHALL be by kind, host and port, with count, first and last time and reason codes. A group of CONNECT denials by policy for a valid hostname on port 443 SHALL show `--hull-acl add --tunnel <host>`; any other group SHALL state why a tunnel grant cannot admit it. The command SHALL change no ACL.

#### Scenario: Summary with a suggested grant
- **WHEN** the selected log holds 14 CONNECT denials of `github.com:443` with `policy-denied`
- **THEN** the summary prints one group for `github.com:443` with count 14, its first and last time, the reason and `--hull-acl add --tunnel github.com`

#### Scenario: Denials a tunnel grant cannot admit
- **WHEN** the selected log holds a CONNECT denial with `unsafe-address`, a CONNECT denial of `example.org:8443` with `policy-denied`, a TLS server-name rejection and a denied mirror route
- **THEN** each group states its reason (private address, port other than 443, TLS rejection, or a mirror or ACL route) and none shows a grant command

#### Scenario: Host granted after the session
- **WHEN** a summarized host already has a tunnel grant in the project's current ACLs
- **THEN** its group is marked as granted and shows no grant command

#### Scenario: Log without denials
- **WHEN** the selected log holds no denied record
- **THEN** the command states that the log has no denials and exits successfully

#### Scenario: Machine-readable summary
- **WHEN** the operator runs `--hull-netlog --denied --json`
- **THEN** each group is printed as one JSON object with its kind, host, port, count, first and last time, reasons and suggested command or explanation

#### Scenario: Follow is refused
- **WHEN** the operator runs `--hull-netlog --denied --follow`
- **THEN** the command fails with usage guidance and reads no log

### Requirement: Traffic log command
The host SHALL provide `--hull-netlog` as the first argument for the project of the current directory. It SHALL print the log of the running session (the most recent if several run), or else of the latest retained one. `--follow` SHALL stream new records until interrupted or the selected session ends. `--session <n>` SHALL select the n-th most recent retained log. Output SHALL be one readable line per record. `--json` SHALL print raw records.

#### Scenario: Follow a running session
- **WHEN** the operator runs `--hull-netlog --follow` on the host while a mirror session of the project runs
- **THEN** each new request appears as it is recorded, until the session ends or the operator interrupts

#### Scenario: The final records move to retention between polls
- **WHEN** a followed session appends its final records after the last poll and moves its log to retention during normal shutdown
- **THEN** the follower emits every remaining complete record for that session exactly once and in file order before reporting that the session ended
- **AND** this holds for both readable output and `--json`

#### Scenario: The selected session's log first becomes available in retention
- **WHEN** the selected running session creates and retains its log before the follower can open the live file, and that session's retained log is available
- **THEN** the follower emits that log's complete records once and finishes, even if a different session in the project has a newer retained log

#### Scenario: A followed session ends without records
- **WHEN** the selected running session ends without creating a traffic log
- **THEN** the follower reports that the session ended and exits successfully with empty record output

#### Scenario: No traffic log available
- **WHEN** the project has no running session and no retained log, or the only sessions ran offline or unrestricted
- **THEN** the command states that no traffic log exists and that `offline` and `unrestricted` sessions produce none

### Requirement: Traffic record redaction
Traffic records SHALL NOT contain headers, credentials, cookies, query strings, fragments, request or response bodies, TLS payloads or raw rejected input. Paths SHALL appear only in records of allowed mirror and ACL requests, after route normalization, bounded in length and free of control characters; denial records SHALL keep only destination, port, session identity and reason. CONNECT records SHALL contain only the normalized host and port.

#### Scenario: Injection attempt in a path
- **WHEN** a rejected request path contains control characters, an encoded newline or a token-like query
- **THEN** the record holds the reason code without the raw path and cannot split into extra log lines

### Requirement: Trusted session traffic records
In mirror-enabled modes the trusted proxy SHALL append one JSON record per mirror or ACL request and per CONNECT tunnel to a session traffic log on host storage that the session cannot write. A record SHALL give time, kind (`mirror`, `acl`, `connect`), profile or ACL ID, method, host, port, sanitized path, outcome, status, bytes in each direction, duration and reason code. A CONNECT admitted by a tunnel grant SHALL carry that grant's ACL ID.

#### Scenario: Allowed and denied reads are recorded
- **WHEN** a session reads an approved ACL path and then requests a path outside every ACL
- **THEN** the log holds an allowed record with status and bytes and a denied record with its reason code

#### Scenario: Tunnel record names its grant
- **WHEN** a mirror session opens and closes a tunnel to a host through its tunnel grant
- **THEN** the log holds `connect` records with that grant's ACL ID, the host, port 443, the outcome, bytes in each direction and duration, and no path

#### Scenario: Denied CONNECT in a mirror session
- **WHEN** a mirror session of a project without tunnel grants runs a client that honors the proxy variables against `https://example.com/`
- **THEN** the log holds a denied `connect` record with host `example.com`, port 443 and `policy-denied`

#### Scenario: Session cannot alter the log
- **WHEN** a session process tries to write or truncate the traffic log
- **THEN** no path to the log is writable from the session
