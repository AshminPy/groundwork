---
name: validate
description: Prove a change works before calling it done. Use after implementing any code, infrastructure, configuration or script change, when writing or fixing tests, or when asked to verify, test or confirm behaviour. Do not use for questions or read-only investigations.
---

# Validate

Adapted from Matt Pocock's `tdd` skill and its `tests.md`/`mocking.md` (mattpocock/skills `f72828b`, MIT) and ECC's `verification-loop` (affaan-m/ECC `5064474`, v2.2.1, MIT). See CREDITS.md. Standards: `docs/VALIDATION.md` § GW-3.0 testing standards in the Groundwork repository.

## Before testing
1. Map each test to a requirement or acceptance criterion, and write the expected behaviour first.
2. Derive the commands from the project: README, Makefile, package manifests, CI workflows, test layout. Never run a generic command the project does not use; if nothing is documented, pick the narrowest check the files support and label it INFERENCE.
3. Check the fixtures, paths, environment and dependencies the result relies on.

## Tests worth keeping
- Test behaviour through public interfaces (seams), not internals. A test that breaks on a refactor with unchanged behaviour is coupled to implementation.
- Expected values come from an independent source: a literal, a worked example, the spec. A test that recomputes the answer the way the code does proves nothing.
- Mock only system boundaries (external APIs, time, randomness, sometimes databases or the filesystem), never your own modules.
- Include positive, negative, boundary and failure tests (dependency down, timeout, partial failure where they apply), plus integration and security cases where the change crosses a boundary or controls access. Prove each negative test fails for the intended reason: run it against the unfixed code or assert its precondition.
- Write the test first where it helps (a bug with a clear seam, new behaviour with a clear interface): one failing test, then the minimal code to pass it, then refactor with the tests green, then the next. Test-first is a tool, not a rule.

## Ladder
Run the rungs that apply, in order, until the change's real risk is covered: static checks (lint, type, schema, `terraform validate`) · unit · integration · build or package · infrastructure plan or dry run · controlled runtime run · real non-production environment. Mocks and unit tests never prove runtime behaviour; when runtime matters and it is safe, exercise the real path. Run what is installed: the installed copy, the exact commands Groundwork or the tool prints, and one realistic end-to-end run, with a resume when the change touches state.

## When something fails
Classify it as implementation defect, test defect or environment failure, with evidence, before rerunning anything. Fix the cause, run the targeted tests after each fix, and every declared check once on the final change, before the pull request. A check shown as stale during development needs no rerun until then. Fix the class, not the instance: list the other variants of the same defect and test them all, then re-run the tests of the fixed code's callers and of the paths its condition changes. Never weaken, skip or delete a test, hide a failure or change an acceptance criterion to get green. Reuse evidence that is still valid; repeat expensive runtime sessions only when the behaviour they cover changed. Note avoidable reruns as findings. An environment failure is reported with its evidence, not retried in a loop; after two failed attempts at the same problem, stop and report what is known. Prefer deterministic local tests to repeated Claude sessions; run a Claude or runtime session only for behaviour no local test can show. A real run is required when the change touches a hook, a permission decision, an installer, or anything whose result depends on Claude Code, a cloud service or a deployed system: a unit test of the code does not prove it there.

## Recording declared checks
Run each command the task's plan declares under `## Verification` exactly as declared, on its own, or through the check runner: `groundwork task check <KEY> -- <command>`. If `groundwork` is not on PATH, use the literal task CLI path that Groundwork's messages print, never a shell variable. The runner records the command's own exit status, so a pipe after it (`| tail -20`) is fine. A declared command inside `;`, `|` or `||` without the runner is recorded as unknown and never counts. A check goes stale when anything changes, unless the approved plan gave it `(paths: …)`; at the final change rerun only the stale ones. For the independent review, dispatch a fresh `groundwork:reviewer` for each round; never resume a previous reviewer with `SendMessage`.

## Before review
1. **Requirement walk.** For every requirement and scenario of the approved spec, record the test that proves it and its observed result, including each state or ordering variant it implies (before and after an external event, a retry, a resume). A scenario without a test that ran is not ready.
2. **Adversarial pass**, for code that allows, denies, parses or records evidence: try to get the wrong verdict through argument positions, flag spellings (long, short, attached, clustered, `=`), wrappers and compound forms (`;`, `&&`, `||`, `|`, redirects, heredocs), other routes to the same effect (CLI, API, MCP), malformed, missing or failing input, and stale state. Each attempt that succeeds becomes a test that fails first.
3. **Self-review** against the dimensions the reviewer uses: requirements complete, design (plan § Design checks), security, reliability and failure paths, maintainability, test quality, and whether each claim's evidence is real runtime or simulated. Fix what you find before dispatching.
4. **Recognised reviewer.** Dispatch `groundwork:reviewer`, or an agent type listed in `GROUNDWORK_REVIEWERS`, with the fingerprint; a review the gate does not count is not a review. The first review covers the whole change. A re-review gets the previous findings, the diff since the reviewed fingerprint and the code that diff affects, and reuses evidence that is still valid; it covers the whole change again when the diff touches hooks, permissions, gates or installation.
5. **Review findings.** Fix them and review again without asking, as long as each round resolves what the last one found. Groundwork blocks the task for the owner when the same problem remains after two fix attempts, two more reviews do not lower the Must-fix count, or the reviewer names a decision that is the owner's. Fix the mechanism behind a finding: a patch for its one input comes back as the same problem.

## Done means verified
Report what was tested → exact command → observed result → what it proves and what it does not. Code written is not done; tests passing is not deployed; deployed is not live-validated. A failing test, including a pre-existing one, makes the result partial: name it and show whether it fails on the base revision. What could not be validated is stated as RUNTIME VALIDATION REQUIRED. For a test-heavy change, give a matrix: requirement · scenario · expected · actual · status · evidence.

## Recording acceptance tests
Run a `run:` item only through the runner, from the checkout of the item's repository: `groundwork task check <KEY> -- <the expanded command>`. Its output passes through; it passes only when the exit status is 0 and the `expect:` pattern matches. Record an `observe:` item with `groundwork task check <KEY> --observe A<n> --evidence "<source: URL, log query or command and line> + what was seen>"`; it runs nothing and is labelled observed, never passed. A `post` item waits for the merge read-back and an `after:` item for its time: report them as pending, never as failed or done. Leave items marked `by: owner` for the one session after the merge, and then give the owner all of them in one list: what to do, in order, and what they should see. Only the owner can waive an item (`groundwork task waive`, from their own terminal); never ask to work around one. `groundwork task acceptance-report <KEY>` writes the redacted report.

