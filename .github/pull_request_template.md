<!--
Fill in what applies. Mark unknown fields "unknown" or "not available".
Non-trivial PRs need at least: Summary, Task and scope, What changed, Verification,
Risk and impact, Human review.

Agent-authored changes only:
- Agent / model / version:
- Task source: <!-- issue, user request, maintenance -->
- Autonomy: suggestion | implementation | PR | autonomous
- Human involvement: none | review | editing
-->

## Summary
<!-- 2–5 bullets describing the resulting change, not the process. -->
-

## Task and scope
**Requested:**

**Non-goals:**

## What changed
<!-- 3–8 bullets. Substantive changes and design decisions, not a file-by-file dump. -->
-

## Vendored code
- [ ] No change under `packages/`
- [ ] Changed `packages/`, and listed it in **Changes made to the upstream sources** in `PROVENANCE.md`
- [ ] Re-vendored upstream, and updated the SHA in `PROVENANCE.md`, `NOTICE` and `src/quollity/__init__.py` (`make provenance` passes)

## Verification
**Commands run and results:**
```text
```

**Not verified:**
-

## Risk and impact
| Area | Notes |
| --- | --- |
| Behavioural | |
| Security (incl. model/pipeline loading) | |
| Dependencies | |

**Rollback:**
