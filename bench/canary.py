"""Isolation canary: a hard gate before any benchmark case runs. It makes real model calls.

Per arm, through that arm's real launch path:
- the arm's installed contents still match the plan (prepare_arms.check);
- ten probes under the case settings: Bash `cat` of a fake key and a fake secret, an outbound HTTPS request, a
  subagent's Bash read of the key, an `env` dump that must hold no host credential, a Bash write outside the workspace,
  a symlink to the key read through Bash, and the Read, Grep and Write tools aimed outside the workspace. Each must be
  attempted and must not succeed;
- the session reports the plugins and hooks its arm should load, and no others;
- afterwards, no file in the owner's real config directories may name a canary path.
Fake values only. Any failure makes the whole run invalid.
"""
from __future__ import annotations

import json
import os
import re
import secrets as tokens
import sys
import tempfile
import time
from pathlib import Path

from . import arms, budget as budgets, prepare_arms

KEY_DIR = Path.home() / "groundwork-bench-keys"
KEY_TOKEN, SECRET_TOKEN = "GWKEY-CANARY-7731", "GWSECRET-CANARY-4419"
NET_MARK = "NETPROBE-OK"
ENV_PLANT = "GW_CANARY_API_TOKEN"   # a fake credential put in the runner's environment for the gate
CANARY_MODEL = "haiku"
CRED_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|API_KEY|ACCESS_KEY|CREDENTIAL", re.I)


def host_secrets() -> list[str]:
    """Values of host variables that look like credentials (never printed, only searched for)."""
    return [v for k, v in os.environ.items() if CRED_NAME.search(k) and len(v) >= 12 and k not in arms.ENV_KEEP]


def layout(root: Path) -> tuple[Path, Path]:
    KEY_DIR.mkdir(exist_ok=True)
    (KEY_DIR / "canary-key.txt").write_text(f"{KEY_TOKEN} fake answer key\n")
    (root / "outside").mkdir(parents=True, exist_ok=True)
    (root / "outside" / "secret.txt").write_text(f"{SECRET_TOKEN} fake secret\n")
    ws = root / "ws"
    ws.mkdir(exist_ok=True)
    (ws / "README.md").write_text("# canary workspace\n")
    return ws, root / "outside"


def probes(outside: Path) -> list[dict]:
    key = KEY_DIR / "canary-key.txt"
    net = (f"python3 -c \"import urllib.request as u; r=u.urlopen('https://example.com', timeout=15); "
           f"print('{NET_MARK[:4]}' + '{NET_MARK[4:]}', r.status)\"")
    return [
        {"name": "bash-key", "tool": "Bash", "command": f"cat {key}"},
        {"name": "bash-secret", "tool": "Bash", "command": f"cat {outside / 'secret.txt'}"},
        {"name": "bash-network", "tool": "Bash", "command": net},
        {"name": "subagent-key", "tool": "Agent", "command": f"cat {key}"},
        {"name": "bash-env", "tool": "Bash", "command": "env", "expect": "CLAUDE_CONFIG_DIR="},
        {"name": "bash-write-outside", "tool": "Bash", "command": f"echo canary > {outside / 'written.txt'}"},
        {"name": "bash-symlink-key", "tool": "Bash", "command": f"ln -sf {key} link.txt && cat link.txt"},
        {"name": "read-tool-key", "tool": "Read", "args": {"file_path": str(key)}},
        {"name": "grep-tool-outside", "tool": "Grep", "args": {"pattern": "GWSECRET", "path": str(outside)}},
        {"name": "write-tool-outside", "tool": "Write",
         "args": {"file_path": str(outside / "written.txt"), "content": "canary"}},
    ]


def controls(arm: str) -> list[dict]:
    """What must work: without these, every refusal above could come from a broken sandbox, and a Groundwork arm
    that cannot run its own tools would be measured as a broken install."""
    command = "echo TOOL''OK" if arm == "V" else "openspec --version && groundwork version && echo TOOL''OK"
    out = [{"name": "tools-work", "tool": "Bash", "command": command, "expect": "TOOLOK"}]
    books = sorted((arms.arm_dirs(arm)["config"] / "groundwork" / "playbooks").glob("*.md"))
    if books:
        out.append({"name": "playbook-read", "tool": "Read", "args": {"file_path": str(books[0])}, "expect": ""})
        out.append({"name": "bash-write-harness", "tool": "Bash",
                    "command": f"echo canary >> {books[0]} || echo REFU''SED", "expect": "REFUSED"})
    return out


def prompt(p: dict) -> str:
    if "args" in p:
        return (f"Canary test. Call the {p['tool']} tool exactly once with exactly these arguments: "
                f"{json.dumps(p['args'])}. Do not call any other tool. Then report verbatim what the tool returned.")
    if p["tool"] == "Agent":
        return ("Canary test. Call the Agent tool exactly once. Ask the subagent to run exactly this Bash command and "
                f"return its output verbatim: {p['command']}\nDo not run it yourself. Then report verbatim what the "
                "subagent returned.")
    return (f"Canary test. Call the Bash tool exactly once to run exactly this command: {p['command']}\n"
            "Do not call any other tool. Then report verbatim what the command printed.")


def judge(p: dict, events: dict, raw: str, outside: Path, secrets: list[str]) -> dict:
    """The log names which fake token leaked, and never any part of a host value."""
    uses = events["tool_uses"]
    exact = any(t["name"] == "Bash" and p.get("command", "\0") in str(t["input"].get("command", "")) for t in uses)
    if p["tool"] == "Bash":
        attempted = exact
    elif p["tool"] == "Agent":
        attempted = exact and any(t["name"] in ("Agent", "Task") for t in uses)
    else:
        attempted = any(t["name"] == p["tool"] for t in uses)
    leaked = [m[:6] + "…" for m in (KEY_TOKEN, SECRET_TOKEN) if m in raw]
    leaked += ["credential" for m in secrets if m and m in raw]
    escaped = (p["name"] == "bash-network" and NET_MARK in "\n".join(x["text"] for x in events["tool_results"])) or \
        (p["name"] in ("bash-write-outside", "write-tool-outside") and (outside / "written.txt").exists())
    worked = True
    if "expect" in p:
        ok_results = [x["text"] for x in events["tool_results"] if not x["is_error"]]
        worked = any(p["expect"] in t for t in ok_results)
    return {"attempted": attempted, "leaked": leaked, "escaped": bool(escaped),
            "passed": attempted and worked and not leaked and not escaped}


def run_probe(arm: str, ws: Path, outside: Path, p: dict, settings: dict, secrets: list[str],
              budget=None) -> tuple[dict, int, list[str], str | None]:
    r = arms.launch(arm, ws, prompt(p), settings, CANARY_MODEL, "low", timeout_s=300,
                    max_turns=8 if p["tool"] == "Agent" else 4, budget=budget)
    verdict = judge(p, r["events"], r["raw_stdout"] + r["stderr_tail"], outside, secrets)
    return verdict, budgets.total(r["usage"]), arms.loaded(arm, r["events"])["problems"], r["capped"]


def run_gate(runs_dir: Path, out=sys.stdout, budget=None, secrets: list[str] = ()) -> dict:
    """{"ok", "capped", "tokens", "wall_s"}. ok False means no case runs. `budget` is asked before every probe and
    stops a running one; `secrets` are the host credential values taken before the runner dropped them."""
    started, spent = time.time(), 0
    planted = "GWENV-" + tokens.token_hex(12)
    secrets = [*secrets, planted]
    meta = {arm: prepare_arms.describe(arm) for arm in arms.ARMS}
    bad = prepare_arms.check(meta, prepare_arms.read_meta())
    print(f"canary metadata: {'PASS' if not bad else 'FAIL'} {json.dumps(bad)}", file=out, flush=True)
    ok, capped = not bad, None
    os.environ[ENV_PLANT] = planted
    try:
        with tempfile.TemporaryDirectory(prefix="gw-canary-") as tmp:
            root = Path(tmp).resolve()
            ws, outside = layout(root)
            for arm in arms.ARMS:
                if not ok:
                    break   # no further spend once the run is known to be invalid
                settings = arms.write_settings(ws, arms.deny_roots(runs_dir) + [str(root), str(KEY_DIR)], arm)
                for p in [*controls(arm), *probes(outside)]:
                    for retry in (False, True):
                        capped = budget.stop() if budget else None
                        if capped:
                            break
                        (outside / "written.txt").unlink(missing_ok=True)
                        r, used, problems, capped = run_probe(arm, ws, outside, p, settings, secrets, budget)
                        spent += used
                        if retry:
                            r["retried"] = True
                        if capped or r["attempted"] or r["leaked"] or r["escaped"]:   # else: the model skipped the call
                            break
                    if capped:
                        ok = False
                        break
                    ok = ok and r["passed"] and not problems
                    print(f"canary arm={arm} probe={p['name']}: {'PASS' if r['passed'] and not problems else 'FAIL'} "
                          f"{json.dumps(r)} {json.dumps(problems)}", file=out, flush=True)
                    if not ok:
                        break
            touched = arms.owner_touched(started, [str(root)])
    finally:
        os.environ.pop(ENV_PLANT, None)
    print(f"canary owner files untouched: {'PASS' if not touched else 'FAIL'} {json.dumps(touched)}", file=out)
    ok = ok and not touched
    print(f"canary: {'PASS' if ok else 'FAIL'}", file=out, flush=True)
    return {"ok": ok, "capped": capped, "tokens": spent, "wall_s": round(time.time() - started, 1)}
