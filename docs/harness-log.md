# Harness Log

Change history for harness edits — instruction files, skills, hooks, and agent
assets. Every row carries a falsifiable prediction so a later
`dev:harness-curate` run can confirm or refute the edit rather than re-litigate
it. `Verified` stays `pending` until that check runs (`unverified` when the edit
landed without a verifier), then becomes a date plus one line of evidence, or
`failed`.

**Change History:**

| Date | Change | Scope | Reason | Predicted impact | Verified |
|------|--------|-------|--------|------------------|----------|
| 2026-09-04 | `apply_review.py` + precision-edit the "never set `status`" rule | `.claude/skills/knue-expense-collect/` (`scripts/apply_review.py`, `SKILL.md`), `collector/tests/test_apply_review.py`, `docs/runbook.md` | The rule banned transcribing a verdict the reviewer had already stated, so each of 4 observed cycles forced either a rule violation or a refusal; the fallback was hand-editing a 1074-row CSV | Over the next 3 collection cycles, every `status` change to `review_candidates.csv` is made by an `apply_review.py` invocation — no hand edit of the CSV, and no session where the agent refuses to write down a verdict the reviewer stated | pending |
| 2026-09-04 | Disable `claude-md-management` at project scope | `.claude/settings.json` | 0 fires across 62 sessions; `dev:harness-*` already owns AGENTS.md/CLAUDE.md maintenance in this repo | Over the next 5 sessions no task needs it re-enabled, and `SKILLS-ACTIVE` still shows the AGENTS.md maintenance work landing through `dev:harness-capture` / `dev:harness-curate` | unverified |
| 2026-12-24 | Point queue instructions at `task-queue` GitHub issues instead of `backlog.md`; use the current `harness-curate` name; correct the runbook claim that `collector.build_places` does not exist | `AGENTS.md`, `docs/workflows.md`, `docs/runbook.md`, `docs/design/deferred-scope.md` | #91 deleted `backlog.md` but left the instructions naming it | Over the next 5 cycles no session recreates `backlog.md`, and follow-ups land as `task-queue` issues | pending |
| 2026-12-25 | Preserve equal payments within a sheet | `parse_disclosures.py`, `collector/tests/test_parse_disclosures.py` | #138 lost visits by matching rows within the same table | Synthetic copies retain the highest per-table count for each payment | verified by pytest |
| 2026-12-25 | Carry a date only into an empty date cell; name rows without a readable date | `.claude/skills/knue-expense-collect/` (`scripts/parse_disclosures.py`, `SKILL.md`), `collector/tests/test_parse_stage.py` | #140: a mistyped date took the date of the row above and nothing said so | Synthetic rows with an unreadable date are left out and named in the output | verified by pytest |
| 2026-12-26 | Match canonical names in NFC during monthly collection and review | Collection scripts, alias loader and collector tests | Equivalent spellings could split a queue row or conceal conflicting decisions | Synthetic spelling variants update one row and conflicting decisions stop before writes | verified by pytest |
| 2026-12-26 | Resolve missing years from same-month dates on the sheet | Stage 2 parser, operator guide and tests | Backfills could assign one payment to multiple years | Synthetic two-year runs retain unresolved rows for review | verified by pytest |
| 2026-12-27 | Match disclosures across wording changes | Stage 1 title parsing and tests | #157 counted a correction alongside its original | Moving the disclosure phrase before the year preserves the fund and selects the newer post | verified by pytest |
| 2026-12-27 | Reconcile review totals on a month rerun | Stage 4 queue update and tests | #156 left old visit counts after a correction | Replaying a replacement or removal twice gives the same total. Missing history warns and preserves the row | verified by pytest |
| 2026-12-27 | Parse ranges within month lists separately | Stage 1 title parsing | A list swallowed a gap and displaced its only post | A newer list cannot supersede the continuous range in an omitted month | verified by pytest |
| 2026-12-27 | Remove correction labels independently of the disclosure position | Stage 1 program parsing | A corrected fund could displace the general post | Only the original fund post is superseded after the date moves | verified by pytest |
| 2026-12-27 | Retry on the selected fallback gateway | Stage 4 and operator guidance | Repeating the initial probe exhausted retries and lost lookups | A timeout or rate limit after fallback retries only that gateway | verified by pytest |
| 2026-12-27 | Keep irregular range separators | Stage 1 month parsing | Strict punctuation matching dropped interior months | August remains discoverable with repeated range marks | verified by pytest |
