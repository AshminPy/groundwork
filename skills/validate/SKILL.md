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
- Include positive tests and meaningful negative tests. Prove each negative test fails for the intended reason: run it against the unfixed code or assert its precondition.
- Write the test first where it helps (a bug with a clear seam, new behaviour with a clear interface): one test, then the minimal code, then the next. Test-first is a tool, not a rule.

## Ladder
Run the rungs that apply, in order, until the change's real risk is covered: static checks (lint, type, schema, `terraform validate`) · unit · integration · build or package · infrastructure plan or dry run · controlled runtime run · real non-production environment. Mocks and unit tests never prove runtime behaviour; when runtime matters and it is safe, exercise the real path.

## When something fails
Classify it as implementation defect, test defect or environment failure, with evidence, before rerunning anything. Fix the cause, run the targeted tests after each fix, and the full applicable regression once on the final change. Never weaken, skip or delete a test to get green. Reuse evidence that is still valid; repeat expensive runtime sessions only when the behaviour they cover changed. Note avoidable reruns as findings. An environment failure is reported with its evidence, not retried in a loop; after two failed attempts at the same problem, stop and report what is known. Prefer deterministic local tests to repeated Claude sessions; run a Claude or runtime session only for behaviour no local test can show.

## Recording declared checks
Run each command the task's plan declares under `## Verification` exactly as declared, on its own, or through the check runner: `groundwork task check <KEY> -- <command>`. The runner records the command's own exit status, so a pipe after it (`| tail -20`) is fine. A declared command inside `;`, `|` or `||` without the runner is recorded as unknown and never counts. For the independent review, dispatch a fresh `groundwork:reviewer` for each round; never resume a previous reviewer with `SendMessage`.

## Done means verified
Report what was tested → exact command → observed result → what it proves and what it does not. Code written is not done; tests passing is not deployed; deployed is not live-validated. A failing test, including a pre-existing one, makes the result partial: name it and show whether it fails on the base revision. What could not be validated is stated as RUNTIME VALIDATION REQUIRED. For a test-heavy change, give a matrix: requirement · scenario · expected · actual · status · evidence.
