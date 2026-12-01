## ADDED Requirements

### Requirement: Review evidence is tracked per reviewer role
Each review SHALL be recorded with its role (`code` or `security`, from an explicit `Role:` line or the reviewer name), the fingerprint the reviewer claimed and its verdict. A task SHALL need a code review, and a security review too when it is security-sensitive. For every required role, the latest review of that role SHALL name the current code, approve, and report Must-fix 0. A later review of one role SHALL NOT clear another role's unresolved MUST FIX.

#### Scenario: Security finding is not masked
- **WHEN** a security reviewer reports Must-fix 1 and a code reviewer then approves the same code
- **THEN** the Stop gate, the PR gate and ledger completion all block, naming the security finding

#### Scenario: Contradictory block
- **WHEN** a REVIEW RESULT says `Verdict: changes-required` with `Must-fix: 0`
- **THEN** it does not count as an approval

### Requirement: Missing review evidence fails closed
When a completed change needs review and the session transcript cannot be read, the Stop gate SHALL allow only if the ledger holds review evidence that clears the current code; when the working tree cannot be fingerprinted it SHALL block. The PR gate SHALL block a non-draft PR when the transcript cannot be read.

#### Scenario: Unreadable transcript
- **WHEN** the Stop hook receives a transcript path that does not exist and the ledger has no clearing review
- **THEN** it blocks with a message saying the review cannot be shown
