# Spec Delta: model-routing

## ADDED Requirements

### Requirement: Opt-in routing profile with a safe default
`routing.profile` SHALL default to `baseline`, which changes no model or effort. The opt-in `hybrid` profile SHALL set a lighter model only for non-critical delegated agents through the documented Mod `agent.spawn` model field; reviewer agents, forks and agents marked critical SHALL keep their model. Effort SHALL come only from documented agent frontmatter or per-invocation settings.

#### Scenario: Reviewer under hybrid
- **WHEN** the hybrid profile is active and the reviewer agent starts
- **THEN** its model is unchanged

### Requirement: Routing never changes controls and is measured
A model change SHALL NOT change permissions, approvals, review or validation requirements. The requested and actual model and effort SHALL be recorded per observable agent; values the client does not report SHALL be UNKNOWN.

#### Scenario: Lighter model
- **WHEN** an agent runs on a lighter model under hybrid
- **THEN** the same gates, approvals and review requirements apply and the routing record shows requested and actual model
