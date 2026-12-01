#!/usr/bin/env python3
"""Groundwork task hook — native OpenSpec stays the workflow; this adds tracking, evidence and authorization
(openspec/changes/add-task-lifecycle-gate/).

  UserPromptSubmit     automatic, lightweight task intake (groundwork_tasks.intake): engineering prompts are
                       recorded; MATERIAL work gets its OpenSpec change and plain guidance; known keys get status
  PreToolUse           sensitive actions — cloud, cluster, production or data changes, deletes outside the working
                       tree, discarding Git history or work, credential access, elevated privileges, Groundwork's own
                       hooks and settings, commands that cannot be checked — return Claude Code's native "ask", so
                       the user authorizes them in the normal permission prompt. Everything else is untouched.
  PostToolUse          evidence for open tasks: declared verification commands, review results, sensitive
  PostToolUseFailure   operations, and completion when the change is archived natively

No approval codes, no scope gate: plans and implementation can be revised at any time. Fail-open: an unreadable
input or a missing module never blocks work; an internal error while checking a command asks the user.
Kill switch: GROUNDWORK_TASK_GATE=off in settings.json env.

Not a sandbox (docs/TASK-LIFECYCLE.md): programs such as Python are not inspected; shell commands and scripts run
directly are.
"""
import fnmatch
import glob as globmod
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import groundwork_tasks as gt
except Exception:  # partial install: fail open
    sys.exit(0)
try:
    import groundwork_backup as gb
except Exception:  # without the backup module, gated actions still ask and say no backup was taken
    gb = None
try:
    import groundwork_scope as gsc
except Exception:  # without it, every stop asks and nothing is approved for the session
    gsc = None
try:
    import groundwork_targets as gtg
except Exception:  # without the target module, cloud and cluster changes are stopped as before
    gtg = None
try:
    from require_material_review import is_review_call, parse_review_result  # reused, not copied
except Exception:
    pr_review_problem = None

    def is_review_call(name, tool_input):
        target = " ".join(str((tool_input or {}).get(f, "") or "") for f in ("subagent_type", "name"))
        return name in ("Agent", "Task") and re.search(r"(?<![a-zA-Z])review", target, re.I) is not None

    def parse_review_result(text):
        return {}
else:
    try:
        from require_material_review import pr_review_problem
    except Exception:
        pr_review_problem = None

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
GCLOUD_WRITE = {"create", "delete", "update", "patch", "set", "deploy", "start", "stop", "reset", "resize", "ssh",
                "scp", "import", "export", "move", "apply", "enable", "disable", "attach-disk", "detach-disk",
                "rollback", "undelete", "suspend", "resume", "replace", "submit", "run", "execute", "cancel",
                "set-iam-policy", "add-iam-policy-binding", "remove-iam-policy-binding", "print-access-token",
                "activate-service-account", "login", "revoke"}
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


def _prepare_command(cmd: str) -> tuple[str, list[str], list[str], list[bool]] | None:
    """Quote-aware pass before shlex, matching bash where it matters to the gate. Returns (text, here-doc bodies,
    command-substitution bodies, whether each here-document delimiter is quoted); the substitutions are what bash
    would run (see substitutions()).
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
    out, i, n, boundary, heredocs, bodies, subs, quoted_docs = [], 0, len(cmd), True, [], [], [], []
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
                out.append("<< " + HEREDOC_MARK + _encode(found[0]) + " ")  # body taken out below; `-` no longer matters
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
                quoted_docs.append(quoted)
                if not quoted and not _expansions(bodies[-1], subs):  # unquoted delimiter: the body is expanded
                    return None
            heredocs = []
        else:
            out.append(c)
            i, boundary = i + 1, c in COMMENT_AFTER
    if heredocs:
        return None
    return "".join(out), bodies, subs, quoted_docs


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
    segments, cur, writes, targets, docs, prev, n_docs, clobbers = [], [], False, [], [], None, 0, []
    opens = 0  # `(` before the next segment: it starts that many subshells; "closes" counts the `)` after one
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in SEPARATORS:
            if cur or writes or docs:
                segments.append({"argv": cur, "writes": writes, "targets": targets, "heredocs": docs, "prev": prev,
                                 "next": tok, "clobbers": clobbers, "opens": opens, "closes": 0})
                opens = 0
                prev = tok
            elif tok != "\n" or prev is None:
                prev = tok
            if tok == "(":
                opens += 1
            elif tok == ")" and segments:
                segments[-1]["closes"] += 1
            cur, writes, targets, docs, clobbers = [], False, [], [], []
        elif REDIRECT_RE.match(tok):
            target = (tokens[i + 1] if i + 1 < len(tokens) else "").translate(_DECODE)
            if tok == "<<" and target.startswith(HEREDOC_MARK):
                docs.append(n_docs)  # index into _prepare_command's bodies
                n_docs += 1
            if (tok.startswith((">", "&>")) or tok == "<>") and not (tok == ">&" and target.isdigit()) \
                    and target not in DEV_SINKS:
                writes = True
                targets.append(target)
                if not tok.endswith(">>"):
                    clobbers.append(target)  # truncated, unlike an append
            i += 1  # skip the redirection target / heredoc delimiter
        elif tok.isdigit() and i + 1 < len(tokens) and REDIRECT_RE.match(tokens[i + 1]):
            pass  # the "2" in "2>&1"
        else:
            cur.append(tok.translate(_DECODE))
        i += 1
    if cur or writes or docs:
        segments.append({"argv": cur, "writes": writes, "targets": targets, "heredocs": docs, "prev": prev,
                         "next": None, "clobbers": clobbers, "opens": opens, "closes": 0})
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


def strip_wrappers(argv: list[str]):
    """Drop env assignments and harmless wrappers. Returns (argv, had_assignments)."""
    i, assigns = 0, False
    while i < len(argv):
        t = argv[i]
        name = os.path.basename(t)
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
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
HELP_CLIS = {"gcloud", "kubectl", "terraform", "tofu", "helm", "aws", "az", "gsutil", "bq", "docker", "oc"}
CLAUDE_READ_ONLY = {("--version",), ("-v",), ("--help",), ("-h",), ("plugin", "list")}
CLAUDE_READ_ONLY_PATH = {("plugin", "validate"), ("plugin", "test")}
CLAUDE_INFO_ONLY = {("--version",), ("-v",), ("--help",), ("-h",)}
CLAUDE_BARE = "a bare `claude` subcommand (a shell function may add options that start a session)"


def _claude_read_only(args: list[str]) -> bool:
    """True for `claude` invocations that start no session (`plugin test` runs a mod's tests, like any test command).
    Subcommands are honoured only for `command claude` or a path: a shell function named claude may add options that
    start a session (`--remote-control plugin list` does). CLAUDE_INFO_ONLY forms exit at once whatever is added."""
    if tuple(args) in CLAUDE_READ_ONLY:
        return True
    return (len(args) == 3 and tuple(args[:2]) in CLAUDE_READ_ONLY_PATH
            and not args[2].startswith("-"))


HELM_VALUE_FLAGS = {"-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-apiserver", "--kube-token",
                    "--kube-as-user", "--kube-as-group", "--kube-ca-file", "--registry-config", "--repository-config",
                    "--repository-cache", "--burst-limit", "--qps", "--kube-tls-server-name"}


def _helm_subcommand(args: list[str]) -> str:
    """helm's subcommand after its global flags (`helm -n prod uninstall web` is `uninstall`)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in HELM_VALUE_FLAGS else 1
    return args[i] if i < len(args) else ""


def segment_sensitive(argv: list[str], cwd: str, depth: int = 0, base: str | None = None) -> str | None:
    """A label when the command needs the user's authorization: it changes cloud, cluster, production or data
    systems, deletes outside the working tree, discards Git history or work, handles credentials, runs with elevated
    privileges, or runs commands Groundwork cannot see; else None."""
    if argv and os.path.basename(argv[0]) == "command" and argv[1:2] in (["-v"], ["-V"]):
        return None  # `command -v sudo` only looks the command up (found by review)
    unwrapped = unwrap_run(argv)
    for w in argv[:len(argv) - len(unwrapped) + 1] if argv else []:  # the wrapper chain and the command itself
        if os.path.basename(w) in ELEVATORS:
            return f"a command run with elevated privileges ({os.path.basename(w)})"
    direct = len(argv) > len(unwrapped) and os.path.basename(argv[len(argv) - len(unwrapped) - 1]) == "command" \
        or bool(unwrapped and "/" in unwrapped[0])  # not a shell function or alias of the same name
    argv = unwrapped
    if not argv:
        return None
    name, args = os.path.basename(argv[0]), argv[1:]
    words = _words(args)
    found = _credential_access(name, words, args)
    if found:
        return found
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
        if (direct or tuple(args) in CLAUDE_INFO_ONLY) and _claude_read_only(args):
            return None
        if _claude_read_only(args):
            return CLAUDE_BARE
        return "a nested Claude Code session"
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
                    return f"{found} (run by find {flag})"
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
    own = args[:args.index("--")] if "--" in args else args  # after `--` the words belong to another program
    if name in HELP_CLIS and (any(a in ("--help", "-help") for a in own) or own[:1] == ["help"]
                              or (name == "aws" and len(own) >= 2 and own[-1] == "help" and not own[-2].startswith("-"))):
        return None  # these CLIs print help and change nothing (`gcloud compute instances create --help`; live run)
    if name == "gcloud" and any(w in GCLOUD_WRITE or w.startswith(("add-", "remove-", "set-")) for w in words):
        return "a gcloud mutation"
    if name == "kubectl" and any(w in KUBECTL_WRITE for w in words):
        return "a kubectl mutation"
    if name in ("terraform", "tofu"):
        sub = words[0] if words else ""
        if sub in ("apply", "destroy", "import", "taint", "untaint", "force-unlock") or \
                (sub == "state" and words[1:2] and words[1] in ("rm", "mv", "push", "replace-provider")) or \
                (sub == "workspace" and words[1:2] and words[1] in ("delete", "new")):
            return f"{name} {sub}"
    if name == "helm":
        changes = ("install", "upgrade", "uninstall", "delete", "rollback")
        sub = _helm_subcommand(args)
        if sub in changes or any(w in changes for w in words):  # any position: an unknown value flag fails closed
            return f"helm {sub if sub in changes else next(w for w in words if w in changes)}"
    if name == "aws" and len(words) >= 2:
        if words[0] == "s3":
            if words[1] in ("cp", "mv", "rm", "sync", "mb", "rb"):
                return f"aws s3 {words[1]}"
        elif not words[1].startswith(("describe", "list", "get", "wait", "help")):
            return f"an aws {words[0]} {words[1]} call"
    if name == "az" and any(w in ("create", "delete", "update", "set", "start", "stop", "restart", "deploy", "purge",
                                  "assign", "remove", "add") for w in words):
        return "an az mutation"
    if name == "gsutil" and words and words[0] in ("rm", "rb", "mb", "cp", "mv", "rsync", "setmeta", "acl", "iam",
                                                   "defacl", "lifecycle"):
        return f"gsutil {words[0]}"
    if name == "bq" and words and words[0] in ("rm", "mk", "load", "insert", "update", "cp", "query"):
        return f"bq {words[0]}"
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
    if sub == "clean" and any(re.match(r"^-[a-zA-Z]*f", a) or a == "--force" for a in args):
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
    forced = any(a in ("-f", "--force") for a in args)
    if words[:2] == ["worktree", "remove"] and forced:
        return "git worktree remove --force (discards that worktree's uncommitted and untracked work)"
    if words[:2] == ["submodule", "deinit"] and forced:
        return "git submodule deinit --force (discards the submodule's uncommitted work)"
    if sub == "gc" and any(a.startswith("--prune=now") or a == "--prune=all" for a in args):
        return "git gc --prune=now (drops unreachable commits for good)"
    if sub == "filter-branch" or (sub == "update-ref" and "-d" in args) or words[:2] == ["reflog", "expire"]:
        return f"git {' '.join(words[:2]) if sub == 'reflog' else sub} (rewrites or drops history)"
    return None


def _script_sensitive(script: str, cwd: str, depth: int, sourced: bool = False, base: str | None = None) -> str | None:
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
    return f"{found} inside {script}" if found else None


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
        label = None
        for d in dirs:
            label = segment_sensitive(argv, d, depth, base)
            if label:
                break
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


def command_sensitive(cmd: str, cwd: str, depth: int = 0, base: str | None = None) -> str | None:
    segs = split_segments(cmd)
    if segs is None:
        return "a command Groundwork could not parse"
    for _s, _argv, label in checked_segments(segs, cwd, depth, base):
        if label:
            return label
    return embedded_sensitive(cmd, segs, cwd, depth)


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


def embedded_sensitive(cmd: str, segs: list[dict], cwd: str, depth: int = 0) -> str | None:
    """Sensitive work that is not a command word of `cmd` itself: a script written and run in the same command, or
    a sensitive command in a here-document fed to something that may run it (`bash /dev/stdin <<EOF`,
    `sudo -s <<EOF`, `while read c; do eval "$c"; done <<EOF`; found by independent review). A body that does not
    parse as commands is treated as text."""
    if _written_and_run(segs):
        return "a script written and run in the same command (it cannot be checked before it runs; write it first, " \
               "then run it in a separate command)"
    subs = substitutions(cmd)
    if subs is None:
        return "an unclosed command substitution"
    if depth >= MAX_DEPTH and (subs or any(s.get("heredocs") for s in segs)):
        return "deeply nested commands"  # only when something nested is left unchecked (found by independent review)
    for body in subs:
        found = command_sensitive(body, cwd, depth + 1)
        if found:
            return f"{found} (in a command substitution)"
    bodies = heredoc_bodies(cmd)
    for s in segs:
        receiver = unwrap_run(s["argv"])
        rname = os.path.basename(receiver[0]) if receiver else ""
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
                        return f"{found} (in a here-document)"
    return None


def _norm_tokens(cmd: str) -> list[str] | None:
    try:
        return shlex.split(cmd)
    except ValueError:
        return None


def verification_status(segs, verify_cmd: str) -> str | None:
    return verification_match(segs, verify_cmd)[0]


def verification_match(segs, verify_cmd: str) -> tuple[str | None, int | None]:
    """'counted' when the declared verification command ran exactly as declared (same words; output redirection
    allowed) and its exit status is the tool's exit status: started at the beginning, after ; or && (not after ||)
    and followed only by && (found by independent review: `cmd && echo PASS || echo FAIL` exits 0 when cmd fails,
    and `cmd -k x` / `--collect-only` are not the declared run). 'masked' when it ran but its status was not
    observable or it ran with extra arguments; else None."""
    toks = _norm_tokens(verify_cmd)
    if not toks:
        return None, None
    found = None
    for k, s in enumerate(segs):
        argv = s["argv"]
        if argv[: len(toks)] != toks:
            continue
        if argv != toks:
            found = "masked"
            continue
        later_ok = all(t["prev"] == "&&" for t in segs[k + 1:])
        if s["prev"] in (None, ";", "&&", "\n") and later_ok and s["next"] in (None, "&&", "\n"):
            return "counted", k
        found = "masked"
    return found, None


def _response_text(resp) -> str:
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        content = resp.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
        return str(resp.get("result") or resp.get("text") or "")
    if isinstance(resp, list):
        return "\n".join(b.get("text", "") for b in resp if isinstance(b, dict))
    return ""


# ---------------------------------------------------------------------------------------------- output


def emit(obj) -> None:
    print(json.dumps(obj))
    sys.exit(0)


HANDBACK = (" Nothing was run. If it is needed, tell the owner what it does and why, and give them the exact command to "
            "run themselves (they can type `! <command>`); continue with the rest of the task.")


CURRENT = {"session": "", "key": "", "command": ""}  # the call being checked, for session approvals and the log


def ask(reason: str, prompt: bool = False, kinds: list[str] | None = None) -> None:
    """Stop the call with the owner's permission prompt; returns (the call goes on to the remaining checks) when every
    kind in `kinds` was already approved for this session. Approving a prompt for approvable kinds approves them for
    the rest of the session (groundwork_scope). GROUNDWORK_STOP=ask: a prompt for every stop, no session approvals;
    GROUNDWORK_STOP=deny: refuse with the reason instead of prompting (except `prompt`). A -p run denies prompts."""
    mode = os.environ.get("GROUNDWORK_STOP", "")
    kinds = [k for k in (kinds or []) if gsc is not None and k in gsc.KINDS] if mode == "" else []
    if kinds and all(gsc.granted(CURRENT["session"], k) for k in kinds):
        gsc.log("allowed", CURRENT["session"], ",".join(kinds), "approved earlier this session: " + reason,
                CURRENT["command"])
        return
    if mode == "deny" and not prompt:
        deny("Groundwork: " + reason + HANDBACK)
    if kinds:
        gsc.add_pending(CURRENT["key"], CURRENT["session"], kinds)
        reason += (" Approving also allows " + "; ".join(gsc.KINDS[k] for k in kinds) +
                   f" for the rest of this session ({gsc.DEFAULT_HOURS} h); later ones run without asking and are logged.")
    if gsc is not None:
        gsc.log("asked", CURRENT["session"], ",".join(kinds) or None, reason, CURRENT["command"])
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                 "permissionDecisionReason": "Groundwork: " + reason}})


def deny(reason: str) -> None:
    if gsc is not None:
        gsc.log("refused", CURRENT["session"], None, reason, CURRENT["command"])
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                 "permissionDecisionReason": reason}})


LABEL_KINDS = (("credential access", "credentials"), ("nested Claude Code session", "claude-session"),
               ("remote execution", "remote"), ("remote copy", "remote"), ("HTTP", "remote"), ("docker", "docker"),
               ("database client", "database"), ("ansible", "ansible"), ("elevated privileges", "sudo"))


def label_kind(label: str) -> str | None:
    """The approvable kind of a gated action, or None when each one asks (irreversible without a backup, …)."""
    return next((kind for text, kind in LABEL_KINDS if text in label), None)


def _grant_kind(label: str, argv: list[str], where: str | None) -> str | None:
    """The kind a session approval may cover for this action. A wrapper (sudo) is approvable only when the command it
    runs would not be stopped by itself: `sudo kubectl delete …` or `sudo git push --force` ask every time."""
    kind = label_kind(label)
    if kind == "sudo":
        core = unwrap_run(argv)
        inner = core[1:] if core and os.path.basename(core[0]) in ELEVATORS else core
        if inner and segment_sensitive(inner, where or os.getcwd()):
            return None
    return kind


def add_context(event: str, text: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def under(path: str, base: Path) -> bool:
    real, b = os.path.realpath(path), os.path.realpath(str(base))
    return real == b or real.startswith(b + os.sep)


# ---------------------------------------------------------------------------------------------- events


def on_prompt(data: dict) -> None:
    if os.environ.get("GROUNDWORK_WORKER") == "1":  # a worker session (War Room role, dispatched step) records no task
        return
    prompt = str(data.get("prompt") or "")
    res = gt.intake(data.get("cwd") or os.getcwd(), prompt, str(data.get("session_id") or ""))
    if not res:
        return
    root = res["root"]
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
            add_context("UserPromptSubmit", (
                f"[Groundwork] {how} {t['key']} as a MATERIAL task (risk {risk.get('level')}: "
                f"{', '.join(risk.get('categories', []))}). Its OpenSpec change is {gt.plan_rel(root, t)}/ "
                f"({status}).{create}\n"
                "Work the native OpenSpec way: plan the change (proposal, design, specs, tasks — /opsx:propose or the "
                "openspec-propose skill), then implement it (/opsx:apply), revising the plan whenever the work needs "
                "it. In design.md, settle the checklist below and add a ## Verification section listing the exact "
                "commands (one per line, in backticks) that prove the change works. Ask the owner only about real open "
                "decisions; otherwise proceed. Sensitive actions (cloud, cluster or production changes, deletes "
                "outside the repository, credential access) ask the owner through Claude Code's permission prompt.\n"
                f"To finish: run each verification command on its own, get an independent review (a foreground "
                f"review subagent ending with a REVIEW RESULT block), then run: {gt.task_cli()} complete {t['key']}. "
                "Archive the change natively when it is done (/opsx:archive or openspec archive).\n"
                f"Intake checklist:\n{checklist}\n"
                f"Mission, in the owner's words: {gt.clip(t.get('mission'), 400)}"))
        add_context("UserPromptSubmit", (
            f"[Groundwork] recorded {t['key']} (STANDARD): plan inline, implement and test. When done: "
            f"{gt.task_cli()} complete {t['key']}."))
    tasks = [t for t in res["tasks"] if t]
    if tasks:
        lead = ("[Groundwork] this continues the open task(s) below; no new task was recorded."
                if res.get("suppressed") else "[Groundwork task ledger]")
        add_context("UserPromptSubmit", lead + "\n" + "\n".join(gt.render(root, t) for t in tasks))


def config_paths() -> set[str]:
    cdir = gt.claude_dir()
    return {os.path.realpath(str(cdir / n)) for n in ("settings.json", "settings.local.json")}


def check_file(tool: str, path: str, cwd: str) -> None:
    """File tools: the ledger is written only by Groundwork; Groundwork's hooks and settings, project settings and
    credential files need the user's authorization."""
    if not path:
        return
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    if tool in FILE_TOOLS and under(path, gt.tasks_root()):
        deny("Groundwork: the task ledger is written only by Groundwork (it holds the evidence for each task).")
    if tool in FILE_TOOLS and gtg is not None and os.path.realpath(path) == os.path.realpath(gtg.registry_path()):
        deny("Groundwork: confirmed cloud targets are recorded only through `groundwork_targets.py confirm`, which asks "
             "the owner.")
    state = gt.claude_dir() / "groundwork"
    if tool in FILE_TOOLS and under(path, state) and not any(under(path, state / d) for d in CLAUDE_WRITABLE_STATE):
        ask("this writes Groundwork's own records (session approvals, pending prompts, the target cache and registry, "
            "the decision log or backups). Whatever writes them can approve itself, so this asks every time and no "
            "scope covers it.")
    if tool in FILE_TOOLS and (under(path, gt.claude_dir() / "hooks") or os.path.realpath(path) in config_paths()
                               or re.search(r"(^|/)\.claude/settings(\.local)?\.json$", path)):
        ask("this edits Claude Code settings or Groundwork's hooks (it can change what is checked).", kinds=["config"])
    if credential_path(path) or credential_path(path.rstrip("/") + "/"):  # also a credential directory (~/.ssh)
        ask(f"this {'reads' if tool in READ_TOOLS else 'changes'} a credential file ({os.path.basename(path)}).",
            kinds=["credentials"])


# Groundwork state Claude maintains itself with file tools (engineering-workflow.md §7): the investigation file and
# task briefs. Everything else under $CLAUDE_CONFIG_DIR/groundwork is written only by Groundwork.
CLAUDE_WRITABLE_STATE = ("investigations", "briefs")
# Groundwork state a command must never write, even with the session's `config` approval: each write asks.
GROUNDWORK_STATE_RE = re.compile(r"groundwork/(?:scopes|cache|backups|targets\.json|stops\.log)")
GROUNDWORK_STATE_PART_RE = re.compile(r"(?<![\w.-])(?:scopes|cache|backups|targets\.json|stops\.log|pending\.json)"
                                      r"(?![\w-])")


def _names_groundwork_state(cmd: str) -> bool:
    """The command may write Groundwork's own records: their path in one piece, or split by a `cd` (`cd …/groundwork
    && echo x > scopes/a.json`), so a `groundwork` directory and a state name anywhere in the command count."""
    return bool(GROUNDWORK_STATE_RE.search(cmd) or (re.search(r"groundwork(?![\w-])", cmd)
                                                    and GROUNDWORK_STATE_PART_RE.search(cmd)))


PLAIN_WRITE_COMMANDS = {"cp", "mv", "tee", "echo", "printf", "sed", "touch", "ln", "mkdir", "rm", "install", "cat",
                        "chmod", "ls", "grep", "head", "tail", "jq", "diff", "true"}


def _plain_protected_write(segs: list[dict], cwd: str = "") -> bool:
    """A shell change to settings or hooks the session's `config` approval may cover: its words (quotes already
    removed) name no Groundwork state, hold no glob, and it changes no directory. Anything else asks every time, so
    quoting, globs or a cd cannot steer a write into Groundwork's own records (fails closed). A command that runs
    inside Groundwork's folder (relative paths land in its records) is never covered either."""
    if cwd and under(cwd, gt.claude_dir() / "groundwork"):
        return False
    for s in segs:
        words = list(s["argv"]) + list(s.get("targets") or [])
        paths = [w for w in words if "/" in w or "." in w] + list(s.get("targets") or [])
        if any("groundwork" in w.lower() for w in words) or \
                any(any(c in w for c in "*?[]{}$`'\"\\") for w in paths):  # path words: no shell can rejoin them
            return False
        core = s["argv"]  # no wrappers either: `env`, `command`, `exec` … can run something else
        if not core or os.path.basename(core[0]) not in PLAIN_WRITE_COMMANDS:
            return False  # only plain file commands: a shell, interpreter or wrapper can hide what it writes
        if _cd_target(s["argv"]) is not None or _wrapper_chdir(s["argv"]) is not None:
            return False
    return True


# Groundwork's own approval and gate scripts: run only in the exact form the gate recognises.
APPROVAL_SCRIPTS_RE = re.compile(r"groundwork_(?:targets|scope|task_gate)\.py")


PROTECTED_TEXT = ("disableAllHooks", "GROUNDWORK_TASK_GATE", "GROUNDWORK_STOP", "groundwork/tasks",
                  "groundwork/targets.json")


GH_VALUE_FLAGS = {"-R", "--repo", "-H", "--head", "-B", "--base", "-t", "--title", "-b", "--body", "-F", "--body-file",
                  "-a", "--assignee", "-l", "--label", "-m", "--milestone", "-p", "--project", "-r", "--reviewer",
                  "-T", "--template", "--recover"}


def _pr_create(argv: list[str]) -> str | None:
    """For a non-draft `gh pr create` (or its alias `gh pr new`): the local revision it publishes (`--head` when it names a local branch, else
    HEAD). For `gh pr edit` that sets the description, where the recorded review lives: HEAD. None for anything else,
    including drafts, which may open before the review."""
    i = next((n for n, w in enumerate(argv) if os.path.basename(w) == "gh"), None)
    if i is None:
        return None
    rest, words, head, draft, body = argv[i + 1:], [], None, False, False
    n = 0
    while n < len(rest):
        w = rest[n]
        flag, _, inline = w.partition("=")
        if w in ("-d", "--draft") or (flag == "--draft" and inline.lower() != "false"):
            draft = True
        elif flag in GH_VALUE_FLAGS:
            value = inline if inline else (rest[n + 1] if n + 1 < len(rest) else "")
            if flag in ("-H", "--head"):
                head = value.split(":", 1)[-1]
            body = body or flag in ("-b", "--body", "-F", "--body-file")
            n += 0 if inline else 1
        elif not w.startswith("-"):
            words.append(w)
        n += 1
    if words[:2] == ["pr", "edit"] and body:
        return "HEAD"
    if words[:2] not in (["pr", "create"], ["pr", "new"]) or draft:  # `new` is gh's built-in alias
        return None
    return head or "HEAD"


def check_pr_review(segs: list[dict], cwd: str, transcript_path: str) -> None:
    """Deny a non-draft `gh pr create`, or a `gh pr edit` of the description, until a reviewer subagent approved
    exactly the commit it publishes."""
    if pr_review_problem is None or not transcript_path:
        return
    dirs = [cwd]
    for s in segs:
        rev = _pr_create(s["argv"])
        if rev:
            for d in dirs:
                root = gt.repo_root(d)
                if not root:
                    continue
                if rev != "HEAD" and not (gt.git(root, "rev-parse", "--verify", "-q", rev) or "").strip():
                    rev = "HEAD"  # a remote-only --head branch: the local HEAD is the best available evidence
                problem = pr_review_problem(transcript_path, root, rev)
                if problem:
                    deny(f"Groundwork review check: this opens or describes a pull request, but {problem}")
        target = _cd_target(s["argv"])
        if target:
            dirs = list(dict.fromkeys(dirs + [os.path.normpath(os.path.join(d, target)) for d in dirs]))[:32]


def _plain(args: list[str]) -> list[str]:
    """Operands: words that are not options, and every word after `--`."""
    if "--" in args:
        i = args.index("--")
        return [a for a in args[:i] if not a.startswith("-")] + args[i + 1:]
    return [a for a in args if not a.startswith("-")]


_rm_targets = _plain


class Unresolved(Exception):
    """A path that comes from a variable or command output, so it cannot be backed up before the command runs."""


TEMP_VAR_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)=\$\(\s*mktemp\b")


def _temp_vars(cmd: str) -> set[str]:
    """Variables the command assigns only from `mktemp`: a later reassignment (`T=$(mktemp) && T=u.txt`) drops one."""
    names = TEMP_VAR_RE.findall(cmd)
    return {v for v in set(names) if len(re.findall(r"(?<![A-Za-z0-9_])" + v + "=", cmd)) == names.count(v)}


class Where:
    """The directory later segments run in, following literal `cd` / `pushd`. A cd inside `( … )`, a pipeline or the
    background ends there; a cd that may not have run (after `||`, after `&&` once that chain ends, into a directory
    that does not exist), `popd`, `cd -` or a computed target leave the directory unknown (None)."""

    def __init__(self, where: str | None):
        self.where, self.cond, self.stack = where, False, []

    def enter(self, s: dict) -> str | None:
        for _ in range(s.get("opens", 0)):
            self.stack.append((self.where, self.cond))
        if self.cond and s.get("prev") != "&&":
            self.where, self.cond = None, False
        return self.where

    def leave(self, s: dict, argv: list[str]) -> None:
        u = unwrap_run(argv)
        name = os.path.basename(u[0]) if u else ""
        piped_in, piped_out = s.get("prev") in ("|", "|&"), s.get("next") in ("|", "|&", "&")
        alone = not piped_in and not piped_out
        target = _cd_target(argv)
        if piped_in and not piped_out and (target is not None or name == "popd"):
            self.where, self.cond = None, False  # zsh runs a pipeline's last command in the current shell
        elif alone and target is not None:
            new = os.path.normpath(os.path.join(self.where, target)) if target and self.where is not None else None
            if new is None or s.get("prev") == "||" or (not os.path.isdir(new) and s.get("next") != "&&"):
                self.where, self.cond = None, False
            else:
                self.where, self.cond = new, self.cond or s.get("prev") == "&&"
        elif alone and name == "popd":
            self.where, self.cond = None, False
        for _ in range(s.get("closes", 0)):
            if self.stack:
                self.where, self.cond = self.stack.pop()


def _backup_assignments(cmd: str, segs: list[dict]) -> dict:
    """Literal assignments for resolving backup paths; a name assigned more than once counts as computed, since which
    value a later word sees depends on its position."""
    assigns = _literal_assignments(segs)
    for k in assigns:
        if len(re.findall(r"(?<![A-Za-z0-9_$])" + k + "=", cmd)) > 1:
            assigns[k] = None
    assigns["__temp__"] = _temp_vars(cmd)
    return assigns


def _segment_dir(argv: list[str], where: str | None) -> str | None:
    """The directory one segment runs in: `env -C DIR` / `sudo -D DIR` move only that command."""
    d = _wrapper_chdir(argv)
    if d is None:
        return where
    if where is None or "$" in d or "`" in d:
        return None
    return os.path.normpath(os.path.join(where, os.path.expanduser(d)))


GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
TARGET_ENV = {"kubectl": ("KUBECONFIG",), "helm": ("KUBECONFIG", "HELM_NAMESPACE", "HELM_KUBECONTEXT", "HELM_DRIVER"),
              "terraform": ("TF_WORKSPACE", "TF_DATA_DIR")}


def _prefix_assignments(argv: list[str]) -> dict[str, str]:
    """NAME=VALUE words before the command itself, including after `env`."""
    lead = argv[:len(argv) - len(unwrap_run(argv))]
    return {m.group(1): m.group(2) for t in lead if (m := re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", t, re.DOTALL))}


def _target_env(name: str, argv: list[str], assigns: dict) -> dict[str, str]:
    """The variables this command sets that choose the cluster, release namespace or Terraform workspace, so the export
    reads the same target the change will hit; raises when one is computed."""
    wanted = lambda k: k in TARGET_ENV[name] or (name == "terraform" and k.startswith("TF_CLI_ARGS"))
    env = {}
    found = {**{k: v for k, v in assigns.items() if k != "__temp__"}, **_prefix_assignments(argv)}
    for k, v in found.items():
        if not wanted(k):
            continue
        if v is None or "$" in v or "`" in v:
            raise RuntimeError(f"{k} is set from a variable or command output")
        env[k] = os.path.expanduser(v)
    return env


def _prior_switch(name: str, prior: list[list[str]]) -> None:
    """Raises when an earlier part of the command (also inside `sh -c`) switches the Terraform workspace or the
    cluster, context or namespace, so the export would read a different target than the change."""
    for u in prior:
        text = " ".join(u or [])
        if name == "terraform" and TF_SWITCH_RE.search(text):
            raise RuntimeError("an earlier part of the command changes the Terraform workspace")
        if name in ("kubectl", "helm") and CLUSTER_SWITCH_RE.search(text):
            raise RuntimeError("an earlier part of the command changes the cluster, context or namespace")


TF_SWITCH_RE = re.compile(r"\bworkspace\s+(?:select|new)\b")
CLUSTER_SWITCH_RE = re.compile(r"\b(?:get-credentials|update-kubeconfig|kubectx|kubens|use-context|set-context|"
                               r"set\s+current-context|config\s+use)\b")


def _expand_targets(words: list[str], where: str | None, assigns: dict | None = None) -> list[str]:
    """Paths the words name from `where`, literal assignments and the environment substituted and globs expanded;
    raises Unresolved for a word that still holds `$` or a backquote, or when `where` is unknown (a `cd` that cannot
    be followed). A variable assigned from `mktemp` in the same command names a temporary file and is skipped."""
    out = []
    temp_vars = (assigns or {}).get("__temp__", set())
    for w in words:
        if any(re.search(r"\$\{?" + v + r"\b", w) for v in temp_vars):
            continue
        if where is None:
            raise Unresolved(f"{w}, where the directory is unknown")
        if re.search(r"\$\{?OLDPWD\b", w) or BRACE_RE.search(w):
            raise Unresolved(w)
        w = re.sub(r"\$\{PWD\}|\$PWD\b", lambda _: where, w)  # the shell's directory, not the hook's
        w = os.path.expandvars(_expand_literal(w, {k: v for k, v in (assigns or {}).items() if k != "__temp__"}))
        if "$" in w or "`" in w:
            fixed = os.path.dirname(re.split(r"[$`]", os.path.join(where, w), maxsplit=1)[0])
            real = os.path.realpath(fixed) + "/"
            if real.startswith(TEMP_DIRS) and not real.startswith(os.path.realpath(where) + "/") and ".." not in w:
                continue  # inside a temporary directory other than the working one: scratch space, as for literals
            raise Unresolved(w)
        p = os.path.join(where, os.path.expanduser(w))
        out += globmod.glob(p, recursive=True) if any(c in w for c in "*?[") else [p]
    return out


BRACE_RE = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")  # brace expansion: {a,b} or {1..3}


def _find_roots(args: list[str]) -> list[str]:
    k = 0
    while k < len(args) and (args[k] in ("-H", "-L", "-P") or re.match(r"^-O\d$", args[k]) or args[k] == "-D"):
        k += 2 if args[k] == "-D" else 1
    end = next((j for j in range(k, len(args)) if args[j].startswith(("-", "(", "!"))), len(args))
    return args[k:end] or ["."]


def _git_dir(raw: list[str], args: list[str], where: str | None, assigns: dict | None = None) -> str:
    """The directory git runs in; raises when it cannot be known (an unfollowable cd, --git-dir/--work-tree,
    -c core.worktree, GIT_DIR/GIT_WORK_TREE set on the command, exported earlier in it or in the environment), so the
    prompt says no backup instead of naming the wrong repository's."""
    if where is None:
        raise RuntimeError("it runs after a cd Groundwork cannot follow")
    if any(k in GIT_LOCATION_ENV for k in {**(assigns or {}), **_prefix_assignments(raw)}) or \
            any(os.environ.get(k) for k in GIT_LOCATION_ENV):
        raise RuntimeError("GIT_DIR or GIT_WORK_TREE chooses the repository")
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i].split("=", 1)[0] in ("--git-dir", "--work-tree"):
            raise RuntimeError("--git-dir or --work-tree chooses the repository")
        if (args[i] == "-c" and i + 1 < len(args) and args[i + 1].lower().startswith("core.worktree")) or \
                args[i].lower().startswith("-ccore.worktree"):
            raise RuntimeError("-c core.worktree chooses the work tree")
        if args[i] == "-C" and i + 1 < len(args):
            c = os.path.expanduser(args[i + 1])
            if "$" in c or "`" in c:
                raise RuntimeError("git -C takes a computed directory")
            where = os.path.join(where, c)
        i += 2 if args[i] in GIT_VALUE_OPTIONS else 1
    return where


def _copy_destinations(args: list[str]) -> list[str]:
    """What `mv`, `cp`, `install` or `ln -f` may replace: the destination, or each source's name inside it."""
    for i, a in enumerate(args):
        if a in ("-t", "--target-directory") and i + 1 < len(args):
            target, sources = args[i + 1], [w for w in _plain(args[:i] + args[i + 2:])]
            return [os.path.join(target, os.path.basename(s.rstrip("/"))) for s in sources]
        if a.startswith("--target-directory="):
            target = a.split("=", 1)[1]
            return [os.path.join(target, os.path.basename(s.rstrip("/"))) for s in _plain(args[:i] + args[i + 1:])]
    ops = _plain(args)
    if len(ops) < 2:
        return []
    dest = ops[-1]
    return [dest] + [os.path.join(dest, os.path.basename(s.rstrip("/"))) for s in ops[:-1]]


IN_PLACE_EDITORS = {"sed", "gsed", "perl"}


def _edited_files(args: list[str]) -> list[str]:
    """The files `sed -i` / `perl -i` edit: operands after the script. The values of -e/-f/--expression are scripts,
    BSD sed's `-i ''` suffix is skipped, and without -e/-f the first operand is the script."""
    files, scripted, i = [], False, 0
    while i < len(args):
        a = args[i]
        if a in ("-e", "-f", "--expression", "--file"):
            scripted, i = True, i + 2
            continue
        if a.startswith(("--expression=", "--file=")):
            scripted = True
        elif a == "-i" and i + 1 < len(args) and args[i + 1] == "":
            i += 2
            continue
        elif a == "--":
            files += args[i + 1:]
            break
        elif not a.startswith("-") or a == "":
            files.append(a)
        i += 1
    files = [f for f in files if f != ""]
    return files if scripted else files[1:]


def _git_discarded(raw: list[str], args: list[str], where: str | None, assigns: dict) -> list[str]:
    """Modified files that `git checkout <paths>`, `git restore <paths>` or `git rm` would discard, as absolute paths
    (untracked files are not touched by these). Raises Unresolved when the repository or a path cannot be known."""
    sub = _git_subcommand_args(args)
    verb, rest = (sub[0], sub[1:]) if sub else ("", [])
    if verb not in ("checkout", "restore", "rm") or (verb == "rm" and "--cached" in rest) or (
            verb == "restore" and any(a in ("--staged", "-S") for a in rest)
            and not any(a in ("--worktree", "-W") for a in rest)):
        return []
    specs = _plain(rest)
    if not specs:
        return []
    try:
        gdir = _git_dir(raw, args, where, assigns)
    except RuntimeError as exc:
        raise Unresolved(f"git {verb} ({exc})")
    specs = [_expand_literal(s, {k: v for k, v in assigns.items() if k != "__temp__"}) for s in specs]
    if any("$" in s or "`" in s for s in specs):
        raise Unresolved(f"git {verb} of a computed path")
    r = subprocess.run(["git", "-C", gdir, "ls-files", "-z", "-m", "--", *specs], capture_output=True, text=True,
                       timeout=gb.time_left() if gb else 5)
    return [os.path.join(gdir, n) for n in r.stdout.split("\0") if n] if r.returncode == 0 else []


def at_risk(s: dict, argv: list[str], where: str, assigns: dict, depth: int = 0) -> list[str]:
    """Local paths this segment may delete or overwrite, whatever the command (rm, find -delete, a truncating
    redirect, mv/cp/install/ln -f onto a file, in-place edits, truncate, dd of=, shred, tee), also inside `sh -c`
    and `eval`. Raises Unresolved when a destructive operand cannot be computed."""
    words = list(s.get("clobbers") or [])
    core = unwrap_run(argv)
    if where is None and not core:
        return []
    name, args = (os.path.basename(core[0]), core[1:]) if core else ("", [])
    if name == "rm" or name == "shred":
        words += _plain(args)
    elif name == "find" and ("-delete" in args or any(a in ("-exec", "-execdir") and i + 1 < len(args)
                                                      and os.path.basename(args[i + 1]) in ("rm", "shred")
                                                      for i, a in enumerate(args))):
        words += _find_roots(args)
    elif name in ("mv", "cp", "install") or (name == "ln" and any(re.match(r"^-[a-zA-Z]*f", a) for a in args)):
        if not any(a in ("-n", "--no-clobber") for a in args):
            words += _copy_destinations(args)
    elif name in IN_PLACE_EDITORS and any(IN_PLACE_RE.match(a) for a in args):
        words += _edited_files(args)
    elif name == "truncate":
        words += [w for i, w in enumerate(args) if not w.startswith("-") and args[i - 1:i] not in (["-s"], ["-r"])]
    elif name == "tee" and not any(a in ("-a", "--append") for a in args):
        words += _plain(args)
    elif name == "dd":
        words += [a[3:] for a in args if a.startswith("of=")]
    elif name == "xargs":
        inner = unwrap_run(_xargs_command(args))
        if inner and os.path.basename(inner[0]) in {"rm", "shred", "mv", "truncate"} | IN_PLACE_EDITORS:
            raise Unresolved("xargs")
    elif name == "git":
        words += _git_discarded(argv, args, where, assigns)
    elif depth < 3 and (name in SHELLS or name == "eval"):
        kind, inner = ("c", " ".join(args)) if name == "eval" else _shell_invocation(args)
        if kind == "c" and inner:
            segs = split_segments(inner)
            if segs is None:
                return []
            inner_assigns = {**assigns, **_literal_assignments(segs)}
            inner_assigns["__temp__"] = _temp_vars(inner) | assigns.get("__temp__", set())
            out, w = [], Where(where)
            for t in segs:
                targv = _resolve_head(t["argv"], inner_assigns)
                out += at_risk(t, targv, _segment_dir(targv, w.enter(t)), inner_assigns, depth + 1)
                w.leave(t, targv)
            return out
    paths = _expand_targets(words, where, assigns)
    return [p for p in paths if os.path.lexists(p)]


def _holds_repository(p: str) -> bool:
    """`p` is a `.git` entry, lies inside one, or is a directory with a `.git` entry anywhere below it (a nested or
    embedded repository, a submodule)."""
    if ".git" in p.rstrip("/").split("/"):
        return True
    if not os.path.isdir(p) or os.path.islink(p):
        return False
    for n, (root, dirs, names) in enumerate(os.walk(p)):
        if n % 500 == 0 and gb:
            gb.time_left()
        if ".git" in dirs or ".git" in names:
            return True
    return False


def _git_unrecoverable(paths: list[str], base: str) -> list[str]:
    """The part of `paths` git cannot bring back: untracked files (ignored ones too: local state, databases, `.env`),
    modified files and nested repositories inside a repository (listed whole, `.git` included); everything outside
    one. git runs from the path's parent, so a path that is itself a repository's top is kept whole. Temporary
    directories outside the working directory are scratch space."""
    inside = os.path.realpath(base).rstrip("/") + "/"
    backups = str(gb.backups_dir()) if gb else ""
    keep = []
    for p in dict.fromkeys(os.path.abspath(p) for p in paths):
        real = os.path.realpath(p)
        if (real.startswith(TEMP_DIRS) and not real.startswith(inside)) or (backups and real.startswith(backups)):
            continue
        if _holds_repository(p):
            keep.append(p)  # a .git directory or a tree holding one: history git itself cannot bring back
            continue
        d = os.path.dirname(p.rstrip("/")) or "/"
        r = subprocess.run(["git", "-C", d, "ls-files", "-z", "-o", "-m", "--full-name", "--", p],
                           capture_output=True, text=True, timeout=gb.time_left())
        if r.returncode != 0:
            keep.append(p)  # not in a repository
            continue
        top = subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             timeout=gb.time_left()).stdout.strip()
        keep += [os.path.join(top, n) for n in r.stdout.split("\0") if n]
    return list(dict.fromkeys(keep))


LOCAL_FILE_COMMANDS = {"rm", "find", "shred", "mv", "cp", "install", "ln", "truncate", "tee", "dd", "xargs"} | \
    IN_PLACE_EDITORS


def remote_backup(argv: list[str], where: str | None, assigns: dict | None = None, prior: list | None = None,
                  depth: int = 0) -> str:
    """The backup taken before a gated action on Git history, a cluster or Terraform state, also inside `sh -c` and
    `eval`; the text the prompt shows."""
    core = unwrap_run(argv)
    if not core or gb is None:
        return " No automatic backup was taken."
    assigns, prior = assigns or {}, prior or []
    name, args = os.path.basename(core[0]), core[1:]
    try:
        if name in ("kubectl", "helm", "terraform", "tofu") and where is None:
            raise RuntimeError("it runs after a cd Groundwork cannot follow")
        if name in ("kubectl", "helm", "terraform", "tofu"):
            kind = "terraform" if name == "tofu" else name
            _prior_switch(kind, prior)
            env = _target_env(kind, argv, assigns)
            m = gb.backup_terraform(args, where, env, binary=name) if kind == "terraform" else \
                getattr(gb, f"backup_{name}")(args, where, env)
        elif name == "git":
            sub = _git_subcommand_args(args)
            gdir = _git_dir(argv, args, where, assigns)
            ws = _words(sub)
            if ws[:2] in (["worktree", "remove"], ["submodule", "deinit"]):
                targets = ws[2:]
                if not targets or "--all" in sub or any("$" in t or "`" in t for t in targets):
                    raise RuntimeError("the worktree or submodule it removes is not named literally")
                if ws[0] == "worktree":
                    m = gb.backup_git(os.path.join(gdir, os.path.expanduser(targets[0])), "git worktree remove")
                else:
                    m = gb.backup_paths([os.path.join(gdir, t) for t in targets], "git submodule deinit")
            else:
                ignored = bool(sub[:1] == ["clean"] and any(re.match(r"^-[a-zA-Z]*[xX]", a) for a in sub))
                m = gb.backup_git(gdir, "git " + " ".join(ws[:2]), ignored, write_refs=sub[:1] != ["push"],
                                  files_required=sub[:1] == ["clean"])
                if ws[:1] in (["gc"], ["reflog"], ["prune"]):
                    return (" " + gb.describe(m) + "; NO BACKUP of commits reachable only from the reflog, which it "
                            "drops for good.")
        elif name in SHELLS or name == "eval":
            kind, inner = ("c", " ".join(args)) if name == "eval" else _shell_invocation(args)
            segs = split_segments(inner) if kind == "c" and inner and depth < 3 else None
            if not segs:
                return " No automatic backup was taken (the action is inside another command)."
            inner_assigns, before, w, notes = {**assigns, **_literal_assignments(segs)}, list(prior), Where(where), []
            for t, targv, tlabel in checked_segments(segs, where or "/", depth + 1):
                here = _segment_dir(targv, w.enter(t))
                if tlabel:
                    notes.append(remote_backup(targv, here, inner_assigns, before, depth + 1))
                before.append(unwrap_run(targv))
                w.leave(t, targv)
            return "".join(notes)
        elif name in LOCAL_FILE_COMMANDS:
            return ""  # its files are covered by the local backup of the whole command
        else:
            return (" No automatic backup exists for this kind of action (cloud API, database, remote host); take "
                    "one yourself before approving if it matters.")
    except Exception as exc:
        return f" NO BACKUP could be taken ({exc}); approving makes this unrecoverable."
    return " " + gb.describe(m) + "."


# Anything that may change a file. A command naming a protected path with none of these is denied with guidance (no
# prompt; Claude rereads it with a plain reader); with any of them the owner is asked, as before.
WRITE_HINT_RE = re.compile(
    r">|\b(?:tee|mv|cp|rm|ln|install|truncate|dd|chmod|chown|touch|mkdir|rsync|tar|unzip|patch|git|curl|wget|perl|"
    r"ed|ex|vi|vim|nano|xargs|python3?\s+(?![^|;&\n]*?(?<!\S)-c\b|-\s)\S+)\b|\b(?:sed|awk)\s[^|;&\n]*-i|"
    r"(?<![/.\w-])(?:groundwork|claude)(?![/.\w-])|write|\bdump\(|unlink|remove|rmdir|rmtree|"
    r"rename|replace|shutil|copy|move|chmod|utime|symlink|truncate|open\([^)]*,\s*['\"][^'\"]*[wax+]|mode\s*=|"
    r"\bsave|\bset\(|\bput\b|\bpost\b|subprocess|os\.system|exec|eval|Popen|spawn|child_process|fs\.|\bexport\b|"
    r"\bunset\b|\benv\b|(?-i:GROUNDWORK_[A-Z]|CLAUDE_[A-Z])", re.I)
BENIGN_REDIRECT_RE = re.compile(r"\d?>&\d|&?>\s*/dev/null|2>\s*/dev/null")


BACKUP_GAPS = ("NO BACKUP", "No automatic backup", "NOT backed up", "INCOMPLETE", "nothing existed")


def _reversible(argv: list[str], note: str) -> bool:
    """A gated action whose effect the backup taken just before it fully undoes: a local delete or overwrite (the
    files are covered by the local backup), or Git work whose backup saved everything it discards. Not a push (the
    remote's commits are not saved), `gc`/`reflog expire` (unreachable commits are not in the backup), or anything
    remote."""
    core = unwrap_run(argv)
    name = os.path.basename(core[0]) if core else ""
    if any(gap in note for gap in BACKUP_GAPS):
        return False
    if name in LOCAL_FILE_COMMANDS:
        return note == ""
    if name == "git":
        sub = _words(_git_subcommand_args(core[1:]))
        return sub[:1] not in (["push"], ["gc"], ["reflog"]) and note.strip().startswith("backup saved first")
    if name in SHELLS or name == "eval":
        return note == "" or note.strip().startswith("backup saved first")
    return False


def _hook_cli(segs: list[dict], script: str) -> list[str] | None:
    """The arguments of a lone `python3 <hooks dir>/<script> …` command (the copy next to this hook), or None."""
    if len(segs) != 1:
        return None
    core = unwrap_run(segs[0]["argv"])
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    if len(core) >= 2 and re.match(r"^python3?$", os.path.basename(core[0])) and \
            os.path.realpath(os.path.expanduser(core[1])) == os.path.realpath(here):
        return core[2:]
    return None


def _targets_cli(segs: list[dict]) -> list[str] | None:
    return _hook_cli(segs, "groundwork_targets.py")


def _apply_targets(gated: list, assigns: dict, local: str) -> list:
    """Cloud and cluster changes (aws, gcloud, kubectl, helm, terraform, …) are decided by where they land
    (groundwork_targets.decide): refused with the reason, a permission prompt for production, or run. Returns the
    gated actions that are not cloud or cluster changes."""
    remaining, prompts, denies = [], [], []
    for item in gated:
        label, argv, at, before = item
        core = unwrap_run(argv)
        name = os.path.basename(core[0]) if core else ""
        if name not in gtg.TOOLS or label_kind(label) == "credentials":  # a credential read is not a change; a
            # wrapper label (sudo) never hides the command's own target check
            remaining.append(item)
            continue
        if at is None:
            prompts.append(f"{label}: it runs after a cd Groundwork cannot follow, so its target cannot be checked.")
            continue
        try:
            _prior_switch(name, before)
            env = {k: v for k, v in {**assigns, **_prefix_assignments(argv)}.items()
                   if k != "__temp__" and isinstance(v, str)}
            verdict, text = gtg.decide(name, core[1:], env, at)
        except RuntimeError as exc:
            verdict, text = "prompt", f"{exc}, so where it lands cannot be checked."
        if verdict == "deny":
            denies.append(f"{label}: {text}")
        elif verdict == "prompt":
            prompts.append(f"{label}: {text}" + remote_backup(argv, at, assigns, before))
        else:
            remote_backup(argv, at, assigns, before)  # a backup where one exists (a local cluster); it runs
    if denies:
        deny("Groundwork: " + " ".join(denies) + " Nothing was run.")
    if prompts:
        ask(" ".join(prompts + [f"{label}." + remote_backup(argv, at, assigns, before)
                                for label, argv, at, before in remaining]) + local, prompt=True)
    return remaining


def check_command(cmd: str, cwd: str, transcript_path: str = "") -> None:
    segs = split_segments(cmd)
    if segs is None:
        ask("this command could not be parsed, so Groundwork cannot tell what it does.")
    scope_args = _hook_cli(segs, "groundwork_scope.py") if gsc is not None else None
    if scope_args is not None:
        req = gsc.parse_request(scope_args)
        if req:
            gsc.add_pending(CURRENT["key"], CURRENT["session"], req["kinds"], req["hours"], req["targets"])
            ask(gsc.describe_request(req), prompt=True)  # one prompt; the hook records the scope after it runs
        if scope_args[:1] in ([], ["kinds"], ["show"], ["log"]):
            return
    targets_args = _targets_cli(segs) if gtg is not None else None
    if targets_args is not None:
        text = gtg.describe_confirm(targets_args)
        if text:
            ask(text, prompt=True)  # only the owner's approval records or changes a target
        if targets_args[:1] in ([], ["list"]):
            return
    for s in segs:
        core = unwrap_run(s["argv"])
        if core and (APPROVAL_SCRIPTS_RE.search(os.path.basename(core[0])) or (
                re.match(r"^python[0-9.]*$", os.path.basename(core[0]))
                and any(APPROVAL_SCRIPTS_RE.search(w) for w in core[1:] if not w.startswith("-")))):
            ask("this runs one of Groundwork's approval or gate scripts in a form other than the lone installed "
                "command (another copy, an interpreter option or a second command), so it can change approvals "
                "without the usual prompt; this asks every time and no scope covers it.")
    check_pr_review(segs, cwd, transcript_path)
    if gb is not None:
        gb.start_budget()
    assigns = _backup_assignments(cmd, segs)
    w, gated, paths, unresolved, prior = Where(cwd), [], [], None, []
    for s, argv, label in checked_segments(segs, cwd):
        where = _segment_dir(argv, w.enter(s))
        if label:
            gated.append((label, argv, where, list(prior)))
        try:
            paths += at_risk(s, argv, where, assigns)
        except Unresolved as exc:
            unresolved = unresolved or str(exc)
        prior.append(unwrap_run(argv))
        w.leave(s, argv)
    for body in substitutions(cmd) or []:  # `$(…)` and backticks run before the command around them
        inner = split_segments(body) or []
        iw = Where(cwd)
        for t in inner:
            targv = _resolve_head(t["argv"], assigns)
            try:
                paths += at_risk(t, targv, _segment_dir(targv, iw.enter(t)), assigns)
            except Unresolved as exc:
                unresolved = unresolved or str(exc)
            iw.leave(t, targv)
    # local files first, whatever the command: what git cannot restore is backed up before anything runs
    local = ""
    if gb is None and paths:
        local = (" NO BACKUP of the files it deletes or overwrites (Groundwork's backup module is missing); approving "
                 "makes that unrecoverable.")
    elif paths:
        try:
            keep = _git_unrecoverable(paths, cwd)
            if keep:
                local = " Files it changes: " + gb.describe(gb.backup_paths(keep, "before " + cmd[:30])) + "."
        except Exception as exc:
            local = f" NO BACKUP of the files it deletes or overwrites ({exc}); approving makes that unrecoverable."
    if unresolved and gated:
        local += f" NO BACKUP of {unresolved}: the path comes from a variable or command output."
    if any(label == CLAUDE_BARE for label, *_ in gated):
        deny("Groundwork: run it as `command claude …` (for example `command claude plugin validate <dir>`): a bare "
             "`claude` may be a shell function that adds options which start a session. With `command` it runs "
             "without a prompt.")
    prompting = os.environ.get("GROUNDWORK_STOP") == "ask"
    if gated and gtg is not None and not prompting:
        gated = _apply_targets(gated, assigns, local)
    if gated:
        notes = [(label, argv, remote_backup(argv, at, assigns, before)) for label, argv, at, before in gated]
        if not prompting and not unresolved and not local.startswith(" NO BACKUP") and \
                all(label_kind(label) is None and _reversible(argv, note) for label, argv, note in notes):
            pass  # every irreversible part has a complete backup first, so it can be undone: it runs
        else:
            kinds = [_grant_kind(label, argv, at) for label, argv, at, _before in gated]
            ask(" ".join(f"{label}.{note}" for label, _argv, note in notes) + local,
                kinds=kinds if all(kinds) and not local.startswith(" NO BACKUP") and not unresolved else None)
    label = embedded_sensitive(cmd, segs, cwd)
    if label:
        kind = label_kind(label)
        ask(f"{label}. No automatic backup was taken (the action is inside another command).",
            kinds=[kind] if kind else None)
    if _touches_protected(segs, cmd, cwd) and (prompting or WRITE_HINT_RE.search(BENIGN_REDIRECT_RE.sub(" ", cmd))):
        # a command that only reads them runs; one that may change them asks (approvable for the session)
        ask("this command touches Claude Code settings, Groundwork's hooks or the task ledger.",
            kinds=None if _names_groundwork_state(cmd) or not _plain_protected_write(segs, cwd) else ["config"])
    if unresolved:
        ask(f"this command deletes or overwrites a path that comes from a variable or command output ({unresolved}),"
            " so no backup can be taken first; approving makes it unrecoverable.")
    if local.startswith(" NO BACKUP"):
        ask("this command deletes or overwrites files git cannot restore." + local)


def backup_before_file_tool(path: str, cwd: str) -> None:
    """Edit / Write / NotebookEdit: an existing file git cannot restore is backed up before it changes."""
    if gb is None or not path or not os.path.isfile(path):
        return
    gb.start_budget()
    try:
        keep = _git_unrecoverable([path], cwd)
        if keep:
            gb.backup_paths(keep, "edit " + os.path.basename(path), kind="edit")
    except Exception as exc:
        ask(f"the automatic backup of {path} failed before this edit ({exc}); approving makes the change unrecoverable.")


PROTECTED_READERS = {"cat", "ls", "grep", "rg", "head", "tail", "jq", "less", "wc", "diff", "stat", "file", "echo",
                     "printf", "test", "[", "realpath", "readlink", "dirname", "basename"}
# Programs that copy a here-document as data. When the whole command is that one copy into files inside the working
# directory, nothing in the same command can run or consume the body, so only its arguments and targets can name a
# protected path. Any other segment, a pipe, or a target outside the working directory keeps the body as command text.
HEREDOC_DATA_SINKS = {"cat", "tee"}


def _heredoc_is_data(segs: list[dict], s: dict, argv: list[str], cwd: str, cmd: str) -> bool:
    # the program word itself, with no wrapper (`exec -a tee bash`, `env -P …/tee bash` hide another program) and no path
    name = argv[0] if argv and argv == s["argv"] else ""
    if len(segs) != 1 or name not in HEREDOC_DATA_SINKS or s.get("next") in ("|", "|&"):
        return False
    # bash expands the body of an unquoted delimiter, which can run code (`$(…)`, backticks, an arithmetic subscript
    # such as `${x:=a[\$(…)]}$((x))`), so only quoted delimiters with no substitution anywhere count as data
    prepared = _prepare_command(cmd)
    if not prepared or prepared[2] or not prepared[3] or not all(prepared[3]):
        return False
    if name == "cat" and len(argv) > 1:
        return False
    files = list(s["targets"]) + ([w for w in argv[1:] if not w.startswith("-")] if name == "tee" else [])
    if not files or any(ch in f for f in files for ch in "$`*?[{~"):
        return False
    base = os.path.realpath(cwd or os.getcwd())
    paths = [os.path.realpath(os.path.join(base, f)) for f in files]
    # project Claude settings in any spelling (`./.claude//settings.local.json`, `.claude/./settings.json`, any case)
    if any(re.search(r"(^|/)\.claude/settings(\.local)?\.json$", p, re.I) for p in paths):
        return False
    return all(p.startswith(base + os.sep) for p in paths)


def _task_cli(argv: list[str]) -> bool:
    """Groundwork's own task CLI (`groundwork task …`, or python3 running the installed groundwork_tasks.py): it
    writes the ledger only through its own checks, so running it never asks (found in the live run)."""
    if argv[:2] == ["groundwork", "task"]:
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


# project Claude settings in any spelling: `./.claude//settings.json`, `.claude/./settings.local.json`, any case
PROJECT_SETTINGS_RE = re.compile(r"\.claude/+(?:\./+)*settings(?:\.local)?\.json", re.I)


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
    strings are checked the same way (independent review)."""
    cdir = str(gt.claude_dir())
    markers = PROTECTED_TEXT + (cdir + "/settings", cdir + "/hooks", cdir + "/groundwork", "~/.claude/settings",
                                "~/.claude/hooks", ".claude/settings")
    config_name = os.path.basename(cdir.rstrip("/")) or ".claude"
    protected = [os.path.join(cdir, "hooks"), os.path.join(cdir, "groundwork"), str(gt.tasks_root())]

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
                   for p, q in zip(parts, parts[1:]))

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
    dirs, inside, config_sub = [cwd], False, False
    unknown = bool(os.environ.get("CDPATH")) or "CDPATH" in cmd  # `cd name` may then go anywhere CDPATH lists
    # from another folder of the config directory, a word can reach a protected path in ways the path checks cannot
    # follow: `..` with a pattern or `{a,b}` list mid-path, `$(...)`, xargs, an interpreter string, a new symlink
    # (independent review of the plugins/ fix). Such a command counts as naming it; plain reads there still flow.
    reaches = any(t in cmd for t in ("..", "{", "$", "`", "*", "?", "["))
    for s in segs:
        argv = unwrap_run(s["argv"]) or s["argv"]
        docs = [] if _heredoc_is_data(segs, s, argv, cwd, cmd) else [bodies[i] for i in s["heredocs"] if i < len(bodies)]
        text = os.path.expandvars(" ".join(s["argv"] + s["targets"] + docs))
        named = inside or any(m in text for m in markers) or bool(PROJECT_SETTINGS_RE.search(text))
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
        words = argv[1:] + s["targets"]
        named = (named or any(resolves_protected(w, where) for w in words)
                 or (unknown and any(names_protected(w) for w in words)) or (config_sub and reaches))
        name = os.path.basename(argv[0]) if argv else ""
        if depth < 3 and (name in SHELLS or name == "eval"):
            inner = " ".join(argv[1:]) if name == "eval" else _shell_command_arg(argv[1:])
            if inner:
                inner_segs = split_segments(inner)
                if inner_segs is None:
                    if config_name in inner or any(m in inner for m in markers):
                        return True
                elif any(_touches_protected(inner_segs, inner, d, depth + 1) for d in where[:8]):
                    return True
        if named and (s["writes"] or (name not in PROTECTED_READERS and not _task_cli(argv))):
            return True
    return False


ENGINE_SCRIPTS = {"groundwork_engine.py", "groundwork_engine", "groundwork_cli.py", "groundwork"}
# Environment markers the engine's own human check reads; a command that sets, unsets or clears them is not run
# by Claude without the user (openspec/changes/cloudops-platform-mvp/ 9.5).
APPROVAL_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PID")
ENV_CLEAR_RE = re.compile(r"(?:^|[\s;&|(`])(?:env\s+(?:-[A-Za-z0-9]*i[A-Za-z0-9]*\b|--ignore-environment\b|-\s)|"
                          r"exec\s+-[A-Za-z]*c[A-Za-z]*\b)")
NAMES_CLI_RE = re.compile(r"\b(?:approve|workflow|groundwork\w*)\b")
_MARKERS = "|".join(APPROVAL_MARKERS)
# a marker assigned (NAME=…, export NAME=…), unset (unset / env -u / --unset) or exported away (export -n);
# merely reading one (`echo $CLAUDE_PID`, `env | grep CLAUDECODE`) is not a change
MARKER_CHANGE_RE = re.compile(rf"(?<![A-Za-z0-9_$])(?:{_MARKERS})=|\bunset\b[^;&|\n]*\b(?:{_MARKERS})\b|"
                              rf"(?:-u\s*|--unset[=\s]+)(?:{_MARKERS})\b|"
                              rf"\b(?:export|declare|typeset|local|readonly)\b[^;&|\n]*\b(?:{_MARKERS})\b")
# programs that run a command string they are given (a new terminal, session or login): their string arguments are
# checked as commands
LAUNCHERS = {"script", "tmux", "screen", "osascript", "ssh", "su", "sudo", "doas", "nohup", "setsid", "timeout",
             "watch", "env", "exec", "expect", "nice", "flock", "parallel", "unbuffer", "time", "xargs", "open"}
WORD_RE = re.compile(r"\b(?:approve|workflow)\b")


def workflow_approve(cmd: str, cwd: str = "", depth: int = 0) -> str | None:
    """Why the command may approve a workflow step, or None. Approval is a person's act in their own terminal, so
    Claude's command tools never run it. Matched on parsed words (quotes and escapes removed), anywhere in a segment
    (wrappers such as env, timeout, script, xargs), inside `sh -c` / `eval` / shell and interpreter here-documents
    and shell script files; a command built from variables or fed to a shell on stdin that names the workflow CLI
    fails closed, and so does one that changes Claude Code's environment markers."""
    if depth > 3:
        return "the command nests shells too deeply to check" if NAMES_CLI_RE.search(cmd) else None
    if MARKER_CHANGE_RE.search(cmd) or ENV_CLEAR_RE.search(cmd):
        return "the command changes or clears Claude Code's environment markers"
    segs = split_segments(cmd)
    if segs is None:
        # unparseable commands that do not name the workflow CLI go on to check_command's own prompt
        return "the command could not be parsed and names the workflow CLI" if NAMES_CLI_RE.search(cmd) else None
    for sub in substitutions(cmd) or []:  # $(…), backticks and <(…) run as commands, quoted or not
        why = workflow_approve(sub, cwd, depth + 1)
        if why:
            return why
    bodies = heredoc_bodies(cmd)
    stdin_fed = False
    for k, s in enumerate(segs):
        words = s["argv"]
        if not words:
            continue
        # the engine or CLI as a word (the program run, or the command a wrapper such as env, timeout, script or
        # xargs runs), followed later by the exact word `approve`; readers name a path first (`grep approve x.py`)
        cli = next((i for i, w in enumerate(words) if os.path.basename(w) in ENGINE_SCRIPTS), None)
        if cli is not None and "approve" in words[cli + 1:]:
            return "the command runs `groundwork workflow approve`"
        if os.path.basename(words[0]).startswith("python") and "-c" in words and any(
                "groundwork_engine" in w and re.search(r"\bapprove\b", w) for w in words):
            return "a Python one-liner calls the engine's approve"
        # a program named by a variable or substitution (`$G workflow ...`), or variable words after the Groundwork
        # CLI (`groundwork workflow ${A}ove`); a known program with variables (`gh workflow run x --ref $B`) is not it
        dynamic = [i for i, w in enumerate(words) if "$" in w or "`" in w]
        run_at = len(words) - len(unwrap_run(words) or words)
        if (run_at in dynamic and "workflow" in words) or (cli is not None and any(i > cli for i in dynamic)):
            return "the command builds a workflow command from variables or substitutions"
        # an interpreter whose script is named by a variable, then `approve` (`python3 $gw approve r s`)
        interp = next((i for i, w in enumerate(words) if re.match(r"^(?:python[\d.]*|perl|ruby|node)$",
                                                                   os.path.basename(w))), None)
        if interp is not None and any(i > interp and "approve" in words[i + 1:] for i in dynamic):
            return "an interpreter runs a script named by a variable with `approve`"
        if run_at in dynamic and any(i > run_at and "approve" in words[i + 1:] for i in dynamic):
            return "a program named by a variable runs a script named by a variable with `approve`"
        # `approve` right after a variable word (`$GW approve`, `script -q /dev/null $G approve`), or after a program
        # word produced by a substitution (`$(command -v groundwork) workflow approve`)
        if any(i + 1 < len(words) and words[i + 1] == "approve" for i in dynamic) or (
                s["prev"] == ")" and "approve" in words):
            return "the command runs `approve` through a variable or substitution"
        # environment builtins with variable operands, or naming a marker once quotes are removed
        builtin = os.path.basename((unwrap_run(words) or words)[0])
        if builtin in {"unset", "export", "declare", "typeset", "local", "readonly", "env"}:
            # a variable *name* (`unset $v`), not a value (`export PATH=$PATH:/x`)
            if builtin != "env" and any(not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i]) for i in dynamic):
                return f"`{builtin}` with variable names may change Claude Code's environment markers"
            if any(m in w for w in words for m in APPROVAL_MARKERS):
                return "the command changes Claude Code's environment markers"
        if depth < 3 and os.path.basename(words[0]) in LAUNCHERS | SHELLS:
            for w in words[1:]:
                if any(c in w for c in " \t;|&") and not w.startswith("-"):
                    # a script for another language (osascript `do script "..."`) names the command inside a string
                    if re.search(r"\b(?:groundwork|groundwork_engine(?:\.py)?|groundwork_cli\.py)\b[^\n]*\bapprove\b", w):
                        return "a launched command string runs `groundwork workflow approve`"
                    why = workflow_approve(w, cwd, depth + 1)
                    if why:
                        return why
        argv = unwrap_run(words) or words
        name = os.path.basename(argv[0])
        if name in SHELLS or name == "eval":
            inner = " ".join(argv[1:]) if name == "eval" else _shell_command_arg(argv[1:])
            if inner:
                why = workflow_approve(inner, cwd, depth + 1)
                if why:
                    return why
            elif inner == "" and not s["heredocs"] and s["prev"] in ("|", "|&"):
                stdin_fed = True
        if name in SHELLS or name.startswith("python") or name == "eval":
            for i in s["heredocs"]:
                body = bodies[i] if i < len(bodies) else ""
                why = workflow_approve(body, cwd, depth + 1) if name in SHELLS else (
                    "a here-document runs the workflow engine" if "approve" in body and
                    ("groundwork_engine" in body or "workflow" in body) else None)
                if why:
                    return why
        for w in argv:
            path = w if os.path.isabs(w) else os.path.join(cwd or os.getcwd(), w)
            try:
                if not os.path.isfile(path) or os.path.getsize(path) > 200_000:
                    continue
                script = (name in SHELLS and w != argv[0]) or (w == argv[0] and "/" in w)
                text = Path(path).read_text(errors="replace") if script else ""
            except OSError:
                continue
            if "\0" in text:
                continue
            if text:
                why = workflow_approve(text, os.path.dirname(path), depth + 1)
                if why:
                    return f"{why} (inside {w})"
    if stdin_fed and WORD_RE.search(cmd):
        return "a shell reads commands from a pipe that names the workflow CLI"
    return None


def _call_context(data: dict) -> None:
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    text = str(ti.get("command") or ti.get("file_path") or ti.get("notebook_path") or "")
    CURRENT["session"] = str(data.get("session_id") or "")
    CURRENT["command"] = text
    CURRENT["key"] = gsc.call_key(CURRENT["session"], str(data.get("tool_use_id") or ""),
                                  f"{data.get('tool_name')}\0{text}") if gsc is not None else ""


def on_pre(data: dict) -> None:
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cwd = data.get("cwd") or os.getcwd()
    _call_context(data)
    if tool in COMMAND_TOOLS and isinstance(ti.get("command"), str):
        try:
            why = workflow_approve(ti["command"], cwd)
        except Exception:
            why = "the approval check failed" if "appr" in ti["command"] else None
        if why:
            deny(f"Groundwork: workflow approval is a person's decision ({why}). Claude Code never runs "
                 "`groundwork workflow approve`; ask the user to run it in their own terminal.")
    try:
        if tool in FILE_TOOLS:
            target = str(ti.get("file_path") or ti.get("notebook_path") or "")
            backup_before_file_tool(os.path.join(cwd, target) if target else "", cwd)
        if tool in FILE_TOOLS or tool in READ_TOOLS:
            check_file(tool, str(ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ""), cwd)
        elif tool in COMMAND_TOOLS and isinstance(ti.get("command"), str):
            check_command(ti["command"], cwd, str(data.get("transcript_path") or ""))
        elif tool == "PowerShell" and isinstance(ti.get("command"), str):
            ask("PowerShell commands are not parsed, so Groundwork cannot tell what this one does.")
    except SystemExit:
        raise
    except Exception as exc:
        ask(f"an internal error stopped the check of this call ({type(exc).__name__}); confirm it yourself.")


CREDENTIAL_FILE_READERS = {"cat", "less", "more", "head", "tail", "grep", "rg", "jq", "yq", "wc", "diff", "stat",
                            "file", "source", "."}


def _credential_read(label: str) -> bool:
    """Reading a credential file changes nothing, so it is not an operation; credential commands (creating a
    secret, an access key, logging in) are (found by review)."""
    m = re.match(r"credential access \(a credential file, via (\S+)\)$", label)
    return bool(m and m.group(1) in CREDENTIAL_FILE_READERS)


def _record_approval(data: dict) -> None:
    """The call ran after Groundwork's prompt, so the owner approved it: record the kinds (and cloud targets) that
    prompt offered for the rest of the session."""
    if gsc is None or str(data.get("hook_event_name") or "PostToolUse") != "PostToolUse":
        return
    _call_context(data)
    entry = gsc.pop_pending(CURRENT["key"])
    if not entry or entry.get("session") != CURRENT["session"]:
        return
    if entry.get("kinds"):
        gsc.grant(CURRENT["session"], entry["kinds"], entry.get("hours", gsc.DEFAULT_HOURS))
    if entry.get("targets") and gtg is not None:
        reg = gtg.load()
        for key, cls in entry["targets"].items():
            reg["targets"][key] = {"class": cls, "label": "approved in a session scope", "confirmed_at": time.time()}
        gtg.save(reg)
    gsc.log("approved", CURRENT["session"], ",".join(entry.get("kinds") or []) or None,
            "owner approved " + ", ".join((entry.get("kinds") or []) + list(entry.get("targets") or {})),
            CURRENT["command"])


def on_post(data: dict) -> None:
    tool = str(data.get("tool_name") or "")
    event = str(data.get("hook_event_name") or "PostToolUse")
    try:
        _record_approval(data)
    except Exception:
        pass  # an approval that could not be recorded only means the next call asks again
    if tool not in COMMAND_TOOLS and tool not in ("Agent", "Task"):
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
        plans = {t["key"]: (gt.read_plan(root, t)["verify"] if evidence and t.get("change") else []) for t in tasks}
        declared = [toks for v in {v for vs in plans.values() for v in vs} if (toks := _norm_tokens(v))]
        events = []
        for t in tasks:
            for v in plans[t["key"]]:
                status, k = verification_match(segs, v)
                if status == "counted":
                    events.append((k, 1, t, v))
                elif status == "masked":
                    notes.append(f"{t['key']}: `{v}` ran with extra arguments, piped or chained, so it does not count "
                                 "as the declared verification. Run it exactly as declared, on its own.")
        for k, (seg, argv, label) in enumerate(checked_segments(segs, cwd)):
            if label and not _credential_read(label) and seg["argv"] not in declared:
                events.append((k, 0, None, " ".join(argv)))
        ops = 0
        for _k, _order, t, what in sorted(events, key=lambda e: (e[0], e[1])):
            if t is not None:
                gt.record_verification(root, t["key"], what, ok, detail)
                notes.append(f"{t['key']}: verification `{what}` recorded as {'PASSED' if ok else 'FAILED'}.")
                continue
            for task in tasks:  # every operation is recorded; only the first three are reported
                if task.get("tier") == gt.MATERIAL:
                    gt.record_operation(root, task["key"], what)
            ops += 1
            if ops <= 3:
                notes.append(f"sensitive operation recorded (`{gt.clip(what, 80)}`); verification counts only after it.")
        if ok and "archive" in ti["command"]:
            # Native archive (openspec archive, or the /opsx:archive move into openspec/changes/archive/) completes
            # the task when its evidence is in place.
            for t in tasks:
                if t.get("change") and gt.is_archived(root, t):
                    done, msg = gt.complete(root, t["key"])
                    notes.append(f"{t['key']}: change archived; " + (msg.splitlines()[0] if done else
                                 "not complete yet — " + "; ".join(m.strip(" -") for m in msg.splitlines()[1:3])))
    if tool in ("Agent", "Task") and is_review_call(tool, ti):
        resp = data.get("tool_response")
        if isinstance(resp, dict) and resp.get("status") not in (None, "completed"):
            notes.append(f"A review that has not finished ({resp.get('status')}) is not captured as evidence; run the "
                         "review in the foreground so its result is returned.")
        else:
            result = parse_review_result(_response_text(resp))
            reviewer = str(ti.get("subagent_type") or ti.get("name") or "reviewer")
            for t in tasks:
                gt.record_review(root, t["key"], reviewer, result)
            mf = result.get("must_fix", 0 if result.get("verdict") == "approve" else None)
            notes.append(f"Review by {reviewer} recorded: " + ("no REVIEW RESULT block found, so it cannot count "
                         "toward completion." if mf is None else f"{mf} MUST FIX finding(s)."))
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
    try:
        if event == "UserPromptSubmit":
            on_prompt(data)
        elif event == "PreToolUse":
            on_pre(data)  # asks the user itself on an internal error
        elif event in ("PostToolUse", "PostToolUseFailure"):
            on_post(data)
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)
    sys.exit(0)


if __name__ == "__main__":
    main()
