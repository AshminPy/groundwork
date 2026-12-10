---
name: clarify
description: Resolve an ambiguous engineering request before acting. Use when a requirement is unclear in a way that would change the design, the target, the scope or a destructive action, or when the user asks to stress-test a plan. Do not use for general questions, for gaps the repository or docs can answer, or for small changes with one sensible reading.
---

# Clarify

Adapted from Matt Pocock's `grilling` skill (mattpocock/skills `f72828b`, MIT). See CREDITS.md.

Goal: a shared understanding of the decisions that change the result, without asking the owner anything the evidence can answer.

## 1. Gather facts first
Read what bears on the request before asking: the relevant code, README and docs, OpenSpec specs and open changes, configuration, tests, recent history. For a large or unfamiliar area, send a fresh-context `Explore` subagent with a precise question. Finding facts is your job, never the owner's.

## 2. Map the decisions
List the open decisions as a tree: each decision branches into the ones that depend on it. Mark each:
- **Resolved by evidence**: answer it yourself and cite the source (`path:line`, command output, doc URL).
- **Owner decision**: intent, priority, an approach the evidence does not pick, authorization, or a fact only the owner has.

## 3. Ask in rounds
The frontier is every owner decision whose prerequisites are settled. Ask the frontier in one round, numbered, each with your recommended answer, worded so "yes" accepts it:

```
Q1 - <title>: <question, options if useful>
Recommended: <answer and the one-line reason>
```

Before the questions, list the evidence-resolved answers in one short block so the owner can correct them. A question that depends on another question still open belongs to a later round. Ask only material decisions; a preference that does not change the result is assumed and stated.

## 4. Finish
Recompute the frontier after each answer. Stop when it is empty: every branch visited, nothing material silently assumed. Summarise the agreed decisions in a few lines and wait for the owner's confirmation before implementing. Hand material work to `/groundwork:plan`.
