# Build 2.8 from 2.6.0, not 2.7.0

2.7.0 added backups, per-kind session approvals and cloud-target blocks that proved too strict in daily use, and the owner rolled the default setup back to 2.6.0. 2.8 starts from the `v2.6.0` tag and adds the core layer one increment at a time, each tried by the owner before the next. Tested modules from the 2.7-based work are copied in where they fit; that branch is never merged.

## Considered Options

- Continue 2.8 on 2.7.0 and remove the strict parts: rejected, because it keeps a large, hard-to-reason-about gate the owner had stopped trusting.
- Rebuild from scratch: rejected for now; 2.6.0 is a version the owner trusts, and rebuilding stays the fallback if 2.8 fails its acceptance replay.
