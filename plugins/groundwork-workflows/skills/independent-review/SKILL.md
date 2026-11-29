---
description: Get an independent fresh-context review of the current change through a reviewer subagent with the model set, ending in a REVIEW RESULT block bound to the current fingerprint. Use for the review step of every workflow.
---

# Independent review

1. Get the fingerprint of the code under review: `groundwork task fingerprint` (for committed code: `groundwork task fingerprint --commit HEAD`).
2. Launch the reviewer with the Agent tool. Set `model` on every call.
   - `subagent_type: ecc:code-reviewer`, `model: opus`. Always.
   - Add `subagent_type: ecc:security-reviewer`, `model: opus` when the change touches IAM, network exposure, secrets, authentication or policy.
   - For an RCA report, the same `ecc:code-reviewer` reviews the evidence chain instead of code.
3. The reviewer prompt contains: the goal, the changed files or the report path, the validation evidence, the fingerprint, and this instruction: classify findings MUST FIX or NICE TO HAVE, and end with
   ```
   REVIEW RESULT
   Verdict:   approve | changes-required
   Must-fix:  <N>
   Findings:  <short labels, only when N > 0>
   Reviewed:  <fingerprint>
   ```
   Give the reviewer the code and evidence, not your conclusion.
4. If Must-fix is above 0: fix each finding, run validation again, then launch a fresh reviewer on the new fingerprint. Repeat until a review reports `Must-fix: 0`. Do not loop on NICE TO HAVE items.
5. The final REVIEW RESULT block is the evidence reference for the workflow `review` step. Do not write the block yourself; only a reviewer subagent's block counts.
