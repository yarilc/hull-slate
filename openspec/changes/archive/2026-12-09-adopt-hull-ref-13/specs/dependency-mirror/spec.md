# Spec Delta

## MODIFIED Requirements

### Requirement: Read-only requests on approved routes
The trusted mirror SHALL accept only bodyless `GET` and `HEAD` requests on protocol routes under an active upstream's approved base or artifact prefixes, or under an active project ACL `web` route. It SHALL generate upstream authority and framing from validated inputs, forward only approved read-related headers and omit all client credentials. It SHALL bound request and response processing and redact rejected input from diagnostics.

#### Scenario: Approved dependency download
- **WHEN** a client requests a permitted object with a bodyless `GET` or `HEAD`
- **THEN** the mirror uses the approved route and returns the corresponding download or head response
- **AND** the upstream receives no caller-supplied authorization, cookie or proxy credential headers

#### Scenario: Method, framing or route rejected
- **WHEN** the client sends a write method, CONNECT, a request body, ambiguous framing, an absolute target, unsafe path encoding or a path outside an active repository's protocol
- **THEN** the mirror rejects it and the upstream receives no request

#### Scenario: Unapproved redirect or embedded link
- **WHEN** upstream metadata or a redirect names another URL
- **THEN** the mirror only permits subsequent requests for explicitly approved origins and protocol paths
- **AND** it refuses redirects that leave the applicable protected policy

#### Scenario: Project ACL route
- **WHEN** a client requests a path under an active project ACL `web` route with a bodyless `GET` or `HEAD` and no query string
- **THEN** the mirror applies the same header, credential and upstream verification rules as for dependency routes
