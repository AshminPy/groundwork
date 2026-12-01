## 1. Policy

- [x] 1.1 Add `policy/groundwork-policy.json` (deny, ask, allow, approved) with the `git merge *` fix
- [x] 1.2 Add `scripts/groundwork_policy.py`: load/validate, show, doctor, apply [--prune], managed

## 2. Settings merge

- [x] 2.1 `merge_settings.py` reads deny, ask and allow from the policy and records the ask/allow rules it adds
- [x] 2.2 `unmerge_settings.py` removes only recorded ask/allow rules, plus the policy deny rules

## 3. Install and CLI

- [x] 3.1 `install.sh` copies the policy and the script, and stages the managed file without writing the system path
- [x] 3.2 `groundwork policy ...` dispatch in `scripts/groundwork_cli.py`
- [x] 3.3 `setup.sh --doctor` shows the policy drift line

## 4. Tests and docs

- [x] 4.1 `tests/test_policy.py` covers the spec scenarios
- [x] 4.2 Existing test files still pass
- [x] 4.3 `docs/POLICY.md`, the README entry, and CHANGELOG `## 2.7.0`

## 5. Validation

- [x] 5.1 Doctor against the live settings (read-only)
- [x] 5.2 Merge, apply --prune and doctor against a copy of the live settings
- [x] 5.3 Independent review with zero MUST FIX (superseded: re-review after section 6)

## 6. Smaller design (2026-11-29)

- [x] 6.1 Uninstall no longer reads the policy (review MUST FIX); test for a missing or invalid policy
- [x] 6.2 Company base plus optional personal layer (`policy.personal.json`, `policy/personal.example.json`)
- [x] 6.3 Ask list cut to one backup rule per gated category (18)
- [x] 6.4 Managed staging sets `permissions.disableBypassPermissionsMode`; doctor checks it
- [x] 6.5 Allow list drops rules that can write files (`tflint`, `terraform providers`, `terraform fmt -check*`)
- [ ] 6.6 Independent review with zero MUST FIX
