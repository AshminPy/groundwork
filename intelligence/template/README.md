# Company engineering knowledge

Approved standards, patterns, playbooks and validators that Groundwork reads before it plans work, so engineers no
longer point Claude at other repositories to learn how things are done here.

| Folder | Kind | What it holds |
|---|---|---|
| `standards/` | standard | Mandatory rules (naming, security, tagging, networking), each with an id and severity |
| `patterns/<area>/<id>/` | pattern | Approved infrastructure approaches, with inputs, checks and limits |
| `playbooks/` | playbook | Required execution sequences that use standards, patterns and validators |
| `validators/` | validator | Declarative file checks (regex, required keys) that enforce standard rules |
| `registry.yaml` | generated | Index of every artifact with its version and approval state |

## Approval

Every artifact starts as `candidate`. It becomes `approved` only in a reviewed, merged pull request that sets
`approval.state: approved`, `approved_by`, `approved_at` and at least one `evidence` entry pinned to a commit SHA.
An approved artifact may only use approved artifacts. Deprecate instead of deleting, naming `superseded_by`.
Groundwork resolves approved artifacts only; candidates are never applied as company rules.

## Checks (run them in CI)

```
python3 <groundwork>/scripts/groundwork_knowledge.py validate .
python3 <groundwork>/scripts/groundwork_knowledge.py index . --check
```

Validators are data, not code: Groundwork never executes scripts from this repository.
