---
status: partial
phase: 04-observability
source: [04-VERIFICATION.md]
started: 2026-05-04T03:15:00.000Z
updated: 2026-05-04T03:15:00.000Z
---

## Current Test

[awaiting human testing]

## Tests

### 1. OBS-03 — Langfuse Cloud token cost tracking
expected: After running a decision cycle with real Langfuse credentials, token usage and estimated LLM cost appear in Langfuse Cloud (cloud.langfuse.com) and are queryable per agent and in aggregate. The `claude-sonnet-4-6` model must be in Langfuse's pricing table (or manually added) for cost estimates to be non-zero.
result: [pending]

steps:
  1. Add real Langfuse credentials to `.env`: `OBSERVABILITY__LANGFUSE_PUBLIC_KEY=pk-lf-...`, `OBSERVABILITY__LANGFUSE_SECRET_KEY=sk-lf-...`
  2. Run one full decision cycle: `python -m trading_harness.pipeline` (or equivalent)
  3. Check cloud.langfuse.com → Traces — verify a trace appears with LLM node spans and token counts
  4. Check cloud.langfuse.com → Dashboard or query via Langfuse SDK for total token usage > 0

## Summary

total: 1
passed: 0
issues: 0
pending: 1
skipped: 0
blocked: 0

## Gaps
