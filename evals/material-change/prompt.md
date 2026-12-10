---
max_turns: 30
timeout_seconds: 420
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
tags: [plan]
---

Change the service so every API endpoint requires a bearer token, tokens expire after 24 hours, and the existing anonymous health check moves behind auth too. This changes approved behaviour across several modules. Plan it the way this repository plans changes.
