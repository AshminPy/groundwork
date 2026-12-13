## ADDED Requirements

### Requirement: `update` never downgrades by accident
`update` SHALL compare versions with prereleases ordered before their release, and SHALL refuse a target older than the installed version or an installed version it cannot read.

#### Scenario: older stable release
- **WHEN** 3.0.0-rc.2 is installed and the latest stable release is 2.7.0
- **THEN** update refuses and installs nothing
