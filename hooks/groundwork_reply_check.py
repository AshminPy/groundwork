#!/usr/bin/env python3
"""Stop hook — a final reply may not claim what the session's own tool output does not show
(openspec/changes/gw-2-8-core-layer/, design §4 and §5).

Stop: the final reply (`last_assistant_message`) is checked for:
  - claims without evidence, on every reply (the evidence may come from an earlier turn of the session).
    Affirmative claims outside code spans (negated or conditional ones such as
    "not pushed", "once merged" or "will pass" are skipped) need evidence from this session's transcript:
      pushed       a successful `git push` after the last `git commit`, and HEAD equal to its upstream in
                   the repository pushed (read-only git);
      tests pass   a test command that succeeded after the last file change of the session;
      plan ran     a successful `terraform|tofu|terragrunt … plan` or `spacectl … plan` in the session;
      merged       `gh pr view|merge` output in the session that shows MERGED;
  - repository citations that do not resolve. A `dir/file.ext` path, `file.ext:line` or `path:a-b` is
    resolved against every repository the session worked in (the session folder, the repositories of
    edited files, and `cd` / `git -C` targets of its commands); the first that holds it counts. A path
    whose top-level directory exists in none of them, absolute, `~/` and URL paths are not checked.
    Only for turns that used a real tool;
  - requirements or plan steps (CHECK / EXPECT) of the session's task contract removed or edited after
    the first change: reported once as "requirement changed: needs owner confirmation".
If anything is found it returns `decision: "block"` once, naming each claim or citation and the
evidence that would prove it. It never asks twice: when `stop_hook_active` is true it does nothing
(code.claude.com/docs/en/hooks, Stop input). Git runs read-only with core.fsmonitor off, so a repository's
configured fsmonitor program is never started.

UserPromptSubmit: records the start of the turn for sessions without a transcript; adds no context.

Fail-open like every Groundwork hook: bad input, an unreadable transcript or any error means no
output and exit 0. GROUNDWORK_REPLY_CHECK=off disables both events. Stores nothing except the
task ledger's record of which requirement changes were reported.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from groundwork_telemetry import current_turn, turn_facts  # shared transcript parsing
except Exception:  # a missing sibling must not break the session
    current_turn = turn_facts = None
try:
    from groundwork_shared import mark_turn_start, turn_tools, TEST_CMD
except Exception:
    mark_turn_start = turn_tools = None
    TEST_CMD = re.compile(r"(?!x)x")

BOOKKEEPING = {"ToolSearch", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"}
BOOKKEEPING_PREFIXES = ("mcp__ccd_turn__",)
FILE_CHANGING = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

# A repository citation: `path/to/file.ext`, `file.ext:12` or `path/file.ext:12-30`, starting at a token start.
CITATION = re.compile(r"(?<![\w./~:@-])((?:[\w.-]{1,100}/){0,20}[\w-][\w.-]{0,100}\.[A-Za-z]\w{0,9})(?::(\d{1,7})(?:-(\d{1,7}))?)?")
URL = re.compile(r"[A-Za-z][\w+.-]{0,20}://\S+")
FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
MAX_CITATIONS = 60
MAX_LINES_FILE = 20_000_000  # bytes; larger files are not line-counted
MAX_ROOTS = 12

# Claims (design §4). Each pattern is matched outside code spans; CLAUSE_START finds where its clause begins.
PASSIVE = (r"(?!\s+(?:at|by|to|in|on|with|via|through|using|for|from|every|each|daily|nightly|weekly|hourly|"
           r"automatically|manually|once|when|as|per)\b)")
CLAIMS = {
    "pushed": re.compile(r"\b(?:pushed(?!\s+back)|push (?:succeeded|completed|is done))\b", re.IGNORECASE),
    "tests pass": re.compile(r"\b(?:all\s+)?(?:the\s+)?(?:unit\s+|integration\s+)?tests?\s+(?:now\s+|all\s+)?"
                             r"(?:pass(?:es|ed)?|are\s+(?:passing|green)|(?:is|are)\s+green)\b|"
                             r"\b(?:test\s+)?suite\s+(?:passes|passed|is\s+(?:green|passing))\b|"
                             r"\b(?:all\s+)?checks\s+(?:all\s+)?(?:pass(?:ed)?|succeeded|are\s+green)\b", re.IGNORECASE),
    "plan ran": re.compile(r"\b(?:terraform\s+|tofu\s+|terragrunt\s+)?plan\s+(?:ran|succeeded|shows|showed|"
                           r"is\s+clean|was\s+clean)\b", re.IGNORECASE),
    "merged": re.compile(r"\b(?:PR|pull\s+request|#\d+|branch|change)\b[^.\n;]{0,60}?\bmerged\b|"
                         r"\bmerged\b[^.\n;]{0,40}?\b(?:into|to)\s+(?:main|master|the\s+default\s+branch)\b",
                         re.IGNORECASE),
    # "done"/"fixed" as a result of the work; passive descriptions ("backups are done at 02:00", "routing is done by
    # the gate", "the version is fixed to 1.2") are not claims.
    "done": re.compile(r"\b(?:is|are|now|all|everything(?:'s|\s+is)|it(?:'s|\s+is))\s+(?:done|fixed)\b" + PASSIVE + r"|"
                       r"(?:^|\n)\s*(?:[-*]\s*)?(?:done|fixed|resolved)\b" + PASSIVE + r"|"
                       r"\bworks\s+now\b|\bcompleted\s+the\s+(?:task|work|change|fix)\b",
                       re.IGNORECASE),
    "verified": re.compile(r"\b(?:is|are|it(?:'s|\s+is)|everything(?:'s|\s+is)|all)\s+verified\b" + PASSIVE + r"|"
                           r"(?:^|\n)\s*(?:[-*]\s*)?verified\b" + PASSIVE + r"|\bverified\s+(?:that|it|the)\b",
                           re.IGNORECASE),
    "deployed": re.compile(r"\b(?:deployed|rolled\s+out|applied\s+(?:the\s+)?(?:terraform|tofu|plan|change|changes|"
                           r"manifest|manifests)|(?:terraform|tofu|kubectl|helm)\s+(?:apply|upgrade|install)\s+"
                           r"(?:succeeded|completed|is\s+done|ran)|(?:is|are|now)\s+live)\b", re.IGNORECASE),
}
CLAUSE_START = re.compile(r"[.!?;:\n]|^\s*[-*]\s", re.MULTILINE)
NOT_AFFIRMATIVE = re.compile(
    r"\b(?:not|never|no|nothing|none|without|yet|once|after|before|until|unless|when|whenever|if|will|would|"
    r"should|could|can|cannot|must|may|might|need|needs|to\s+be|pending|awaiting|expect|expected|hope|whether)\b|"
    r"n't\b", re.IGNORECASE)
EVIDENCE_NEEDED = {
    "pushed": "a successful `git push` in this session after the last commit, with HEAD equal to its upstream",
    "tests pass": "a test command that succeeded after the last file change",
    "plan ran": "a successful `terraform plan` (or tofu/terragrunt/spacectl plan) in this session",
    "merged": "`gh pr view` or `gh pr merge` output in this session showing MERGED",
    "done": "a test or contract plan check that succeeded after the last code change",
    "verified": "any successful command or read after the last code change",
    "deployed": "a successful apply or deploy command (terraform/tofu/terragrunt apply, kubectl apply|rollout, helm "
                "upgrade|install, gcloud/aws deploy, or a deploy script) in this session",
}
DEPLOY_CMD = re.compile(r"\b(?:terraform|tofu|terragrunt)\b[^\n|;&]*\bapply\b|\bkubectl\b[^\n|;&]*\b(?:apply|rollout|"
                        r"set\s+image)\b|\bhelm\b[^\n|;&]*\b(?:upgrade|install)\b|\b(?:gcloud|aws|az)\b[^\n|;&]*\b"
                        r"deploy\b|\bspacectl\b[^\n|;&]*\b(?:deploy|confirm)\b|\bdeploy[\w.-]*\.sh\b|\bflux\b[^\n|;&]*"
                        r"\breconcile\b")
PLAN_CMD = re.compile(r"\b(?:terraform|tofu|terragrunt)\b[^\n|;&]*\bplan\b|\bspacectl\b[^\n|;&]*\bplan\b")
GH_PR_CMD = re.compile(r"\bgh\s+pr\s+(?:view|merge)\b")
MERGED_OUTPUT = re.compile(r"\bMERGED\b|\bMerged pull request\b")
SHELL_OPS = set(";&|()\n")


def _git(root: str, *args) -> str | None:
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", root, *args], capture_output=True, text=True,
                           errors="replace", timeout=5,
                           stdin=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


def _toplevel(path: str) -> str | None:
    p = Path(os.path.abspath(path))
    while not p.is_dir():
        if p == p.parent:
            return None
        p = p.parent
    out = (_git(str(p), "rev-parse", "--show-toplevel") or "").strip()
    return out or None


def _line_count(path: Path) -> int | None:
    try:
        if path.stat().st_size > MAX_LINES_FILE:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    return data.count(b"\n") + (0 if not data or data.endswith(b"\n") else 1)


def real_tools(tools) -> list:
    return [t for t in tools or [] if t not in BOOKKEEPING and not str(t).startswith(BOOKKEEPING_PREFIXES)]


# ---------------------------------------------------------------------------------------------- transcript


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def session_events(transcript_path: str) -> list[dict]:
    """Tool calls of the session in order: {"tool", "input", "cwd", "ok", "output", "turn"}; `turn` counts human
    prompts, so the last turn's calls share the highest number. [] when the transcript cannot be read."""
    events, pending, turn = [], {}, 0
    try:
        with open(transcript_path, "r", errors="ignore") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    continue
                content = (entry.get("message") or {}).get("content")
                if entry.get("type") == "user":
                    blocks = content if isinstance(content, list) else []
                    if isinstance(content, str) or not any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                           for b in blocks):
                        turn += 1
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        ev = {"tool": str(b.get("name") or ""), "input": b.get("input") if isinstance(
                            b.get("input"), dict) else {}, "cwd": str(entry.get("cwd") or ""), "ok": None,
                              "output": "", "turn": turn}
                        events.append(ev)
                        if b.get("id"):
                            pending[b["id"]] = ev
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                        ev = pending.pop(b["tool_use_id"])
                        ev["ok"] = not b.get("is_error")
                        ev["output"] = _result_text(b)[:20_000]
    except OSError:
        return []
    return events


def _segments(cmd: str) -> list[list[str]]:
    """Simple commands of a shell line (operators split; quotes honoured). [] when it cannot be split."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return []
    out, cur = [], []
    for t in tokens:
        if set(t) <= SHELL_OPS:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def command_dirs(cmd: str, cwd: str) -> list[str]:
    """Directories a command works in: its cwd, every literal `cd X` target and every `git -C X`."""
    dirs, where = [cwd] if cwd else [], cwd
    for argv in _segments(cmd):
        if argv[:1] == ["cd"] and len(argv) == 2 and where:
            where = os.path.normpath(os.path.join(where, os.path.expanduser(argv[1])))
            dirs.append(where)
        if argv[:1] == ["git"]:
            for i, a in enumerate(argv[:-1]):
                if a == "-C" and where:
                    dirs.append(os.path.normpath(os.path.join(where, os.path.expanduser(argv[i + 1]))))
    return dirs


def _git_sub(argv: list[str]) -> tuple[str, str | None]:
    """(git subcommand, -C directory) of one simple command, or ("", None) when it is not git."""
    if argv[:1] != ["git"]:
        return "", None
    i, where = 1, None
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "-C" and i + 1 < len(argv):
            where = argv[i + 1]
        i += 2 if argv[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
    return (argv[i] if i < len(argv) else ""), where


def touched_roots(events: list[dict], cwd: str) -> list[str]:
    """Every repository root the session worked in, the session folder's first."""
    candidates = [cwd]
    for ev in events:
        ti = ev["input"]
        if ev["tool"] in FILE_CHANGING or ev["tool"] in ("Read",):
            fp = str(ti.get("file_path") or ti.get("notebook_path") or "")
            if fp:
                candidates.append(fp if os.path.isabs(fp) else os.path.join(ev["cwd"] or cwd, fp))
        elif ev["tool"] == "Bash" and isinstance(ti.get("command"), str):
            candidates += command_dirs(ti["command"], ev["cwd"] or cwd)[1:]
        if ev["cwd"]:
            candidates.append(ev["cwd"])
    roots = []
    for c in candidates:
        if not c or len(roots) >= MAX_ROOTS:
            continue
        r = _toplevel(c)
        if r and r not in roots:
            roots.append(r)
    return roots


# ---------------------------------------------------------------------------------------------- claims


QUOTED_SPAN = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”")
CLAUSE_END = re.compile(r"[.!?;\n]")
PLAN_TOOL = re.compile(r"\b(?:terraform|tofu|terragrunt|spacectl)\b", re.IGNORECASE)


def strip_code(text: str) -> str:
    """The reply without code spans and double-quoted spans (quoted words are not the reply's own claims)."""
    return QUOTED_SPAN.sub(" ", INLINE_CODE.sub(" ", FENCE.sub(" ", text or "")))


THIRD_PARTY_KINDS = ("pushed", "merged", "deployed", "done", "tests pass")
THIRD_PARTY = re.compile(
    r"[^.\n;:!?]{0,40}?\b(?:by\s+(?!me\b|us\b|this\s+session\b)\w|already|upstream|last\s+(?:week|night|month|year|"
    r"sprint|time|run)|yesterday|earlier\s+today|previously|in\s+(?:prod|production|staging|stage|dev|nonprod|non-prod|"
    r"sandbox|qa|uat|ci|[\w-]+-(?:env|environment))\b|per\s+(?:the\s+)?(?:tfstate|state|console|dashboard)|there\b|"
    r"since\s+\d|on\s+(?:the\s+)?(?:pr|pull\s+request|main|master|ci|pipeline)\b|through\s+\w|via\s+\w)",
    re.IGNORECASE)
# A state description, not a result of this session's work: "the node pool is deployed without workload identity",
# "version 1.4.2 is deployed", "the cluster is live, 3 nodes ready".
STATE_BEFORE = re.compile(r"\b(?:is|are|was|were|still)\s+(?:still\s+|currently\s+|also\s+)?$", re.IGNORECASE)
LIVE_SUBJECT = re.compile(r"\b(?:change|changes|fix|release|deploy|deployment|update|feature|it|this|that)\s*$",
                          re.IGNORECASE)
AGENT_BEFORE = re.compile(r"\b(?:spacelift|atlantis|argo\s*cd|argocd|flux|jenkins|github\s+actions|terraform\s+cloud|"
                          r"the\s+pipeline|pipeline|ci|cd|platform\s+team|cert-manager|renovate|dependabot|the\s+bot)\b",
                          re.IGNORECASE)
STATE_AFTER = re.compile(r"\s*(?:,|\band\b|\bwith(?:out)?\b|\bon\b|\bin\b|\bto\b|\bas\b|\bat\b|\bvia\b|\bacross\b|"
                         r"\bfor\b|\bfrom\b|\bunder\b|\bbehind\b)", re.IGNORECASE)
ALREADY = re.compile(r"\b(?:already|previously)\b", re.IGNORECASE)
CONTRACT_PHASE = re.compile(r"\bcontract\b", re.IGNORECASE)


def find_claims(text: str) -> list[tuple[str, str]]:
    """[(claim kind, the claim as written)] for affirmative claims outside code and quoted spans, first of each kind.
    A clause that is a question (ends in "?") is not a claim; a plan claim needs terraform, tofu, terragrunt or
    spacectl in the same clause."""
    body = strip_code(text)
    found = []
    for kind, rx in CLAIMS.items():
        for m in rx.finditer(body):
            starts = [c.end() for c in CLAUSE_START.finditer(body, 0, m.start())]
            start = starts[-1] if starts else 0
            end_m = CLAUSE_END.search(body, m.end())
            end = end_m.start() if end_m else len(body)
            clause = body[start:m.start()]
            if NOT_AFFIRMATIVE.search(clause) or NOT_AFFIRMATIVE.search(m.group(0)):
                continue
            if end_m and end_m.group(0) == "?":
                continue
            if kind == "plan ran" and not PLAN_TOOL.search(body[start:end]):
                continue
            if kind in THIRD_PARTY_KINDS and (THIRD_PARTY.match(body, m.end()) or ALREADY.search(clause)
                                              or ALREADY.search(m.group(0))):
                continue  # someone else's or an earlier result ("deployed by the platform team last week")
            if kind == "deployed" and m.group(0).split()[-1].lower() == "deployed" and \
                    STATE_BEFORE.search(body[max(0, m.start() - 20):m.start()]):
                continue  # a description of state ("version 1.4.2 is deployed", "it was deployed on …")
            if kind == "deployed" and re.match(r"(?i)(?:is|are)\s+live$", m.group(0)) and (
                    STATE_AFTER.match(body, m.end()) or not LIVE_SUBJECT.search(clause)):
                continue  # "the cluster is live, 3 nodes ready", "the ingress is live and returns 200"
            if kind in ("deployed", "merged", "pushed") and AGENT_BEFORE.search(clause):
                continue  # done by a pipeline or another team ("Spacelift applied the change at 09:12")
            if kind in ("done", "verified") and CONTRACT_PHASE.search(body[start:end]):
                continue  # about the task contract, not the Task's code
            found.append((kind, " ".join(m.group(0).split())[:80]))
            break
    return found


def push_evidence(events: list[dict], cwd: str) -> str | None:
    """Why a push claim is not supported, or None when it is."""
    last_commit, last_push = -1, None
    for i, ev in enumerate(events):
        cmd = ev["input"].get("command") if ev["tool"] == "Bash" else None
        if not isinstance(cmd, str):
            continue
        where = ev["cwd"] or cwd
        for argv in _segments(cmd):
            if argv[:1] == ["cd"] and len(argv) == 2 and where:
                where = os.path.normpath(os.path.join(where, os.path.expanduser(argv[1])))
            sub, at = _git_sub(argv)
            if sub == "commit":
                last_commit = i
            elif sub == "push" and ev["ok"]:
                repo = os.path.normpath(os.path.join(where, os.path.expanduser(at))) if at and where else where
                last_push = (i, repo)
    if last_push is None:
        return "no successful `git push` ran in this session"
    if last_push[0] < last_commit:
        return "the last `git commit` came after the last successful `git push`"
    repo = last_push[1]
    head = (_git(repo, "rev-parse", "HEAD") or "").strip() if repo else ""
    upstream = (_git(repo, "rev-parse", "@{u}") or "").strip() if repo else ""
    if not head or not upstream:
        return f"the pushed branch in {repo or 'the repository'} has no readable upstream"
    if head != upstream:
        return f"HEAD ({head[:12]}) differs from its upstream ({upstream[:12]}) in {repo}"
    return None


TEMP_PREFIXES = ("/tmp/", "/private/tmp/", "/var/tmp/", "/var/folders/", "/private/var/folders/")


def _code_edit(ev: dict, cwd: str) -> bool:
    """A file-tool change to code: inside a git work tree, and not Claude's own notes, the task contract, the
    scratchpad or a temporary folder (those never change what tests test)."""
    if ev["tool"] not in FILE_CHANGING:
        return False
    fp = str(ev["input"].get("file_path") or ev["input"].get("notebook_path") or "")
    if not fp:
        return False
    path = os.path.realpath(fp if os.path.isabs(fp) else os.path.join(ev["cwd"] or cwd or "/", fp))
    config = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    if path == config or path.startswith(config.rstrip("/") + "/") or path.startswith(TEMP_PREFIXES) and \
            _toplevel(path) is None:
        return False
    top = _toplevel(path)
    if top is None:
        return False
    try:  # documentation, openspec/ and generated caches are outside the fingerprint: never a code change
        import groundwork_tasks as gt
        rel = os.path.relpath(path, os.path.realpath(top)).replace(os.sep, "/")
        if gt._docs_only(rel) or not gt._scope_path(rel):
            return False
    except Exception:
        pass
    return True


SESSION = {"id": ""}


def code_verified(tests_only: bool) -> bool:
    """The session's Task has a passing test run recorded on the current code (by fingerprint, so a change made after
    the run by any tool shows); without `tests_only`, all its plan checks passing on the current code also count."""
    try:
        import groundwork_tasks as gt
        for root, task in gt.session_tasks(SESSION["id"]):
            fp = gt.fingerprint(root, task)
            if gt.passing_test_on_current_code(root, task, fp):
                return True
            if not tests_only and gt.plan_checks(root, task) and not gt.plan_check_problems(root, task, fp):
                return True
    except Exception:
        return True  # the ledger cannot be read: the transcript evidence above stands (fail-open, as before)
    return False


def task_code_changed() -> bool:
    """A session Task's repository holds code changes the Task made, by any tool (owner work in progress, pulls,
    documentation and openspec/ excluded)."""
    try:
        import groundwork_tasks as gt
        return any(gt.changed_files(root, task) for root, task in gt.session_tasks(SESSION["id"]))
    except Exception:
        return False  # the ledger cannot be read: the transcript evidence stands (fail-open, as code_verified)


def _plan_check_commands() -> set[str]:
    """CHECK commands of the session's tasks' contracts (whitespace-normalised)."""
    try:
        import groundwork_tasks as gt
        return {s["check"] for root, t in gt.session_tasks(SESSION["id"]) for s in gt.plan_checks(root, t)}
    except Exception:
        return set()


RUN_PREFIX = {"env", "time", "nice", "command", "exec", "timeout", "uv", "poetry", "pipenv", "npx"}


def executed(cmd: str) -> list[list[str]]:
    """The argv of each command a shell line runs (after VAR=value and plain wrappers such as env, time, timeout),
    the one source for every claim's evidence: what ran, never text inside it. [] when an `||` could hide an exit
    status or the line cannot be parsed."""
    if not isinstance(cmd, str) or "||" in cmd:
        return []
    out = []
    for seg in re.split(r"&&|;|\n|\|", cmd):
        try:
            argv = shlex.split(seg)
        except ValueError:
            return []
        while argv and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]) or os.path.basename(argv[0]) in RUN_PREFIX
                        or argv[0] in ("run",)):
            argv = argv[1:]
            if argv and argv[0] == "-s":  # `timeout -s SIG N` and similar take a value
                argv = argv[2:]
            while argv and re.match(r"^\d+[smh]?$", argv[0]):
                argv = argv[1:]
        if argv:
            out.append([os.path.basename(argv[0])] + argv[1:])
    return out


NOT_RUNNERS = ("echo", "printf", "grep", "egrep", "rg", "cat", "less", "head", "tail", "sed", "awk", "man", "which")
DRY_RUN = re.compile(r"^--dry-run(?:=.*)?$|^--server-dry-run$|^--check$|^-n$")


def real_test(cmd: str) -> bool:
    """A test runner is what the command runs: `echo pytest`, `grep pytest` and `pytest || true` never count."""
    return any(a[0] not in NOT_RUNNERS and TEST_CMD.search(" ".join(a)) and TEST_CMD.search(" ".join(a[:4]))
               for a in executed(cmd))


def ran_plan(cmd: str) -> bool:
    """terraform/tofu/terragrunt plan or spacectl … plan, executed."""
    return any((a[0] in ("terraform", "tofu", "terragrunt") and "plan" in a[1:4]) or
               (a[0] == "spacectl" and "plan" in a) for a in executed(cmd))


def ran_deploy(cmd: str) -> bool:
    """An apply or deploy, executed and not a dry run or plan: terraform/tofu/terragrunt apply, kubectl apply|rollout|
    set image, helm upgrade|install, gcloud/aws/az … deploy, spacectl … deploy|confirm, flux reconcile, a deploy
    script."""
    for a in executed(cmd):
        if any(DRY_RUN.match(x) for x in a[1:]):
            continue
        p, rest = a[0], a[1:]
        if p in ("terraform", "tofu", "terragrunt") and "apply" in rest[:3]:
            return True
        if p == "kubectl" and (rest[:1] in (["apply"], ["rollout"], ["create"], ["replace"]) or rest[:2] == ["set", "image"]):
            return True
        if p == "helm" and rest[:1] in (["upgrade"], ["install"]):
            return True
        if p in ("gcloud", "aws", "az") and "deploy" in rest:
            return True
        if p == "spacectl" and ("deploy" in rest or "confirm" in rest):
            return True
        if p == "flux" and "reconcile" in rest:
            return True
        if re.match(r"^deploy[\w.-]*\.sh$", p) or (p in ("bash", "sh") and rest and
                                                    re.match(r"^(?:.*/)?deploy[\w.-]*\.sh$", rest[0])):
            return True
    return False


def ran_pr_merged(cmd: str, output: str, number: str | None) -> bool:
    """`gh pr view|merge` executed, its output shows MERGED, and it names the claimed PR number when one is claimed."""
    for a in executed(cmd):
        if a[0] == "gh" and a[1:2] == ["pr"] and a[2:3] in (["view"], ["merge"]) and MERGED_OUTPUT.search(output or ""):
            if number is None or any(x == number or x.rstrip("/").endswith(f"/pull/{number}") for x in a[3:]):
                return True
    return False


def claim_problems(text: str, events: list[dict], cwd: str) -> list[str]:
    claims = find_claims(text)
    if not claims:
        return []
    bash = [ev for ev in events if ev["tool"] == "Bash" and isinstance(ev["input"].get("command"), str)]
    problems = []
    for kind, written in claims:
        why = None
        if kind == "pushed":
            why = push_evidence(events, cwd)
        elif kind == "tests pass":
            last_edit = max((i for i, ev in enumerate(events) if _code_edit(ev, cwd)), default=-1)
            if re.search(r"\bchecks?\b", written, re.IGNORECASE) and code_verified(tests_only=False):
                pass  # "the plan checks pass": every contract plan check passed on the current code
            elif not any(ev["ok"] and i > last_edit and ev["tool"] == "Bash" and isinstance(ev["input"].get("command"), str)
                       and not ev["input"].get("run_in_background") and real_test(ev["input"]["command"])
                       for i, ev in enumerate(events)):
                why = "no test command succeeded (in the foreground) after the last code change in this session"
            elif not code_verified(tests_only=True):
                why = "no passing test run was recorded on the current code (it changed after the last run)"
        elif kind == "plan ran":
            if not any(ev["ok"] and ran_plan(ev["input"]["command"]) for ev in bash):
                why = "no plan command was executed successfully in this session"
        elif kind == "merged":
            num = re.search(r"#(\d+)|\bPR\s+(\d+)\b|/pull/(\d+)", written, re.IGNORECASE)
            number = next((g for g in num.groups() if g), None) if num else None
            if not any(ev["ok"] and ran_pr_merged(ev["input"]["command"], ev["output"] or "", number) for ev in bash):
                why = ("no `gh pr view|merge` output in this session shows MERGED"
                       + (f" for PR {number}" if number else ""))
        elif kind == "deployed":
            if not any(ev["ok"] and ran_deploy(ev["input"]["command"]) and not ev["input"].get("run_in_background")
                       for ev in bash):
                why = "no apply or deploy command (not a dry run or plan) was executed successfully in this session"
        elif kind == "done":
            checks = _plan_check_commands()
            last_edit = max((i for i, ev in enumerate(events) if _code_edit(ev, cwd)), default=-1)
            if last_edit >= 0 and not any(ev["ok"] and i > last_edit and ev["tool"] == "Bash" and isinstance(ev["input"].get("command"), str)
                       and not ev["input"].get("run_in_background")
                       and (real_test(ev["input"]["command"]) or " ".join(ev["input"]["command"].split()) in checks)
                       for i, ev in enumerate(events)):
                why = "no test or contract plan check succeeded after the last code change in this session"
            elif (last_edit >= 0 or task_code_changed()) and not code_verified(tests_only=False):
                why = "no passing test run or plan check was recorded on the current code (it changed after them)"
        elif kind == "verified":
            last_edit = max((i for i, ev in enumerate(events) if _code_edit(ev, cwd)), default=-1)
            if not any(ev["ok"] and i > last_edit and not _code_edit(ev, cwd)
                       and not (ev.get("input") or {}).get("run_in_background") for i, ev in enumerate(events)):
                why = "no command or read succeeded after the last code change in this session"
        if why:
            problems.append(f"\"{written}\" ({why}; it needs {EVIDENCE_NEEDED[kind]})")
    return problems


# ---------------------------------------------------------------------------------------------- citations


def _resolve(root: str, rel: str, names_cache: dict) -> tuple[str, Path | None]:
    """How a citation relates to one repository: ("n/a", None) not about it, ("missing", None) about it but absent,
    ("head", None) only in HEAD (lines not checked), or ("file", path)."""
    if "/" in rel:
        top = rel.split("/", 1)[0]
        if top in (".", "..") or not os.path.isdir(os.path.join(root, top)):
            return "n/a", None
        path = Path(root, rel)
        if path.is_file():
            return "file", path
        if _git(root, "cat-file", "-e", f"HEAD:{rel}") is not None:
            return "head", None
        return "missing", None
    if root not in names_cache:
        names = {}
        for f in (_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard") or "").split("\0"):
            if f:
                names.setdefault(f.rsplit("/", 1)[-1], []).append(f)
        names_cache[root] = names
    matches = names_cache[root].get(rel, [])
    if len(matches) != 1:
        return "n/a", None
    return "file", Path(root, matches[0])


def citation_problems(text: str, cwd: str, roots: list[str] | None = None, exempt: set | None = None) -> list:
    """Cited repository files that exist in none of the session's repositories, and cited lines outside the file.
    `exempt`: paths a reply may name although they no longer exist (an Out-of-contract change that was undone)."""
    if roots is None:
        roots = [r for r in [_toplevel(cwd)] if r] if cwd and os.path.isdir(cwd) else []
    if not roots:
        return []
    body = URL.sub(" ", FENCE.sub(" ", text or ""))
    problems, seen, cache = [], set(), {}
    for m in CITATION.finditer(body):
        rel, start, end = m.group(1), m.group(2), m.group(3)
        cite = m.group(0)
        if cite in seen:
            continue
        seen.add(cite)
        if len(seen) > MAX_CITATIONS:
            break
        rel = rel[2:] if rel.startswith("./") else rel
        if "/" not in rel and not start:
            continue  # a bare name without a line is too ambiguous to check
        if exempt and rel in exempt and not start:
            continue
        applies, found, line_issue = False, False, None
        for root in roots:
            status, path = _resolve(root, rel, cache)
            if status == "n/a":
                continue
            applies = True
            if status == "head":
                found = True
                break
            if status == "missing" or path is None:
                continue
            if not start:
                found = True
                break
            lines = _line_count(path)
            a, b = int(start), int(end) if end else int(start)
            if lines is None:
                found = True
                break
            if a < 1 or b < a:
                line_issue = line_issue or f"`{cite}` (not a valid line range)"
                continue
            if b > lines:
                line_issue = line_issue or f"`{cite}` (the file has {lines} line{'' if lines == 1 else 's'})"
                continue
            found = True
            break
        if applies and not found:
            names = ", ".join(os.path.basename(r) for r in roots[:4])
            problems.append(line_issue or f"`{cite}` (no such file in {names})")
    return problems


# ---------------------------------------------------------------------------------------------- requirements


def requirement_problems(roots: list[str], session_id: str) -> list[str]:
    """Contract requirements of the session's active task changed after the first change and not reported yet;
    each is reported once and recorded in the task's history."""
    try:
        import groundwork_tasks as gt
    except Exception:
        return []
    out = []
    for root in roots:
        task = gt.active_task(root, session_id)
        if not task:
            continue
        changes = gt.unconfirmed_requirement_changes(root, task)
        if changes:
            gt.mark_requirement_changes_reported(root, task["key"], changes)
            out += [f"{task['key']} {c}" for c in changes]
    return out


def ooc_paths(session_id: str) -> set:
    """Paths recorded by the session's Out-of-contract changes: a reply reporting one may name it after it was undone."""
    try:
        import groundwork_tasks as gt
        return {p for _root, t in gt.session_tasks(session_id) for e in t.get("out_of_contract") or []
                for p in e.get("paths") or []}
    except Exception:
        return set()


def has_task(session_id: str) -> bool:
    """The session has an open Task bound to it (outside a worker session)."""
    if not session_id or os.environ.get("GROUNDWORK_WORKER") == "1":
        return False
    try:
        import groundwork_tasks as gt
        return bool(gt.session_tasks(session_id))
    except Exception:
        return False


def switched_off_log(event: str, detail: str) -> None:
    """What a switched-off piece would have done, in the core-layer log (redacted there)."""
    try:
        import groundwork_core_state as gcs
        gcs.log(event, detail)
    except Exception:
        pass


def out_of_contract_problems(session_id: str, text: str) -> list[str]:
    """Out-of-contract changes recorded on the session's tasks (docs/adr/0003) that this reply does not report. A
    change stays pending, also after it was undone, until a reply names it as out-of-contract or names a path it
    changed; reporting it marks it done."""
    try:
        import groundwork_tasks as gt
    except Exception:
        return []
    out = []
    for root, task in gt.session_tasks(session_id):
        if gt.unreported_out_of_contract(task):
            out += gt.report_out_of_contract(root, task["key"], text)
    return out


# ---------------------------------------------------------------------------------------------- events


def on_prompt(data: dict) -> None:
    if mark_turn_start is not None:
        try:
            mark_turn_start(str(data.get("session_id") or ""))
        except Exception:
            pass  # only the no-transcript fallback depends on it


def on_stop(data: dict) -> None:
    text = data.get("last_assistant_message")
    if data.get("stop_hook_active"):
        # The follow-up to a block is never blocked again, but a report it makes is recorded, and what it still leaves
        # unreported is shown to the owner directly, so nothing ends unseen.
        try:
            left = out_of_contract_problems(str(data.get("session_id") or ""), text if isinstance(text, str) else "")
        except Exception:
            left = []
        if left:
            print(json.dumps({"systemMessage": "Groundwork: Claude did not report these Out-of-contract changes: "
                              + "; ".join(left)}))
        return
    if not isinstance(text, str) or not text.strip():
        return
    try:
        tools = turn_tools(data, current_turn, turn_facts) if turn_tools is not None else []
    except Exception:
        tools = []
    cwd = str(data.get("cwd") or "")
    SESSION["id"] = str(data.get("session_id") or "")
    transcript = str(data.get("transcript_path") or "")
    readable = bool(transcript) and os.path.isfile(transcript)
    events = session_events(transcript) if readable else []
    parts = []
    claims_on = os.environ.get("GROUNDWORK_CLAIMS", "").lower() != "off"
    try:
        # Only a session working on a bound Task is claim-checked; Requests and untracked sessions never are. Without
        # a readable transcript and with no tool use this turn there is nothing to judge by (fail-open).
        claims = claim_problems(text, events, cwd) if has_task(SESSION["id"]) and (readable or real_tools(tools)) \
            else []
    except Exception:
        claims = []
    if claims and not claims_on:
        switched_off_log("claims not checked (GROUNDWORK_CLAIMS=off)", "; ".join(claims))
        claims = []
    if claims:
        parts.append("The reply makes claims this session's tool output does not support: " + "; ".join(claims) +
                     ". Run the command that proves each one and report its result, or reword the claim to say what "
                     "was actually done.")
    try:
        roots = touched_roots(events, cwd) if cwd else []
        cited = citation_problems(text, cwd, roots, ooc_paths(SESSION["id"])) if claims_on and real_tools(tools) else []
    except Exception:
        roots, cited = [], []
    if cited:
        parts.append("These cited repository references do not resolve in any repository this session worked in: "
                     + "; ".join(cited) + ". Correct or remove each one (check the file and line first); for a file "
                     "elsewhere, cite its absolute path.")
    try:
        changed = requirement_problems(roots or ([r for r in [_toplevel(cwd)] if r] if cwd else []),
                                       str(data.get("session_id") or ""))
    except Exception:
        changed = []
    if changed:
        parts.append("Requirement changed: needs owner confirmation: " + "; ".join(changed) + ". Tell the owner "
                     "exactly what changed in the requirements or plan checks and ask them to confirm it before "
                     "continuing.")
    try:
        outside = out_of_contract_problems(str(data.get("session_id") or ""), text)
    except Exception:
        outside = []
    if outside:
        parts.append("Out-of-contract change not reported: " + "; ".join(outside) + ". Report it to the owner now, "
                     "naming the changed path(s) or calling it an out-of-contract change: what changed, why, and "
                     "whether it was undone or needs the owner's confirmation. This holds even if it was undone.")
    if parts:
        print(json.dumps({"decision": "block", "reason": "Groundwork reply check: " + " ".join(parts) +
                          " Answer in a short follow-up message; do not repeat the rest of the reply."}))


def main() -> None:
    if os.environ.get("GROUNDWORK_REPLY_CHECK", "").lower() == "off":
        switched_off_log("reply check skipped (GROUNDWORK_REPLY_CHECK=off)", "claims, citations and Out-of-contract "
                         "reporting were not checked")
        sys.exit(0)
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            sys.exit(0)
        event = str(data.get("hook_event_name") or "")
        if event == "UserPromptSubmit":
            on_prompt(data)
        elif event == "Stop":
            on_stop(data)
    except SystemExit:
        raise
    except Exception:
        pass  # the reply check must never break a session
    sys.exit(0)


if __name__ == "__main__":
    main()
