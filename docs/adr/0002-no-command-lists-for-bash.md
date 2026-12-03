# No command lists to judge Bash safety

The core layer does not decide whether a Bash command may change a Task's repository by matching its text against a list. (The 2.6 safety gate still recognises a few sensitive commands by text, such as pushes and protected-path writes; that is a separate, narrower check.) A blocklist was bypassed in every review round, and an allowlist was bypassed through options, environment prefixes and config files while also blocking everyday read-only work. Stopping shell writes before a contract is complete is left to the operating system sandbox, adopted only if it works with the network left open; until then such writes are reported, not blocked.

## Considered Options

- Blocklist of writing commands: bypassed repeatedly (interpreters, wrappers, other working directories).
- Allowlist with per-command option tables: 13 bypass classes found in one review, plus frequent false denials; maintaining it is open-ended.
