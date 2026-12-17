## 1. Verification integrity

- [x] 1.1 Regression tests for evidence from another repository and for a change after the test (fail first)
- [x] 1.2 Attribute evidence to the repository the command ran in; record nothing when unknown
- [x] 1.3 Pre/post fingerprint check when segments follow the evidence
- [x] 1.4 Tests for legitimate forms: monorepo subdir, `cd X && pytest`, other repo with its own task, `pytest && git status`

## 2. Eval environment

- [x] 2.1 Temp run root, minimal environment, move runs into `--out`
- [x] 2.2 Isolation preflight and `--check-isolation`
- [x] 2.3 Correct `asks-retention` and `names-weak-test`; scoped validation rules for two cases
- [x] 2.4 Tests for the preflight, environment and graders (old outputs re-scored)

## 3. Migration

- [x] 3.1 `install.sh` migration check and acknowledgement; `setup.sh` runs it before the backup
- [x] 3.2 Tests: 2.7.x without acknowledgement changes nothing; with it proceeds; 2.6.x is not asked
- [x] 3.3 Remove the 2.7-only hooks, files and registrations once accepted; rollback re-registers the gateway. Isolated v2.7.0 → candidate upgrade, verify, rollback, uninstall; fresh install and 2.6.0 upgrade

## 4. Validation

- [ ] 4.1 Verification commands, full suite, independent review
- [ ] 4.2 Clean 18-run eval within $8 and report
