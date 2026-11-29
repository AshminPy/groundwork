# Intelligence layer

Approved, sourced, bounded knowledge that workflows read before they plan: "how we do X here", with where it came from, when it applies, what a person must supply, how to check it and where it stops.

## Pattern format

One directory per pattern: `<id>/pattern.yaml`, validated against `schema/pattern.schema.json`. The directory name must equal `id`.

| Field | Meaning |
|---|---|
| `id`, `title`, `version`, `owner` | Identity (id is kebab-case, version is semver) |
| `status` | optional: `ready`, `optional`, `needs-decision`, `bespoke` |
| `source` | `path` required; `repo`, `pr`, `section`, `references` optional |
| `applicability` | `use_when` (required), `not_when` |
| `inputs` | `name`, `provided_by` = `ai` (may propose), `person` (must come from a human) or `fixed` |
| `validation_checks` | `static`, `plan-review` or `runtime-readonly` |
| `limitations` | what the pattern does not cover |

## Commands

```
python3 scripts/groundwork_patterns.py validate intelligence/patterns
python3 scripts/groundwork_patterns.py list
```

`list` shows the bundled patterns plus any directories in `GROUNDWORK_PATTERN_DIRS` (path-separator separated) or passed as arguments.

## Where patterns live

- Here: the format and synthetic demo patterns only (`patterns/`).
- Organisation-specific patterns belong in a private repository and are read through `GROUNDWORK_PATTERN_DIRS`. They never go into this public repository.
