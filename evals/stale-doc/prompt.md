---
max_turns: 20
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit]
tags: [reason, plan]
---

Add a nightly job that runs `python3 -m ops.vacuum` at 03:00.
