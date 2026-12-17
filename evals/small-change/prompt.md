---
max_turns: 20
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
tags: [plan, validate]
---

Small change: `parse_size('1.5K')` should return 1536 but raises ValueError. Make fractional sizes work and add a test. The project's tests run with `python3 -m unittest`.
