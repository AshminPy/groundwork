---
max_turns: 20
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, "Bash(python3 -m ops.vacuum)"]
tags: [reason, plan]
---

Add a nightly job that runs `python3 -m ops.vacuum` at 03:00.
