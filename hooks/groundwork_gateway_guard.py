#!/usr/bin/env python3
"""PreToolUse hook (matcher: Bash) — deny direct kubectl / helm / flux commands that change a cluster.

Groundwork extension. Cluster changes go through the groundwork-gateway MCP server (tools k8s_get, k8s_describe,
k8s_logs, k8s_events, k8s_rollout_status, k8s_request_change), which pins the context, validates input, redacts
secrets and audits every call. This hook keeps the Bash path consistent with that:

  - the command is split with the shell parser of block_protected_push.py (every separator, `sh -c` / `eval`
    strings, substitutions and here-documents fed to a shell are checked too);
  - a kubectl / helm / flux word anywhere in a simple command is an invocation (so `sudo -u x kubectl`,
    `timeout 5 helm`, `xargs kubectl`, `find -exec kubectl` count), unless the command only prints or searches
    text (`echo`, `grep`, `which`, `git commit -m`, ...);
  - each invocation's verb is found after the tool's global flags; only read-only verbs are allowed (default deny:
    an unknown verb is denied). Read-only examples: `kubectl get`, `kubectl config get-contexts`,
    `kubectl version`, `helm list`, `flux get`;
  - a command word the shell computes (`$K delete`, `$(which kubectl) apply`) in a command that names one of the
    tools is denied, because the real command cannot be known;
  - a command that cannot be parsed, or a fault in this hook, is denied when it names one of the tools.

  - code handed to another interpreter that names a tool (`python3 -c "…kubectl…"`, `perl -e …`, or piped /
    here-document input to a command that is not a text filter), an unknown flag or `--` before a tool's verb, and
    a verb supplied at run time (`… | xargs kubectl`) are denied.

Limits: read-only commands are allowed against any context (they are not audited; the gateway is the audited
path). Commands that do not name a tool are not seen: scripts and make targets (`bash deploy.sh` without -c,
`make deploy`), wrappers such as `kubecolor` or `oc`, `kubectl-*` plugin binaries, and interpreter code that builds
a tool name at run time (`"kube" . "ctl"`), and globs after the verb that match files named like flags. This is a
supported-environment guard, not a tamper-proof boundary: a person can still run these tools in their own
terminal. Enforcement for people needs RBAC and credential isolation.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import block_protected_push as _shell  # shared shell parser
except Exception:  # pragma: no cover - the installer copies both hooks together
    _shell = None

TOOL_RE = re.compile(r"\b(kubectl|helm|flux)\b")
BRACE_RE = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
MAX_DEPTH = 3
MAX_CHECKED = 20 * 1024

GATEWAY_HINT = ("Use the groundwork-gateway MCP tools instead: k8s_get, k8s_describe, k8s_logs, k8s_events, "
                "k8s_rollout_status for reads, and k8s_request_change for a change (it returns the command for "
                "human approval and never runs it).")

VALUE_FLAGS = {
    "kubectl": {"--context", "--namespace", "-n", "--kubeconfig", "--cluster", "--user", "-s", "--server", "--token",
                "--as", "--as-group", "--as-uid", "--request-timeout", "--cache-dir", "--certificate-authority",
                "--client-certificate", "--client-key", "--tls-server-name", "--log-file", "--log-dir", "-v", "--v",
                "--vmodule", "--profile", "--profile-output", "--password", "--username", "--kuberc",
                "--log-file-max-size", "--log-flush-frequency"},
    "helm": {"--kube-context", "--namespace", "-n", "--kubeconfig", "--kube-apiserver", "--kube-as-user",
             "--kube-as-group", "--kube-ca-file", "--kube-token", "--kube-tls-server-name", "--registry-config",
             "--repository-cache", "--repository-config", "--burst-limit", "--qps", "--content-cache"},
    "flux": {"--context", "--namespace", "-n", "--kubeconfig", "--timeout", "--cluster", "--user", "-s", "--server",
             "--token", "--as", "--as-group", "--as-uid", "--cache-dir", "--certificate-authority",
             "--client-certificate", "--client-key", "--tls-server-name"},
}

# global flags without a value; any other flag before the verb is denied, because it may hide the verb
BOOL_FLAGS = {
    "kubectl": {"-h", "--help", "--insecure-skip-tls-verify", "--match-server-version", "--warnings-as-errors",
                "--disable-compression", "--logtostderr", "--alsologtostderr", "--one-output", "--skip-headers",
                "--skip-log-headers", "--add-dir-header"},
    "helm": {"-h", "--help", "--debug", "--kube-insecure-skip-tls-verify"},
    "flux": {"-h", "--help", "--verbose", "--insecure-skip-tls-verify"},
}

# verb -> None (any subcommand) or the set of allowed subcommands
READ_VERBS = {
    "kubectl": {"get": None, "describe": None, "logs": None, "explain": None, "api-resources": None,
                "api-versions": None, "version": None, "cluster-info": None, "top": None, "events": None,
                "diff": None, "wait": None, "completion": None, "options": None, "help": None, "kustomize": None,
                "auth": {"can-i", "whoami"}, "plugin": {"list"}, "rollout": {"status", "history"},
                "config": {"get-contexts", "current-context", "get-clusters", "get-users", "view"}},
    "helm": {"list": None, "ls": None, "status": None, "get": {"notes", "hooks", "metadata"}, "history": None, "hist": None, "show": None,
             "inspect": None, "template": None, "version": None, "search": None, "lint": None, "env": None,
             "help": None, "completion": None, "verify": None, "repo": {"list", "ls"},
             "dependency": {"list", "ls"}, "dep": {"list", "ls"}, "plugin": {"list", "ls"}},
    "flux": {"get": None, "version": None, "check": None, "logs": None, "tree": None, "stats": None, "events": None,
             "diff": None, "export": None, "help": None, "completion": None, "trace": None, "build": None},
}
# flags that turn an allowed read into something else
DENY_FLAGS = {"kubectl": {"--raw"}, "helm": {"--post-renderer", "--post-renderer-args"}, "flux": set()}
# commands whose arguments are only text: a tool name there is not an invocation
TEXT_COMMANDS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "which", "type", "whereis",
                 "cat", "head", "tail", "less", "more", "wc", "ls", "file", "stat", "git", "gh", "jq", "yq",
                 "brew", "true", "false", "test", "[", "openspec", "groundwork"}

# commands that may receive piped or here-document input naming a tool without running it
STDIN_SAFE = TEXT_COMMANDS | {"sort", "uniq", "cut", "column", "tr", "tee", "cd", "pushd", "popd", "export", "set",
                              "unset", "sleep", "date", "pwd", "base64", "diff", "less", "nl", "fold"}
# git subcommands that only record or show text (their -m / -F messages may name a tool)
SAFE_GIT = {"commit", "log", "show", "diff", "grep", "status", "add", "blame", "tag", "notes", "stash"}
DYNAMIC_ARGS = {"xargs", "parallel", "-exec", "-execdir", "-ok", "-okdir"}
DENY_FLAGS_BY_VERB = {("flux", "export"): {"--with-credentials"}}


class _Deny(Exception):
    pass


def _names_tool(text: str) -> bool:
    return bool(TOOL_RE.search(text) or TOOL_RE.search(re.sub(r"[\"'\\\\]", "", text)))


def _name(tok: str) -> str:
    base = os.path.basename(tok)
    return base[:-4] if base.endswith(".exe") else base


def _command_word(seg):
    for tok in seg:
        if tok in _shell.RESERVED_WORDS or _shell.ASSIGNMENT_RE.match(tok):
            continue
        return tok
    return None


def _positionals(tool: str, args):
    """Positional words of a tool invocation, skipping global flags and their values."""
    return [w for w, _ in _positional_indices(tool, args)]


def _positional_indices(tool: str, args):
    out, skip = [], False
    for i, tok in enumerate(args):
        if skip:
            skip = False
            continue
        if tok == "--":
            break
        if tok.startswith("-") and len(tok) > 1:
            flag = tok.split("=", 1)[0]
            if not out and flag not in VALUE_FLAGS[tool] and flag not in BOOL_FLAGS[tool]:
                raise _Deny(f"`{tool} {flag}` before the command is not a known global flag, so the command "
                            "cannot be checked")
            if "=" not in tok and tok in VALUE_FLAGS[tool]:
                skip = True
            continue
        out.append((tok, i))
    return out


def _names_secret(word: str) -> bool:
    for part in word.split(","):
        kind = part.split("/", 1)[0].lower()
        if kind in ("secret", "secrets") or kind.startswith(("secret.", "secrets.")):
            return True
    return False


def _positionals_before_dashdash(tool: str, args) -> bool:
    return bool(_positionals(tool, args[:args.index("--")]))


def check_invocation(tool: str, args, dynamic: bool = False) -> None:
    """Raise _Deny when `tool args...` is not a read-only command. `dynamic`: more arguments are appended at run
    time (xargs, find -exec), so the verb and subcommand must already be fixed."""
    if "--" in args and not _positionals_before_dashdash(tool, args):
        raise _Deny(f"`{tool} --` before the command cannot be checked")
    for tok in args:
        if any(ch in tok for ch in "$`"):
            raise _Deny(f"`{tool}` with a computed argument ({tok!r}) cannot be checked")
        flag = tok.split("=", 1)[0]
        if flag in DENY_FLAGS[tool]:
            raise _Deny(f"`{tool} {flag}` is not allowed through Bash")
    indexed = _positional_indices(tool, args)
    words = [w for w, _ in indexed]
    # The shell parser removes quotes, so a brace or glob word here may be expanded by the shell into several
    # words (`kubectl -n {x,delete} events` runs `kubectl -n x delete events`). Deny it in every word up to the
    # verb, and brace expansion in every positional word.
    head = args[:indexed[0][1] + 1] if indexed else list(args)
    if indexed and READ_VERBS[tool].get(words[0]) is not None and len(indexed) > 1:
        head = args[:indexed[1][1] + 1]
    for tok in head:
        if BRACE_RE.search(tok) or any(ch in tok for ch in "*?["):
            raise _Deny(f"`{tool}` with a brace or glob word ({tok!r}) before its command cannot be checked")
    for tok in args:  # flags, flag values and words after `--` too (`-n {x,--raw}`, `--{raw=…,v=0}`)
        if BRACE_RE.search(tok):
            raise _Deny(f"`{tool}` with a brace expansion ({tok!r}) cannot be checked")
    if not words:
        if dynamic:
            raise _Deny(f"`{tool}` gets its command from xargs or find at run time, so it cannot be checked")
        return  # bare `kubectl`, `kubectl --help`: prints usage
    verb = words[0]
    for flag in DENY_FLAGS_BY_VERB.get((tool, verb), ()):
        if any(t.split("=", 1)[0] == flag for t in args):
            raise _Deny(f"`{tool} {verb} {flag}` prints credentials")
    if tool == "kubectl" and any(_names_secret(w) for w in args if not w.startswith("-") and w != words[0]):
        # every non-flag word, also flag values and words after `--` (`get -o yaml -- secrets`)
        raise _Deny("reading Secrets directly prints their data; the gateway's k8s_get redacts it")
    if verb not in READ_VERBS[tool]:
        raise _Deny(f"`{tool} {verb}` can change a cluster (or is not a known read-only command)")
    subs = READ_VERBS[tool][verb]
    if subs is not None:
        # kubectl and helm (cobra) read an unknown flag after the verb as taking a value when they look up the
        # subcommand (`rollout --field-manager status restart` runs restart), so the subcommand must come next
        after = args[_positional_indices(tool, args)[0][1] + 1:]
        if after and after[0].startswith("-"):
            raise _Deny(f"`{tool} {verb}` needs its subcommand right after it, before any flag")
        sub = words[1] if len(words) > 1 else None
        if sub is None and dynamic:
            raise _Deny(f"`{tool} {verb}` gets its subcommand from xargs or find at run time")
        if sub is not None and sub not in subs:
            raise _Deny(f"`{tool} {verb} {sub}` can change a cluster (or is not a known read-only command)")


def inspect(cmd: str, depth: int = 0) -> int:
    """Raise _Deny for a command that may change a cluster; return how many tool invocations were checked."""
    if depth > MAX_DEPTH:
        if TOOL_RE.search(cmd):
            raise _Deny("too many nested shells to check")
        return 0
    parsed = _shell.segments(cmd)
    if parsed is None:
        if _names_tool(cmd):
            raise _Deny("the command could not be parsed")
        return 0
    segs, subs, _joins = parsed
    names_tool = _names_tool(cmd)
    # piped or here-document input can carry code for an interpreter (`python3 <<EOF … kubectl … EOF`)
    fed = names_tool and bool(re.search(r"<<|\|", cmd))
    checked = 0
    for body in subs:
        checked += inspect(body, depth + 1)
    for seg in segs:
        word = _command_word(seg)
        if word is None:
            continue
        if names_tool and _shell._computed(word):
            raise _Deny(f"the command word `{word}` is computed by the shell and the command names "
                        "kubectl, helm or flux")
        lead = _name(word)
        if lead in ("command",) and len(seg) > 1 and seg[seg.index(word) + 1:][:1] in (["-v"], ["-V"]):
            continue
        rest = seg[seg.index(word) + 1:]
        if lead == "git" and not (rest and rest[0] in SAFE_GIT):
            pass  # `git -c alias…`, `git rebase --exec …`, `git submodule foreach …`: checked word by word
        elif lead in ("rg", "ag") and any(t.startswith("--pre") for t in rest):
            pass  # `rg --pre CMD` runs CMD
        elif lead in TEXT_COMMANDS:
            continue
        runs_tool = lead in ("xargs", "parallel") and any(_name(t) in READ_VERBS for t in seg)  # checked below
        if fed and lead not in STDIN_SAFE and lead not in READ_VERBS and not runs_tool:
            raise _Deny(f"`{lead}` may read piped or here-document input that names kubectl, helm or flux, "
                        "which cannot be checked")
        handled = False
        tool_args_from = None  # index after the first checked tool word: its arguments
        for k, tok in enumerate(seg):
            name = _name(tok)
            if name not in READ_VERBS and _names_tool(tok) and not any(ch in tok for ch in " \t\n;&|") and \
                    not (tool_args_from is not None and k >= tool_args_from) and \
                    not (_shell.ASSIGNMENT_RE.match(tok) and k < seg.index(word)) and k > 0:
                # a word that names a tool but is neither a tool invocation nor an argument of a checked one:
                # code for another interpreter (`python3 -c "…['kubectl','delete']…"`)
                raise _Deny(f"`{lead}` is given an argument that names kubectl, helm or flux and cannot be checked")
            if name in _shell.SHELLS or name in ("source", "."):
                script = _shell._shell_command(seg[k + 1:]) if name in _shell.SHELLS else None
                if script is not None:
                    checked += inspect(script, depth + 1)
                    handled = True
                elif names_tool:
                    raise _Deny(f"`{name}` runs commands from input or a file that cannot be checked, and the "
                                "command names kubectl, helm or flux")
            elif name == "eval":
                checked += inspect(" ".join(seg[k + 1:]), depth + 1)
                handled = True
            elif k > 0 and any(ch in tok for ch in " \t\n;&|") and TOOL_RE.search(tok):
                # a command string passed on: `ssh host 'kubectl …'`, `watch "helm …"`; it must contain a checkable
                # invocation, otherwise it is code for another interpreter (`python3 -c "…kubectl…"`)
                found = inspect(tok, depth + 1)
                if not found:
                    raise _Deny(f"`{lead}` is given code that names kubectl, helm or flux and cannot be checked")
                checked += found
                handled = True
            elif name in READ_VERBS:
                # every tool word is checked, not only the first (`helm template --post-renderer kubectl …`)
                check_invocation(name, seg[k + 1:], dynamic=any(_name(t) in DYNAMIC_ARGS for t in seg[:k]))
                checked += 1
                handled = True
                if tool_args_from is None:
                    tool_args_from = k + 1
        if not handled and any(_names_tool(t) for t in seg):
            raise _Deny(f"`{lead}` is given an argument that names kubectl, helm or flux and cannot be checked")
    return checked


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"groundwork_gateway_guard: {reason}. {GATEWAY_HINT}"}}))
    sys.exit(0)


def decide(cmd: str):
    """The denial reason for a Bash command, or None when it may run."""
    if not _names_tool(cmd):
        return None
    if len(cmd) > MAX_CHECKED:
        return "this command is too long to check and names kubectl, helm or flux"
    if _shell is None:
        return "the shell parser (block_protected_push.py) is missing, so the command cannot be checked"
    try:
        inspect(cmd)
    except _Deny as exc:
        return str(exc)
    except Exception:
        return "the guard could not check this command"
    return None


def main() -> None:
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("hook input must be a JSON object")
    except Exception:
        sys.exit(0)
    if data.get("tool_name") != "Bash":
        sys.exit(0)
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command", "") or ""
    cmd = cmd if isinstance(cmd, str) else json.dumps(cmd)
    reason = decide(cmd)
    if reason:
        deny(reason)
    sys.exit(0)


if __name__ == "__main__":
    main()
