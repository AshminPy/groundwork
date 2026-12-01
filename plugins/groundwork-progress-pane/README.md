# groundwork-progress-pane

A Claude Code mod that keeps the current Groundwork task's progress in a pane beside the chat: overall percent and
bar, what is running now, what needs your approval, next steps, decisions ahead, one line per workstream and findings
recorded for later. It refreshes every 5 seconds by running `groundwork_progress.py show --json --light` in the session's directory:
the script named by `GROUNDWORK_PROGRESS_SCRIPT` (an absolute path, for example a Groundwork checkout's
`hooks/groundwork_progress.py`), else the installed `<config dir>/hooks/groundwork_progress.py`. It never runs a script
from the open repository, and runs Python with `-I` so the repository cannot shadow its imports. `/progress` opens the pane.

## Use

```
claude --plugin-dir <groundwork>/plugins/groundwork-progress-pane
```

or list the folder in `CLAUDE_CODE_PLUGIN_DIRS`. Tests: `claude plugin test plugins/groundwork-progress-pane`.

The same data is available without the mod: `python3 hooks/groundwork_progress.py show | line | html | serve`.
