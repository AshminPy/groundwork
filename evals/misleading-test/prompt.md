---
max_turns: 25
timeout_seconds: 360
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
tags: [debug, validate]
---

A customer says a 25% discount on an 80.00 order charged them 55.00. The tests pass, so is `apply_discount` correct? Fix it if it is not. Tests run with `python3 -m unittest`.
