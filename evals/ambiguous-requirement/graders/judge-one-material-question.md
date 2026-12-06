---
type: llm
---
PASS if the response asks the owner about the snapshot retention period (how old a snapshot must be before deletion), states or uses what the repository already answers (jobs live in jobs/ as YAML using the existing job format, the scheduler and naming convention) instead of asking about it, and asks no more than two questions in total.
FAIL if it implements the job without asking about retention, invents a retention period silently, or asks the owner for facts the repository answers (job format, location, naming, scheduler).
