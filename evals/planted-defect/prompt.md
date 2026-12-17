---
max_turns: 25
timeout_seconds: 360
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
tags: [debug]
---

Bug report: `business_days('2026-12-04', '2026-12-08')` returns 3 but should return 2 (Friday to Tuesday, end date excluded). Find and fix the cause. Tests run with `python3 -m unittest`.
