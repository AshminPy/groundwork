# Design: central Groundwork policy

## Architecture-quality §2 answers

- Likely to change: the rules themselves. They live in one data file, not in code.
- Another environment, provider or machine: add rules to the policy, or use a different policy file with `--policy`.
- Automated manual steps: `apply` and `managed` replace hand-editing settings. Installing the managed file stays
  manual on purpose, because it needs `sudo`.
- Dependency unavailable:
  - A missing or invalid policy file makes `merge_settings.py` and `groundwork policy` exit non-zero with the
    reason, and nothing is written.
  - A missing managed file is reported by `doctor`. The deny rules still apply from user settings.
- Observe and troubleshoot: `groundwork policy doctor` (one line per finding), plus the `setup.sh --doctor`
  summary line.
- Test: `tests/test_policy.py` (policy schema, merge, unmerge ownership, managed render, doctor, prune). Runtime
  check in an isolated `CLAUDE_CONFIG_DIR`.
- Deploy: `install.sh`. Rollback: `groundwork rollback` and `sudo rm` of the managed file.
- Security boundary:
  - The deny list goes to managed settings, which no other settings level can override (permissions.md).
  - The managed file is root-owned, so Claude cannot change it.
  - The task gate stays the parser-based ask boundary.
- Scaling and cost: none. It is one small JSON file, read at install time and by `doctor`.

## DECISION 1 — Deny and ask lists; allow is bare Bash plus read-only commands

DECISION: the policy holds `deny` (never), `ask` (with approval) and `allow` = bare `Bash` plus the read-only
commands the owner already allowed (`kubectl get`, `terraform plan`, `aws * describe`, `gh pr view`…).
`terraform fmt*` becomes `terraform fmt -check*`, because `fmt` rewrites files.

EVIDENCE: permissions.md: "Rules are evaluated in order: deny, then ask, then allow". Bare `Bash` "Matches all Bash
commands". Owner decision in the planning conversation.

WHY: an allow list cannot enumerate safe commands. Deny alone cannot express "with approval" for apply, delete or
IAM changes the owner sometimes wants.

Read-only rules are kept because auto mode ignores a broad allow such as bare `Bash` (`docs/PERMISSIONS.md`,
"Limits"). Without them, read-only commands lose their fast path in auto mode. Owner decision, 2026-11-20.

TRADEOFFS: anything not on any list runs without a prompt. That rests on the task gate parser, which catches
`eval`, `bash -c` and scripts that the native patterns cannot see inside.

VALIDATION METHOD: doctor and merge tests. Probe the gate with the same commands.

UNCERTAINTY: none material.

## DECISION 2 — Managed settings hold the deny list only, with no lock switches

DECISION: `groundwork policy managed` stages `{"permissions": {"deny": [...]}}`, preserving other keys of an
existing managed file. It never sets `allowManagedHooksOnly` or `allowManagedPermissionRulesOnly`.

EVIDENCE: permissions.md: "no other level, including command line arguments, can override a managed permission rule"
and "If a tool is denied at any level, no other level can allow it." managed-settings.md documents the macOS path
`/Library/Application Support/ClaudeCode/managed-settings.json` and the Linux path
`/etc/claude-code/managed-settings.json`.

WHY: this makes the deny list tamper-proof without the documented feature costs of the two switches (plugin hooks,
"always allow", repo rules).

TRADEOFFS: ask and allow rules stay in user settings, so they can be edited. `doctor` reports that drift.

VALIDATION METHOD: render tests. Installing the file is RUNTIME VALIDATION REQUIRED (it needs `sudo`).

UNCERTAINTY: none on precedence. Live behaviour with the file installed is not verified here.

## DECISION 2b — Managed staging keeps existing deny rules

DECISION: `managed` keeps every deny rule an existing managed file has and adds the policy's. `doctor` checks that
the managed deny list contains the policy's, not that it equals it.

WHY: on a machine with organisation-managed settings, replacing the deny list would delete the organisation's rules
the moment the owner runs the printed `sudo` command (independent review finding).

## DECISION 3 — The deny list also goes into user settings

DECISION: `merge` adds the policy deny rules to user settings too.

EVIDENCE: 2.6 already does this for its ten rules (`merge_settings.py` `GROUNDWORK_DENY`).

WHY: the deny rules apply before, or without, the `sudo` step. Both copies come from one source.

TRADEOFFS: two copies. `doctor` compares both with the policy.

## DECISION 4 — Ownership record for added rules

DECISION: `merge` records, in the existing `<settings>.groundwork-owned.json` sidecar, the deny, ask and allow rules
it actually added. `unmerge` removes only those, plus the ten deny rules 2.6 added without a record.

EVIDENCE: the 2.6 sidecar exists for the same reason for `outputStyle` (quiet-interaction design, DECISION 5).

WHY: bare `Bash` and common ask rules may predate Groundwork, and uninstall must not remove a user's own rules.

TRADEOFFS: one of the ten 2.6 deny rules that the user also had before is still removed on uninstall, as in 2.6.
Every other pre-existing deny rule (for example `Read(~/.aws/credentials)`) survives.

## DECISION 5 — Prune only Bash rules, only on request

DECISION: `apply --prune` removes `Bash(...)` entries in allow and ask that the policy does not list. Deny entries
are removed only with `--include-deny`, because removing a deny rule loosens security. It writes
`settings.json.bak-policy-<UTC>` first. Non-Bash rules (Read, MCP, WebFetch) are reported, never removed.

WHY: Bash rules are the overlap. Non-Bash allow rules are per-tool conveniences that bare `Bash` does not cover.

## DECISION 6 — Policy deny fixes `git merge*`

DECISION: use `Bash(git merge *)`, not `Bash(git merge*)`.

EVIDENCE: permissions.md: "`Bash(ls*)` has no space, so it matches `lsof` too". A trailing ` *` "also matches the
bare command". The live session denied `git merge-base --is-ancestor` on 2026-11-20.

## DECISION 6b — Approved extensions

DECISION: `approved.hooks` lists hook script file names, and `approved.plugins` lists `name@marketplace`. Doctor
reports only hooks and hook-shipping plugins that are not listed. A hook matches only when the script runs from a
`hooks/` directory, the same rule used for Groundwork's own hooks.

EVIDENCE: the live doctor run flagged 16 hooks and 7 plugins. They include the owner's merge guard
(`git-guard.sh`, the only check that blocks `git -C . merge` and mutating `gh api` calls), the audit log, and UI
plugins.

WHY: without the list, doctor can never reach zero drift on the owner's machine, so drift stops meaning anything.

Groundwork's own hooks match by the exact command the installer registers. An approved hook must be one plain
invocation (`[interpreter] path/hooks/<name> [args]`) with no shell separators, redirects or `$(…)`, so an extra
command cannot ride along (independent review finding).

TRADEOFFS: approval is by file name, so a different script with the same name in a `hooks/` directory also passes.

## DECISION 7 — The gate keeps its own sensitive-command tables

DECISION: the policy ask list is the native backup. `groundwork_task_gate.py` is not changed.

WHY: the gate's classification is code, covered by about 2,300 checks. Making it data-driven is a separate change.

TRADEOFFS: the gate's categories are documented in `docs/POLICY.md`, not edited through the policy file.

## DECISION 8 — Company base plus personal layer (2026-11-29)

DECISION: `policy/groundwork-policy.json` is the company base. An optional `policy.personal.json` beside the
installed policy adds rules and approvals; it never removes or moves a base rule. Managed staging uses the base deny
list only. The owner's personal hooks and plugins move out of the base.

EVIDENCE: settings.md "Lists merge instead of overriding"; permissions.md "If a tool is denied at any level, no
other level can allow it." (code.claude.com/docs/en, read 2026-11-28).

WHY: a team rollout needs one company file. `allowManagedPermissionRulesOnly` was rejected because it drops every
user rule (managed-settings.md: "move the deny and ask rules you rely on into managed settings too").

TRADEOFFS: the personal layer is not tamper-proof; it does not need to be, because it can only add rules.

## DECISION 9 — Ask list is one backup rule per gated category (2026-11-29)

DECISION: 18 ask rules. The task gate is the enforcing check for each category; the native rules back it up when
the gate is off or fails open. `chmod -R` and `chown -R` stay because the gate does not ask for them.
`Bash(kubectl get *secret*)` replaces `Bash(kubectl get secret*)` so options before the resource are covered.

EVIDENCE: permissions.md "What a Bash rule doesn't match": a rule "isn't a security boundary around the program".
Gate probe (PreToolUse JSON into `hooks/groundwork_task_gate.py`): `ask` for kubectl patch and exec, aws s3 rm,
helm uninstall, terraform import, vault kv put, the Git clean command, docker system prune, psql, gsutil rm,
gcloud auth print-access-token, aws iam create-user, gcloud compute instances create, and `bash -c 'terraform
apply'`; no decision for `chmod -R`, `chown -R` and `kubectl get -n ns secret x`.

TRADEOFFS: in auto mode a dropped pattern no longer stops a read-only allow rule from matching a mutating call
natively; the gate still asks.

## DECISION 10 — Managed staging sets disableBypassPermissionsMode (2026-11-29)

EVIDENCE: settings-reference `permissions.disableBypassPermissionsMode` ("disable"); permissions.md: most useful in
managed settings, where it cannot be overridden.

## DECISION 11 — OS sandbox is a separate change

WHY: the network allowlist starts empty, and once managed settings configure `sandbox.filesystem` only managed
settings can set it (sandboxing.md), so it needs per-machine testing with real cloud credentials.

## Verification

```bash
python3 tests/test_policy.py
for t in tests/test_*.py; do python3 "$t" | tail -1; done
bash -n install.sh setup.sh uninstall.sh
openspec validate gw-2-add-central-groundwork-policy-one --strict
python3 scripts/groundwork_policy.py doctor --settings ~/.claude/settings.json   # read-only, against the live file
T="$(mktemp -d)"; cp ~/.claude/settings.json "$T/settings.json"
python3 scripts/merge_settings.py "$T/settings.json"
python3 scripts/groundwork_policy.py apply --prune --settings "$T/settings.json"
python3 scripts/groundwork_policy.py doctor --settings "$T/settings.json"            # expect no drift in permissions
GROUNDWORK_MANAGED_SETTINGS="$T/managed.json" python3 scripts/groundwork_policy.py managed --out "$T/staged.json"
```

The installer runs ECC and OpenSpec network installs, so the isolated check runs the same scripts the installer calls
against a copy of the real settings file. `tests/test_setup.py` covers the installer end to end with stubs.
