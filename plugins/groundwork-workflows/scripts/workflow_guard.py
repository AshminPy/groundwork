#!/usr/bin/env python3
"""PreToolUse(Bash) guard for groundwork-workflows commands.

Modes:
  aws-readonly  allow `aws` only with a describe-*, list-* or get-* operation; deny
                credential and secret reads, and any `aws` reached indirectly.
  sre           deny direct cluster and cloud CLIs; infrastructure access goes through
                the groundwork-gateway MCP tools.

Reads the hook JSON on stdin. Exit 0 = no decision (normal permission flow),
exit 2 = block, with the reason on stderr.
"""
import json
import re
import shlex
import sys

READ_VERB = re.compile(r"^(describe|list|get)-[a-z0-9-]+$")
SENSITIVE_VERB = re.compile(r"(secret|password|credential|token|login|decrypt|key-pair|private-key|federation)")
SENSITIVE_OPS = {("lambda", "get-function"), ("lambda", "get-function-configuration"), ("s3api", "get-object")}
RESERVED = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "}", "time", "for", "case", "in"}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SENSITIVE_FLAGS = {"--with-decryption"}
AWS_GLOBAL_WITH_VALUE = {
    "--profile", "--region", "--output", "--query", "--endpoint-url", "--color",
    "--ca-bundle", "--cli-read-timeout", "--cli-connect-timeout", "--cli-binary-format",
}
SEPARATORS = {";", "&", "&&", "|", "||", "(", ")", "\n"}
WRAPPERS = {"sudo", "env", "command", "exec", "nohup", "time", "xargs", "eval", "sh", "bash", "zsh", "watch", "find", "parallel", "timeout", "nice"}
SRE_DENIED = {"kubectl", "helm", "flux", "kustomize", "k9s", "kind", "gcloud", "aws", "az", "terraform", "docker"}
SRE_DENIED_TEXT = SRE_DENIED - {"kind"}


def segments(command: str) -> list[list[str]]:
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    out, cur = [], []
    for tok in lex:
        if tok in SEPARATORS or set(tok) <= set(";&|()\n"):
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(tok)
    if cur:
        out.append(cur)
    return out


def base(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def check_aws(argv: list[str]) -> str | None:
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        flag = argv[i].split("=", 1)[0]
        i += 2 if (flag in AWS_GLOBAL_WITH_VALUE and "=" not in argv[i]) else 1
    if i + 1 >= len(argv):
        return "aws-readonly: an aws call must name a service and a describe-/list-/get- operation"
    service, op = argv[i], argv[i + 1]
    if not READ_VERB.match(op):
        return f"aws-readonly: '{service} {op}' is not a read-only operation (only describe-*, list-*, get-*)"
    if SENSITIVE_VERB.search(op) or (service, op) in SENSITIVE_OPS or any(a.split("=", 1)[0] in SENSITIVE_FLAGS for a in argv):
        return f"aws-readonly: '{service} {op}' can return credentials or secret values and is refused"
    return None


def decide(mode: str, command: str) -> str | None:
    if mode == "aws-readonly" and re.search(r"\baws\b", command) and ("$(" in command or "`" in command):
        return "aws-readonly: aws inside command substitution is refused"
    try:
        segs = segments(command)
    except ValueError:
        return f"{mode}: the command could not be parsed safely"
    for argv in segs:
        names = [base(t) for t in argv]
        if mode == "sre":
            hit = next((n for n in names if n in SRE_DENIED), None)
            if not hit:
                hit = next((d for d in SRE_DENIED_TEXT for t in argv if re.search(rf"\b{d}\b", t)), None)
            if hit:
                return (f"sre-agent: direct '{hit}' is refused; use the groundwork-gateway MCP tools "
                        "(k8s_get, k8s_describe, k8s_logs, k8s_events, k8s_rollout_status, k8s_request_change)")
        elif mode == "aws-readonly":
            i = 0
            while i < len(argv) and (argv[i] in RESERVED or ASSIGNMENT.match(argv[i])):
                i += 1
            rest = argv[i:]
            if rest and base(rest[0]) == "aws":
                reason = check_aws(rest)
                if reason:
                    return reason
            elif any(re.search(r"\baws\b", t) for t in argv):
                return "aws-readonly: aws must be the first word of a command, not wrapped or passed as an argument"
    return None


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in {"aws-readonly", "sre"}:
        print(f"workflow_guard: unknown mode '{mode}'", file=sys.stderr)
        return 2
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        print("workflow_guard: hook input is not valid JSON", file=sys.stderr)
        return 2
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    reason = decide(mode, command)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
