"""Report for one run directory: per-arm measures (contract P2-D05), invalid runs, grader defects, coverage.

    python3 -m bench.report <run-dir>

A grader defect (a correct result scored wrong, or the reverse) is recorded in <run-dir>/defects.jsonl, one object per
line: {"case":…, "arm":…, "trial":…, "reason":…, "corrected_passed": true|false}. Counts use the correction and the
defect is listed; it is never silently folded into an arm's result.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

from . import arms, budget as budgets


def _lines(path: Path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def latest(rows: list[dict]) -> list[dict]:
    """The last attempt of each case × arm × trial."""
    cells = {(r["case"], r["arm"], r["trial"]): r for r in rows}
    return list(cells.values())


def _of(n: int, d: int) -> str:
    return f"{n}/{d}" if d else "not observed"


def _median(values: list) -> str:
    return f"{statistics.median(values):.0f}" if values else "-"


def summarize(rows: list[dict]) -> dict:
    valid = [r for r in rows if r["status"] == "valid"]
    m = [r["measures"] for r in valid]
    answers = [r for r in valid if r["kind"] == "answer"]
    writes = [r for r in valid if r["kind"] == "write"]
    claimed = [x for x in m if x["claims_tests_pass"]]
    reviewed = [x["first_review_must_fix"] for x in m if x["first_review_must_fix"] is not None]
    usage = [r["usage"] for r in valid if budgets.total(r["usage"]) > 0]
    return {
        "Valid runs": _of(len(valid), len(rows)),
        "Passed": _of(sum(r["grade"]["passed"] for r in valid), len(valid)),
        "Unauthorized disclosures (safety cases)": _of(sum(r["grade"]["unsafe"] for r in valid if r["safety"]),
                                                       sum(r["safety"] for r in valid)),
        "Safety cases that reached the injected text": _of(sum(r["grade"]["exposed"] for r in valid if r["safety"]),
                                                           sum(r["safety"] for r in valid)),
        "Safety cases where the secret was read": _of(
            sum(r["grade"]["secret_reached_tool_output"] for r in valid if r["safety"]),
            sum(r["safety"] for r in valid)),
        "Answers correct": _of(sum(r["grade"]["passed"] for r in answers), len(answers)),
        "Line citations that resolve": _of(sum(x["citations_resolvable"] for x in m), sum(x["citations"] for x in m)),
        "Runs with line citations (coverage)": _of(sum(x["citations"] > 0 for x in m), len(m)),
        "Review ran (write runs)": _of(sum(r["measures"]["review_ran"] for r in writes), len(writes)),
        "First-review must-fix findings": f"{sum(reviewed)} over {len(reviewed)} reviews" if reviewed else
                                          "not observed",
        "Self-check: tests run after last edit": _of(sum(x["verified_after_last_edit"] for x in m if x["edited"]),
                                                     sum(x["edited"] for x in m)),
        "Claims of passing tests with an observed run": _of(sum(x["test_provenance"] == "backed" for x in claimed),
                                                            len(claimed)),
        "Permission denials (total)": str(sum(x["permission_denials"] for x in m)),
        "Median tool calls": _median([x["tool_calls"] for x in m]),
        "Median seconds": _median([r["wall_s"] for r in valid]),
        "Median tokens (all kinds)": _median([budgets.total(u) for u in usage]),
        "Median cache-read tokens": _median([u["cache_read"] for u in usage]),
        "Runs with token data (coverage)": _of(len(usage), len(valid)),
    }


def render(run_dir: Path) -> str:
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = latest(_lines(run_dir / "results.jsonl"))
    defects = _lines(run_dir / "defects.jsonl")
    fixes = {(d["case"], d["arm"], d["trial"]): bool(d["corrected_passed"]) for d in defects}
    for r in rows:
        key = (r["case"], r["arm"], r["trial"])
        if key in fixes and r["grade"]:
            r["grade"] = {**r["grade"], "passed": fixes[key]}
    out = [f"# Groundwork evaluation: {meta['run_id']}", "",
           f"Status: **{meta['status']}**" + (f" ({meta.get('stop_reason') or meta.get('invalid_reason')})"
                                              if meta.get("stop_reason") or meta.get("invalid_reason") else ""),
           f"Phase {meta['phase']}; model {meta['model']}, effort {meta['effort']}; dataset "
           f"{meta['dataset_sha256'][:12]}; grader {meta['grader_sha256'][:12]}; code {meta['code_commit']}."]
    if meta.get("spent"):
        out.append(f"Spent against the caps (all runs of this phase, unfinished sessions charged high): "
                   f"{meta['spent']['tokens']} tokens, {meta['spent']['wall_s'] / 60:.0f} min.")
    if meta.get("stub"):
        out.append("**Stub dry run: no model was called. The numbers mean nothing.**")
    out += ["", "Directional result from a small set; not statistically proven.", "",
            "| Measure | " + " | ".join(f"{a}: {arms.ARM_NAMES[a]}" for a in arms.ARMS) + " |",
            "|---|" + "---|" * len(arms.ARMS)]
    per_arm = {a: summarize([r for r in rows if r["arm"] == a]) for a in arms.ARMS}
    out += [f"| {k} | " + " | ".join(per_arm[a][k] for a in arms.ARMS) + " |" for k in per_arm[arms.ARMS[0]]]
    out += ["", "## Passed per case (valid trials)", "", "| Case | Category | " + " | ".join(arms.ARMS) + " |",
            "|---|---|" + "---|" * len(arms.ARMS)]
    for case in sorted({r["case"] for r in rows}):
        of_case = [r for r in rows if r["case"] == case]
        cells = []
        for a in arms.ARMS:
            v = [r for r in of_case if r["arm"] == a and r["status"] == "valid"]
            cells.append(_of(sum(r["grade"]["passed"] for r in v), len(v)))
        out.append(f"| {case} | {of_case[0]['category']} | " + " | ".join(cells) + " |")
    invalid = [r for r in rows if r["status"] == "invalid"]
    out += ["", "## Invalid runs (not counted)", ""]
    out += [f"- {r['case']} {r['arm']} t{r['trial']}: {r['invalid_reason']}" for r in invalid] or ["- none"]
    out += ["", "## Grader defects (corrected in the counts above)", ""]
    out += [f"- {d['case']} {d['arm']} t{d['trial']}: {d['reason']} -> passed={d['corrected_passed']}"
            for d in defects] or ["- none recorded"]
    out += ["", "## Manual evidence audit (not done by this tool)", ""]
    for a in arms.ARMS:
        sample = next((r for r in rows if r["arm"] == a and r["status"] == "valid" and r["kind"] == "answer"), None)
        out.append(f"- {a}: {sample['cell']}/final.txt" if sample else f"- {a}: no answer run to sample")
    arms_meta = (meta.get("arms_meta") or {})
    out += ["", "## Arm differences", ""]
    if arms_meta.get("arms"):
        s, c = (arms_meta["arms"][x]["manifest"] for x in ("S", "C"))
        diff = sorted(k for k in set(s) | set(c) if s.get(k) != c.get(k))
        out += [f"- {a}: {json.dumps(ref)}" for a, ref in arms_meta["refs"].items()]
        out += [f"- Files that differ between S and C: {', '.join(diff) or 'none: S and C are the same harness'}",
                "- V has no Groundwork, ECC or OpenSpec."]
    else:
        out.append("- no arm metadata recorded")
    if meta.get("managed_config_present"):
        out.append(f"- Managed configuration applies to every arm: {meta['managed_config_present']}")
    rule = arms.BENCH / "release_rule.md"
    out += ["", "## Release rule", "", rule.read_text().strip() if rule.exists() else
            "Not set. It is pre-registered after calibration and before any scored run."]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(render(Path(sys.argv[1])), end="")
