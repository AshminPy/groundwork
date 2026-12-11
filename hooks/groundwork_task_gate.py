#!/usr/bin/env python3
"""Groundwork task hook — native OpenSpec stays the workflow; this adds tracking, evidence and authorization
(openspec/changes/add-task-lifecycle-gate/).

  UserPromptSubmit     automatic, lightweight task intake (groundwork_tasks.intake): engineering prompts are
                       recorded; MATERIAL work gets its OpenSpec change and plain guidance; known keys get status
  PreToolUse           sensitive actions — cloud, cluster, production or data changes, deletes outside the working
                       tree, discarding Git history or work, credential access, elevated privileges, Groundwork's own
                       hooks and settings, commands that cannot be checked — return Claude Code's native "ask", so
                       the user authorizes them in the normal permission prompt. Everything else is untouched.
                       A MATERIAL task's covered writes wait for the owner's plan approval, and pull-request
                       routes for its checks at the head commit (M2 revision 3,
                       openspec/changes/m2-authority-state-enforcement-planning/).
  PostToolUse          evidence for open tasks: declared verification commands, sensitive operations, plan approval
  PostToolUseFailure   (ExitPlanMode), reviewer reports (SubagentHandback), skill routing, pull requests, and
                       completion when the change is archived natively
  SubagentStart/Stop   binds a subagent to the dispatching session's task; captures reviewer reports
  TaskCompleted        a native `<KEY>: <checkpoint>` item completes only when the ledger shows it satisfied

Fail-open: an unreadable
input never blocks work; an internal error while checking a command asks the user, and a missing module or
any other failure on PreToolUse fails the hook, which blocks the call.
Kill switch: GROUNDWORK_TASK_GATE=off in settings.json env.

Not a sandbox (docs/TASK-LIFECYCLE.md): programs such as Python are not inspected; shell commands and scripts run
directly are.
"""
from __future__ import annotations
import fnmatch
import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# A missing or broken sibling module is an exception here, so the hook fails: Claude Code blocks the PreToolUse call
# (its entry has onFailure "block") and reports the failure on the other events.
import groundwork_destructive as destructive  # noqa: E402
import groundwork_operations as ops_policy  # noqa: E402
import groundwork_tasks as gt  # noqa: E402
from groundwork_operations import DENY, EXTERNAL, LOCAL, NO_EFFECT, Finding, worst  # noqa: E402
from require_material_review import parse_review_result  # noqa: E402

os.environ.pop("_", None)  # this process's `$_` is not the `$_` of the command being checked

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "NotebookRead", "Grep"}
COMMAND_TOOLS = {"Bash", "Monitor"}

# ---------------------------------------------------------------------------------------------- shell parsing

SEPARATORS = {";", "&&", "||", "|", "&", "|&", "\n", "(", ")", ";;"}
REDIRECT_RE = re.compile(r"^(?:&>>?|>>?|>\||>&|<<<|<<-?|<&|<>|<)$")
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
DEV_SINKS = {"/dev/null", "/dev/stdout", "/dev/stderr"}

ALWAYS_RO = {"ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "stat", "file", "pwd", "echo",
             "printf", "which", "type", "tree", "du", "df", "date", "uname", "whoami", "id", "hostname", "basename",
             "dirname", "realpath", "readlink", "sort", "uniq", "cut", "tr", "diff", "cmp", "md5sum", "sha1sum",
             "sha256sum", "shasum", "jq", "test", "[", "true", "false", "printenv", "column", "nl", "ps", "uptime",
             "nproc", "free", "cd", "comm", "fold", "fmt", "rev", "seq"}
KUBECTL_WRITE = {"apply", "create", "delete", "replace", "patch", "scale", "rollout", "drain", "cordon", "uncordon",
                 "edit", "set", "label", "annotate", "taint", "expose", "run", "exec", "cp", "autoscale",
                 "attach", "port-forward", "debug"}
# Prefixes that run the command after them; unwrapped before the sensitivity check (found by independent review:
# `sudo gcloud … delete`, `watch kubectl delete …`, `setsid terraform destroy` were not classified as sensitive).
RUN_WRAPPERS = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-U", "-r", "-t", "-D", "-T", "-R", "--user", "--group",
                         "--close-from", "--host", "--prompt", "--other-user", "--role", "--type", "--chdir", "--chroot",
                         "--command-timeout"},
                "doas": {"-u", "-C"},
                "watch": {"-n", "--interval"}, "setsid": set(),
                "ionice": {"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"},
                "chrt": set(), "taskset": set(), "unbuffer": set()}
RUN_WRAPPER_POSITIONALS = {"chrt": 1, "taskset": 1}  # chrt PRIORITY cmd …, taskset MASK cmd …
MAX_DEPTH = 6  # nested shells, scripts, substitutions and here-documents checked before failing closed
DB_CLIENTS = {"psql", "mysql", "sqlplus", "mongosh", "mongo", "redis-cli", "cqlsh", "sqlcmd", "sqlite3"}


# Shell operators, longest first. shlex returns a run of adjacent operator characters as one token ("&&\n", ";\n",
# ")&&"), so runs are split into these (found by independent review: the line after `&&⏎` joined the previous command).
OPERATORS = ("&>>", "<<<", "<<-", "&&", "||", ";;", "|&", "&>", ">>", ">&", "<&", ">|", "<>", "<<", ";", "|", "&",
             "(", ")", "<", ">", "\n")
OPERATOR_CHARS = "();<>|&\n"
# A `#` that starts a word (at the start or after one of these) begins a comment. Not after a carriage return: bash's
# blanks are space and tab, so `ls\r# ;cmd` is the word `ls\r#` and then `cmd` (2026-10-12 security scan, F8). The
# lexer still splits words at a carriage return: that can only add words to check, never hide a command.
COMMENT_AFTER = " \t\n;&|()<>"
# Quoted or escaped operator characters (and blanks inside ${…}) are literal text. They are encoded as private-use
# characters before lexing and decoded in the argv, so `grep '||'`, `cut -d '|'` and `find … \;` keep them as
# arguments and `rm '&&' -rf dir` is not split into `rm` and `-rf dir` (found by independent review).
_ENCODED = {c: chr(0xE000 + k) for k, c in enumerate(OPERATOR_CHARS + " \t")}
_DECODE = str.maketrans({v: k for k, v in _ENCODED.items()})
HEREDOC_MARK = "\ue0ff"  # prefixes a here-document delimiter so split_segments can tie each body to its command


def _encode(text: str) -> str:
    return "".join(_ENCODED.get(ch, ch) for ch in text)


def _heredoc_delimiter(cmd: str, j: int):
    """(delimiter, index after it, quoted) for the word after `<<`/`<<-` at j, or None when it is not a here-document
    delimiter this parser accepts (it must start with a letter, `_`, a quote or a backslash; `1<<2` is arithmetic)."""
    n = len(cmd)
    while j < n and cmd[j] in " \t":
        j += 1
    if j >= n or not (cmd[j].isalpha() or cmd[j] in "_'\"\\"):
        return None
    word, quoted = [], False
    while j < n and cmd[j] not in " \t\r" and cmd[j] not in OPERATOR_CHARS:
        if cmd[j] in "'\"":
            k = cmd.find(cmd[j], j + 1)
            if k < 0:
                return None
            word.append(cmd[j + 1:k])
            j, quoted = k + 1, True
        elif cmd[j] == "\\":
            word.append(cmd[j + 1:j + 2])
            j, quoted = j + 2, True
        else:
            word.append(cmd[j])
            j += 1
    return ("".join(word), j, quoted) if word else None


def _scan_braced(cmd: str, j: int) -> int | None:
    """Index just past the `}` closing a `${` whose body starts at j; quotes and escapes inside are honoured
    (found by independent review: `${x:-'{'}` must not swallow later commands). None when unclosed."""
    n, depth = len(cmd), 1
    while j < n and depth:
        ch = cmd[j]
        if ch == "\\":
            j += 2
            continue
        if ch in "'\"":
            k = j + 1
            while k < n and cmd[k] != ch:
                k += 2 if ch == '"' and cmd[k] == "\\" else 1
            if k >= n:
                return None
            j = k + 1
            continue
        depth += {"{": 1, "}": -1}.get(ch, 0)
        j += 1
    return j if depth == 0 else None


def _scan_arithmetic(cmd: str, j: int) -> int | None:
    """Index just past the `))` closing an arithmetic `((` whose body starts at j, or None when the parentheses do
    not close as `))` (then it is nested subshells, `((cd a); ls)`, and is parsed as such)."""
    n, depth, first_close = len(cmd), 2, None
    while j < n and depth:
        if cmd[j] == "(":
            depth += 1
        elif cmd[j] == ")":
            depth -= 1
            if depth == 1 and first_close is None:
                first_close = j
        j += 1
    return j if depth == 0 and first_close == j - 2 else None


def _matching_paren(text: str, j: int) -> int | None:
    """Index of the `)` closing a group whose body starts at j, honouring quotes, escapes and here-document bodies
    inside it (found by independent review: `"$(cat <<'EOF' … don't … EOF)"`, the usual commit-message form, must
    not read the apostrophe as a quote)."""
    n, depth, pending = len(text), 1, []
    while j < n:
        ch = text[j]
        if ch == "\\":
            j += 2
        elif ch in "'\"":
            k = j + 1
            while k < n and text[k] != ch:
                k += 2 if ch == '"' and text[k] == "\\" else 1
            if k >= n:
                return None
            j = k + 1
        elif text.startswith("<<", j) and not text.startswith("<<<", j):
            strip = text.startswith("<<-", j)
            found = _heredoc_delimiter(text, j + (3 if strip else 2))
            if found:
                pending.append((found[0], strip))
                j = found[1]
            else:
                j += 2
        elif ch == "\n" and pending:
            j += 1
            for delim, strip in pending:  # skip each body up to its terminator line
                while True:
                    if j >= n:
                        return None
                    k = text.find("\n", j)
                    k = n if k < 0 else k
                    line = text[j:k].rstrip("\r")
                    j = min(k + 1, n)
                    if (line.lstrip("\t") if strip else line) == delim:
                        break
            pending = []
        else:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return j
            j += 1
    return None


def _expansions(text: str, subs: list[str]) -> bool:
    """Record the `$(…)` and backtick bodies in text where quotes are literal (double-quoted text, an unquoted
    here-document body, `${…}`, `$((…))`). False when one is not closed."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif text.startswith("$((", i):
            i += 3  # arithmetic: keep scanning inside it for a nested $(…)
        elif text.startswith("$(", i):
            j = _matching_paren(text, i + 2)
            if j is None:
                return False
            subs.append(text[i + 2:j])
            i = j + 1
        elif c == "`":
            j = i + 1
            while j < n and text[j] != "`":
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                return False
            subs.append(text[i + 1:j])
            i = j + 1
        else:
            i += 1
    return True


def _scan_test(cmd: str, j: int) -> int | None:
    """Index just past the `]]` closing a `[[` test whose body starts at j (quotes and escapes honoured), or None."""
    n = len(cmd)
    while j < n:
        ch = cmd[j]
        if ch == "\\":
            j += 2
        elif ch in "'\"":
            k = j + 1
            while k < n and cmd[k] != ch:
                k += 2 if ch == '"' and cmd[k] == "\\" else 1
            if k >= n:
                return None
            j = k + 1
        elif cmd.startswith("]]", j) and cmd[j - 1] in " \t" and (j + 2 == n or cmd[j + 2] in " \t\r\n;&|)"):
            return j + 2
        else:
            j += 1
    return None


TEST_OPENERS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "time"}


def _command_position(prefix: str) -> bool:
    """True when the next word of the prepared text `prefix` is where bash reads a command name: at the start, after
    an operator or a newline, or after a reserved word that is itself in command position (`if [[`, `! [[`). Only
    there is `[[` a test; as an argument (`echo [[ ; cmd ; echo ]]`) it is a plain word (security scan, F7)."""
    text = prefix.rstrip(" \t")
    if not text or text[-1] in ";&|(\n":
        return True
    word = re.search(r"\S+$", text)
    return word.group(0) in TEST_OPENERS and _command_position(text[:word.start()])


def _prepare_command(cmd: str) -> tuple[str, list[str], list[str]] | None:
    r"""Quote-aware pass before shlex, matching bash where it matters to the gate. Returns (text, here-doc bodies,
    command-substitution bodies); the substitutions are what bash would run (see substitutions()).
    - quoted or escaped operator characters are literal (encoded, see _ENCODED); `\⏎` is a line continuation;
    - a `#` that starts a word begins a comment, removed up to (not including) the newline; elsewhere (`a#b`,
      `a\\ #b`, `${x#y}`, `$#`) it is literal;
    - `${…}`, `$((…))` and `((…))` are one word each; `<<<` is a here-string;
    - here-document bodies are taken out of the text (they are data for the command, returned separately so the
      caller can still check them; found by independent review).
    None when the command cannot be checked: an unbalanced quote or `${`, a here-document without its terminator,
    `$'…'` / `$"…"` quoting (shlex does not decode it), or a private-use character used by the encoding."""
    if any(ch in _DECODE for ch in map(ord, cmd)) or HEREDOC_MARK in cmd:
        return None
    out, i, n, boundary, heredocs, bodies, subs = [], 0, len(cmd), True, [], [], []
    while i < n:
        c = cmd[i]
        if c == "\\":
            nxt = cmd[i + 1:i + 2]
            if nxt == "\n":
                i += 2  # continuation: the word goes on, `boundary` unchanged
                continue
            out.append(_ENCODED[nxt] if nxt and nxt in OPERATOR_CHARS else cmd[i:i + 2])
            i, boundary = i + 2, False
        elif c == "#" and boundary:
            j = cmd.find("\n", i)
            i = n if j < 0 else j
        elif c == "$" and cmd[i + 1:i + 2] in ("'", '"'):
            return None
        elif c == "$" and cmd[i + 1:i + 2] == "{":
            j = _scan_braced(cmd, i + 2)
            if j is None:
                return None
            if not _expansions(cmd[i + 2:j], subs):
                return None
            out.append("${" + _encode(cmd[i + 2:j]))
            i, boundary = j, False
        elif (c == "$" and cmd.startswith("$((", i) and _scan_arithmetic(cmd, i + 3)) or \
                (c == "(" and boundary and cmd.startswith("((", i) and _scan_arithmetic(cmd, i + 2)):
            j = _scan_arithmetic(cmd, i + (3 if c == "$" else 2))
            if not _expansions(cmd[i:j], subs):
                return None
            out.append(_encode(cmd[i:j]))  # arithmetic: `<<` is a shift, not a here-document
            i, boundary = j, False
        elif c == "[" and boundary and cmd.startswith("[[", i) and cmd[i + 2:i + 3] in (" ", "\t") and \
                _command_position("".join(out)) and _scan_test(cmd, i + 3):
            j = _scan_test(cmd, i + 3)  # `[[ a && b ]]` is one test, not two commands (found by independent review)
            if not _expansions(cmd[i:j], subs):
                return None
            out.append(_encode(cmd[i:j]))
            i, boundary = j, False
        elif c == "$" and cmd[i + 1:i + 2] == "(":
            j = _matching_paren(cmd, i + 2)
            if j is None:
                return None
            subs.append(cmd[i + 2:j])  # also parsed in place below, as before
            out.append(c)
            i, boundary = i + 1, False
        elif c == "`":
            j = i + 1
            while j < n and cmd[j] != "`":
                j += 2 if cmd[j] == "\\" else 1
            if j >= n:
                return None
            subs.append(cmd[i + 1:j])
            out.append(_encode(cmd[i:j + 1]))
            i, boundary = j + 1, False
        elif c in "<>" and cmd[i + 1:i + 2] == "(":
            j = _matching_paren(cmd, i + 2)
            if j is None:
                return None
            subs.append(cmd[i + 2:j])  # process substitution: its commands are checked as a substitution, and
            out.append("/dev/fd/63")    # the word is a pipe path, so `bash <(curl …)` reads unseen input
            i, boundary = j + 1, False
        elif c in "'\"":
            j = i + 1
            while j < n and cmd[j] != c:
                if c == "'":
                    j += 1
                elif cmd[j] == "\\":
                    j += 2
                elif cmd.startswith("$(", j) and not cmd.startswith("$((", j):  # "$(echo ")")" stays one word
                    k = _matching_paren(cmd, j + 2)
                    if k is None:
                        return None
                    j = k + 1
                elif cmd[j] == "`":
                    k = j + 1
                    while k < n and cmd[k] != "`":
                        k += 2 if cmd[k] == "\\" else 1
                    j = k + 1
                else:
                    j += 1
            if j >= n:
                return None
            body = cmd[i + 1:j]
            if c == '"':
                body = body.replace("\\\n", "")
                if not _expansions(body, subs):
                    return None
            out.append(c + _encode(body) + c)
            i, boundary = j + 1, False
        elif cmd.startswith("<<<", i):
            out.append("<<<")  # a here-string, not a here-document (found by independent review)
            i, boundary = i + 3, True
        elif cmd.startswith("<<", i):
            strip = cmd.startswith("<<-", i)
            j = i + (3 if strip else 2)
            found = _heredoc_delimiter(cmd, j)
            if found:
                heredocs.append((found[0], strip, found[2]))
                mark = HEREDOC_MARK * (2 if found[2] else 1)  # twice: a quoted delimiter, so the body is plain text
                out.append("<< " + mark + _encode(found[0]) + " ")  # body taken out below; `-` no longer matters
                i, boundary = found[1], False
            else:
                out.append(cmd[i:j])
                i, boundary = j, True
        elif c == "\n":
            out.append(c)
            i, boundary = i + 1, True
            for delim, strip, quoted in heredocs:  # the bodies start after this newline, one after another
                lines = []
                while True:
                    if i >= n:
                        return None
                    j = cmd.find("\n", i)
                    j = n if j < 0 else j
                    line = cmd[i:j].rstrip("\r")
                    i = min(j + 1, n)
                    if (line.lstrip("\t") if strip else line) == delim:
                        break
                    lines.append(line)
                bodies.append("\n".join(lines))
                if not quoted and not _expansions(bodies[-1], subs):  # unquoted delimiter: the body is expanded
                    return None
            heredocs = []
        else:
            out.append(c)
            i, boundary = i + 1, c in COMMENT_AFTER
    if heredocs:
        return None
    return "".join(out), bodies, subs


def _split_operators(tok: str) -> list[str]:
    if not tok or any(ch not in OPERATOR_CHARS for ch in tok):
        return [tok]
    parts, k = [], 0
    while k < len(tok):
        op = next(o for o in OPERATORS if tok.startswith(o, k))
        parts.append(op)
        k += len(op)
    return parts


def split_segments(cmd: str):
    """[{argv, writes, prev, next}] for each simple command, or None when the command cannot be parsed.
    `inputs`: here-string operands. `literal`: no here-document of the segment is expanded by the shell (their delimiters are quoted).
    `writes`: an output redirection to a real file (also with no command, `> f`). prev/next: the operator
    before/after the segment; a newline after an operator (`a ||⏎b`) does not replace it."""
    prepared = _prepare_command(cmd)
    if prepared is None:
        return None
    try:
        lex = shlex.shlex(prepared[0], posix=True, punctuation_chars=OPERATOR_CHARS)
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        lex.commenters = ""  # comments were removed by _prepare_command; shlex's own would swallow the newline
        tokens = [part for tok in lex for part in _split_operators(tok)]
    except ValueError:
        return None
    segments, cur, writes, targets, docs, prev, n_docs, literal = [], [], False, [], [], None, 0, True
    inputs: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in SEPARATORS:
            if cur or writes or docs:
                segments.append({"argv": cur, "writes": writes, "targets": targets, "heredocs": docs, "prev": prev,
                                 "next": tok, "literal": literal, "inputs": inputs})
                prev = tok
            elif tok != "\n" or prev is None:
                prev = tok
            cur, writes, targets, docs, literal, inputs = [], False, [], [], True, []
        elif REDIRECT_RE.match(tok):
            target = (tokens[i + 1] if i + 1 < len(tokens) else "").translate(_DECODE)
            if tok == "<<<":
                inputs.append(target)
            if tok == "<<" and target.startswith(HEREDOC_MARK):
                docs.append(n_docs)  # index into _prepare_command's bodies
                literal = literal and target.startswith(HEREDOC_MARK * 2)
                n_docs += 1
            if (tok.startswith((">", "&>")) or tok == "<>") and not (tok == ">&" and target.isdigit()) \
                    and target not in DEV_SINKS:
                writes = True
                targets.append(target)
            i += 1  # skip the redirection target / heredoc delimiter
        elif tok.isdigit() and i + 1 < len(tokens) and REDIRECT_RE.match(tokens[i + 1]):
            pass  # the "2" in "2>&1"
        else:
            cur.append(tok.translate(_DECODE))
        i += 1
    if cur or writes or docs:
        segments.append({"argv": cur, "writes": writes, "targets": targets, "heredocs": docs, "prev": prev,
                         "next": None, "literal": literal, "inputs": inputs})
    return segments


def substitutions(cmd: str) -> list[str] | None:
    """The command text of every `$(…)`, backtick and `<(…)` / `>(…)` that bash would run for cmd: unquoted, in
    double quotes, in `${…}`, in `$((…))`, or in a here-document whose delimiter is unquoted; not in single quotes
    or a quoted-delimiter here-document, where they are text (found by independent review). None when cmd cannot
    be parsed."""
    prepared = _prepare_command(cmd)
    return prepared[2] if prepared else None


def heredoc_bodies(cmd: str) -> list[str]:
    prepared = _prepare_command(cmd)
    return prepared[1] if prepared else []


# Words that open or continue a compound command; the command after them is what runs (found by independent
# review: `if …; then terraform destroy; fi`, `do kubectl delete …`, `{ terraform apply; }`, `! terraform apply`).
RESERVED_WORDS = {"!", "{", "}", "if", "then", "elif", "else", "fi", "while", "until", "do", "done", "esac", "coproc"}


def _runner_command(argv: list[str], i: int) -> int | None:
    """Index of the command that `groundwork task check KEY -- CMD` (also the launcher path, or python running the
    installed groundwork_tasks.py) runs, when argv[i] starts such a runner call; else None."""
    if not _task_cli(argv[i:]):
        return None
    if os.path.basename(argv[i]) == "groundwork" and argv[i + 1:i + 3] == ["task", "check"]:
        start = i + 3
    elif os.path.basename(argv[i]).startswith("python") and argv[i + 2:i + 3] == ["check"]:
        start = i + 3
    else:
        return None
    return argv.index("--", start) + 1 if "--" in argv[start:] else None


def _without_runner(argv: list[str]) -> list[str]:
    """argv without the check runner's own words (`groundwork task check KEY --`), which name the installed CLI. Only
    a runner where the command starts (after assignments and wrappers, as strip_wrappers reads it) is removed."""
    for i in range(len(argv)):
        runner = _runner_command(argv, i)
        if runner is not None:
            if strip_wrappers(argv[:i] + ["-"])[0] == ["-"]:
                return argv[:i] + argv[runner:]
            return argv
    return argv


def strip_wrappers(argv: list[str]):
    """Drop env assignments and harmless wrappers, and the check runner's prefix. Returns (argv, had_assignments)."""
    i, assigns = 0, False
    while i < len(argv):
        t = argv[i]
        name = os.path.basename(t)
        runner = _runner_command(argv, i)
        if runner is not None:
            i = runner
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            assigns, i = True, i + 1
        elif t in RESERVED_WORDS:
            i += 1
        elif t == "function":
            i += 2  # function NAME { … }: the body follows
        elif name in ("command", "builtin", "nohup", "time", "exec"):
            i += 1
            while i < len(argv) and argv[i].startswith("-") and name != "nohup":
                i += 1
        elif name == "env":
            i += 1
            while i < len(argv) and argv[i].startswith("-"):
                i += 2 if argv[i] in ("-u", "--unset", "-C", "--chdir") else 1
        elif name == "nice":
            i += 1
            if i < len(argv) and argv[i] == "-n":
                i += 2
            elif i < len(argv) and argv[i].startswith("-"):
                i += 1
        elif name == "timeout":
            i += 1
            while i < len(argv) and argv[i].startswith("-"):
                i += 2 if argv[i] in ("-s", "--signal", "-k", "--kill-after") else 1
            i += 1  # the duration
        elif name == "stdbuf":
            i += 1
            while i < len(argv) and argv[i].startswith("-"):
                i += 1
        else:
            break
    return argv[i:], assigns


def _words(args):
    return [a for a in args if not a.startswith("-")]


def _xargs_command(args: list[str]) -> list[str]:
    """The command xargs runs: after its options, skipping the values of -I, -n, -P, … (found by independent review:
    `xargs -n 1 kubectl delete pod` was read as the command `1`)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "--max-args", "--max-procs",
                              "--max-chars", "--delimiter", "--arg-file") else 1
    return args[i:]


def unwrap_run(argv: list[str]) -> list[str]:
    """strip_wrappers() plus the prefixes in RUN_WRAPPERS (sudo, watch, setsid, …), repeatedly."""
    argv, _ = strip_wrappers(argv)
    while argv and os.path.basename(argv[0]) in RUN_WRAPPERS:
        name = os.path.basename(argv[0])
        value_flags = RUN_WRAPPERS[name]
        i = 1
        while i < len(argv) and argv[i].startswith("-"):
            flag = argv[i]
            i += 1
            if flag == "--":
                break
            if flag.startswith("--"):
                i += 1 if flag in value_flags else 0
                continue
            # a short cluster, left to right: the first value letter takes the rest of the cluster (-uroot) or, when
            # it is last, the next argument (-dn 5); found by independent review (-uroot hid `terraform apply`)
            for pos, letter in enumerate(flag[1:], 1):
                if f"-{letter}" in value_flags:
                    i += 1 if pos == len(flag) - 1 else 0
                    break
        i += RUN_WRAPPER_POSITIONALS.get(name, 0)
        argv, _ = strip_wrappers(argv[i:])
    return argv


def _shell_invocation(args: list[str]) -> tuple[str, str | None]:
    """How `sh ARGS` gets its commands: ("c", CMD) for -c (also -lc, -ec, `-o pipefail -c`, `-c -o pipefail CMD`);
    ("stdin", None) for -s or no operand; ("script", PATH) for a script file."""
    i, has_c, has_s = 0, False, False
    while i < len(args):
        a = args[i]
        if a in ("--", "-"):
            i += 1
            break
        if a.startswith("--"):
            i += 2 if a in ("--rcfile", "--init-file") else 1
            continue
        if re.match(r"^[-+][a-zA-Z]+$", a):
            # each o/O in a cluster takes the next argument as its option name: -euo pipefail, -oc pipefail,
            # -c -o pipefail (found by independent review); -c makes the first operand the command string
            if a[0] == "-":
                has_c, has_s = has_c or "c" in a, has_s or "s" in a
            i += 1 + sum(ch in "oO" for ch in a[1:])
            continue
        break
    if has_c:
        return "c", args[i] if i < len(args) else ""
    if has_s or i >= len(args) or _is_stdin_path(args[i]):
        return "stdin", None  # -s: commands come from stdin, operands are positional parameters (independent review)
    return "script", args[i]


def _is_stdin_path(path: str) -> bool:
    return path in ("/dev/stdin", "/proc/self/fd/0", "-") or path.startswith("/dev/fd/")


def _shell_command_arg(args: list[str]):
    """The command string of `sh -c CMD`; "" when the shell reads its commands from stdin; None for a script file."""
    kind, value = _shell_invocation(args)
    return value if kind == "c" else "" if kind == "stdin" else None


ELEVATORS = {"sudo", "doas", "su", "pkexec"}
# CLIs whose --help (or `help` subcommand) only prints help. Not rm and the like: BSD rm reads a late `--help` as a file.
HELP_CLIS = {"gcloud", "kubectl", "terraform", "helm", "aws", "az", "gsutil", "bq", "docker", "oc"}


def segment_sensitive(argv: list[str], cwd: str, depth: int = 0, base: str | None = None) -> Finding | None:
    """A Finding when the command needs the user's authorization or is refused: it changes cloud, cluster, production
    or data systems, deletes outside the working tree, discards Git history or work, handles credentials, runs with
    elevated privileges, or runs commands Groundwork cannot see; else None (routine)."""
    found = _segment_label(argv, cwd, depth, base) or _guard_words(argv)
    if found is not None and not isinstance(found, Finding):
        found = _finding(found, argv, cwd, base)
    if (found is None or found.outcome != DENY) and _guarded(argv, cwd, found):
        found = (found or Finding("a destructive command", None, NO_EFFECT)).copy(guard=True)
    return found


def _guarded(argv: list[str], cwd: str, found: Finding | None) -> bool:
    """Whether `groundwork task guard` handles this command. A recursive delete: one that asks today, or one inside
    a repository that removes files Git does not have."""
    u = unwrap_run(argv)
    form = destructive.form(u)
    if form is None:
        return False
    if form[0] != "rm":
        return True
    if found is not None:
        return found.startswith("a recursive delete")
    paths = [os.path.normpath(os.path.join(cwd, w)) for w in form[2]]
    return not all(p.startswith(TEMP_DIRS) for p in paths) and any(destructive.unsaved_in(p) for p in paths)


def _finding(label: str, argv: list[str], cwd: str, base: str | None) -> Finding:
    """The Finding for a plain label: which evidence the operation can affect, and where."""
    if _credential_read(label):
        return Finding(label, effect=NO_EFFECT)
    u = unwrap_run(argv)
    args = u[1:]
    found = _placed(label, u, args, cwd, base)
    found.facts = {"action": " ".join(u), "where": cwd, "rule": "Groundwork confirms this kind of command",
                   **_cluster(os.path.basename(u[0]) if u else "", args)}
    return found


def _cluster(name: str, args: list[str]) -> dict:
    """Where a cluster command acts: the context and namespace it names."""
    if name not in ("kubectl", "helm", "oc"):
        return {}
    named = {n: next((a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
                      for i, a in enumerate(args) if a.split("=", 1)[0] in flags), "") or ops_policy.UNKNOWN
             for n, flags in (("context", ("--context", "--kube-context")), ("namespace", ("-n", "--namespace")))}
    return {"where": f"cluster context {named['context']}, namespace {named['namespace']}", "changes": " ".join(args)}


def _placed(label: str, u: list[str], args: list[str], cwd: str, base: str | None) -> Finding:
    if label.startswith("git "):
        argv = u
        target = _git_dir_flag(argv, cwd)
        known = base != "" and not ops_policy.computed(target) and not any(
            a.startswith(("--git-dir", "--work-tree")) for a in args)
        return Finding(label, effect=LOCAL, paths=(target,) if known else ())
    if label.startswith("a recursive delete") and u and os.path.basename(u[0]) == "rm":
        words = [os.path.expanduser(w) for w in _words(args)]
        known = base != "" and not any(ops_policy.computed(w) for w in words)
        return Finding(label, effect=LOCAL, paths=tuple(os.path.normpath(os.path.join(cwd, w)) for w in words)
                       if known else ())
    if label.startswith("a recursive delete"):
        return Finding(label, effect=LOCAL)
    return Finding(label)


def _guard_run(argv: list[str]) -> Finding | None:
    """`groundwork task guard run KEY ID`, run by the task CLI itself: the one prompt of a guarded command."""
    if not _task_cli(argv) or argv[2:4] != ["guard", "run"] or len(argv) != 6:
        return None
    rec = destructive.load(gt.tasks_root(), argv[5])
    if rec is None:
        return Finding("a guarded destructive command that is not prepared", effect=LOCAL)
    return Finding("a guarded destructive command", effect=EXTERNAL if rec.get("external") else LOCAL,
                   paths=(rec["where"],) if rec["kind"] != "rm" else tuple(rec["targets"]),
                   facts={**destructive.shown(rec), "guard": rec["id"]})


def _guard_words(argv: list[str]) -> Finding | None:
    """`guard run` in a command that is not plainly the task CLI (`$G task guard run …`): it asks, and the CLI then
    refuses, because the prompt could not show what would run."""
    if ("guard", "run") in zip(argv, argv[1:]):
        return Finding("a guarded destructive command in a form Groundwork cannot check (run the printed command)",
                       effect=LOCAL)
    return None


CLAUDE_INFO = (["--version"], ["-v"], ["--help"], ["-h"], ["doctor"])


def _claude_routine(args: list[str]) -> bool:
    """`claude` commands that only report, or check a plugin's files; every other form starts a session or changes
    the installation."""
    if args in CLAUDE_INFO or (args[:1] in (["plugin"], ["plugins"]) and args[1:2] in (["list"], ["validate"], ["test"])):
        return True
    return len(args) > 1 and args[-1] in ("--help", "-h") and all(re.match(r"^[a-z-]*[a-z]$", a) for a in args[:-1])


INTERPRETER_RE = re.compile(r"^(?:python[\d.]*|node|nodejs)$")


def _program(argv: list[str], cwd: str) -> Finding | None:
    """The cloud policy for a Python or Node program given inline (`-c`, `-e`) or as a file that can be read."""
    name, args = os.path.basename(argv[0]), argv[1:]
    script = argv[0] if "/" in argv[0] else ""
    if INTERPRETER_RE.match(name):
        i = 0
        while i < len(args) and args[i].startswith("-"):
            flag = args[i]
            if flag in ("-c", "-e", "-p", "--eval", "--print"):
                return ops_policy.program(args[i + 1] if i + 1 < len(args) else "")
            inline = re.match(r"^-[A-Za-z]*c(.*)$", flag, re.DOTALL) if name.startswith("python") else None
            if inline:
                return ops_policy.program(inline.group(1) or (args[i + 1] if i + 1 < len(args) else ""))
            i += 2 if flag in ("-W", "-X", "-r", "--require", "--import", "--loader") else 1
            if flag == "-m":
                return None
        script = args[i] if i < len(args) else ""
    if not script:
        return None
    path = os.path.join(cwd, os.path.expanduser(script))
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > 500_000:
            return None
        text = Path(path).read_text(errors="replace")
    except OSError:
        return None
    if script == argv[0] and not re.match(r"#!.*\b(?:python|node)", text):
        return None
    found = ops_policy.program(text)
    return found.within(f" ({script})") if found else None


CLOUD_PROGRAMS = {"aws", "gcloud", "gsutil", "bq", "spacectl"} | ops_policy.HTTP_CLIENTS | ops_policy.TERRAFORM


def _segment_label(argv: list[str], cwd: str, depth: int, base: str | None) -> Finding | str | None:
    if argv and os.path.basename(argv[0]) == "command" and argv[1:2] in (["-v"], ["-V"]):
        return None  # `command -v sudo` only looks the command up (found by review)
    unwrapped = unwrap_run(argv)
    for w in argv[:len(argv) - len(unwrapped) + 1] if argv else []:  # the wrapper chain and the command itself
        if os.path.basename(w) in ELEVATORS:
            return f"a command run with elevated privileges ({os.path.basename(w)})"
    lead = argv[:len(argv) - len(unwrapped)]
    argv = unwrapped
    if not argv:
        return None
    pending = _guard_run(argv)
    if pending:
        return pending
    name, args = os.path.basename(argv[0]), argv[1:]
    words = _words(args)
    own = args[:args.index("--")] if "--" in args else args  # after `--` the words belong to another program
    helps = name in HELP_CLIS and (any(a in ("--help", "-help") for a in own) or own[:1] == ["help"] or (
        name == "aws" and len(own) >= 2 and own[-1] == "help" and not own[-2].startswith("-")))
    cloud = None
    if name in CLOUD_PROGRAMS and not helps:
        before = dict(a.split("=", 1) for a in lead if re.match(r"^[A-Za-z_]\w*=", a))
        cloud = ops_policy.command(name, args, cwd, base, before)
        if cloud and cloud.outcome == DENY:
            return cloud
    found = _credential_access(name, words, args)
    if found:
        return found
    if cloud:
        return cloud
    if "`" in argv[0]:
        return "a command whose name comes from a command substitution (it cannot be checked)"
    if name == "eval":
        if any("$" in a or "`" in a for a in args):
            return "eval of a variable or command output (it cannot be checked)"
        return command_sensitive(" ".join(args), cwd, depth + 1, base) if depth < MAX_DEPTH else "a deeply nested eval"
    if name == "trap" and args and not args[0].startswith("-") and depth < MAX_DEPTH:
        return command_sensitive(args[0], cwd, depth + 1, base)
    if name in SHELLS:
        kind, value = _shell_invocation(args)
        if kind == "stdin" or (kind == "c" and value == ""):
            return "commands piped into a shell (they cannot be checked)"
        if kind == "c" and value.lstrip().startswith(("$(", "`")):
            return "a shell running downloaded or computed commands (they cannot be checked)"
        if kind == "c":
            return command_sensitive(value, cwd, depth + 1, base) if depth < MAX_DEPTH else "a deeply nested shell"
        return _script_sensitive(value, cwd, depth, base=base)
    if name in ("source", ".") and words:
        if _is_stdin_path(words[0]):
            return "commands piped into a shell (they cannot be checked)"
        return _script_sensitive(words[0], cwd, depth, sourced=True, base=base)
    if name == "claude":
        return None if _claude_routine(args) else "a nested Claude Code session"
    found = _program(argv, cwd)
    if found:
        return found
    if name == "find" and depth < MAX_DEPTH:
        k0 = 0
        while k0 < len(args) and (args[k0] in ("-H", "-L", "-P") or re.match(r"^-O\d$", args[k0]) or args[k0] == "-D"):
            k0 += 2 if args[k0] == "-D" else 1  # options before find's start points
        roots = args[k0:next((j for j in range(k0, len(args)) if args[j].startswith(("-", "(", "!"))), len(args))] \
            or ["."]  # find's start points: what it finds, and deletes, is under them
        if "-delete" in args and any(_risky_delete_target(os.path.join(r, "x"), cwd, base) for r in roots):
            return "a recursive delete of, or outside, the working directory (find -delete)"
        for k, flag in enumerate(args):  # every -exec clause, not only the first (found by independent review)
            if flag in ("-exec", "-execdir", "-ok", "-okdir"):
                rest = args[k + 1:]
                end = next((j for j, a in enumerate(rest) if a in (";", "+")), len(rest))
                found = segment_sensitive(rest[:end], cwd, depth + 1, base)
                if not found and "{}" in rest[:end]:  # `{}` is whatever find finds under its start points
                    found = segment_sensitive([w for w in rest[:end] if w != "{}"] + [os.path.join(r, "{}") for r in roots],
                                              cwd, depth + 1, base)
                if found:
                    return found.within(f" (run by find {flag})")
    if "/" in argv[0] or argv[0].endswith(".sh"):
        found = _script_sensitive(argv[0], cwd, depth, base=base)
        if found:
            return found
    if name == "xargs":
        raw = _xargs_command(args)
        rest = unwrap_run(raw)
        if rest and os.path.basename(rest[0]) in SHELLS | {"eval"}:
            return "commands built by xargs for a shell (they cannot be checked)"
        return segment_sensitive(raw, cwd, depth + 1, base) if rest and depth < MAX_DEPTH else None
    if helps:
        return None  # these CLIs print help and change nothing (`gcloud compute instances create --help`; live run)
    if name == "kubectl" and any(w in KUBECTL_WRITE for w in words):
        return "a kubectl mutation"
    if name == "helm" and words and words[0] in ("install", "upgrade", "uninstall", "delete", "rollback"):
        return f"helm {words[0]}"
    if name == "az" and any(w in ("create", "delete", "update", "set", "start", "stop", "restart", "deploy", "purge",
                                  "assign", "remove", "add") for w in words):
        return "an az mutation"
    if name == "docker" and words and (words[0] in ("push", "rm", "rmi", "prune", "kill", "stop") or
                                       (words[0] == "system" and "prune" in words)):
        return f"docker {words[0]}"
    if name in ("ansible", "ansible-playbook"):
        return name
    if name in DB_CLIENTS:
        return f"a database client ({name})"
    if name == "rm" and any(a in ("-r", "-R", "--recursive") or re.match(r"^-[a-zA-Z]*[rR]", a) for a in args) and \
            any(_risky_delete_target(w, cwd, base) for w in words):
        return "a recursive delete of, or outside, the working directory"
    if name == "ssh":
        return "remote execution (ssh)"
    if name in ("scp", "rsync") and any(":" in w and not w.startswith(("/", "./")) for w in words):
        return f"a remote copy ({name})"
    if name == "curl":
        for i, a in enumerate(args):
            if a in ("-X", "--request") and i + 1 < len(args) and args[i + 1].upper() != "GET":
                return f"an HTTP {args[i + 1].upper()} request"
            if re.match(r"^-X(?!GET)[A-Z]+$", a) or a.startswith(("-d", "--data", "-F", "--form", "-T", "--upload-file", "--json")):
                return "an HTTP request that sends data"
    if name == "wget" and any(a.startswith(("--post-data", "--post-file", "--method", "--body-data")) for a in args):
        return "an HTTP request that sends data"
    if name == "git":
        sub_args = _git_subcommand_args(args)
        return _git_destructive(_words(sub_args), sub_args)
    return None


# Credential directories match with or without a trailing slash, and the whole of ~/.aws and ~/.config/gcloud counts:
# `tar czf - ~/.ssh`, `cp -r ~/.ssh /tmp/k` and `grep -r . ~/.aws` name the directory (2026-10-12 security scan, F12).
CREDENTIAL_PATH_RE = re.compile(
    r"(?:^|/)(?:\.ssh(?:/|$)|\.aws(?:/|$)|\.config/gcloud(?:/|$)|\.kube/config|\.netrc|\.docker/config\.json|"
    r"\.npmrc|\.pypirc|\.git-credentials|\.gnupg(?:/|$)|\.vault-token)|(?:^|/)\.env(?:\.(?!example|sample|template)[\w.-]+)?$|"
    r"(?:^|/)id_(?:rsa|ed25519|ecdsa|dsa)(?:\.pub)?$")
# Key and certificate files by extension: only for a path-like word (no spaces; a `.key` file needs a directory), so
# `grep -rn "event.key"` or a commit message mentioning `item.key` is not credential access (found by review).
CREDENTIAL_EXT_RE = re.compile(r"^[^\s]*\.(?:pem|p12|pfx)$|^[^\s]*/[^/\s]+\.key$")


def credential_path(word: str) -> bool:
    return bool(CREDENTIAL_PATH_RE.search(word) or CREDENTIAL_EXT_RE.search(word))


CREDENTIAL_COMMANDS = {  # name -> subcommand word sequences that read, print, store or change credentials
    "gh": (("auth",),), "aws": (("configure",), ("sts", "get-session-token"), ("secretsmanager", "get-secret-value"),
                                ("ssm", "get-parameter"), ("iam", "create-access-key")),
    "gcloud": (("auth",), ("secrets", "versions", "access"), ("iam", "service-accounts", "keys")),
    "az": (("account", "get-access-token"), ("keyvault", "secret")), "vault": ((),), "op": ((),),
    "kubectl": (("get", "secret"), ("get", "secrets"), ("create", "secret"), ("config", "view")),
    "docker": (("login",),), "npm": (("login",), ("token",)), "security": (("find-generic-password",),
                                                                      ("find-internet-password",)),
    "ssh-add": ((),), "ssh-keygen": ((),),
}


def _credential_access(name: str, words: list[str], args: list[str]) -> str | None:
    """Reading, printing, storing or changing credentials (found as a requirement: credential-related actions need
    explicit authorization)."""
    if (name == "gcloud" and words[:2] == ["auth", "list"]) or (
            name == "gh" and words == ["auth", "status"] and not any(
                a.startswith(("--show", "-t")) or re.match(r"^-[a-zA-Z]*t", a) for a in args)) or (
            name == "aws" and args[:2] in (["configure", "list"], ["configure", "list-profiles"])):
        return None  # account names and sign-in state, no token
    for seq in CREDENTIAL_COMMANDS.get(name, ()):
        n = len(seq)
        # A one-word sequence is the subcommand; a longer one may follow global options' values
        # (`kubectl -n ns get secret`, `aws --profile p secretsmanager ...`; found by review).
        hit = words[:n] == list(seq) if n <= 1 else any(words[i:i + n] == list(seq) for i in range(len(words)))
        if hit and (name != "aws" or seq != ("ssm", "get-parameter") or "--with-decryption" in args):
            return f"credential access ({' '.join([name, *seq])})"
    if any(credential_path(a) for a in args if not a.startswith("-")):
        return f"credential access (a credential file, via {name})"
    return None


TEMP_DIRS = ("/tmp/", "/private/tmp/", "/var/tmp/", "/var/folders/")


def _risky_delete_target(word: str, cwd: str, base: str | None = None) -> bool:
    """A recursive delete target outside the session's working directory `base` (or that directory itself, or
    everything in it): unknown ($VAR, ~), absolute, or up the tree. `cwd` is where the command runs (after a `cd`);
    the boundary stays `base` (found by independent review: `cd /other && <delete> data`). base "" means a `cd`
    Groundwork could not follow, so every target is unknown. Temporary directories are ordinary scratch space."""
    base = cwd if base is None else base
    if not base or "$" in word or "`" in word or word.startswith("~"):
        return True
    if word in ("*", ".*", "./*", ".", "./", "/", "..") or word.rstrip("/") in ("", ".", ".."):
        return True
    path = os.path.normpath(word if os.path.isabs(word) else os.path.join(cwd, word))
    if path.startswith(TEMP_DIRS) or (os.environ.get("TMPDIR") and path.startswith(os.environ["TMPDIR"].rstrip("/") + "/")):
        return False
    return not path.startswith(os.path.normpath(base).rstrip("/") + "/")


GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                     "--super-prefix", "--list-cmds", "--attr-source"}


def _git_subcommand_args(args: list[str]) -> list[str]:
    """git's arguments from the subcommand on: global options (`-C dir`, `-c k=v`, `--git-dir=...`, `--no-pager`)
    are skipped, so they cannot hide the subcommand (found by independent review)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_VALUE_OPTIONS else 1
    return args[i:]


def _git_destructive(words: list[str], args: list[str]) -> str | None:
    """Git commands that discard history or uncommitted work; `git push` to a protected branch is the separate
    block_protected_push hook. `args` start at the subcommand."""
    sub = words[0] if words else ""
    # -f or -d inside a short-flag cluster (`-uf`, `-fu`, `-ud`) forces or deletes too (security scan, F6)
    if sub == "push" and any(a in ("-f", "--force", "--force-with-lease", "--mirror", "--delete", "-d")
                             or a.startswith(("--force", "+")) or re.match(r"^-[A-Za-z0-9]*[fd][A-Za-z0-9]*$", a)
                             for a in args[1:]):
        return "a forced or deleting git push"
    if sub == "reset" and "--hard" in args:
        return "git reset --hard (discards uncommitted work)"
    if sub == "clean" and any(re.match(r"^-[a-zA-Z]*f", a) or a == "--force" for a in args) and not any(
            re.match(r"^-[a-zA-Z]*n", a) or a == "--dry-run" for a in args):
        return "git clean (deletes untracked files)"
    if sub == "branch" and (any(re.match(r"^-[a-zA-Z]*D", a) for a in args) or (
            any(a == "--delete" or re.match(r"^-[a-zA-Z]*d", a) for a in args)
            and any(a == "--force" or re.match(r"^-[a-zA-Z]*f", a) for a in args))):
        return "git branch force-delete (discards unmerged commits)"
    if sub == "stash" and words[1:2] in (["drop"], ["clear"]):
        return f"git stash {words[1]} (discards stashed work)"
    if sub in ("checkout", "restore") and ("." in words[1:] or "--" in args and words[-1:] == ["."]) and not (
            sub == "restore" and any(a in ("--staged", "-S") for a in args) and
            not any(a in ("--worktree", "-W") for a in args)):  # `restore --staged .` only unstages
        return f"git {sub} . (discards uncommitted changes)"
    if sub in ("checkout", "switch") and any(a in ("-f", "--force", "--discard-changes") for a in args):
        return f"git {sub} --force (discards uncommitted changes)"
    if words[:2] == ["worktree", "remove"] and any(a == "--force" or re.match(r"^-f+$", a) for a in args):
        return "git worktree remove --force (discards uncommitted work)"
    if sub == "filter-branch" or (sub == "update-ref" and "-d" in args) or words[:2] == ["reflog", "expire"]:
        return f"git {' '.join(words[:2]) if sub == 'reflog' else sub} (rewrites or drops history)"
    return None


def _script_sensitive(script: str, cwd: str, depth: int, sourced: bool = False,
                      base: str | None = None) -> Finding | str | None:
    path = script if os.path.isabs(script) else os.path.join(cwd, script)
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > 200_000:
            return None
        text = Path(path).read_text(errors="replace")
    except OSError:
        return None
    if not (sourced or path.endswith(".sh") or re.match(r"#!\S*\b(?:ba|z|k|da)?sh\b|#!\S*env\s+(?:ba|z|k|da)?sh\b", text)):
        return None
    if depth >= MAX_DEPTH:
        return f"a deeply nested script ({script})"
    found = command_sensitive(text, cwd, depth + 1, base)
    return found.within(f" inside {script}") if found else None


VAR_REF_RE = re.compile(r"^\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?$")


def _literal_assignments(segs: list[dict]) -> dict[str, str | None]:
    """NAME -> value for assignments made in this command (`T=terraform`, `export T=…`, `local T=…`); the value is
    None when it is computed (contains `$` or a backtick)."""
    found = {}
    for s in segs:
        argv = s["argv"]
        if argv and argv[0] in ("export", "local", "declare", "typeset", "readonly"):
            argv = argv[1:]
        for tok in argv:
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", tok, re.DOTALL)
            if not m:
                break
            value = m.group(2)
            default = re.match(r"^\$\{[A-Za-z_][A-Za-z0-9_]*:?-([^$`{}]*)\}$", value)  # ${TF:-terraform}
            found[m.group(1)] = default.group(1) if default else (None if ("$" in value or "`" in value) else value)
    return found


def _resolve_head(argv: list[str], assigns: dict) -> list[str] | str:
    """A command whose name is `$T` / `${T}`: when T is assigned a literal value (or `${T:-literal}`) in the same
    command, that value stands in for the name (`T=terraform; $T apply` is `terraform apply`). A computed value or
    a variable from outside the command (`"$@"`, `"$PY"`) is left as is: the gate cannot know it (found by
    independent review: stricter rules denied many ordinary scripts)."""
    lead = len(argv) - len(unwrap_run(argv))
    head = argv[lead] if lead < len(argv) else ""
    m = VAR_REF_RE.match(head)
    if not m or m.group(1) not in assigns:
        return argv
    value = assigns[m.group(1)]
    if value is None:
        return argv  # computed: like a variable from outside the command (found by independent review)
    return argv[:lead] + (value.split() or [""]) + argv[lead + 1:]


def _cd_target(argv: list[str]) -> str | None:
    """The literal directory of `cd DIR` / `pushd DIR`; "" for a target Groundwork cannot follow; None otherwise."""
    u = unwrap_run(argv)
    if not u or os.path.basename(u[0]) not in ("cd", "pushd"):
        return None
    words = [a for a in u[1:] if a not in ("-P", "-L", "-e", "-@", "--")]
    target = words[0] if words else "~"
    return "" if ("$" in target or "`" in target or target == "-") else os.path.expanduser(target)


def checked_segments(segs: list[dict], cwd: str, depth: int = 0, base: str | None = None):
    """(segment, argv as checked, label or None) for each segment: a variable command name resolved from a literal
    assignment in the same command, and scripts read in every directory a literal `cd` / `pushd` may have moved to
    (`cd scripts && ./tfa.sh`; found by independent review). Used for the typed command and for nested commands."""
    assigns = _literal_assignments(segs)
    dirs = [cwd]
    base = cwd if base is None else base  # the delete boundary stays the starting directory
    for s in segs:
        argv = _resolve_head(s["argv"], assigns)
        cli = [_expand_literal(w, assigns) for w in unwrap_run(argv)]
        label = _guard_run(cli) or worst((segment_sensitive(argv, d, depth, base) for d in dirs), same_command=True)
        if label and label.paths and len(dirs) > 1:
            label = label.copy(paths=())
        yield s, argv, label
        target = _cd_target(argv)
        if target == "":
            base = ""  # a cd Groundwork cannot follow: where a later delete lands is unknown
        if target:
            # Every directory the command may now be in: a cd can fail, be skipped (`a || cd x`), run in a pipeline
            # or subshell, or be undone by popd, so the earlier directories stay candidates. Precise tracking missed
            # real shell forms (found by independent review); the cost is a rare extra prompt.
            dirs = list(dict.fromkeys(dirs + [os.path.normpath(os.path.join(d, target)) for d in dirs]))
            if len(dirs) > 32:
                dirs = [cwd] + dirs[-31:]  # keep the start and the newest directories


def command_sensitive(cmd: str, cwd: str, depth: int = 0, base: str | None = None) -> Finding | None:
    segs = split_segments(cmd)
    if segs is None:
        return Finding("a command Groundwork could not parse")
    return worst([label for _s, _argv, label in checked_segments(segs, cwd, depth, base)]
                 + [embedded_sensitive(cmd, segs, cwd, depth)])


# Programs that can create or replace a file other than through a shell redirect.
FILE_WRITERS = {"wget", "tar", "unzip", "patch", "rsync", "scp"}


GIT_TREE_WRITERS = {"checkout", "restore", "reset", "apply", "am", "pull", "merge", "stash", "switch", "clone",
                    "cherry-pick", "revert", "rebase", "mv", "worktree", "submodule"}
IN_PLACE_RE = re.compile(r"^-[A-Za-z0-9]*i|^--in-place")  # sed -i/-ri/-Ei/--in-place, perl -i/-pi/-0pi


def _written_and_run(segs: list[dict]) -> bool:
    """One command writes a file and later runs a script of that name (`cat > d.sh <<EOF … EOF; bash d.sh`,
    `curl -o d.sh URL && bash d.sh`, `sed -ri … d.sh; bash d.sh`). The gate reads a script when it runs, so one
    created or changed earlier in the same command cannot be checked first (found by independent review). Names
    are compared by basename. A writer whose targets are unknown (wget, tar, curl -O, git checkout …) counts as
    writing every relative path."""
    written, everything = set(), False
    for s in segs:
        argv = unwrap_run(s["argv"])
        name, args = (os.path.basename(argv[0]), argv[1:]) if argv else ("", [])
        words = _words(args)
        runs = None
        if name in SHELLS:
            kind, value = _shell_invocation(args)
            runs = value if kind == "script" and value else None
        elif name in ("source", ".") and words:
            runs = words[0]
        elif argv and "/" in argv[0]:
            runs = argv[0]
        if runs and (os.path.basename(runs) in written or (everything and not os.path.isabs(runs))):
            return True
        written.update(os.path.basename(t) for t in s.get("targets", []))
        if name in ("tee", "cp", "mv", "install", "ln"):
            written.update(os.path.basename(w.rstrip("/")) for w in words)
        elif name == "dd":
            written.update(os.path.basename(a[3:]) for a in args if a.startswith("of="))
        elif name in ("sed", "perl") and any(IN_PLACE_RE.match(a) for a in args):
            written.update(os.path.basename(w) for w in words)
        elif name == "curl":
            everything |= any(re.match(r"^-[a-zA-Z]*[oO]", a) or a.startswith(("--output", "--remote-name"))
                              for a in args)
        elif name in FILE_WRITERS or (name == "git" and words[:1] and words[0] in GIT_TREE_WRITERS
                                      and words[1:2] not in (["list"], ["show"])):
            everything = True
    return False


# Programs that only read a here-document as data. Any other receiver (a shell, `sudo -s`, `su`, `docker exec … sh`,
# a `while read; do eval` loop, an interpreter) may run it as commands, so its body is checked.
HEREDOC_DATA_READERS = ALWAYS_RO | {"git", "gh", "openspec", "tee", "base64", "xxd", "od", "less", "more", ":", "read",
                                    "mapfile", "readarray", "python", "python3", "node", "ruby", "perl", "php"}
CONTAINER_RUNNERS = {"docker", "podman", "kubectl", "oc", "nerdctl"}  # read stdin as data unless they exec/run


def embedded_sensitive(cmd: str, segs: list[dict], cwd: str, depth: int = 0) -> Finding | None:
    """Sensitive work that is not a command word of `cmd` itself: a script written and run in the same command, or
    a sensitive command in a here-document fed to something that may run it (`bash /dev/stdin <<EOF`,
    `sudo -s <<EOF`, `while read c; do eval "$c"; done <<EOF`; found by independent review). A body that does not
    parse as commands is treated as text."""
    if _written_and_run(segs):
        return Finding("a script written and run in the same command (it cannot be checked before it runs; write it "
                       "first, then run it in a separate command)")
    subs = substitutions(cmd)
    if subs is None:
        return Finding("an unclosed command substitution")
    if depth >= MAX_DEPTH and (subs or any(s.get("heredocs") for s in segs)):
        return Finding("deeply nested commands")  # only when something nested is left unchecked (found by independent review)
    hits = []
    for body in subs:
        found = command_sensitive(body, cwd, depth + 1)
        if found:
            hits.append(found.within(" (in a command substitution)"))
    bodies = heredoc_bodies(cmd)
    for s in segs:
        receiver = unwrap_run(s["argv"])
        rname = os.path.basename(receiver[0]) if receiver else ""
        if INTERPRETER_RE.match(rname):
            hits += [ops_policy.program(bodies[k]) for k in s.get("heredocs") or [] if k < len(bodies)]
        if not s.get("heredocs") or rname in HEREDOC_DATA_READERS or (
                rname in CONTAINER_RUNNERS and not set(_words(receiver[1:])) & {"exec", "run", "attach", "debug"}):
            continue
        for k in s["heredocs"]:
            body = bodies[k] if k < len(bodies) else ""
            # a body that is not shell as a whole (an apostrophe in prose) is still checked line by line
            for part in ([body] if split_segments(body) is not None else body.splitlines()):
                if split_segments(part) is not None:
                    found = command_sensitive(part, cwd, depth + 1)
                    if found:
                        hits.append(found.within(" (in a here-document)"))
    return worst(hits)


def _norm_tokens(cmd: str) -> list[str] | None:
    try:
        return shlex.split(cmd)
    except ValueError:
        return None


def verification_status(segs, verify_cmd: str) -> str | None:
    """'counted', 'masked' (did not count: extra arguments, or its own status not observable) or None."""
    status = verification_match(segs, verify_cmd)[0]
    return "masked" if status == "unknown" else status


def verification_match(segs, verify_cmd: str) -> tuple[str | None, int | None]:
    """'counted' when the declared verification command ran exactly as declared (same words; output redirection
    allowed) and its exit status is the tool's exit status: started at the beginning, after ; or && (not after ||)
    and followed only by && (found by independent review: `cmd && echo PASS || echo FAIL` exits 0 when cmd fails,
    and `cmd -k x` / `--collect-only` are not the declared run). 'unknown' when it ran as declared but its own
    status was not observable (inside `;`, `|` or `||`); 'masked' when it ran with extra arguments; else None."""
    toks = _norm_tokens(verify_cmd)
    if not toks:
        return None, None
    found, at = None, None
    for k, s in enumerate(segs):
        argv = s["argv"]
        if argv[: len(toks)] != toks:
            continue
        if argv != toks:
            found = found or "masked"
            continue
        later_ok = all(t["prev"] == "&&" for t in segs[k + 1:])
        if s["prev"] in (None, ";", "&&", "\n") and later_ok and s["next"] in (None, "&&", "\n"):
            return "counted", k
        found, at = "unknown", k
    return found, (at if found == "unknown" else None)


# ---------------------------------------------------------------------------------------------- output


def emit(obj) -> None:
    print(json.dumps(obj))
    sys.exit(0)


CALL: dict = {}  # the PreToolUse payload being decided, for the prompt's purpose and place


def explained(reason: str) -> str:
    """The prompt: what would happen, for which task, where, what changes, whether it can be undone, and which rule
    asked. Anything the command does not say reads UNKNOWN. About 400 characters."""
    facts = getattr(reason, "facts", {})
    label = str(reason).rstrip(".")
    title = ops_policy.UNKNOWN
    try:
        here = _bound(CALL) if CALL else None
        title = f"{here[1]['key']} {here[1].get('title') or ''}" if here else title
    except Exception:
        pass
    action = str(facts.get("action") or "")
    if action and action not in label:
        label = f"{label}: {action}"
    home = os.path.expanduser("~")
    fields = [label, title] + [str(facts.get(f) or ops_policy.UNKNOWN) for f in ("where", "changes", "undo")] + [
        str(facts.get("rule") or "it needs your OK")]
    fields = [" ".join(f.replace(home + "/", "~/").split()) for f in fields]
    safe = gt.redact("\n".join(fields)).split("\n")
    if len(safe) != len(fields):  # the redaction patterns could not be loaded: show only the kind of command
        safe = [str(reason).split(":")[0].split("(")[0]] + [ops_policy.UNKNOWN] * 4 + ["it needs your OK"]
    label, title, where, changes, undo, rule = (
        gt.clip(f, n) or ops_policy.UNKNOWN for f, n in zip(safe, (170, 50, 70, 90, 110, 60)))
    return (f"Groundwork: {label}. Purpose: {title}\nWhere: {where} | Changes: {changes}\n"
            f"Undo: {undo} | Why asked: {rule}")


def ask(reason: str) -> None:
    """Claude Code's own permission prompt: the user authorizes or declines (in a -p run with no one to answer, the
    call is denied and Claude reads the reason). `reason` may be a Finding."""
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                 "permissionDecisionReason": explained(reason)}})


def deny(reason: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                 "permissionDecisionReason": reason}})


PENDING: list[str] = []  # review notes captured at SubagentStop, delivered with the main session's next PostToolUse


def add_context(event: str, text: str) -> None:
    if event in ("PostToolUse", "PostToolUseFailure") and PENDING:
        text = "\n".join(PENDING + [text])
        PENDING.clear()
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def under(path: str, base: Path) -> bool:
    real, b = os.path.realpath(path), os.path.realpath(str(base))
    return real == b or real.startswith(b + os.sep)


# ---------------------------------------------------------------------------------------------- authority (M2)

# Operation classes from the sensitivity labels above: a STANDARD task reaching one needs a plan approval.
LABEL_CLASSES = (("gcloud", "cloud"), ("an aws", "cloud"), ("aws s3", "cloud"), ("an az ", "cloud"),
                 ("gsutil", "cloud"), ("bq ", "cloud"), ("kubectl", "cluster"), ("helm", "cluster"),
                 ("terraform", "terraform"), ("database client", "data"), ("recursive delete", "delete"),
                 ("credential", "credential"), ("elevated privileges", "elevated"), ("ssh", "remote"),
                 ("remote copy", "remote"), ("HTTP", "network"), ("docker", "container"), ("git ", "git-history"),
                 ("discard", "git-history"), ("history", "git-history"))
# Classes a STANDARD task may not reach without a plan approval (D3 anti-bypass).
STANDARD_DRIFT = {"cloud", "cluster", "terraform", "data", "credential", "remote"}
GH_COMMANDS = {"auth", "browse", "codespace", "gist", "issue", "org", "pr", "project", "release", "repo", "cache",
               "run", "workflow", "label", "ruleset", "search", "secret", "variable", "api", "completion", "config",
               "extension", "gpg-key", "ssh-key", "status", "attestation", "alias", "help", "version", "preview",
               "copilot", "agent-task"}
MCP_PR_RE = re.compile(r"^mcp__.*__create_pull_request$")
PR_URL_RE = re.compile(r"https://[^\s/]+/[^\s/]+/[^\s/]+/pull/\d+")


def label_class(label: str) -> str | None:
    for needle, cls in LABEL_CLASSES:
        if needle in label:
            return cls
    return None


def _git_words(argv: list[str]) -> list[str]:
    a = unwrap_run(argv)
    if not a or os.path.basename(a[0]) != "git":
        return []
    return _words(_git_subcommand_args(a[1:]))


def _git_dir_flag(argv: list[str], cwd: str) -> str:
    a = unwrap_run(argv)
    for n, w in enumerate(a[1:-1], 1):
        if w == "-C":
            return os.path.normpath(os.path.join(cwd, os.path.expanduser(a[n + 1])))
    return cwd


PR_API_UNVERIFIABLE = ("a pull request opened through `gh api` names its repository and head branch in request fields "
                       "that Groundwork does not match to the reviewed commit.")
PR_MCP_UNVERIFIABLE = ("a pull request opened through an MCP tool names its repository and head branch in tool arguments "
                       "that Groundwork does not match to the reviewed commit.")


def pr_route(argv: list[str]) -> tuple[str, str, str] | None:
    """(kind, head, repo) for a command that opens or readies a pull request: ("create", head branch or "", --repo
    value or "") for `gh pr create` (draft or not) and `gh pr new`; ("ready", "", repo) for `gh pr ready` on the
    current branch; ("unverifiable", reason, "") for a route whose repository and head cannot be matched to the
    reviewed commit (`gh api` POST to …/pulls, `gh pr ready <PR>`); ("unparseable", "", "") for a route Groundwork
    cannot read (an HTTP client calling the GitHub pulls API, a gh alias or extension mentioning pull requests).
    Metadata edits are not routes."""
    a = unwrap_run(argv)
    if not a:
        return None
    name = os.path.basename(a[0])
    if name in ("curl", "wget", "http", "https", "xh") and any("api.github" in w and "/pulls" in w for w in a):
        return ("unparseable", "", "")
    if name != "gh":
        return None
    rest, words, head, repo, n = a[1:], [], None, "", 0
    method = None
    while n < len(rest):
        w = rest[n]
        flag, eq, inline = w.partition("=")
        if flag in ("-X", "--method"):
            method = (inline if eq else (rest[n + 1] if n + 1 < len(rest) else "")).upper()
            n += 0 if eq else 1
        elif flag in ("-f", "-F", "--field", "--raw-field", "--input") and words[:1] == ["api"]:
            method = method or "POST"
            n += 0 if eq else 1
        elif flag in GH_VALUE_FLAGS:
            value = inline if eq else (rest[n + 1] if n + 1 < len(rest) else "")
            if flag in ("-H", "--head") and words[:2] in (["pr", "create"], ["pr", "new"]):
                head = value
            elif flag in ("-R", "--repo"):
                repo = value
            n += 0 if eq else 1
        elif not w.startswith("-"):
            words.append(w)
        n += 1
    if words[:2] in (["pr", "create"], ["pr", "new"]):
        return ("create", head or "", repo)
    if words[:2] == ["pr", "ready"]:
        if len(words) > 2:
            return ("unverifiable", f"`gh pr ready {words[2]}` names a pull request whose head Groundwork does not "
                    "match to the reviewed commit; run `gh pr ready` with no argument on the reviewed branch.", "")
        return ("ready", "", repo)
    if words[:1] == ["api"] and len(words) > 1 and re.search(r"/pulls/?$", words[1]) and method == "POST":
        return ("unverifiable", PR_API_UNVERIFIABLE, "")
    if words[:1] and words[0] not in GH_COMMANDS and any(re.search(r"\bpr\b|pull", w) for w in rest):
        return ("unparseable", "", "")
    return None


def shell_edit_targets(seg: dict, argv: list[str], cwd: str) -> list[str]:
    """Paths a shell segment writes (redirects, tee/cp/mv/install/ln destinations, sed/perl -i files), resolved
    against cwd. A writer with unknown targets (tar, unzip, rsync, git tree writers) writes the working directory."""
    a = unwrap_run(argv)
    name, args = (os.path.basename(a[0]), a[1:]) if a else ("", [])
    words = _words(args)
    out = [t for t in seg.get("targets", []) if t not in DEV_SINKS and not t.startswith("&")]
    if name in ("tee", "cp", "mv", "install", "ln", "touch", "mkdir", "rm", "rmdir", "truncate"):
        out += words if name in ("tee", "touch", "mkdir", "rm", "rmdir", "truncate") else words[-1:]
    elif name in ("sed", "perl") and any(IN_PLACE_RE.match(x) for x in args):
        out += words[1:] if name == "sed" else words
    elif name in FILE_WRITERS or (name == "git" and _git_words(a)[:1] and _git_words(a)[0] in GIT_TREE_WRITERS
                                  and _git_words(a)[1:2] not in (["list"], ["show"])):
        out.append(".")
    return [os.path.normpath(os.path.join(cwd, os.path.expanduser(p))) for p in out if p]


def covered_operations(tool: str, ti: dict, cwd: str) -> list[tuple[str, str, list[str], str]]:
    """(class, path in the repository, unused, revision) for each covered operation of one tool call."""
    ops = []
    if tool in FILE_TOOLS:
        path = str(ti.get("file_path") or ti.get("notebook_path") or "")
        if path:
            ops.append(("edit", path if os.path.isabs(path) else os.path.join(cwd, path), [], ""))
        return ops
    if MCP_PR_RE.match(tool):
        return [("pr", cwd, [], ("unverifiable", PR_MCP_UNVERIFIABLE, ""))]
    if tool not in COMMAND_TOOLS or not isinstance(ti.get("command"), str):
        return ops
    segs = split_segments(ti["command"])
    if segs is None:
        return ops
    dirs = [cwd]
    for s, argv, label in checked_segments(segs, cwd):
        here = dirs[-1]
        route = pr_route(argv)
        gw = _git_words(argv)
        if route:
            ops.append(("pr", _git_dir_flag(argv, here), [], route))
        elif gw[:1] == ["commit"]:
            ops.append(("commit", _git_dir_flag(argv, here), [], ""))
        elif gw[:1] == ["push"]:
            ops.append(("push", _git_dir_flag(argv, here), argv, ""))  # this push's own argv (push_check)
        if label and not route:
            cls = label_class(label)
            if cls:
                ops.append((cls, here, [], ""))
        for p in shell_edit_targets(s, argv, here):
            ops.append(("edit", p, [], ""))
        target = _cd_target(argv)
        if target:
            dirs.append(os.path.normpath(os.path.join(here, os.path.expanduser(target))))
    return ops


def _in_change(path: str, root: str, task: dict) -> bool:
    change = task.get("change")
    if not change:
        return False
    for base in {root, gt.main_root(root)}:
        if under(path, gt.changes_root(base) / change):
            return True
    return False


def register_first_work(data: dict, ops: list) -> None:
    """The first change of a session whose MATERIAL request is not recorded yet: record the task in the repository
    being changed and refuse the change, since no plan is approved."""
    sid = str(data.get("session_id") or "")
    pending = gt.pending_intake(sid) if ops else None
    if pending is None:
        return
    for _cls, path, _targets, _rev in ops:
        root = gt.repo_root(path)
        if not root and ("$" in path or "`" in path):
            root = gt.repo_root(data.get("cwd") or os.getcwd()) or pending.get("root")
        if not root or (root != pending.get("root") and _throwaway(root)):
            continue
        res = gt.register_pending(root, sid)
        if res and res.get("tasks"):
            deny(registered_note(root, res) + " This change was refused; it can be made once the owner approves the "
                 "plan.")
        return


def registered_note(root: str, res: dict) -> str:
    t = res["tasks"][0]
    return (f"Groundwork approval gate: this is MATERIAL work, now recorded as {t['key']}; its OpenSpec change is "
            f"{gt.plan_rel(root, t)}/ ({res.get('openspec') or 'exists'}). {t['key']} has no plan approval yet: plan "
            f"it in Plan mode and present the plan with ExitPlanMode, naming {t['key']} and including a "
            "## Verification section with the exact commands that prove the change.")


def approval_check(data: dict, ops: list) -> None:
    """Covered writes and operations of the bound task (design revision 3, R3-2): a MATERIAL task waits for the
    owner's plan approval; a STANDARD task reaching a MATERIAL operation class is escalated. Denies with a reason;
    returns when the call is allowed (M0 asks still follow for sensitive operations)."""
    sid, agent_id = str(data.get("session_id") or ""), str(data.get("agent_id") or "")
    for cls, path, _targets, _rev in ops:
        root = gt.repo_root(path)
        if not root and ("$" in path or "`" in path):  # a target that cannot be resolved: the session's own task
            root = gt.repo_root(data.get("cwd") or os.getcwd()) or (
                gt.session_task_elsewhere("", sid, agent_id) or {}).get("_ledger_root")
        if not root:
            continue  # outside every repository: not repository work
        task = gt.bound_task(root, sid, agent_id)
        troot = root  # where the task is recorded
        if agent_id and (task is None or not gt.agent_record(task, agent_id)):
            own = gt.session_task_elsewhere(root, "", agent_id)  # an agent acts only under its own task
            if own is not None:
                task, troot = own, own.pop("_ledger_root")
        if task is not None and troot == root and sid not in task.get("sessions", []) and not (
                agent_id and gt.agent_record(task, agent_id)):
            own = gt.session_task_elsewhere(root, sid, agent_id)  # this repository's task is not the session's own
            if own is not None:
                task, troot = own, own.pop("_ledger_root")
        if task is None:
            if agent_id and any(t.get("tier") == gt.MATERIAL for t in gt.open_tasks(root)):
                deny(f"Groundwork approval gate: this subagent is not bound to any task, and {repo_label(root)} has "
                     "an open MATERIAL task; delegated work runs inside the dispatching session's task.")
            # A session whose task closed resolves no task (bound_task). While a MATERIAL task is open in this
            # worktree its covered operations are denied; otherwise housekeeping of the finished task (archive,
            # commit, push, pull) passes as in rc.1. Another worktree's tasks never count.
            owner = gt.session_owner(root, sid)
            if owner is not None and not gt.is_open(owner) and not (cls == "edit" and _in_change(path, root, owner)) \
                    and gt.local_material_tasks(root):
                deny(f"Groundwork approval gate: this session finished {owner['key']}, and its approval does not carry "
                     "to new work, nor does another task's. One engineering task per session: start a new session "
                     f"for this work (in a new terminal, cd {shlex.quote(root)} and run claude).")
            task = gt.session_task_elsewhere(root, sid, agent_id)
            if task is None:
                continue
            troot = task.pop("_ledger_root")
        key = task["key"]
        if agent_id:
            agent = gt.agent_record(task, agent_id)
            if agent and agent.get("agent_type") in gt.reviewer_types() and cls != "pr":
                gt.note_agent_write(troot, key, agent_id)
                deny("Groundwork: a reviewer is read-only; this write is refused and recorded against the review.")
        if cls == "edit" and _in_change(path, root, task):
            continue  # the task's own OpenSpec change: planning is never gated
        same_repo = gt.repo_key(root) == gt.repo_key(troot)
        if same_repo and os.path.realpath(root) not in gt.task_worktrees(task):
            if agent_id and gt.agent_record(task, agent_id):
                gt.note_agent_worktree(troot, key, agent_id)  # a worktree first entered by the task's own subagent
            else:
                deny(f"Groundwork approval gate: {root} is not {key}'s worktree; its approval holds only in "
                     f"{', '.join(sorted(gt.task_worktrees(task)))} and in worktrees its own subagents enter.")
        if task.get("tier") == gt.STANDARD:
            if cls in STANDARD_DRIFT:
                gt.escalate(troot, key, f"a {cls} operation needs a plan approval")
                deny(f"Groundwork approval gate: {key} was authorized as a small task by your request; a {cls} "
                     f"operation needs a plan approval. {key} is now MATERIAL: plan it and get the plan approved in "
                     "Plan mode.")
            gt.mark_executing(troot, key)
            continue
        why = gt.approval_problem(troot, task)
        if not why and not same_repo and not (cls in ("edit", "commit") and _throwaway(root)):
            why = gt.repo_problem(task, root)
        if why:
            deny(f"Groundwork approval gate: {why}. Read-only work and the task's own OpenSpec change are not "
                 f"affected; implementation continues after approval. `{gt.task_cli()} status {key}` shows the task.")
        gt.mark_executing(troot, key)


def _throwaway(root: str) -> bool:
    """A scratch repository with no remote: nothing in it can be delivered."""
    temp = [tempfile.gettempdir(), "/tmp", "/private/tmp"]
    return not gt.origin_url(root) and any(under(root, Path(os.path.realpath(t))) for t in temp)


def repo_label(root: str) -> str:
    return gt.repo_name(root) or root


PR_SUPPORTED = ("Open it with `gh pr create` from the task's worktree, on the branch that holds the reviewed commit, "
                "after pushing that branch; Groundwork checks that commit against the recorded checks and review.")


def _slug(value: str) -> str:
    """OWNER/REPO from a gh --repo value (OWNER/REPO, HOST/OWNER/REPO or a URL)."""
    m = re.search(r"([^/:]+/[^/:]+?)(?:\.git)?/?$", value.strip())
    return m.group(1).lower() if m else ""


def pr_revision(root: str, route: tuple) -> str:
    """The commit a `gh pr create`/`gh pr ready` route carries: the requested head branch (or the current branch) of
    this repository, pushed as it is locally. Denies when the requested repository or head is not that commit."""
    kind, head, repo = route
    slug = gt.origin_slug(root).lower()
    if repo and (not slug or _slug(repo) != slug):
        deny(f"Groundwork PR gate: the pull request targets `{repo}`, but this worktree's origin is "
             f"`{slug or 'not set'}`, so its recorded checks and review do not apply to that repository. " +
             PR_SUPPORTED)
    owner, _, branch = head.rpartition(":")
    if owner and (not slug or owner.lower() != slug.split("/")[0]):
        deny(f"Groundwork PR gate: the head `{head}` is a branch of another owner, which Groundwork does not match to "
             "the reviewed commit. " + PR_SUPPORTED)
    if not branch:
        branch = (gt.git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
        if not branch:
            deny("Groundwork PR gate: HEAD is not on a branch, so the pull request's head cannot be matched to the "
                 "reviewed commit. " + PR_SUPPORTED)
    sha = (gt.git(root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}") or "").strip()
    if not sha:
        deny(f"Groundwork PR gate: `{branch}` is not a local branch of this worktree, so the commit the pull request "
             "would carry cannot be checked. " + PR_SUPPORTED)
    ref = f"refs/heads/{branch}"
    if not head:
        remote = (gt.git(root, "config", "--get", f"branch.{branch}.remote") or "").strip()
        if remote and remote != "origin":
            deny(f"Groundwork PR gate: `{branch}` tracks the remote `{remote}`, not origin, so the pull request's head "
                 "cannot be matched to the reviewed commit. " + PR_SUPPORTED)
        ref = (gt.git(root, "config", "--get", f"branch.{branch}.merge") or "").strip() or ref
    remote_sha = remote_head(root, ref)
    if remote_sha is None:
        deny(f"Groundwork PR gate: the branch `{ref}` could not be read from origin, so the commit the pull request "
             "would carry cannot be checked. " + PR_SUPPORTED)
    if remote_sha != sha:
        where = f"at {remote_sha[:12]}" if remote_sha else "missing"
        deny(f"Groundwork PR gate: `{branch}` is at {sha[:12]} locally but {where} on origin (`{ref}`), and the pull "
             "request would carry the remote commit. Push the reviewed commit, then run `gh pr create`.")
    return sha


def remote_head(root: str, ref: str) -> str | None:
    """The commit `ref` names on origin now (`git ls-remote`, no cached refs): "" when origin has no such ref, None
    when origin cannot be read."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", root, "ls-remote", "origin", ref], capture_output=True, text=True,
                           errors="replace", timeout=15, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
    except Exception:
        return None
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if name.strip() == ref:
            return sha.strip()
    return ""


def pr_check(data: dict, ops: list) -> None:
    """No pull request — draft, ready or by API — before the task's checks pass at the commit it carries
    (decision 11)."""
    for index, (cls, path, _targets, route) in enumerate(ops):
        if cls != "pr":
            continue
        if route[0] == "unparseable":
            deny("Groundwork PR gate: this command opens or changes a pull request by a route Groundwork cannot read "
                 "(an HTTP client on the pulls API, or a gh alias/extension). " + PR_SUPPORTED)
        if route[0] == "unverifiable":
            deny(f"Groundwork PR gate: {route[1]} " + PR_SUPPORTED)
        root = gt.repo_root(path)
        if not root:
            continue
        bad = gt.ledger_problems(root)
        if bad:
            deny("Groundwork PR gate: the task ledger has records it cannot trust (" + "; ".join(bad[:3]) +
                 "). Run `groundwork doctor`.")
        task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or ""))
        if task is None:
            ready = [t for t in gt.open_tasks(root) if t.get("status") in (gt.CHECKING, gt.VERIFYING,
                                                                         gt.DOCUMENTING, gt.AWAITING_EXTERNAL)]
            task = ready[0] if len(ready) == 1 else None
        if task is None:
            deny(f"Groundwork PR gate: no Groundwork task records this change in {repo_label(root)}, so its checks "
                 "and review cannot be confirmed. Name the ticket key in a prompt so the task is recorded.")
        chained = any(c == "commit" for c, *_ in ops[:index])
        rev = "HEAD" if chained else pr_revision(root, route)
        fp = gt.commit_fingerprint(root, rev)
        if not fp:
            deny(f"Groundwork PR gate: the fingerprint of {rev} cannot be computed, so the checks cannot be confirmed.")
        problems = gt.checks_problems(root, task, fp=fp)
        why = gt.approval_problem(root, task)
        if why:
            problems.insert(0, why)
        if chained:
            # The pull request is checked against a commit that exists; one created in the same command does not yet.
            tree_fp = gt.fingerprint(root, task)
            tree = gt.checks_problems(root, task, fp=tree_fp)
            deny(f"Groundwork PR gate: this command commits and opens the pull request in one step, so the commit the "
                 "pull request would carry cannot be checked yet. Commit (and push) first, then run `gh pr create` "
                 "as its own command. " + (
                     f"{task['key']}'s checks and review of the working tree (fingerprint {tree_fp}) are current: do "
                     "not re-run the checks or the review." if not tree and not why else
                     f"Before the pull request, {task['key']} still needs:\n" +
                     "\n".join(f"  - {p}" for p in ([why] if why else []) + tree)))
        head_sha = (gt.git(root, "rev-parse", "--verify", "-q", "HEAD^{commit}") or "").strip()
        untracked = None
        if problems and not why and rev in ("HEAD", head_sha):
            tree_fp = gt.fingerprint(root, task)
            untracked = untracked_only(root) if tree_fp != fp else None
            if tree_fp != fp and not gt.checks_problems(root, task, fp=tree_fp):
                # The verified and reviewed change exists only in the working tree: its evidence stays current.
                deny(f"Groundwork PR gate: {task['key']}'s checks and review passed for the working tree (fingerprint "
                     f"{tree_fp}), but commit {rev[:12]} (fingerprint {fp}) does not contain that change yet. " +
                     (f"The difference is only untracked path(s): {_names(untracked)}. If they belong to the change, "
                      "commit (and push) them, then run `gh pr create`; the recorded evidence is current, so do not "
                      "re-run the checks or the review. If they are not part of the change, exclude them locally in "
                      ".git/info/exclude (the fingerprint honours it); that changes the fingerprint, so re-run the "
                      "declared checks and one fresh review." if untracked else
                      "Commit (and push) first, then run `gh pr create`. The recorded evidence is current: do not "
                      "re-run the checks or the review."))
        if problems:
            deny(f"Groundwork PR gate: {task['key']} cannot open a pull request for commit fingerprint {fp} yet:\n" +
                 "\n".join(f"  - {p}" for p in problems) +
                 "\nCommit exactly what was verified and reviewed; the review's Reviewed: must equal that fingerprint." +
                 (f"\nThe working tree differs from the commit only by untracked path(s): {_names(untracked)}. " +
                  UNTRACKED_REMEDY if untracked else ""))


UNTRACKED_REMEDY = ("Either commit them (and push) so the pull request carries them, or, when they are not part of "
                    "the change, exclude them locally in .git/info/exclude (the fingerprint honours it). Then re-run "
                    "the declared checks and one fresh review, and run `gh pr create` again.")


def _names(paths: list[str] | None, limit: int = 8) -> str:
    paths = paths or []
    return ", ".join(paths[:limit]) + (f" (+{len(paths) - limit} more)" if len(paths) > limit else "")


def untracked_only(root: str) -> list[str] | None:
    """The untracked, non-ignored paths when they are the working tree's only difference from HEAD (openspec/ and
    generated caches aside, as in the fingerprint); None when a tracked file differs or git cannot tell."""
    out = gt.git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    if out is None:
        return None
    found = []
    for entry in out.split("\0"):
        if not entry:
            continue
        code, rel = entry[:2], entry[3:]
        if code != "??":
            if rel.startswith("openspec/") or gt._generated(rel):
                continue
            return None
        if not rel.startswith("openspec/") and not gt._generated(rel):
            found.append(rel)
    return found or None


PUSH_VALUE_OPTIONS = {"--repo", "-o", "--push-option", "--receive-pack", "--exec"}


def _remote_slug(root: str, remote: str) -> str:
    """OWNER/REPO a push remote names: a configured remote's URL, or the URL given in its place."""
    url = remote if ("/" in remote or ":" in remote) else (gt.git(root, "config", "--get", f"remote.{remote}.url") or "")
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return m.group(1).lower() if m else ""


def push_targets(argv: list[str], root: str) -> list[tuple[str, str]] | None:
    """(source revision, destination branch) for each branch a `git push` sends to this repository's origin
    repository; [] when it pushes elsewhere or nothing; None when Groundwork cannot read what it pushes."""
    a = unwrap_run(argv)
    args = _git_subcommand_args(a[1:])[1:]
    pos, every, i = [], False, 0
    while i < len(args):
        w = args[i]
        if w == "--":
            pos += args[i + 1:]
            break
        if w.startswith("-"):
            if w in ("--all", "--branches"):
                every = True
            i += 2 if w in PUSH_VALUE_OPTIONS else 1
            continue
        pos.append(w)
        i += 1
    branch = gt.current_branch(root)
    remote = pos[0] if pos else ((gt.git(root, "config", "--get", f"branch.{branch}.pushRemote") or "").strip()
                                 or (gt.git(root, "config", "--get", f"branch.{branch}.remote") or "").strip()
                                 or "origin")
    slug = gt.origin_slug(root).lower()
    if not slug or _remote_slug(root, remote) != slug:
        return []
    specs = pos[1:]
    if every:
        heads = gt.git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads") or ""
        specs += [b for b in heads.split() if b]
    if not specs:
        if not branch or branch == "HEAD":
            return None
        merge = (gt.git(root, "config", "--get", f"branch.{branch}.merge") or "").strip()
        return [("HEAD", merge.removeprefix("refs/heads/") or branch)]
    out = []
    for spec in specs:
        src, sep, dst = spec.lstrip("+").partition(":")
        if sep and not src:
            continue  # a deletion: the forced or deleting push rule handles it
        dst = dst if sep else (branch if src == "HEAD" else src)
        if not dst or dst == "HEAD":
            return None
        out.append((src or "HEAD", dst.removeprefix("refs/heads/")))
    return out


def open_prs(root: str, task: dict) -> list[dict]:
    """The task's recorded PRs in this repository's origin repository that have no merged read-back."""
    slug = gt.origin_slug(root).lower()
    merged = {(r.get("repo"), r.get("number")) for r in task.get("pr_readbacks", []) if r.get("merged_at")}
    return [p for p in task.get("prs", []) if p.get("repo") == slug and (p["repo"], p["number"]) not in merged]


def pushed_prs(root: str, prs: list[dict], dst: str) -> list[dict] | None:
    """The recorded PRs a push to branch `dst` updates: those recorded on that branch, and those whose recorded head
    origin's `dst` holds now (records made before branches were recorded). None when origin cannot be read."""
    hit = [p for p in prs if p.get("branch") == dst]
    if all(p.get("branch") for p in prs):
        return hit
    remote = remote_head(root, f"refs/heads/{dst}")
    if remote is None:
        return None
    return hit + [p for p in prs if not p.get("branch") and remote and p.get("head") == remote]


def push_check(data: dict, ops: list) -> None:
    """New commits reach an open recorded PR only after the task's checks pass and a fresh review exists at the
    pushed commit (OD-B). A push to any other branch, or by a session with no such PR, is unchanged."""
    for index, (cls, path, argv, _rev) in enumerate(ops):
        if cls != "push":
            continue
        root = gt.repo_root(path)
        if not root:
            continue
        task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or ""))
        prs = open_prs(root, task) if task else []
        if not prs:
            continue
        key = task["key"]
        targets = push_targets(argv, root) if argv else None
        if targets is None:
            deny(f"Groundwork PR gate: {key} has an open pull request, and Groundwork cannot read which commit this "
                 "push sends to which branch. Push with an explicit branch (`git push origin <branch>`).")
        for src, dst in targets:
            hit = pushed_prs(root, prs, dst)
            if hit is None:
                deny(f"Groundwork PR gate: origin could not be read, so it is unknown whether this push updates "
                     f"{key}'s open pull request. Retry when origin is reachable.")
            if not hit:
                continue
            names = ", ".join(f"{p['repo']}#{p['number']}" for p in hit)
            if any(c == "commit" for c, *_ in ops[:index]):
                deny(f"Groundwork PR gate: this command commits and pushes to {names} in one step, so the pushed "
                     "commit cannot be checked yet. Commit first, then push as its own command.")
            sha = (gt.git(root, "rev-parse", "--verify", "-q", f"{src}^{{commit}}") or "").strip()
            if not sha:
                deny(f"Groundwork PR gate: `{src}` is not a commit of this worktree, so the push to {names} cannot "
                     "be checked.")
            if all(p.get("head") == sha for p in hit):
                continue  # nothing new reaches the pull request
            fp = gt.commit_fingerprint(root, sha)
            problems = gt.checks_problems(root, task, fp=fp) if fp else ["its fingerprint cannot be computed"]
            why = gt.approval_problem(root, task)
            if why:
                problems.insert(0, why)
            if problems:
                deny(f"Groundwork PR gate: this push adds commit {sha[:12]} (fingerprint {fp}) to {names}, which "
                     f"needs the task's checks and a fresh review at that commit first:\n" +
                     "\n".join(f"  - {p}" for p in problems) +
                     f"\nRun the declared checks, dispatch a fresh groundwork:reviewer with fingerprint {fp}, then "
                     "push again.")


def record_push(data: dict, segs: list) -> str:
    """After a push that origin confirms, the open recorded PRs on the pushed branch move to the pushed commit, so
    DONE needs the read-back of that commit (OD-B)."""
    cwd = data.get("cwd") or os.getcwd()
    notes = []
    for s, argv, _label in checked_segments(segs, cwd):
        if _git_words(argv)[:1] != ["push"]:
            continue
        root = gt.repo_root(_git_dir_flag(argv, cwd))
        task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or "")) if root else None
        prs = open_prs(root, task) if task else []
        for src, dst in (push_targets(argv, root) or []) if prs else []:
            sha = (gt.git(root, "rev-parse", "--verify", "-q", f"{src}^{{commit}}") or "").strip()
            if not sha or remote_head(root, f"refs/heads/{dst}") != sha:
                continue  # origin does not hold the pushed commit: the push failed or was rejected
            for p in prs:
                old = p.get("head", "")
                if p.get("branch") == dst or (not p.get("branch") and old and gt.git(
                        root, "merge-base", "--is-ancestor", old, sha) is not None):
                    if old != sha:
                        gt.update_pr_head(root, task["key"], p["repo"], p["number"], sha, dst)
                        notes.append(f"{task['key']}: {p['repo']}#{p['number']} now carries {sha[:12]}; DONE needs "
                                     "its merged read-back at that commit.")
    return " ".join(notes)


def agent_text_from_transcript(path: str) -> str:
    """The last assistant text in a subagent's own transcript (SubagentStop's agent_transcript_path)."""
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size > 50_000_000:
            return ""
        last = ""
        with p.open(errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                msg = r.get("message") if isinstance(r, dict) else None
                if r.get("type") == "assistant" and isinstance(msg, dict):
                    text = "\n".join(b.get("text", "") for b in msg.get("content", []) if isinstance(b, dict)
                                     and b.get("type") == "text")
                    if text.strip():
                        last = text
        return last
    except OSError:
        return ""


def capture_review(data: dict, text: str, source: str) -> str:
    """Record a subagent's report for the task it is bound to; returns a context note (empty when not a review)."""
    agent_id, agent_type = str(data.get("agent_id") or ""), str(data.get("agent_type") or "")
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    if not agent_id or not root:
        return ""
    task = gt.bound_task(root, "", agent_id)
    if task is None or not text:
        return ""
    agent_type = agent_type or (gt.agent_record(task, agent_id) or {}).get("agent_type", "")
    if agent_type not in gt.reviewer_types() and not parse_review_result(text):
        return ""
    rec = gt.record_subagent_review(root, task["key"], agent_id, agent_type, text, source, parse_review_result)
    if not rec:
        return ""
    key = task["key"]
    if not rec["valid"]:
        return f"[Groundwork] {key}: review by {agent_type} recorded but not valid ({rec['reason']})."
    if (rec["must_fix"] or 0) > 0:
        rounds = gt.review_rounds(gt.load_task(root, key))
        if rounds > gt.MAX_REVIEW_ROUNDS:
            gt.set_blocker(root, key, f"third review with MUST FIX ({rec['must_fix']}); owner decision needed", kind="owner")
            return (f"[Groundwork] {key}: a third review reported MUST FIX; {key} is BLOCKED. Report the findings to "
                    "the owner; do not dispatch another review.")
        gt.advance(root, key)
        return (f"[Groundwork] {key}: review reported {rec['must_fix']} MUST FIX finding(s). Fix them within scope, "
                "rerun only the checks whose result changed, then dispatch one fresh groundwork:reviewer.")
    st = gt.advance(root, key)
    return f"[Groundwork] {key}: verified review recorded (Must-fix 0, fingerprint {rec['fp']}); status {st}."


def on_subagent_start(data: dict) -> None:
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    agent_id = str(data.get("agent_id") or "")
    if not root or not agent_id:
        return
    task = gt.bound_task(root, str(data.get("session_id") or ""))
    if task is None:
        return
    agent_type = str(data.get("agent_type") or "")
    gt.bind_agent(root, task["key"], agent_id, agent_type, str(data.get("session_id") or ""), data.get("cwd") or "")
    if agent_type in gt.reviewer_types():
        fp = gt.fingerprint(root, {})
        packet = gt.write_review_packet(root, task["key"], agent_id, fp)
        add_context("SubagentStart", (
            f"[Groundwork] You review {task['key']} at fingerprint {fp}. "
            + (f"The recorded evidence (diff from the task's base commit, verification runs with exit status, PRs and "
               f"read-backs, first-pass failures, note path) is in {packet}: read it and check it against the "
               "files. " if packet else "")
            + f"End with a REVIEW RESULT block: Verdict: approve|changes-required, Must-fix: N, Reviewed: {fp}."))
    else:
        add_context("SubagentStart", gt.assignment_frame(task))


def take_pending_notes(data: dict) -> None:
    """Move the session-bound task's pending review notes into PENDING (main session only)."""
    if data.get("agent_id"):
        return
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    task = gt.bound_task(root, str(data.get("session_id") or "")) if root else None
    if task and task.get("pending_notes"):
        notes = gt.update_task(root, task["key"], lambda t: t.pop("pending_notes", None) or [])
        if isinstance(notes, list):
            PENDING.extend(notes)


def on_subagent_stop(data: dict) -> None:
    text = str(data.get("last_assistant_message") or "")
    if not text and data.get("agent_transcript_path"):
        text = agent_text_from_transcript(str(data["agent_transcript_path"]))
    note = capture_review(data, text, "SubagentStop")
    agent_id, agent_type = str(data.get("agent_id") or ""), str(data.get("agent_type") or "")
    root = gt.repo_root(data.get("cwd") or os.getcwd()) or ""
    task = gt.bound_task(root, "", agent_id) if root and agent_id else None
    if task and not note and gt.agent_record(task, agent_id) and agent_type not in gt.reviewer_types() \
            and not parse_review_result(text):
        if "HANDOVER RESULT" not in text:
            text = str((gt.agent_record(task, agent_id) or {}).get("handback") or text)
        h = gt.record_handover(root, task["key"], agent_id, agent_type, text)
        note = gt.handover_note(task["key"], h)
    if not note:
        task = None
    if task:  # SubagentStop output cannot carry context to the main session
        gt.update_task(gt.repo_root(data.get("cwd") or os.getcwd()), task["key"],
                       lambda t: t.setdefault("pending_notes", []).append(note))


def on_task_completed(data: dict) -> None:
    """Native task list: a `<KEY>: <checkpoint>` item completes only when the ledger shows the checkpoint satisfied."""
    m = re.match(r"^\s*([A-Z][A-Z0-9]{1,9}-\d{1,7})\s*:\s*(.+)$", str(data.get("task_subject") or ""))
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    if not m or not root:
        return
    task = gt.load_task(root, m.group(1))
    if task is None:
        return
    ok = gt.checkpoint_satisfied(root, task, m.group(2))
    if ok is False:
        print(f"Groundwork: {m.group(1)} checkpoint '{m.group(2)}' is not satisfied in the task ledger "
              f"({gt.task_cli()} status {m.group(1)}).", file=sys.stderr)
        sys.exit(2)
    if ok:
        gt.update_task(root, m.group(1), lambda t: t["checkpoints"].update({m.group(2).strip(): gt.now()}))


def capture_approval(data: dict) -> str:
    """PostToolUse ExitPlanMode in the main session. Native Plan mode runs this event only after the owner approves
    in the dialog; it counts only for the same tool call that PreToolUse saw presented in Plan mode (R3-1), so
    calling ExitPlanMode outside Plan mode, from a subagent or with other text never records an approval."""
    if data.get("agent_id"):
        return ""  # a subagent cannot approve
    resp = data.get("tool_response") if isinstance(data.get("tool_response"), dict) else {}
    if resp.get("isAgent"):
        return ""
    plan = str(resp.get("plan") or (data.get("tool_input") or {}).get("plan") or "")
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    if not plan.strip() or not root:
        return ""
    task, tasks = plan_task(root, plan, str(data.get("session_id") or ""))
    if task is None:
        return ("[Groundwork] plan approved in Plan mode, but it does not name exactly one open MATERIAL task "
                f"({', '.join(t['key'] for t in tasks) or 'none open'}); no approval was recorded. Name the task "
                "key in the plan and present it again.")
    sid, mode = str(data.get("session_id") or ""), str(data.get("permission_mode") or "")
    why = gt.presented_problem(task, str(data.get("tool_use_id") or ""), sid, plan)
    if why is None and mode == "plan":
        why = "the session is still in Plan mode"
    if why:
        gt.update_task(root, task["key"], lambda t: gt.add_history(t, "approval-refused", why))
        return (f"[Groundwork] no approval recorded for {task['key']}: {why}. Only the owner's answer to a plan "
                "presented in Plan mode is an approval.")
    ok, msg = gt.record_approval(root, task["key"], "exit-plan-mode", sid, mode, plan)
    return "[Groundwork] " + msg


def plan_task(root: str, plan: str, sid: str = "") -> tuple[dict | None, list[dict]]:
    """The one open MATERIAL task a plan is for: the task it names, or the only open one, or a task the session has
    just had recorded for this plan."""
    tasks = [t for t in gt.open_tasks(root) if t.get("tier") == gt.MATERIAL]
    named = [t for t in tasks if re.search(r"(?<![A-Za-z0-9-])" + re.escape(t["key"]) + r"(?![0-9])", plan)
             or (t.get("change") and t["change"] in plan)]
    if len(named) == 1:
        return named[0], tasks
    if not named and len(tasks) > 1:
        mine = [t for t in tasks if sid and sid in t.get("sessions", []) and not t.get("approvals")]
        return (mine[0] if len(mine) == 1 else None), tasks
    return (tasks[0] if len(tasks) == 1 and not named else None), tasks


def plan_gate(data: dict) -> None:
    """PreToolUse ExitPlanMode in the main session, before the approval dialog (R3-4): with two or more open MATERIAL
    tasks the plan must name one, so the owner's answer can bind. In Plan mode the plan is recorded as presented;
    that record authorizes nothing, it only lets capture_approval recognise the owner's answer to this call."""
    if data.get("agent_id"):
        return
    plan = str((data.get("tool_input") or {}).get("plan") or "")
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    if not plan.strip() or not root:
        return
    sid = str(data.get("session_id") or "")
    gt.register_pending(root, sid)  # presenting a plan is the session's first work
    task, tasks = plan_task(root, plan, sid)
    if task is None:
        if tasks:
            deny("Groundwork plan check (before the owner is asked): the plan must name exactly one open MATERIAL "
                 f"task key ({', '.join(t['key'] for t in tasks)}). Name it in the plan and call ExitPlanMode again.")
        return
    missing = [r for r in (gt.read_plan(root, task, inherit=False)["outcomes"]["pr_repos"] if task.get("change") else [])
               if r not in gt.plan_repos(plan)]
    if missing:
        deny(f"Groundwork plan check (before the owner is asked): {task['key']}'s change also declares "
             f"{', '.join(missing)}, which the presented plan does not name. Add " +
             ", ".join(f"`- pr: {r}`" for r in missing) + " under ## Outcome and call ExitPlanMode again.")
    if str(data.get("permission_mode") or "") == "plan":
        gt.record_plan_presented(root, task["key"], str(data.get("tool_use_id") or ""),
                                 str(data.get("session_id") or ""), plan)


def _opened_branch(root: str, ti: dict) -> str:
    """The branch the PR gate validated for this route: the requested head branch, or the current branch."""
    for s in split_segments(str(ti.get("command") or "")) or []:
        route = pr_route(s["argv"])
        if route and route[0] in ("create", "ready"):
            return route[1].rpartition(":")[2] or gt.current_branch(root)
    return gt.current_branch(root)


def _opened_head(root: str, ti: dict) -> str:
    """The commit the PR gate validated for this route: the requested head branch, or the current branch."""
    for s in split_segments(str(ti.get("command") or "")) or []:
        route = pr_route(s["argv"])
        if route and route[0] in ("create", "ready"):
            branch = route[1].rpartition(":")[2] or (gt.git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
            return (gt.git(root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}") or "").strip()
    return (gt.git(root, "rev-parse", "HEAD") or "").strip()


def pr_view_target(argv: list[str], trusted: frozenset = frozenset()) -> tuple[str, str] | None:
    """(number or URL, --repo value) for `<trusted gh> pr view <N|URL> ... --json ...`, else None. The program must be
    exactly one of the trusted paths (gt.trusted_gh): never resolved from the command, with no wrapper or variable
    prefix, so a substituted or re-pointed `gh` is never trusted (OD-D)."""
    a = argv
    if len(a) < 3 or a[0] not in trusted or a[1:3] != ["pr", "view"] or "--json" not in " ".join(a):
        return None
    target, repo, n = "", "", 3
    while n < len(a):
        flag, eq, inline = a[n].partition("=")
        if flag in ("--jq", "--template") or re.match(r"^-[^-]*[qt]", a[n]):
            return None  # -q/-t, also attached or in a short cluster: the filter writes the output, not observed
        if flag in ("-R", "--repo", "--json"):
            if flag in ("-R", "--repo"):
                repo = inline if eq else (a[n + 1] if n + 1 < len(a) else "")
            n += 1 if eq else 2
            continue
        if not a[n].startswith("-") and not target:
            target = a[n]
        n += 1
    return (target, repo) if target else None


def capture_pr_readback(data: dict, ti: dict, segs: list) -> str:
    """PostToolUse of `gh pr view N --json number,state,headRefOid,mergedAt,url`: the observed PR state, recorded
    against the PR the task depends on (decision 5). Output that is not that JSON is ignored."""
    if len(segs) != 1 or segs[0]["targets"] or segs[0]["heredocs"]:
        return ""  # the output must be the command's own: one command, no redirect, nothing else writing to stdout
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    trusted = gt.trusted_gh(root)[1] if root else frozenset()
    views = [v for s in segs if (v := pr_view_target(s["argv"], trusted))]
    if len(views) != 1:
        return ""
    task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or "")) if root else None
    resp = data.get("tool_response") if isinstance(data.get("tool_response"), dict) else {}
    try:
        view = json.loads(str(resp.get("stdout") or ""))
    except ValueError:
        return ""
    if task is None or not isinstance(view, dict):
        return ""
    target, repo = views[0]
    m = gt.PR_URL_PARTS.match(target)
    number, repo = (m.group(2), m.group(1)) if m else (target, repo or gt.origin_slug(root))
    if str(view.get("number")) != number:
        return ""
    view = {**view, "repo": repo.lower()}
    note = gt.record_pr_readback(root, task["key"], view)
    if note:
        gt.advance(root, task["key"])
    return f"[Groundwork] {note}." if note else ""


def record_pr(data: dict, ti: dict) -> str:
    resp = data.get("tool_response") if isinstance(data.get("tool_response"), dict) else {}
    out = str(resp.get("stdout") or "") + " " + json.dumps(resp)[:4000]
    url = PR_URL_RE.search(out)
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    if not url or not root:
        return ""
    task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or ""))
    if task is None:
        return ""
    key = task["key"]
    if task.get("tier") == gt.STANDARD and task.get("status") in (gt.APPROVED, gt.EXECUTING):
        if task.get("status") == gt.APPROVED:
            gt.transition(root, key, gt.EXECUTING, "request", "pr")
        gt.transition(root, key, gt.CHECKING, "pull request opened", "pr")
    gt.record_pr_opened(root, key, url.group(0), _opened_head(root, ti), _opened_branch(root, ti))
    moved, problems = gt.transition(root, key, gt.AWAITING_EXTERNAL, "validated pull request", "pr",
                                    external=url.group(0))
    if moved:
        return f"[Groundwork] {key}: pull request recorded ({url.group(0)}); status AWAITING_EXTERNAL."
    gt.update_task(root, key, lambda t: t.setdefault("external", []).append({"ts": gt.now(), "ref": url.group(0)}))
    return f"[Groundwork] {key}: pull request recorded ({url.group(0)})."


def route_directive(prompt: str) -> str:
    """Decision 13: which Groundwork skill the prompt routes to, as a directive line (empty for a general question)."""
    cls = gt.classify(prompt)
    if cls is None:
        # An open-ended improvement request is work whose requirements are unclear: the plan skill clarifies them.
        if re.match(r"^\W*(?:make|improve|enhance|polish|clean up|tidy up)\b", prompt, re.IGNORECASE):
            return "Route: load the groundwork:plan skill (Skill tool) before any other tool."
        return ""
    lower = prompt.lower()
    # "error handling", "error messages" name a topic, not a symptom.
    defect = re.search(r"\b(?:bug|broken|fail(?:s|ed|ing|ure)?|error(?!\s+(?:handling|messages?|codes?|types?))|crash\w*|regress\w*|slow|wrong|unexpected|"
                       r"not working|doesn'?t work|exception|flaky)\b", lower)
    if cls["kind"] == "question":
        # A conceptual question ("how does terraform state locking work?") is answered directly; an investigation
        # names a ticket, a repository artifact, or an investigative verb.
        investigation = cls["keys"] or re.search(
            r"\b(?:investigate|analy[sz]e|compare|audit|review|why (?:is|does|did|are)|find|trace|root cause|"
            r"recommend|this (?:repo|repository|codebase|project|service|module)|our |in the (?:repo|codebase))\b|"
            r"[\w-]+\.(?:py|tf|ya?ml|json|sh|go|ts|js|md)\b", lower)
        if defect and investigation:
            return "Route: load the groundwork:debug skill (Skill tool) before any other tool."
        return "Route: load the groundwork:reason skill (Skill tool) before any other tool." if investigation else ""
    if defect:
        return ("Route: load the groundwork:debug skill (Skill tool) before any other tool; then groundwork:validate "
                "before claiming the fix works.")
    return ("Route: load the groundwork:plan skill (Skill tool) before any other tool; after implementing, load "
            "groundwork:validate before claiming checks passed"
            + ("; dispatch the groundwork:reviewer agent once your own checks pass." if cls.get("tier") == gt.MATERIAL
               else "."))


# ---------------------------------------------------------------------------------------------- events


def on_prompt(data: dict) -> None:
    prompt = str(data.get("prompt") or "")
    sid = str(data.get("session_id") or "")
    directive = route_directive(prompt)
    res = gt.intake(data.get("cwd") or os.getcwd(), prompt, sid, defer=True)
    if not res:
        if directive:
            add_context("UserPromptSubmit", "[Groundwork] " + directive)
        return
    root = res["root"]
    if res["action"] == "refused":
        emit({"decision": "block", "reason": res["reason"]})
    owner = res.get("owner")
    # A session that owns a task is bound to nothing else. An unowned session is bound only when its prompt names
    # one open task with a continuation request (`continue KEY`); naming a key in a question binds nothing.
    named = set(gt.find_keys(prompt))
    resumed = [t for t in res.get("tasks") or [] if t and gt.is_open(t) and t["key"] in named
               and gt.continuation(prompt, t)]
    if sid and not owner and len(resumed) == 1 and sid not in resumed[0].get("sessions", []):
        gt.bind_session(root, resumed[0]["key"], sid)
    lead_line = f"[Groundwork] {directive}\n" if directive else ""
    if res["action"] == "pending":
        add_context("UserPromptSubmit", lead_line + (
            "[Groundwork] this reads as MATERIAL work. Nothing is recorded yet: reading and answering need nothing. "
            "Before the first change (an edit, commit, push or pull request), plan it in Plan mode and present the "
            "plan with ExitPlanMode, with a ## Verification section of exact commands; the task is recorded then."))
    if res["action"] == "created":
        t = res["tasks"][0]
        if t.get("tier") == gt.MATERIAL:
            risk = t.get("risk") or {}
            status = res.get("openspec") or "exists"
            create = "" if status in ("created", "exists") else (
                f" The change was not created ({status}); create it: {gt.openspec_cmd(root, 'new', 'change', t['change'])}.")
            checklist = "\n".join(f"  - {c}" for c in t.get("checklist", []))
            how = "now tracks" if res.get("escalated") else "recorded"
            # The OpenSpec skills behind /opsx:* pass --store <id> when told the work lives in a store ("Store
            # selection" in each SKILL.md); naming the store here is what tells them.
            store = gt.openspec_location(root)[1]
            if store:
                create += (f" This change lives in the OpenSpec store '{store}', outside the repository: pass "
                           f"--store {store} to every openspec command, including the ones /opsx:* runs.")
            add_context("UserPromptSubmit", lead_line + (
                f"[Groundwork] {how} {t['key']} as a MATERIAL task (risk {risk.get('level')}: "
                f"{', '.join(risk.get('categories', []))}). Its OpenSpec change is {gt.plan_rel(root, t)}/ "
                f"({status}).{create}\n"
                f"Present the plan with ExitPlanMode naming {t['key']}, including a ## Verification section with "
                "the exact commands that prove the change (one per line, in backticks); implementation edits are "
                "refused until the owner approves it in Plan mode. After approval, write the OpenSpec change "
                "(proposal, design, specs, tasks; design.md settles the checklist below and repeats the "
                "## Verification commands) and work autonomously: routine corrections and implementation details "
                "need no new approval. A material change to the agreed requirements or a significant new risk goes "
                "back to the owner. Ask the owner only about real open decisions.\n"
                f"To finish: run each verification command on its own, dispatch the groundwork:reviewer agent with "
                f"the fingerprint, record the task note ({gt.task_cli()} note-ref {t['key']} <path>), then run: "
                f"{gt.task_cli()} complete {t['key']}.\n"
                f"Intake checklist:\n{checklist}\n"
                f"Mission, in the owner's words: {gt.clip(t.get('mission'), 400)}"))
        add_context("UserPromptSubmit", lead_line + (
            f"[Groundwork] recorded {t['key']} (STANDARD, authorized by your request while it stays small): plan "
            f"inline, implement and test. A cloud, cluster, data or credential operation needs a plan approval. When "
            f"done: {gt.task_cli()} note-ref {t['key']} <path>, then {gt.task_cli()} complete {t['key']}."))
    tasks = [t for t in res["tasks"] if t]
    if tasks:
        lead = ("[Groundwork] this continues the open task(s) below; no new task was recorded."
                if res.get("suppressed") else "[Groundwork task ledger]")
        add_context("UserPromptSubmit", lead_line + lead + "\n" + "\n".join(gt.render(root, t) for t in tasks))


def config_paths() -> set[str]:
    cdir = gt.claude_dir()
    return {os.path.realpath(str(cdir / n)) for n in ("settings.json", "settings.local.json")}


def plugin_paths() -> list[Path]:
    """The installed Groundwork plugin: its staged copy, its interpreter pin and Claude Code's cache copy of it."""
    cdir = gt.claude_dir()
    return [cdir / "groundwork" / "plugin", cdir / "groundwork" / "PYTHON", cdir / "plugins" / "cache" / "groundwork"]


def check_file(tool: str, path: str, cwd: str) -> None:
    """File tools: the ledger is written only by Groundwork; Groundwork's hooks and settings, project settings and
    credential files need the user's authorization."""
    if not path:
        return
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    if tool in FILE_TOOLS and under(path, gt.tasks_root()):
        deny("Groundwork: the task ledger is written only by Groundwork (it holds the evidence for each task).")
    if tool in FILE_TOOLS and (under(path, gt.claude_dir() / "hooks") or os.path.realpath(path) in config_paths()
                               or any(under(path, b) for b in plugin_paths())
                               or re.search(r"(^|/)\.claude/settings(\.local)?\.json$", path)):
        ask(Finding("this edits Claude Code settings or Groundwork's hooks", facts={
            "where": path, "changes": f"the file, with {tool}", "rule": "it can change what is checked"}))
    if credential_path(path) or credential_path(path.rstrip("/") + "/"):  # also a credential directory (~/.ssh)
        reads = tool in READ_TOOLS
        ask(Finding(f"this {'reads' if reads else 'changes'} a credential file ({os.path.basename(path)})", facts={
            "where": path, "changes": "nothing" if reads else f"the file, with {tool}",
            "undo": "what is read stays in the transcript" if reads else "", "rule": "credentials are confirmed"}))


PROTECTED_TEXT = ("disableAllHooks", "GROUNDWORK_TASK_GATE", "groundwork/tasks")


GH_VALUE_FLAGS = {"-R", "--repo", "-H", "--head", "-B", "--base", "-t", "--title", "-b", "--body", "-F", "--body-file",
                  "-a", "--assignee", "-l", "--label", "-m", "--milestone", "-p", "--project", "-r", "--reviewer",
                  "-T", "--template", "--recover"}


def _bound(data: dict) -> tuple[str, dict] | None:
    root = gt.repo_root(data.get("cwd") or os.getcwd())
    task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or "")) if root else None
    return (root, task) if task else None


def decide(found: Finding, data: dict) -> None:
    """Ask or refuse, as the Finding says."""
    if found.outcome == DENY:
        if found.hint == ops_policy.TERRAFORM_ROUTE and data.get("tool_name") in COMMAND_TOOLS:
            here = _bound(data)
            command = str((data.get("tool_input") or {}).get("command") or "")
            if here and gt.take_exception(here[0], here[1]["key"], command, data.get("cwd") or os.getcwd()):
                ask(found.copy(f"GCP EXCEPTION recorded by the owner, used once: {found}"))
        deny(f"Groundwork: {found}. {found.hint}".rstrip())
    if found.guard:
        here = _bound(data)
        if here:
            deny(f"Groundwork: {found} runs through the guard, which fixes the targets, backs up anything that exists "
                 f"only here and asks once. Prepare it (no prompt): {gt.task_cli()} guard prepare {here[1]['key']} -- "
                 "<the command, on its own>; then run the `guard run` command it prints.")
    if found.outcome is None:
        return
    if found.facts.get("guard"):
        destructive.mark_asked(gt.tasks_root(), found.facts["guard"])
    ask(found)


def check_command(cmd: str, cwd: str, data: dict | None = None) -> None:
    segs = split_segments(cmd)
    if segs is None:
        ask("this command could not be parsed, so Groundwork cannot tell what it does.")
    assigns = _literal_assignments(segs)
    checked = list(checked_segments(segs, cwd))
    for s, argv, _label in checked:
        forms = [s["argv"], unwrap_run(s["argv"]), [_expand_literal(w, assigns) for w in unwrap_run(argv)]]
        if any(_task_cli(a) and "approve" in a[1:4] for a in forms):
            deny("Groundwork: `task approve` records the owner's approval; it runs only in the owner's own terminal. "
                 "Present the plan with ExitPlanMode and wait for the owner's answer.")
        if any(_task_cli(a) and "waive" in a[1:4] for a in forms):
            deny("Groundwork: `task waive` records the owner's waiver of an acceptance test; it runs only in the "
                 "owner's own terminal. Report the open item and its evidence to the owner instead.")
    found = worst([label for _s, _argv, label in checked] + [embedded_sensitive(cmd, segs, cwd)])
    if found:
        decide(found, data or {})
    if _touches_protected(segs, cmd, cwd):
        ask(Finding("this command touches Claude Code settings, Groundwork's hooks or the task ledger", facts={
            "where": str(gt.claude_dir()), "changes": cmd, "rule": "it can change what is checked"}))


SED_PRINT_SCRIPT = re.compile(r"^(?:\d+|\$)(?:,(?:\d+|\$))?p$|^/[^/;{}]*/p$")


def _print_only_sed(argv: list[str]) -> bool:
    """`sed -n '<range>p' FILE...`: prints lines and nothing else (no -i, no w/e command, one print script)."""
    if not argv or os.path.basename(argv[0]) != "sed" or len(argv) < 3:
        return False
    opts = [a for a in argv[1:] if a.startswith("-")]
    rest = [a for a in argv[1:] if not a.startswith("-")]
    return set(opts) <= {"-n", "-E", "-r"} and "-n" in opts and len(rest) >= 2 and bool(SED_PRINT_SCRIPT.match(rest[0]))


PROTECTED_READERS = {"cat", "ls", "grep", "rg", "head", "tail", "jq", "less", "wc", "diff", "stat", "file", "echo",
                     "printf", "test", "[", "realpath", "readlink", "dirname", "basename", "cut", "tr", "comm", "cmp",
                     "md5", "md5sum", "sha1sum", "sha256sum", "shasum", "du", "column", "nl", "date", "pwd", "od", "true"}
PROTECTED_GIT_READS = {"status", "log", "diff", "show", "grep", "commit", "ls-files", "rev-parse", "blame"}
PROTECTED_TEXT_FILES = (".md", ".txt", ".rst")


def _plain_reader(argv: list[str], body: str = "") -> bool:
    """A command that only reads what it names. A form that could write, or run something else, is not one."""
    name, args = (os.path.basename(argv[0]), argv[1:]) if argv else ("", [])
    if name in PROTECTED_READERS or _print_only_sed(argv):
        return True
    if name == "find":
        return not any(a.startswith(("-delete", "-exec", "-ok", "-fprint", "-fls")) for a in args)
    if name == "sort":
        return not any(re.match(r"^-[A-Za-z]*o|^--o|^--c(?!heck)", a) for a in args)
    if name == "uniq":
        return len(_words(args)) <= 1
    if name in ("awk", "gawk", "mawk"):
        return bool(args) and not args[0].startswith("-") and not re.search(r">|\||system|getline|@", args[0])
    if name == "git":
        return _git_words(argv)[:1] != [] and _git_words(argv)[0] in PROTECTED_GIT_READS and not any(
            a.startswith(("--output", "-O", "--open", "-c", "--config", "--exec", "--ext", "--git-dir", "--work-tree"))
            for a in args)
    if re.match(r"^python[\d.]*$", name):
        i = 0
        while i < len(args) and args[i] in ("-I", "-u", "-B", "-E", "-s"):
            i += 1
        if args[i:i + 1] == ["-c"] and len(args) > i + 1:
            return not body and _reads_only(args[i + 1])
        return args[i:] in ([], ["-"]) and bool(body) and _reads_only(body)
    return False


READ_MODULES = {"json", "os", "os.path", "sys", "re", "pathlib", "glob", "collections", "datetime", "time", "hashlib",
                "itertools", "math", "textwrap", "statistics", "string", "csv", "tomllib"}
READ_OS = {"path", "environ", "listdir", "walk", "stat", "getcwd", "scandir", "sep", "getpid", "lstat"}
READ_SYS = {"argv", "stdin", "stdout", "stderr", "exit", "path", "version", "version_info", "executable"}
NOT_READ_ONLY = re.compile(
    r"writ|delete|unlink|remove|rename|replace|rmtree|exec|eval|compile|attr|__|import_|subprocess|popen|spawn|chmod|"
    r"chown|truncate|touch|mkdir|rmdir|link|dir_fd|fdopen|globals|locals|vars\b|\.copy|\.move|builtins|breakpoint|input|"
    r"[(,]\s*\*|\._|\bio\b|fileio|system|codecs|"  # star arguments, and modules reached through another module
    r"\$|`|\\(?![nrt'\"\\dswbDSWB.\[\]()|*+?{}^/-])", re.IGNORECASE)
OPEN_READ = re.compile(r"""\s*\(\s*(?:[^(),]|\([^(),]*\))*(?:,\s*(?:mode\s*=\s*)?['"]r[bt]?['"]\s*)?"""
                       r"""(?:,\s*(?:encoding|errors)\s*=\s*['"][\w-]*['"]\s*)*\)""")


def _reads_only(code: str) -> bool:
    """Inline Python that plainly cannot write: only modules that read, no word that writes, deletes, renames, runs or
    looks something up by name, and every open() in read mode."""
    if NOT_READ_ONLY.search(code):
        return False
    for line in re.split(r"[\n;:]", code):
        line = line.strip()
        if re.match(r"from\b", line):
            m = re.match(r"from\s+([\w.]+)\s+import\s+[\w, ]+$", line)
            if not m or m.group(1) not in READ_MODULES - {"os", "sys"}:
                return False
        elif re.match(r"import\b", line):
            if not re.match(r"import\s+[\w., ]+$", line) or " as " in line or any(
                    m.strip() not in READ_MODULES for m in line[6:].split(",")):
                return False
        elif re.search(r"\bimport\b", line):
            return False
    if any(m.group(1) not in READ_OS for m in re.finditer(r"\bos\b(?:\s*\.\s*(\w+))?", re.sub(
            r"\bimport\s+[\w., ]+", "", code))):
        return False
    if any(m.group(1) not in READ_SYS for m in re.finditer(r"\bsys\b(?:\s*\.\s*(\w+))?", re.sub(
            r"\bimport\s+[\w., ]+", "", code))):
        return False
    for m in re.finditer(r"\bopen\b", code):
        before = code[:m.start()].rstrip()
        if before.endswith("."):  # Path.open(): the first argument is the mode
            if not re.match(r"""\s*\(\s*(?:['"]r[bt]?['"])?\s*\)""", code[m.end():]):
                return False
        elif not OPEN_READ.match(code[m.end():]):
            return False
    return True


def _pure_assignment(argv: list[str]) -> bool:
    """`NAME=value …` with no command, or a `for NAME in …` header: it names a path and does nothing with it. Not a
    variable that is already in the environment, which every later program receives."""
    if argv[:1] == ["for"]:
        return not any("$(" in a or "`" in a for a in argv)
    names = [a.split("=", 1)[0] for a in argv if re.match(r"^[A-Za-z_]\w*=", a)]
    return bool(argv) and len(names) == len(argv) and not any(n in os.environ for n in names) and not any(
        "$(" in a or "`" in a for a in argv)


def _may_run(seg: dict, files: list[str], assigns: dict) -> bool:
    """Whether a segment may run one of the documents that the same command writes: any interpreter or program the
    gate cannot name, or a command that mentions the document and is not a reader, Git or the task CLI."""
    argv = unwrap_run(seg["argv"])
    words = [_expand_literal(w, assigns) for w in argv]
    if not words or _task_cli(words) or (_plain_reader(words) and not words[0].startswith("python")):
        return False
    name = os.path.basename(words[0])
    if "/" in words[0] or "$" in words[0] or "`" in words[0] or name in SHELLS | {"source", ".", "eval", "xargs"} or \
            re.match(r"^(?:python|node|perl|ruby|php|lua|deno|bun|osascript|Rscript)", name):
        return True
    return name not in ("git", "cd", "mkdir") and any(os.path.basename(f) in w for f in files for w in words[1:])


def _cannot_hold(name: str, text: str, expanded: str, held: set[str], others: set[str]) -> bool:
    """A segment that cannot reach a protected path kept in a variable of this command (`held`): it never mentions
    one of those names, and it uses only variables this command assigns itself (not `$_`, `$1`, `${!x}`, `$(…)`)."""
    if name in EXPORTERS | {"read", "xargs", "mapfile", "readarray", "printf", "trap", "unset"}:
        return False
    if set(re.findall(r"[A-Za-z_]\w*", text)) & held:
        return False
    left = re.sub(r"\$\{([A-Za-z]\w*)\}|\$([A-Za-z]\w*)",
                  lambda m: "" if (m.group(1) or m.group(2)) in others else m.group(0), expanded)
    return "$" not in left and "`" not in left


EXPORTERS = {"export", "declare", "typeset", "set", "local", "readonly", "source", ".", "eval"}


def _task_cli(argv: list[str]) -> bool:
    """Groundwork's own task CLI (`groundwork task …`, or python3 running the installed groundwork_tasks.py): it
    writes the ledger only through its own checks, so running it never asks (found in the live run)."""
    if argv[:2] == ["groundwork", "task"]:
        return True
    launcher = str(gt.claude_dir() / "groundwork" / "bin" / "groundwork")
    if len(argv) >= 2 and argv[1] == "task" and os.path.realpath(os.path.expanduser(os.path.expandvars(argv[0]))) \
            == os.path.realpath(launcher):
        return True
    if len(argv) >= 2 and os.path.basename(argv[0]).startswith("python"):
        script = os.path.realpath(os.path.expanduser(os.path.expandvars(argv[1])))
        return script in {os.path.realpath(str(gt.claude_dir() / "hooks" / "groundwork_tasks.py")),
                          os.path.realpath(gt.__file__)}
    return False


def _expand_literal(word: str, assigns: dict) -> str:
    """`$NAME` / `${NAME}` replaced by a literal value assigned in the same command, then the environment and `~`."""
    def value(m):
        v = assigns.get(m.group(1) or m.group(2))
        return v if v is not None else m.group(0)
    word = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)", value, word)
    return os.path.expanduser(os.path.expandvars(word))


def _wrapper_chdir(argv: list[str]) -> str | None:
    """The directory `env -C DIR` / `env --chdir=DIR` (also `-iC DIR`) or `sudo -D DIR` runs its command in."""
    for e, prog in enumerate(os.path.basename(a) for a in argv):
        if prog not in ("env", "sudo"):
            continue
        letter = "C" if prog == "env" else "D"
        for x in range(e + 1, len(argv)):
            t = argv[x]
            if not t.startswith("-") or t == "--":
                break
            if t == "--chdir" and x + 1 < len(argv):
                return argv[x + 1]
            if t.startswith("--chdir="):
                return t.split("=", 1)[1]
            if not t.startswith("--") and letter in t[1:]:
                rest = t[t.index(letter, 1) + 1:]
                return rest or (argv[x + 1] if x + 1 < len(argv) else None)
    return None


def _touches_protected(segs: list[dict], cmd: str, cwd: str, depth: int = 0) -> bool:
    """A command that may change Claude Code settings, Groundwork's hooks or the task ledger: a segment that names
    one of them (in its words, redirect targets or here-document) and is not a plain reader or the task CLI. After
    `cd` into one of them, every later segment counts as naming it. A `cd` is followed from the session's directory
    through earlier `cd`s and literal assignments in the same command (`cd ~ && cd .claude`, `D=~/.claude; cd $D`;
    2026-10-12 security scan, F11). Once a `cd` goes where the gate cannot compute (`cd "$X"`, `cd -`, a glob, or any
    `cd` while CDPATH is set), the shell may be anywhere, so a `cd` whose target names the config directory
    (`.claude`, also as a glob such as `.cl*`) counts as entering it (independent review: `cd "$(echo ~)" && cd
    .claude` was missed). A directory the gate cannot compute also counts as inside when the command names the
    config directory's full path or `~/.claude`. A relative word is resolved against every directory the command may
    be in (`cd ~ && rm .claude/hooks/x`, a session started in the config directory, `env -C`), and `sh -c` / `eval`
    strings are checked the same way (independent review). A segment that only assigns a protected path to a variable
    is not a change; any other segment that uses a variable then counts as naming it, unless it only reads."""
    cdir = str(gt.claude_dir())
    markers = PROTECTED_TEXT + (cdir + "/settings", cdir + "/hooks", cdir + "/groundwork", "~/.claude/settings",
                                "~/.claude/hooks", ".claude/settings", cdir + "/plugins/cache/groundwork",
                                "~/.claude/plugins/cache/groundwork")
    config_name = os.path.basename(cdir.rstrip("/")) or ".claude"
    protected = [os.path.join(cdir, "hooks"), os.path.join(cdir, "groundwork"), str(gt.tasks_root())] + \
        [str(b) for b in plugin_paths()]

    def matches(name: str, part: str) -> bool:
        # bash's `*` and `?` never match a leading dot (independent review: `cd packages/*` is not `.claude`)
        return (part.startswith(".") or not name.startswith(".")) and fnmatch.fnmatchcase(name, part)

    def names_config(word: str) -> bool:
        if "$" in word or "`" in word:
            return config_name in word  # `"$HOME/.claude"`, `"$(echo ~/.claude)"`
        return any(matches(config_name, part) for part in word.split("/") if part)

    def names_protected(word: str) -> bool:
        # `.claude/hooks/x` after a cd the gate cannot follow (a project's own `.claude/commands` is not it)
        parts = [p for p in word.split("/") if p]
        return any(matches(config_name, p) and any(matches(n, q) for n in ("hooks", "groundwork", "settings.json",
                                                                            "settings.local.json"))
                   for p, q in zip(parts, parts[1:])) or \
            any(matches(config_name, a) and matches("plugins", b) and matches("cache", c) and matches("groundwork", d)
                for a, b, c, d in zip(parts, parts[1:], parts[2:], parts[3:]))

    def resolves_protected(word: str, where: list[str]) -> bool:
        # the word, the path after `=` in `of=PATH` / `--target-directory=PATH`, or a value glued to a short option
        # (`cp -t.claude/hooks x`, `tar -C.claude/hooks`; independent review)
        letters = re.match(r"^-([A-Za-z]+)", word)
        glued = [word[p:] for p in range(2, 2 + len(letters.group(1)))] if letters and len(word) > 2 else []
        for w in [word] + ([word.split("=", 1)[1]] if "=" in word else []) + glued:
            w = _expand_literal(w, assigns)
            if not w or w.startswith("-") or "$" in w or "`" in w:
                continue
            for d in where:
                p = os.path.normpath(os.path.join(d, w))
                real = os.path.realpath(p)
                # the config directory itself (`rm -rf .claude`, `mv .claude x`), or a protected path inside it
                if real == os.path.realpath(cdir) or real in config_paths() or any(under(p, Path(b)) for b in protected):
                    return True
                # a glob whose folder is the config directory or a protected one (`rm -rf ../*` from plugins/)
                if any(ch in w for ch in "*?[") and resolves_folder(os.path.dirname(p)):
                    return True
        return False

    def resolves_folder(folder: str) -> bool:
        real = os.path.realpath(folder)
        return real == os.path.realpath(cdir) or any(under(folder, Path(b)) for b in protected)

    bodies = heredoc_bodies(cmd)
    assigns = _literal_assignments(segs)
    counts: dict[str, int] = {}
    for s in segs:
        for tok in s["argv"]:
            m = re.match(r"^([A-Za-z_]\w*)=", tok)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    assigns = {k: v for k, v in assigns.items() if counts.get(k, 0) == 1}  # reassigned: its value here is unknown
    dirs, inside, config_sub = [cwd], False, False
    deferred, piped = False, False
    uses: list[list[str]] = []  # segments that use a variable and do more than read
    earlier = False  # an earlier segment may still use a variable assigned after it
    held: set[str] = set()  # variables assigned a protected path here
    rest: list[tuple[str, str, str]] = []  # (command name, text, text the shell expands) of every other segment
    unknown = bool(os.environ.get("CDPATH")) or "CDPATH" in cmd  # `cd name` may then go anywhere CDPATH lists
    # from another folder of the config directory, a word can reach a protected path in ways the path checks cannot
    # follow: `..` with a pattern or `{a,b}` list mid-path, `$(...)`, xargs, an interpreter string, a new symlink
    # (independent review of the plugins/ fix). Such a command counts as naming it; plain reads there still flow.
    reaches = any(t in cmd for t in ("..", "{", "$", "`", "*", "?", "["))
    for s in segs:
        argv = unwrap_run(s["argv"]) or s["argv"]
        own = _without_runner(s["argv"])
        docs = [bodies[i] for i in s["heredocs"] if i < len(bodies)]
        name = os.path.basename(argv[0]) if argv else ""
        body = "\n".join(docs)
        if docs and name in ("cat", "tee") and (s["literal"] or "$(" not in body and "`" not in body):
            files = [_expand_literal(f, assigns) for f in s["targets"] + (_words(argv[1:]) if name == "tee" else [])]
            if files and all(f.endswith(PROTECTED_TEXT_FILES) for f in files) and s["next"] not in ("|", "|&") and \
                    not any(_may_run(o, files, assigns) for o in segs if o is not s):
                docs = []  # prose written to a document
        text = os.path.expandvars(" ".join(own + s["targets"] + s["inputs"] + docs))
        named = inside or any(m in text for m in markers)
        if argv[:1] in (["cd"], ["pushd"]):
            words = _words(argv[1:])
            raw = words[0] if words else "~"
            target = _expand_literal(raw, assigns) if words else os.path.expanduser("~")
            computed = any(ch in target for ch in "$`*?[") or target == "-"
            if not computed:
                new = [os.path.normpath(os.path.join(d, target)) for d in dirs]
                dirs = list(dict.fromkeys(dirs + new))[-32:]
                # the config directory itself or a protected folder in it; its other folders (plugins/, projects/)
                # are not protected, and words that reach back out of them are checked by resolves_protected
                inside = inside or any(resolves_folder(p) for p in new)
                config_sub = config_sub or any(under(p, Path(cdir)) for p in new)
            if computed or unknown:
                inside = inside or names_config(raw) or names_config(target)
            if computed:
                # the full config path or `~/.claude`, not just its name: a project's own `.claude/` is not it
                inside = inside or cdir in cmd or "~/.claude" in cmd
                unknown = True
            inside = inside or named
            continue
        chdir = _wrapper_chdir(s["argv"])
        where = [os.path.normpath(os.path.join(d, os.path.expanduser(chdir))) for d in dirs] if chdir else dirs
        words = argv[1:] + s["targets"] + s["inputs"]
        named = (named or any(resolves_protected(w, where) for w in words)
                 or (unknown and any(names_protected(w) for w in words)) or (config_sub and reaches))
        if depth < 3 and (name in SHELLS or name == "eval"):
            inner = " ".join(argv[1:]) if name == "eval" else _shell_command_arg(argv[1:])
            if inner:
                inner_segs = split_segments(inner)
                if inner_segs is None:
                    if config_name in inner or any(m in inner for m in markers):
                        return True
                elif any(_touches_protected(inner_segs, inner, d, depth + 1) for d in where[:8]):
                    return True
        resolved = [_expand_literal(w, assigns) for w in argv[:2]] + argv[2:]
        reads = not s["writes"] and (_task_cli(argv) or _task_cli(resolved) or (
            _plain_reader(argv, body) and not (strip_wrappers(s["argv"])[1] and name.startswith("python"))))
        if named and not s["writes"] and _pure_assignment(s["argv"]):
            if not deferred and not earlier:
                uses, rest = [], []  # what ran before cannot hold a path that only this assignment names
            deferred = True
            held |= {a.split("=", 1)[0] for a in (s["argv"][1:2] if s["argv"][0] == "for" else s["argv"])}
            continue
        if named and not reads:
            return True
        # a function, loop, trap, export or sourced file started here still acts after a later assignment
        earlier = earlier or name in EXPORTERS | {"trap", "alias", "shopt", "setopt", "coproc", "read"} or (
            s["next"] == "(" and bool(argv) and not argv[-1].endswith("$")) or bool(
            set(s["argv"]) & (RESERVED_WORDS | {"for", "select", "case", "function"}))
        if not _task_cli(resolved):
            rest.append((name, text, " ".join(own + s["targets"] + s["inputs"]) if s["literal"] and name not in SHELLS else text))
        piped = piped or (named and s["next"] in ("|", "|&"))
        xargs = unwrap_run(_xargs_command(argv[1:])) if name == "xargs" else []
        if not reads and not (xargs and _plain_reader(xargs)):
            if name in ("read", "xargs") and any("$" in t for t in s["inputs"] + ([] if s["literal"] else docs)):
                uses.append(["<<"])  # the variable reaches it as input
            uses.append([name] if xargs or name in EXPORTERS | {"read"} or "$" in text or "`" in text else [])
    heads = {u[0] for u in uses if u}
    if deferred and heads - {"read", "xargs"} and not (
            held and all(_cannot_hold(n, t, x, held, set(counts) - held) for n, t, x in rest)):
        return True
    if piped and ("xargs" in heads or "read" in heads and heads - {"read"}):
        return True
    if depth < 3:
        return any(_touches_protected(split_segments(b) or [], b, cwd, depth + 1) for b in substitutions(cmd) or [])
    return False


def on_pre(data: dict) -> None:
    CALL.clear()
    CALL.update(data)
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cwd = data.get("cwd") or os.getcwd()
    if tool == "SubagentHandback":
        message = str(ti.get("message") or "")
        capture_review(data, message, "SubagentHandback")  # captured even if delivery fails
        agent, root = str(data.get("agent_id") or ""), gt.repo_root(cwd)
        task = gt.bound_task(root, "", agent) if root and agent else None
        if task:
            gt.note_handback(root, task["key"], agent, message)
        return
    if tool == "SendMessage":
        root = gt.repo_root(cwd)
        target = str(ti.get("to") or ti.get("recipient") or "")
        if root and gt.is_recorded_reviewer(root, target):
            deny("Groundwork: each review round needs a fresh reviewer; a resumed reviewer's report is not counted. "
                 "Dispatch a fresh groundwork:reviewer for the next round instead of messaging this one.")
        message = ti.get("message")
        if root and target and gt.stopped_agent(root, target) and not (
                isinstance(message, str) and gt.FOLLOW_UP.match(message)):
            deny(f"Groundwork: agent {target} has finished and handed over. Resume it only for a real follow-up: start "
                 "the message with 'Follow-up: <reason>'; for new work dispatch a fresh agent.")
        return
    agent_note = ""
    if tool in ("Agent", "Task") and not data.get("agent_id"):
        root = gt.repo_root(cwd)
        task = gt.bound_task(root, str(data.get("session_id") or "")) if root else None
        if task and task.get("tier") == gt.MATERIAL:
            try:
                agent_note = gt.assign_step(root, task, str(ti.get("prompt") or ""),
                                            str(ti.get("subagent_type") or "general-purpose"))
            except Exception as exc:
                agent_note = f"the step assignment was not recorded ({type(exc).__name__})"
    if tool == "ExitPlanMode":
        try:
            plan_gate(data)
        except SystemExit:
            raise
        except Exception as exc:
            print(f"groundwork_task_gate: plan check failed ({type(exc).__name__}); the approval is checked again "
                  "when recorded", file=sys.stderr)
        return
    try:
        if tool not in READ_TOOLS:
            ops = covered_operations(tool, ti, cwd)
            register_first_work(data, ops)
            try:
                pr_check(data, ops)
                push_check(data, ops)
            except SystemExit:
                raise
            except Exception as exc:
                pr_check_failed(exc)
            approval_check(data, ops)
        found = ops_policy.mcp_tool(tool)
        if found and not MCP_PR_RE.match(tool):
            decide(found, data)
        if tool in FILE_TOOLS or tool in READ_TOOLS:
            check_file(tool, str(ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ""), cwd)
        elif tool in COMMAND_TOOLS and isinstance(ti.get("command"), str):
            check_command(ti["command"], cwd, data)
        elif tool == "PowerShell" and isinstance(ti.get("command"), str):
            ask("PowerShell commands are not parsed, so Groundwork cannot tell what this one does.")
        if agent_note:
            add_context("PreToolUse", f"[Groundwork] {agent_note}")
    except SystemExit:
        raise
    except Exception as exc:
        if MCP_PR_RE.match(tool) or PR_ATTEMPT_RE.search(str(ti.get("command") or "")):
            pr_check_failed(exc)
        ask(f"an internal error stopped the check of this call ({type(exc).__name__}); confirm it yourself.")


PR_ATTEMPT_RE = re.compile(r"\bgh\b.*\b(?:pr|api)\b|/pulls\b", re.DOTALL)


def pr_check_failed(exc: Exception) -> None:
    deny(f"Groundwork PR gate: the pull request check failed ({type(exc).__name__}), so the pull request is refused "
         f"rather than left to a prompt. Run `{gt.task_cli()} status` and `groundwork doctor`, then retry. " +
         PR_SUPPORTED)


CREDENTIAL_FILE_READERS = {"cat", "less", "more", "head", "tail", "grep", "rg", "jq", "yq", "wc", "diff", "stat",
                            "file", "source", "."}


def _credential_read(label: str) -> bool:
    """Reading a credential file changes nothing, so it is not an operation; credential commands (creating a
    secret, an access key, logging in) are (found by review)."""
    m = re.match(r"credential access \(a credential file, via (\S+)\)$", label)
    return bool(m and m.group(1) in CREDENTIAL_FILE_READERS)


def _affects_evidence(found: Finding, root: str) -> bool:
    """An external operation, or a local one that reaches this repository or an unknown place."""
    return found.effect == EXTERNAL or (found.effect == LOCAL and (
        not found.paths or any(under(p, Path(root)) or under(root, Path(p)) for p in found.paths)))


def on_waiting(data: dict) -> None:
    """PermissionRequest: a prompt is on the owner's screen. Recorded for the tracker; never answered here."""
    sid, tool = str(data.get("session_id") or ""), str(data.get("tool_name") or "a tool")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    what = str(ti.get("command") or ti.get("file_path") or ("approve the plan" if tool == "ExitPlanMode" else ""))
    if sid and data.get("tool_name") and tool != "AskUserQuestion":
        gt.set_waiting(sid, str(data.get("agent_id") or ""), f"{tool}: {what}" if what else tool)


def on_denied(data: dict) -> None:
    """PermissionDenied: kept in the task's history, nothing else."""
    here = _bound(data)
    if here:
        ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
        what = gt.redact(f"{data.get('tool_name')}: {ti.get('command') or ti.get('file_path') or ''}")
        gt.update_task(here[0], here[1]["key"], lambda t: gt.add_history(t, "permission-denied", gt.clip(what, 200)))


def on_post(data: dict) -> None:
    tool = str(data.get("tool_name") or "")
    event = str(data.get("hook_event_name") or "PostToolUse")
    if event == "PostToolUse" and tool == "ExitPlanMode":
        note = capture_approval(data)
        if note:
            add_context(event, note)
        return
    if event == "PostToolUse" and tool == "SubagentHandback":
        note = capture_review(data, str((data.get("tool_input") or {}).get("message") or ""), "SubagentHandback")
        if note:
            add_context(event, note)
        return
    if event == "PostToolUse" and tool == "Skill":
        root = gt.repo_root(data.get("cwd") or os.getcwd())
        task = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or "")) if root else None
        skill = str((data.get("tool_input") or {}).get("skill") or "")
        if task and skill:
            gt.record_routing(root, task["key"], skill)
        return
    if event == "PostToolUse" and MCP_PR_RE.match(tool):
        note = record_pr(data, {})
        if note:
            add_context(event, note)
        return
    if tool not in COMMAND_TOOLS:
        return
    cwd = data.get("cwd") or os.getcwd()
    root = gt.repo_root(cwd)
    if not root:
        return
    tasks = gt.open_tasks(root)
    if not tasks:
        return
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    notes = []
    if isinstance(ti.get("command"), str):
        segs = split_segments(ti["command"]) or []
        resp = data.get("tool_response") if isinstance(data.get("tool_response"), dict) else {}
        ok = event == "PostToolUse" and not resp.get("interrupted")
        detail = str(data.get("error") or "").splitlines()[0] if not ok and data.get("error") else ""
        # A background command has only started when this fires: never evidence of a verification result.
        evidence = tool == "Bash" and not ti.get("run_in_background")
        # Evidence is recorded in the order the command ran it, so a verification counts only when it ran after the
        # last sensitive operation; a sensitive command that is itself a declared verification (`psql …`, `ssh …`)
        # is not an operation, and reading credentials changes nothing (found by independent review).
        # Verification evidence belongs to the task this session or agent is bound to, never to another task that
        # declares the same command (owner safeguard 1); sensitive operations invalidate every task's evidence.
        bound = gt.bound_task(root, str(data.get("session_id") or ""), str(data.get("agent_id") or ""))
        vtasks = [bound] if bound else []
        repo = gt.scope_repo(root)
        read = {t["key"]: (gt.read_plan(root, t) if t.get("change") else None) for t in vtasks}
        plans = {k: (gt.declared_commands(p, repo) if evidence and p else []) for k, p in read.items()}
        # A sensitive acceptance command is still an operation (it may change the system): verifications run again
        # after it. Its acceptance result is recorded only by the runner (`groundwork task check KEY -- CMD`).
        declared = [toks for v in {v for vs in plans.values() for v in vs} if (toks := _norm_tokens(v))]
        events = []
        for t in vtasks:
            for v in plans[t["key"]]:
                status, k = verification_match(segs, v)
                if status == "counted" and not ok and (segs[k]["prev"] == "&&" or k + 1 < len(segs)):
                    # a failing `&&` chain shows that one of its commands failed, not which one (OD-A)
                    events.append((k, 1, t, v, None))
                elif status == "counted":
                    events.append((k, 1, t, v))
                elif status == "unknown":
                    events.append((k, 1, t, v, None))
                elif status == "masked":
                    notes.append(f"{t['key']}: `{v}` ran with extra arguments, piped or chained, so it does not count "
                                 "as the declared verification. Run it exactly as declared, on its own.")
        for k, (seg, argv, label) in enumerate(checked_segments(segs, cwd)):
            if label and _affects_evidence(label, root) and _without_runner(seg["argv"]) not in declared:
                events.append((k, 0, None, " ".join(argv), label.effect == EXTERNAL))
        ops = 0
        touched = set()
        for _k, _order, t, what, *unknown in sorted(events, key=lambda e: (e[0], e[1])):
            if t is not None and unknown:  # for an operation, `unknown` holds whether it is external only
                gt.record_verification(root, t["key"], what, None, "compound command")
                notes.append(f"{t['key']}: `{what}` ran inside a compound command, so its own result is unknown and "
                             f"it does not count. Run it as `{gt.task_cli()} check {t['key']} -- {what}` (any pipe "
                             "after it is fine) or on its own.")
                continue
            if t is not None:
                fails = gt.record_verification(root, t["key"], what, ok, detail)
                touched.add(t["key"])
                note = f"{t['key']}: verification `{what}` recorded as {'PASSED' if ok else 'FAILED'}."
                if not ok and fails >= 3:
                    note += (f" This check has now failed after two fix attempts: stop, and record the blocker "
                             f"({gt.task_cli()} block {t['key']} \"<what fails and why>\").")
                elif not ok:
                    note += " Diagnose and fix it within the approved scope, then rerun this check."
                notes.append(note)
                continue
            for task in tasks:  # every operation is recorded; only the first three are reported
                if task.get("tier") == gt.MATERIAL:
                    gt.record_operation(root, task["key"], what, bool(unknown and unknown[0]))
            ops += 1
            if ops <= 3:
                notes.append(f"sensitive operation recorded (`{gt.clip(what, 80)}`); verification counts only after it.")
        for key in touched:
            gt.advance(root, key)
        if ok and any(pr_route(s["argv"]) for s in segs):
            note = record_pr(data, ti)
            if note:
                notes.append(note[len("[Groundwork] "):])
        if ok and evidence and any(_git_words(s["argv"])[:1] == ["push"] for s in segs):
            note = record_push(data, segs)
            if note:
                notes.append(note)
        if ok and evidence:
            note = capture_pr_readback(data, ti, segs)
            if note:
                notes.append(note[len("[Groundwork] "):])
        if ok and "archive" in ti["command"]:
            # Native archive (openspec archive, or the /opsx:archive move into openspec/changes/archive/) completes
            # the task when its evidence is in place.
            for t in tasks:
                if t.get("change") and gt.is_archived(root, t):
                    done, msg = gt.complete(root, t["key"])
                    notes.append(f"{t['key']}: change archived; " + (msg.splitlines()[0] if done else
                                 "not complete yet — " + "; ".join(m.strip(" -") for m in msg.splitlines()[1:3])))
    if notes:
        add_context(event, "[Groundwork] " + " ".join(notes))


def main() -> None:
    if os.environ.get("GROUNDWORK_TASK_GATE", "").lower() == "off":
        sys.exit(0)
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError
    except Exception:
        sys.exit(0)
    event = data.get("hook_event_name")
    if event != "PermissionRequest":
        try:
            gt.clear_waiting(str(data.get("session_id") or ""), str(data.get("agent_id") or ""))
        except Exception:
            pass  # only the tracker's note
    try:
        if event == "UserPromptSubmit":
            on_prompt(data)
        elif event == "PermissionRequest":
            on_waiting(data)
        elif event == "PermissionDenied":
            on_denied(data)
        elif event == "PreToolUse":
            on_pre(data)  # asks the user itself on an internal error
        elif event in ("PostToolUse", "PostToolUseFailure"):
            take_pending_notes(data)
            on_post(data)
            if PENDING:
                add_context(event, PENDING.pop())
        elif event == "SubagentStart":
            on_subagent_start(data)
        elif event == "SubagentStop":
            on_subagent_stop(data)
        elif event == "TaskCompleted":
            on_task_completed(data)
    except SystemExit:
        raise
    except Exception as exc:
        if event == "PreToolUse":
            raise  # the hook fails and its onFailure "block" stops the call
        print(f"Groundwork task gate: {event} handling failed ({type(exc).__name__}: {exc})", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
