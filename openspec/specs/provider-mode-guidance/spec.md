# provider-mode-guidance Specification

## Purpose

Define how the Hull family presents the network access required for hosted inference during setup and in operator documentation.

## Requirements

### Requirement: Compatibility with saved mirror decisions

Setup SHALL honor prior mirror decisions independently of any legacy provider acknowledgement.

#### Scenario: Upgrade with protected acknowledgement state

- **WHEN** an existing record contains provider alone, mirror alone or both
- **THEN** provider setup needs no new acceptance and mirror setup recognizes only an existing mirror acceptance

#### Scenario: First mirror selection

- **WHEN** a user selects mirror mode without a saved mirror acknowledgement
- **THEN** setup still explains request-path and timing visibility and asks for its existing confirmation

### Requirement: Operator guidance for hosted inference

Wrapper documentation and help SHALL describe provider connectivity as required for hosted inference and identify the allowed hosts for each base profile.

#### Scenario: Operator chooses a mode

- **WHEN** an operator consults a wrapper README or help
- **THEN** it identifies the profile destinations and explains that offline and mirror modes provide no access to a hosted model
- **AND** any mention of local inference is conditional on a compatible harness and a configured local model

#### Scenario: Operator reviews data confidentiality

- **WHEN** the operator consults the network contract
- **THEN** it explains that prompts and selected workspace context can reach the authorized service and that filtering destinations does not enforce request content or account identity inside the TLS connection

#### Scenario: Profile without authentication methods

- **WHEN** an operator reads documentation for a profile without authentication methods
- **THEN** it identifies hosted inference as a wrapper feature and states that the profile has no provider profile

### Requirement: Provider setup proceeds after profile selection

Basic and advanced setup SHALL identify the effective provider profile in a short informational line and proceed without requesting or recording a provider risk acknowledgement.

#### Scenario: First basic setup or rerun

- **WHEN** basic setup uses a selected, default or saved provider profile
- **THEN** it identifies that profile as the connection used for remote inference
- **AND** it proceeds to the ordinary setup steps without a foreign-credentials warning or an extra yes/no question

#### Scenario: Advanced setup

- **WHEN** the operator selects provider networking and chooses an authentication profile
- **THEN** setup reports that profile once it is known and continues through the normal plan review

#### Scenario: Another mode

- **WHEN** the effective mode is offline, mirror or unrestricted
- **THEN** setup omits the provider inference line
- **AND** a profile without authentication methods offers only its supported modes
