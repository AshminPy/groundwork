---
name: debug
description: Systematic debugging of a defect, failing test, error, incident or performance regression. Use when something is broken, throwing, failing, slow or behaving unexpectedly and the cause is not yet proven. Do not use for building new features or for questions with no symptom (use plan or reason).
---

# Debug

Adapted from Matt Pocock's `diagnosing-bugs` skill (mattpocock/skills `f72828b`, MIT). See CREDITS.md.

Redact secrets in every command, output and artifact you show (`<REDACTED>`). Read-only first: never change a system to test a hypothesis that read-only evidence can answer.

## 1. Build a failing signal
Before any hypothesis, get one command that reproduces the reported symptom and that you have run: a failing test at the right seam, a request against a running service, a CLI run with a fixture, a replayed payload, a bisection script or a differential run. It must assert the user's exact symptom, give the same verdict each run (or a pinned, high reproduction rate for flaky bugs), and run in seconds. Tighten it until it does. If no loop is possible, stop and say what you tried and what access or artifact would make one possible.

## 2. Reproduce and minimise
Confirm the loop shows the reported failure, not a nearby one. Cut inputs, config and steps one at a time until every remaining element is needed for the failure.

## 3. Hypothesise
Write three to five ranked hypotheses, each with its prediction: "if X is the cause, changing Y makes the bug disappear". Discard any without a prediction. Show the ranking; the owner may know which ones are already ruled out. When the code read while reproducing already points at the cause, still state it as the leading hypothesis with its prediction, name the alternatives and the evidence that rules each out, and let the failing test confirm it.

## 4. Probe
Each probe tests one prediction and changes one variable. Prefer a debugger or REPL, then targeted logs at the boundaries that separate hypotheses. Tag temporary logs with a unique prefix such as `[DEBUG-a4f2]`. For performance, measure a baseline first, then bisect. Record rejected hypotheses with the reason.

## 5. Root cause, fix and regression test
Name the root cause with its evidence chain: symptom → evidence → causal link → alternatives ruled out. Without that chain it is a likely root cause with the gap named. Report all four parts even for a one-line fix; "alternatives ruled out" names at least one other plausible cause and the evidence against it. Then:
1. Turn the minimised repro into a failing test at a seam that exercises the real pattern. If no correct seam exists, record that as a finding.
2. Watch it fail; apply the minimal fix; watch it pass.
3. Re-run the original loop on the unminimised scenario.
4. Add tests for the sibling variants of the same failure class, and re-run the tests of the paths the fix touches.
Fix the mechanism that allowed the defect, and check the other execution paths that share it; do not add a special case for the reported input. A temporary mitigation is labelled as such, with the permanent fix recorded as debt and agreed with the owner. No speculative fixes: one evidence-backed change at a time. After two failed fix attempts, stop and report what is known.

## 6. Clean up
The original loop no longer reproduces; the regression test passes (or the missing seam is recorded); every tagged log is removed (`grep` the prefix); throwaway harnesses are deleted. Then `/groundwork:validate` for the full check, and state the confirmed hypothesis in the commit or PR.
