# DESIGN playbook

## Goal
Recommend one design that satisfies today's requirement with the smallest sound approach while preserving low-cost paths for foreseeable change, with the tradeoffs stated honestly.

## Workflow
1. Pin the requirement: what must be true when this is done, and the constraints that are evidence-backed (existing stack, conventions, scale, budget, security boundary).
2. Inspect what already exists before proposing anything new; reuse the project's platform, patterns and tooling first. For infrastructure/platform/delivery designs also inspect: existing module/chart/pipeline structure; naming/variable/label conventions; environment/workspace organization (how nonprod vs. prod is distinguished); IAM/networking patterns; state/backend patterns; CI/CD and delivery conventions already in use; testing and validation conventions already in use; and — the highest-value discovery — the closest existing analogous implementation. Scope this to the task (a single-variable tweak needs none of this; a new environment or pattern needs all of it). Repository convention wins over generic knowledge (`architecture-quality.md` §5) unless demonstrably unsafe, broken, deprecated or incompatible with the requirement — then deviate and say why.
3. Apply `architecture-quality.md`: consider only the quality dimensions this design touches; for MATERIAL work answer its §2 questions (what changes, what is configuration, what needs a stable interface, how a second instance/provider/environment is added, failure handling, observability, security, testing, deployment/rollback, scale and cost).
4. Compare the two or three genuinely different options; discard the rest without ceremony. Prefer native/platform capability → configuration → existing tooling → small code.
5. Choose. Record the material choice as a DECISION record (`evidence-policy.md` §3) with real references. Say what you would deliberately not build.
6. This is a MATERIAL change in most cases: the design belongs in the OpenSpec `design.md` when the repo uses OpenSpec.

## Evidence
- Repository/config facts for "fits our architecture"; official docs for "why this approach"; label UNVERIFIED anything neither supports.

## Ask Before Acting When
- Two materially different valid architectures remain and no repository evidence, official doc, or stated constraint picks one; or the business/product intent itself is underspecified. Ask one question naming the fork. Do not ask to confirm a design the evidence already supports.

## Completion Criteria
- One recommendation, its material tradeoffs, its foreseeable variation points handled by configuration or an interface, and a named validation method.

## Output Format
Content to cover (it collapses into the compact shape): **Recommendation** · **Design** · **Why** · **Important tradeoffs / risks** · **Next action** (only when needed). The DECISION record for MATERIAL choices belongs in the OpenSpec design or the `Evidence` section.
Then, per `output-contract.md`: one `Evidence` section when tools ran or the answer depends on a source.
