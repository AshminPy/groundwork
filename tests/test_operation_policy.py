#!/usr/bin/env python3
"""What Groundwork does about one command or tool call (rc.3): routine, ask or deny; which operations make evidence
stale; the AWS and GCP policy; and the forms that must not slip through.
Run: python3 tests/test_operation_policy.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_task_lifecycle import GATE, Env, asked, denied, gate, git, make_repo, write_plan  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
PUSH_GUARD = REPO_ROOT / "hooks" / "block_protected_push.py"
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "rc2_prompts.json"
PASS = 0
FAIL = 0
_FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        _FAILURES.append(f"{name}  {detail}")
        print(f"  FAIL {name}  {detail}")


def finish() -> None:
    failures = list(_FAILURES)
    _FAILURES.clear()
    assert not failures, "\n".join(failures)


def outcome(out: dict | None) -> str:
    if out is None:
        return "routine"
    d = out.get("hookSpecificOutput", {}).get("permissionDecision")
    return d if d in ("ask", "deny") else f"UNEXPECTED {d}"


def expect(e: Env, repo: Path, name: str, wanted: str, commands) -> None:
    """Every command gives the wanted outcome from the real hook; "guarded" means ask or deny."""
    bad = {}
    for c in commands:
        got = outcome(e.bash(repo, c))
        if got != wanted and not (wanted == "guarded" and got in ("ask", "deny")):
            bad[c] = got
    check(f"{name} -> {wanted} ({len(list(commands))})", not bad, str(bad))


def of(cmd: str, cwd: str = "/srv/repo") -> str:
    found = gate.command_sensitive(cmd, cwd)
    return "routine" if found is None else found.outcome


def judged(name: str, wanted: str, commands, cwd: str = "/srv/repo") -> None:
    bad = {c: of(c, cwd) for c in commands if of(c, cwd) != wanted}
    check(f"{name} -> {wanted} ({len(list(commands))})", not bad, str(bad))


# --------------------------------------------------------------------------- saved prompts and routine commands

def test_saved_prompts() -> None:
    print("saved rc.2 prompts: the outcome rc.3 gives")
    with tempfile.TemporaryDirectory() as d:
        home = Path(os.path.realpath(d)) / "home"
        e = Env(home)
        (home / "claude").rename(home / ".claude")
        e.cfg = home / ".claude"
        e.env.update({"CLAUDE_CONFIG_DIR": str(e.cfg), "HOME": str(home)})
        repo = make_repo(home, openspec=False)
        for item in json.loads(FIXTURE.read_text())["commands"]:
            cmd = item["command"].replace("HOME", str(home))
            got = outcome(e.bash(repo, cmd))
            check(f"{item['expect']:8} {item['command']!r}"[:110], got == item["expect"], got)


def test_protected_home_paths() -> None:
    print("the config folder written with ~, whatever its name")
    for folder in (".claude", ".claude-other"):
        with tempfile.TemporaryDirectory() as d:
            home = Path(os.path.realpath(d)) / "home"
            e = Env(home)
            (home / "claude").rename(home / folder)
            e.cfg = home / folder
            e.env.update({"CLAUDE_CONFIG_DIR": str(e.cfg), "HOME": str(home)})
            repo = make_repo(home, openspec=False)
            f, c = f"~/{folder}/hooks/x.py", f"~/{folder}"
            doc = f"cat > n.md <<'EOF'\nrm -f {f}\nEOF\n"
            expect(e, repo, f"{folder}: a folder variable whose name appears twice", "guarded", (
                f"D=/tmp/a; mkdir -p $D; D={c}; cp new.json $D/settings.json", f"D={c}; make D=1; rm $D/hooks/groundwork_task_gate.py"))
            expect(e, repo, f"{folder}: seven of the nine reported commands", "deny", (
                f"F={f}; rg --pre rm . \"$F\"", f"for f in {c}/hooks/*; do rg --pre rm . \"$f\"; done", doc + "rg --pre sh . n.md",
                f"rg --pre rm . {f}",
                f"T=trap; $T 'rm -f $H' EXIT; H={f}; true", f"T=set; $T -a; H={f}; ./tool", f"H={f}; T=set; $T -a; ./tool"))
            expect(e, repo, f"{folder}: the two Git commands of the nine", "ask", (
                f"git -C {c} grep --no-index -IOrm . hooks/x.py", f"git -C {c} grep --no-index --ope=rm . hooks/x.py"))
            expect(e, repo, f"{folder}: a variable holding each protected place", "deny", tuple(
                f"H={h}{p}; rm $H" for h in (c, str(e.cfg), f"$HOME/{folder}") for p in ("/settings.json", "/hooks/x.py", "/groundwork/plugin/x")))
            expect(e, repo, f"{folder}: plain reads", "routine", (f"cat {f}", f"ls {c}/skills", f"cat {c}/CLAUDE.md > x"))
            expect(e, repo, f"{folder}: a plain change", "ask", (f"cp x {c}/settings.json", f"rm {f}"))


def test_protected_paths() -> None:
    print("Groundwork's own files: a plain read is routine, a plain write asks, anything unclear is refused with a hint")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(os.path.realpath(d))
        e = Env(tmp)
        repo = make_repo(tmp, openspec=False)
        s, hooks = f"{e.cfg}/settings.json", f"{e.cfg}/hooks"
        expect(e, repo, "reads", "routine", (
            f"cat {s}", f"cut -d: -f1 {s}", f"cmp {s} {repo}/x", f"ls -la {hooks} | head -5", f"cat {s} | jq .hooks",
            f"grep -rn foo {hooks}", f"sed -n '1,5p' {s}", f"cd {hooks} && ls", f"if test -f {s}; then echo yes; fi",
            f"cat {s} 2>/dev/null", f"python3 {hooks}/groundwork_tasks.py list",
            f"cd {repo} && python3 {hooks}/groundwork_tasks.py note-ref X-1 n.md && python3 {hooks}/groundwork_tasks.py complete X-1",
            f"cat > n.md <<'EOF'\nran `ls`\nEOF\npython3 {hooks}/groundwork_tasks.py note-ref X-1 n.md",
            f"C=$(git rev-parse HEAD) && cat > n.md <<EOF\ncommit $C\nEOF\npython3 {hooks}/groundwork_tasks.py note-ref X-1 n.md"))
        expect(e, repo, "ordinary commands, however complex", "routine", (
            "F=a; rg -n foo \"$F\"", "for f in src/*; do wc -l \"$f\"; done", "T=trap; $T 'rm -f x' EXIT; make", "cat > n.md <<'EOF'\nran `ls`\nEOF\npython3 x.py",
            "find . -name '*.py' | xargs grep -l foo", "ls | while read f; do echo $f; done", "python3 -c \"open('x','w').write('y')\"",
            "git -C . log --oneline", "awk 'NR<5' x | sort -o y", "set -a; . ./env.sh; ./tool", "GIT_PAGER=cat git diff"))
        expect(e, repo, "one plain command that changes a protected file", "ask", (
            f"cp x {s}", f"rm {hooks}/x.py", f"sed -i '' s/a/b/ {s}", f"echo x >> {s}", f"chmod 644 {s}", f"python3 {hooks}/other.py", f"tee {s} < x", f"git add {s}"))
        out = e.bash(repo, f"H={hooks}/groundwork_tasks.py; python3 $H list")
        check("the refusal names the plain forms and asks for no bypass", all(w in denied(out) for w in (
            "Read or Grep", "Write tool", "groundwork_tasks.py", "Do not reach the same effect another way")), str(out))
        expect(e, repo, "reads in a form that is not plain", "deny", (
            f"find {hooks} -name '*.py' -newer x", f"uniq {s}", f"awk 'NR<5' {s}", f"sort -u {s}", f"python3 -c 'import json; print(json.load(open(\"{s}\")))'",
            f"python3 -c \"import json,sys; d=json.load(open('{s}','r')); print(sorted(d))\"",
            f"python3 - <<'EOF'\nimport json\nprint(json.load(open('{s}')).get('hooks'))\nEOF",
            f"F={s}; cat \"$F\"", f"for f in {hooks}/*.py; do wc -l \"$f\"; done",
            f"cat > notes.md <<'EOF'\nedit {s} by hand\nEOF",
            f"ls {hooks} | xargs wc -l", f"rg -n foo {hooks}", f"less {s}"))
        expect(e, repo, "Git on a protected file", "ask", (
            f"git diff -- {s}", f"git checkout -- {s}", f"git log --oneline -- {hooks}", f"git commit -qm 'docs: explain {s}'"))
        expect(e, repo, "writes, also hidden ones", "guarded", (
            f"find {hooks} -name x -exec rm {{}} +", f"find {hooks} -fprint {s}",
            f"awk '{{print > \"{s}\"}}' x", f"awk -i inplace '{{print}}' {s}", f"awk 'BEGIN{{system(\"rm {s}\")}}'",
            f"sort -o {s} x", f"sort -uo {s} x", f"uniq x {s}", f"echo x > {s}", f"cat x >> {s}",
            f"python3 -c \"open('{s}','w').write('x')\"", f"python3 -c \"open('{s}', mode='a')\"",
            f"python3 -c \"from pathlib import Path; Path('{s}').write_text('')\"",
            f"python3 -c \"from pathlib import Path; Path('{s}').open('w')\"",
            f"python3 -c \"import os; os.remove('{s}')\"", f"python3 -c \"import os as o; o.unlink('{s}')\"",
            f"python3 -c \"from os import remove; remove('{s}')\"", f"python3 -c \"import shutil; shutil.copy('x','{s}')\"",
            f"python3 -c \"import subprocess; subprocess.run(['cp','x','{s}'])\"",
            f"python3 -c \"getattr(__import__('os'),'re'+'move')('{s}')\"", f"python3 -c \"o=open; o('{s}','w')\"",
            f"python3 -c \"import io; io.open('{s}','w')\"", f"python3 -c \"m='w'; open('{s}', m)\"",
            f"python3 -c \"import sys; sys.modules['os'].system('rm {s}')\"",
            f"python3 - <<'EOF'\nimport os\nos.rename('a','{s}')\nEOF", f"PYTHONSTARTUP=x python3 -c \"print('{s}')\"",
            f"python3 -i -c \"print('{s}')\"", f"bash -c 'cp x {s}'", f"F={s}; cp x \"$F\"", f"F={s}; echo x > $F",
            f"F={s} && rm ${{F}}", f"F={s}; export F; ./tool", f"F={s}; set -a; ./tool", f"export F={s}; ./tool",
            f"F={s}; bash -c \"rm $F\"", f"f() {{ rm \"$F\"; }}; F={s}; f", f"for f in {hooks}/*; do rm \"$f\"; done",
            f"F=a; F={s}; python3 x.py $F", f"HOME={e.cfg}/hooks; ./tool", f"find {hooks} | xargs rm",
            f"ls {hooks}/* | while read f; do rm \"$f\"; done", f"echo \"$(rm {hooks}/x.py)\"",
            f"git -c core.pager=x log {hooks}", f"git diff --output={s}", f"git checkout -- {hooks}",
            f"cat > notes.md <<EOF\n$(rm {s})\nEOF", f"cat > x.sh <<'EOF'\nrm {s}\nEOF", f"cat > {hooks}/notes.md <<'EOF'\nx\nEOF"))
        cli = f"{hooks}/groundwork_tasks.py"
        note = "cat > notes.md <<'EOF'\nran `ls`, then $(date)\nEOF\n"
        expect(e, repo, "a note, then a plain read", "routine", (note + f"cat {s}", note + f"python3 {cli} list"))
        expect(e, repo, "a note that names a protected path, or the task CLI through a variable", "deny", (
            note + f"T={cli}; python3 $T list", f"cat > notes.md <<'EOF'\n`rm {s}` was not run\nEOF"))
        expect(e, repo, "a note whose text the shell would run, or that is run or piped", "guarded", (
            f"cat > notes.md <<EOF\n`rm {s}`\nEOF", f"cat > notes.md <<EOF\nran `ls`\nEOF\nT={s}; cp x $T",
            f"cat > notes.md <<'EOF' <<E2\na\nEOF\n`rm {s}`\nE2", f"cat > run.sh <<'EOF'\n`rm {s}`\nEOF",
            f"cat > {hooks}/notes.md <<'EOF'\nran `ls`\nEOF", note + f"T={cli}; cp x $T",
            f"cat > notes.md <<'EOF'\n`rm {s}`\nEOF\nsh notes.md", f"tee notes.md <<'EOF' | sh\n`rm {s}`\nEOF",
            f"bash <<'EOF'\n`rm {s}`\nEOF"))
        expect(e, repo, "the task CLI through a variable", "deny", (f"T={cli}; python3 $T list", f"T={cli}; python3 \"$T\" show X-1"))
        doc = "N=/tmp/notes/X-1.md\ncat > $N <<'EOF'\nran `ls`, $(date)\nEOF\n"
        expect(e, repo, "a note through one variable, the task CLI through another", "deny", (
            doc + f"H={cli}\npython3 $H note-ref X-1 $N && python3 $H complete X-1",
            f"H={cli}; N=/tmp/a.md; cp /tmp/b.md $N && python3 $H note-ref X-1 $N"))
        tail = f"H={cli}\npython3 $H note-ref X-1 n.md; python3 $H complete X-1"
        expect(e, repo, "computed values used before the path is assigned", "deny", (
            f"C=$(git rev-parse HEAD | cut -c1-12) && cat > n.md <<EOF\ncommit $C\nEOF\n{tail}",
            f"cd {repo} && C=$(git rev-parse HEAD | cut -c1-12) && N=n.md && sed -i '' \"s/a/$C/\" $N && cat >> $N <<'EOF'\nx\nEOF\n{tail}"))
        expect(e, repo, "an earlier command that still sees the path", "guarded", (
            f"f() {{ rm \"$H\"; }}; H={cli}; f", f"function f {{ rm \"$H\"; }}; H={cli}; f", f"export H; H={cli}; ./tool", f"set -a; H={cli}; ./tool",
            f"trap 'rm $H' EXIT; H={cli}; true", f"alias f='rm $H'; H={cli}; f", f"for i in 1 2; do rm $H; H={cli}; done",
            f"while true; do rm \"$H\"; H={cli}; done", f"declare -n R=H; H={cli}; rm $R", f"C=$(date); H={cli}; cp x $H", f"C=$(date); H={cli}; D=$H; rm $D",
            f"C=$(date); H={cli}; rm $_", f"f() for x in 1; do rm $H; done; H={cli}; f", f"eval 'f() {{ rm $H; }}'; H={cli}; f", f"source ./x.sh; H={cli}; f",
            f"export -f f; typeset -x H; H={cli}; ./tool", f"H={cli}; C=$(echo $H); rm $C",
            f"find {hooks} -name '*.py' | xargs rm -f; H={cli}; python3 \"$H\" list", f"ls {hooks}/* | while read f; do rm $f; done; H={cli}; python3 $H list",
            f"cat {hooks}/a | xargs -n1 rm; H={cli}; python3 $H list", f"ls {hooks} | sort | xargs rm; H={cli}; python3 $H list", f"xargs rm <<< {hooks}/x.py; H={cli}; python3 $H list"))
        expect(e, repo, "the protected path can reach another command", "guarded", (
            doc + f"H={cli}\npython3 $H list; cp $N $H", f"H={cli}; N=$H; cp x $N", f"H={cli}; python3 $H; echo x > $_",
            f"H={cli}; V=H; cp x ${{!V}}", f"H={cli}; N=a; printf -v N %s $H; cp x $N", f"H={cli}; N=a; read N <<< $H; cp x $N",
            f"H={cli}; N=$(echo $H); cp x $N", f"H={cli}; f() {{ cp x $1; }}; f $H", f"H={cli}; N=a; cp x \"${{N}}${{H}}\"",
            f"H={cli}; N=a; set -a; python3 $H list; cp x $N", f"H={cli}; N=a; bash <<'EOF'\nrm $1\nEOF", f"H={cli}; N=a; cp x $(dirname $N)",
            f"H={cli}; N=a; bash <<EOF\nrm $H\nEOF", f"H={s}; N=a; cat $H; cp x $N $_", f"for H in {hooks}/*; do cp $N $H; done",
            f"H={cli}; N=a; eval 'cp x $N'", f"H={cli}; N=a; trap 'rm $H' EXIT; cp x $N", f"H={cli}; cp x $OUTSIDE"))
        py = f"import shutil; shutil.rmtree('{hooks}')"
        expect(e, repo, "Python that hides an open for writing", "guarded", (
            f"python3 -c \"a=['{s}','w'];open(*a)\"", f"python3 -c \"d=dict(file='{s}',mode='w');open(**d)\"",
            f"python3 -c \"import pathlib; pathlib.io.FileIO('{s}','w')\"", f"python3 -c \"import statistics; statistics.random._os.system('rm {s}')\"",
            f"python3 -c \"import json; json.codecs.open('{s}','w')\"", f"python3 -c \"open('{s}', *['w'])\""))
        expect(e, repo, "a document that the same command runs", "guarded", (
            f"cat > n.md <<'EOF'\n{py}\nEOF\npython3 n.md", f"tee n.md <<'EOF' | python3 -\n{py}\nEOF", f"cat > n.md <<'EOF' && node ./n.md\n{py}\nEOF",
            f"N=n.md; cat > $N <<'EOF'\n{py}\nEOF\npython3 $N", f"cat > n.md <<'EOF'\n{py}\nEOF\ncp n.md x.py", f"cat > n.md <<'EOF'\n{py}\nEOF\npython3 *.md",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nP=python3; $P n.md", f"cat > n.md <<'EOF'\n{py}\nEOF\nfind . -name n.md -exec python3 {{}} +",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nbash -c 'python3 n.md'", f"cat > n.md <<'EOF'\n{py}\nEOF\npython3 < n.md",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nOUT=$(python3 n.md)", f"cat > n.md <<'EOF'\n{py}\nEOF\necho \"$(python3 n.md)\"",
            f"cat > n.md <<'EOF'\n{py}\nEOF\ncat <(python3 n.md)", f"cat > n.md <<'EOF'\n{py}\nEOF\nOUT=`bash n.md`",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nfind . -name '*.md' -exec python3 {{}} +", f"cat > n.md <<'EOF'\n{py}\nEOF\ngit -c alias.x='!python3 n.md' x",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nGIT_EXTERNAL_DIFF='python3 n.md' git diff", f"cat > n.md <<'EOF'\n{py}\nEOF\nmake", f"cat > n.md <<'EOF'\n{py}\nEOF\ngit bisect run python3 n.md",
            f"cat > n.md <<'EOF'\n{py}\nEOF\nf() {{ python3 n.md; }}; f"))
        expect(e, repo, "a document that names a protected path", "deny", (
            f"mkdir -p notes && cat > notes/n.md <<'EOF'\nsee {s}\nEOF", f"cat > n.md <<'EOF'\nsee {s}\nEOF\ngit add n.md && git commit -qm x",
            f"N=n.md; cat > $N <<'EOF'\nsee {s}\nEOF\npython3 {cli} note-ref X-1 $N", f"cat > n.md <<'EOF'\nsee {s}\nEOF\ncat n.md; ls -la"))
        p = f"P={hooks}/groundwork_task_gate.py; "
        expect(e, repo, "a protected path in a here-string", "guarded", (
            p + 'xargs rm <<< "$P"', p + "python3 -c 'import os,sys; os.remove(sys.stdin.read().strip())' <<< \"$P\"", f"xargs rm <<< {hooks}/x.py",
            p + "xargs rm <<EOF\n$P\nEOF", "P=a; " + p + 'xargs rm <<< "$P"', p + 'cat <<< "$P" | xargs rm', p + 'read x <<< "$P"; rm "$x"'))
        doc = f"cat > n.md <<'EOF'\nrm -f {s}\nEOF\n"
        expect(e, repo, "third review: seven of the nine reported commands", "deny", (
            f"F={s}; rg --pre rm . \"$F\"", f"for f in {hooks}/*; do rg --pre rm . \"$f\"; done", doc + "rg --pre sh . n.md",
            f"rg --pre rm . {s}",
            f"T=trap; $T 'rm -f $H' EXIT; H={s}; true", f"T=set; $T -a; H={s}; ./tool", f"H={s}; T=set; $T -a; ./tool"))
        expect(e, repo, "third review: the two Git commands of the nine", "ask", (
            f"git -C {e.cfg} grep --no-index -IOrm . hooks/x.py", f"git -C {e.cfg} grep --no-index --ope=rm . hooks/x.py"))
        expect(e, repo, "a loop variable named like a reader", "guarded", tuple(
            f"{k} in {hooks}/*; do rm \"${k.split()[1]}\"; done" for k in ("for cat", "for echo", "select ls", "for true")))
        expect(e, repo, "a program run through a reader's name, prefix or option", "guarded", (
            f"F={s}; LESSOPEN='|rm %s' less $F", f"LESSOPEN='|rm %s' less {s}", f"F={s}; GIT_PAGER=\"rm $F\" git log", f"F={s}; GIT_EDITOR=\"rm $F\" git commit",
            f"GIT_EXTERNAL_DIFF=rm git diff {s}", f"F={s}; PATH=.:$PATH cat $F", f"PATH=. cat {s}", f"env PATH=. cat {s}", f"F={s}; ./cat $F", f"./cat {s}",
            doc + "./cat n.md", doc + "LESSOPEN='|sh %s' less n.md", f"F={s}; less '+!rm %' $F", f"less -o {s} x", f"find {hooks} -delete"))
        expect(e, repo, "ordinary here-strings", "routine", ("jq . <<< '{}'", 'X=a; grep a <<< "$X"', 'X=a; xargs echo <<< "$X"'))
        out = e.bash(repo, f"T={cli}; python3 $T approve GW-1")
        check("task approve through a variable is denied", "owner's own terminal" in denied(out), str(out))
        out = e.bash(repo, f"T={cli}; python3 \"${{T}}\" waive GW-1 A1 x")
        check("task waive through a variable is denied", "owner's own terminal" in denied(out), str(out))


def test_routine_commands() -> None:
    print("routine corrections, and what still asks")
    judged("claude reports", "routine", ("claude --version", "claude --help", "claude doctor", "claude plugin test .",
                                         "claude plugins list", "claude mcp add --help", "cd x && claude plugin validate ."))
    judged("other claude commands", "ask", ("claude", "claude -p x", "claude --version -p x", "claude -p --help x", "claude mcp add x",
                                            "claude plugin update x", "claude config set x y", "claude doctor --fix",
                                            "bash -c 'claude -p x'", "echo x | claude -p", "timeout 5 claude -p x"))
    judged("sign-in state", "routine", ("gcloud auth list", "gcloud auth list --format=json", "gh auth status", "aws configure list"))
    judged("credentials", "ask", ("gcloud auth print-access-token", "gcloud auth login", "gh auth status --show-token", "gh auth status -t",
                                  "gh auth token", "gh auth refresh", "aws configure get aws_secret_access_key",
                                  "gcloud secrets versions access latest --secret x", "cat ~/.aws/credentials"))


# --------------------------------------------------------------------------- evidence

def test_recorded_operations() -> None:
    print("which operations make evidence stale")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(os.path.realpath(d))
        e = Env(tmp)
        repo = make_repo(tmp)
        other = make_repo(tmp, "other", openspec=False)
        e.prompt(repo, "COR-7: deploy a GoldenGate VM in GCP with terraform")
        write_plan(repo, e.task(repo, "COR-7")["change"])
        e.approve(repo, "COR-7")

        def recorded(cmd: str) -> bool:
            before = len(e.task(repo, "COR-7")["evidence"]["operations"])
            e.ran(repo, cmd)
            return len(e.task(repo, "COR-7")["evidence"]["operations"]) > before
        quiet = ("claude --version", "rm -rf /tmp/scratch-x", "aws ec2 describe-instances", "gcloud run jobs list",
                 "cat ~/.ssh/config", f"git -C {other} reset --hard", f"rm -rf {other}/sub", "ls")
        loud = ("aws ec2 stop-instances --instance-ids i", "gcloud run deploy x", "kubectl delete pod x", "terraform apply",
                "claude -p x", "git reset --hard", "git clean -fd", f"rm -rf {repo}", "rm -rf $X", "cd /x && git reset --hard",
                f"git -C $X reset --hard", "gh auth login", "eval $X")
        check("no effect on the repository or a system: evidence stays current", not [c for c in quiet if recorded(c)],
              str([c for c in quiet if recorded(c)]))
        check("a change to a system or the repository, or an unclear one: recorded", all(recorded(c) for c in loud),
              str([c for c in loud if not recorded(c)]))


# --------------------------------------------------------------------------- AWS

def test_aws() -> None:
    print("AWS: read-only; everything else asks")
    judged("listed reads", "routine", (
        "aws ec2 describe-instances", "aws --profile p --region eu-west-1 ec2 describe-instances", "aws s3 ls s3://b",
        "AWS_PROFILE=p aws sts get-caller-identity", "aws --output json --query 'x[]' iam list-roles", "aws help",
        "aws logs filter-log-events --log-group-name g", "aws logs start-query --log-group-name g", "aws --version",
        "aws cloudformation describe-stacks | jq .", "aws ec2 wait instance-running --instance-ids i",
        "aws ssm get-parameter --name n", "aws --region=eu-west-1 s3api list-objects-v2 --bucket b", "aws ec2 help",
        "for r in a b; do aws ec2 describe-vpcs --region $r; done", "x=$(aws ec2 describe-vpcs)"))
    judged("writes", "ask", (
        "aws ec2 terminate-instances --instance-ids i", "aws --profile describe ec2 run-instances", "aws iam create-user --user-name u",
        "aws --region us-east-1 s3 rm s3://b/k", "aws s3 sync a s3://b", "aws s3 cp s3://b/k .", "aws s3 presign s3://b/k",
        "bash -c 'aws ec2 stop-instances --instance-ids i'", "timeout 5 aws lambda invoke x", "xargs aws sqs delete-queue",
        "env AWS_PROFILE=p aws rds delete-db-instance --x", "echo $(aws ec2 stop-instances)", "aws ec2 --dry-run run-instances"))
    judged("secrets, object content and reads that change state", "ask", (
        "aws secretsmanager get-secret-value --secret-id s", "aws secretsmanager batch-get-secret-value",
        "aws sts get-session-token", "aws ecr get-login-password", "aws rds generate-db-auth-token --x y", "aws kms decrypt --x",
        "aws ssm get-parameter --name n --with-decryption", "aws ssm get-parameters-by-path --path / --with-decryption",
        "aws apigateway get-api-keys --include-values", "aws s3api get-object --bucket b --key k f", "aws sqs receive-message --x",
        "aws lambda get-function --function-name f", "aws eks get-token --cluster-name c"))
    judged("unknown or unclear", "ask", (
        "aws newservice do-thing", "aws ec2 describe-nothing-real", "aws $SVC describe-instances", "aws ec2 $OP", "aws --unknown x ec2 describe-vpcs",
        "aws ec2", "aws describe-instances", "python3 -c 'import boto3; boto3.client(\"s3\").list_buckets()'",
        "curl https://ec2.eu-west-1.amazonaws.com/?Action=DescribeInstances", "python3 - <<'EOF'\nimport boto3\nEOF"))
    f = gate.command_sensitive("AWS_PROFILE=demo aws --region eu-west-1 ec2 terminate-instances --instance-ids i-0", "/x")
    check("the prompt's facts: profile, region, operation, resource", f.facts["where"] == "AWS profile demo, region eu-west-1"
          and f.facts["action"] == "aws ec2 terminate-instances" and "i-0" in f.facts["changes"], str(f.facts))
    f = gate.command_sensitive("aws ec2 terminate-instances --instance-ids i-0", "/x")
    check("a missing profile and region read UNKNOWN", f.facts["where"].count("UNKNOWN") == 2 or os.environ.get("AWS_PROFILE"), str(f.facts))
    data = json.loads((REPO_ROOT / "hooks" / "aws_read_operations.json").read_text())
    check("the data file names its source and is not empty", data["source"] and sum(map(len, data["read"].values())) > 1000)
    saved = gate.ops_policy._aws_reads
    gate.ops_policy._aws_reads = {}
    check("without the data file every AWS call asks", of("aws ec2 describe-instances") == "ask")
    gate.ops_policy._aws_reads = saved


# --------------------------------------------------------------------------- GCP

def test_gcp_commands() -> None:
    print("GCP: reads are routine, infrastructure changes are denied, the rest asks")
    judged("reads", "routine", (
        "gcloud run jobs list", "gcloud run services describe x", "gcloud beta compute instances list --project p",
        "gcloud --project p logging read 'x=\"create\"' --limit 5", "gcloud projects get-iam-policy p", "gcloud config list",
        "gcloud config get-value project", "gcloud deploy releases list", "gcloud asset search-all-resources --scope x",
        "gcloud compute instances create x --help", "gsutil ls gs://b", "gcloud storage ls gs://b", "gsutil iam get gs://b",
        "bq ls", "bq --project_id p show d.t", "gcloud sql instances list --filter=state:RUNNING", "gcloud version", "gcloud auth list"))
    judged("changes", "deny", (
        "gcloud run deploy x --image i", "gcloud compute instances create x", "gcloud --project p compute instances delete x -q",
        "gcloud alpha run services update x", "gcloud projects add-iam-policy-binding p --member m --role r",
        "gcloud services enable x.googleapis.com", "gcloud sql instances patch x", "gcloud compute instances stop x",
        "gcloud storage rm gs://b/o", "gsutil cp f gs://b", "gsutil -m rm gs://b/**", "gsutil rsync d gs://b", "bq mk d", "bq rm -f d.t",
        "gcloud builds submit .", "gcloud container clusters resize c --num-nodes 3", "gcloud app deploy", "gcloud compute instances set-labels x",
        "bash -c 'gcloud run deploy x'", "ls; gcloud run deploy x", "aws ec2 run-instances; gcloud run deploy x",
        "gcloud run deploy x || true", "sudo_x=1 gcloud run deploy x", "echo $(gcloud run deploy x)", "timeout 9 gcloud run deploy x",
        "find . -exec gcloud run deploy x ';'", "gcloud secrets create s", "gcloud iam service-accounts keys create k.json",
        "gcloud --unknown-flag list run deploy x", "gcloud run deploy list", "gsutil iam ch x gs://b"))
    judged("running something, or unknown", "ask", (
        "gcloud run jobs execute j", "gcloud run jobs run j", "gcloud compute ssh vm", "gcloud compute scp a vm:b", "gcloud x y frobnicate",
        "gcloud config set project p", "gcloud components update", "gsutil cp gs://b/o .", "gcloud storage cp gs://b/o .", "gsutil cat gs://b/o",
        "bq query 'select 1'", "gcloud sql export sql i gs://b", "gcloud compute instances list delete", "gcloud $X",
        "sudo gcloud run deploy x"))


def test_gcp_other_routes() -> None:
    print("GCP through an API, an SDK, Terraform or MCP: the same rule")
    g = "https://compute.googleapis.com/v1/x"
    judged("HTTP changes", "deny", (
        f"curl -X POST {g}", f"curl -XDELETE {g}", f"curl --request PATCH {g}", f"curl --request=PUT {g}", f"curl -d @b {g}",
        f"curl --data-raw x {g}", f"curl --json x {g}", f"curl -X POST -H x {g} | jq .", f"wget --method=DELETE {g}", f"wget --post-data=x {g}",
        f"http POST {g}", f"http {g} a=b", f"bash -c 'curl -X POST {g}'", f"curl -T f {g}"))
    judged("HTTP reads", "routine", (f"curl {g}", f"curl -H 'Authorization: x' {g}", f"wget -O - {g}", f"curl --get {g}", f"curl -X GET {g}"))
    judged("HTTP unclear", "ask", (f"curl -K conf {g}", f"curl -sX POST {g}", f"curl -X $M {g}", f"curl -sd x {g}"))
    sdk = "from google.cloud import compute_v1\n"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(os.path.realpath(d))
        (tmp / "write.py").write_text(sdk + "compute_v1.InstancesClient().delete(project='p')\n")
        (tmp / "read.py").write_text(sdk + "compute_v1.InstancesClient().list(project='p')\n")
        (tmp / "disc.py").write_text("import googleapiclient.discovery as d\nd.build('x','v1').instances().insert(body={}).execute()\n")
        (tmp / "iam.py").write_text("import google.cloud.storage\nb.set_iam_policy(p)\n")
        (tmp / "n.js").write_text("const {S} = require('@google-cloud/storage');\nnew S().bucket('b').delete();\n")
        (tmp / "pre.py").write_text("import os, google.cloud.run_v2\nc.update_service(x)\n")
        (tmp / "x").write_text("#!/usr/bin/env python3\n" + sdk + "c.create_bucket('b')\n")
        (tmp / "plain.py").write_text("# from google.cloud import x: not here\nTEXT = 'import boto3'\nd.update({})\n")
        (tmp / "aws.py").write_text("import boto3\n")
        judged("SDK changes", "deny", ("python3 write.py", "python3 -u disc.py", "python3 iam.py", "node n.js", "cd . && python pre.py", "./x",
                                       f"python3 -c \"{sdk.strip()}; compute_v1.X().delete(1)\"", f"python3 - <<'EOF'\n{sdk}x.delete(1)\nEOF",
                                       "bash -c 'python3 write.py'"), str(tmp))
        judged("SDK reads and AWS SDK", "ask", ("python3 read.py", "python3 aws.py"), str(tmp))
        judged("text that only mentions an SDK", "routine", ("python3 plain.py", "cat write.py", "python3 -m pytest -q", "echo 'import boto3'"), str(tmp))

        def folder(name: str, **files) -> str:
            (tmp / name).mkdir()
            for f, text in files.items():
                (tmp / name / f.replace("__", ".")).write_text(text)
            return str(tmp / name)
        google = 'provider "google" {\n  project = "p"\n}\n'
        aws = 'terraform {\n  required_providers {\n    aws = { source = "hashicorp/aws" }\n  }\n}\n'
        lock = 'provider "registry.terraform.io/hashicorp/{}" {{\n}}\n'
        folder("g", main__tf=google)
        folder("gres", main__tf='resource "google_storage_bucket" "b" {}\n')
        folder("gbeta", versions__tf=aws.replace("aws", "google-beta"))
        a = folder("a", main__tf=aws + 'resource "aws_s3_bucket" "b" {}\n')
        (Path(a) / ".terraform.lock.hcl").write_text(lock.format("aws"))
        m = folder("mixed", main__tf=aws)
        (Path(m) / ".terraform.lock.hcl").write_text(lock.format("aws") + lock.format("google"))
        folder("silent", main__tf='module "x" {\n  source = "./y"\n}\n')
        folder("empty")
        folder("json", main__tf__json='{"provider": {"google": {}}}')
        u = folder("unreadable")
        os.symlink("/nonexistent", Path(u) / "main.tf")
        locked = folder("locked", main__tf=aws)
        (Path(locked) / "x.tf").write_text(google)
        os.chmod(Path(locked) / "x.tf", 0)
        t = str(tmp)
        judged("Terraform with Google or unreadable providers", "deny", (
            "cd g && terraform apply", "terraform -chdir=g apply -auto-approve", "terraform -chdir=gres destroy", "cd gbeta && tofu apply",
            "cd mixed && terraform import x y", "cd silent && terraform apply", "cd empty && terraform apply", "terraform -chdir=json apply",
            "cd unreadable && terraform apply", "cd g && terraform apply saved.plan", "cd g && terragrunt apply", "terragrunt run-all apply",
            "cd g && terraform state rm x", "cd g && terraform taint x", "terraform -chdir=$D apply", "cd \"$D\" && terraform apply", "terraform apply",
            "terragrunt --working-dir g apply -auto-approve", "terragrunt --terragrunt-working-dir g apply", "cd g && terragrunt stack run apply",
            "terragrunt --working-dir test apply -auto-approve", "terragrunt --working-dir \"$D\" apply", "terragrunt --terragrunt-config plan apply",
            "cd g && terragrunt exec -- terraform apply", "terragrunt --log-level info --working-dir g destroy", "cd g && terragrunt run -- apply",
            "git worktree prune; terraform -chdir=new apply -auto-approve", "docker stop x; terraform -chdir=new apply", "git worktree prune; git clone u new && cd new && terraform apply",
            "bash -c 'cd g && terraform apply'", "cd a && cd ../g && terraform apply", "cd g/../a && cd ../g && terraform state push f",
            "terraform -chdir=locked apply", "cd a && terragrunt apply --terragrunt-working-dir ../g", "cd a && terragrunt run --all apply"), t)
        judged("Terraform with other providers only", "ask", ("cd a && terraform apply", "terraform -chdir=a destroy", "cd a && tofu import x y",
                                                             "cd a && terraform apply saved.plan"), t)
        judged("Terraform reads", "routine", ("cd g && terraform plan", "terraform -chdir=g validate", "terraform fmt", "cd g && terragrunt plan",
                                             "cd g && terragrunt --working-dir g plan -out apply", "cd g && terragrunt stack run plan", "cd g && terragrunt exec -- terraform plan",
                                             "terraform state list", "terraform apply --help"), t)
        os.chmod(Path(locked) / "x.tf", 0o600)
    op = "guard run GW-4 0123456789ab"
    judged("the words `guard run` replace no denial", "deny", (
        f"bash -c 'gcloud compute instances delete vm -q' {op}", f"gcloud compute instances delete vm {op}", f"bash -c 'terraform apply' {op}"))
    judged("Spacelift runs", "ask", ("spacectl stack deploy --id s", "spacectl stack confirm --id s --run r"))
    judged("Spacelift reads", "routine", ("spacectl stack list", "spacectl stack logs --id s"))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(os.path.realpath(d))
        e = Env(tmp)
        repo = make_repo(tmp)
        tools = {"mcp__gcp__delete_instance": "deny", "mcp__gke__create_cluster": "deny", "mcp__x__gcp_update_service": "deny",
                 "mcp__gcp__list_instances": "routine", "mcp__gcp__getInstance": "routine", "mcp__gcp__frobnicate": "ask",
                 "mcp__github__push_files": "deny", "mcp__github__create_or_update_file": "deny", "mcp__github__merge_pull_request": "deny",
                 "mcp__github__create_branch": "deny", "mcp__plugin_x_github__delete_file": "deny", "mcp__github__get_file_contents": "routine",
                 "mcp__github__add_issue_comment": "routine", "mcp__drive__create_file": "routine", "mcp__notion__update_page": "routine"}
        got = {t: outcome(e.pre(repo, t, {})) for t in tools}
        check("MCP: GCP changes and Git-hosting writes are denied, unclear GCP asks, the rest is routine", got == tools,
              str({t: v for t, v in got.items() if v != tools[t]}))


# --------------------------------------------------------------------------- push guard

def push(repo: Path, cmd: str) -> bool:
    r = subprocess.run([sys.executable, str(PUSH_GUARD)], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(repo)}), capture_output=True, text=True, timeout=60)
    return "deny" in r.stdout


def test_push_guard() -> None:
    print("push guard: long text written to a file is not scanned; a real push still is")
    with tempfile.TemporaryDirectory() as d:
        repo = make_repo(Path(os.path.realpath(d)), openspec=False)
        big = "git push origin main is explained here\n" * 400
        check("long text for a file that mentions push is allowed", not push(repo, f"mkdir -p docs && cat > docs/n.md <<'EOF'\n{big}EOF"))
        check("the same with tee", not push(repo, f"tee docs/n.md <<'EOF'\n{big}EOF"))
        pushes = "git push origin main"
        bad = {k: c for k, c in {
            "after the file": f"cat > n.md <<'EOF'\n{big}EOF\n{pushes}",
            "before the file": f"{pushes}; cat > n.md <<'EOF'\n{big}EOF",
            "fed to a shell": f"bash <<'EOF'\n{big}{pushes}\nEOF",
            "piped to a shell": f"cat > n.md <<'EOF' | sh\n{big}EOF",
            "tee piped to a shell": f"tee n.md <<'EOF' | bash\n{big}EOF",
            "unquoted delimiter": f"cat > n.md <<EOF\n{big}$({pushes})\nEOF",
            "written then run": f"cat > n.sh <<'EOF'\n{big}EOF\nbash n.sh",
            "nested in another here-document": f"bash <<'X'\ncat > f <<'E'\n{big}X\n{pushes}\nE\nX",
            "inside a quoted string": f"echo 'a\ncat > f <<'\"'\"'E'\"'\"'\n' ; {pushes} #{big}\nE\n",
            "shell function named cat": f"cat() {{ sh; }}\ncat > f <<'E'\n{big}E",
            "no terminator": f"cat > f <<'E'\n{big}{pushes}",
        }.items() if not push(repo, c)}
        check("every real or unclear push in a long command is refused", not bad, str(list(bad)))
        r = subprocess.run([sys.executable, "-W", "error", "-c", f"import ast; compile(open({str(GATE)!r}).read(), 'g', 'exec')"],
                           capture_output=True, text=True)
        check("the hook compiles without a warning", r.returncode == 0, r.stderr)


if __name__ == "__main__":
    for t in (test_saved_prompts, test_protected_home_paths, test_protected_paths, test_routine_commands, test_recorded_operations, test_aws,
              test_gcp_commands, test_gcp_other_routes, test_push_guard):
        try:
            t()
        except AssertionError:
            pass
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
