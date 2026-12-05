# Phase 3 Implementation Report

**Status:** Implemented and locally validated. Not deployed to Render or Supabase.

## Approved promotion policy

The annual session calculation follows the school's BROADSHEET:

1. Read First, Second and Third Term `TermResult.overall_total` values.
2. Add the three term totals for the session cumulative total.
3. Divide the cumulative total by three for the session average.
4. Apply the thresholds to the unrounded average:
   - Below 430: Repeat
   - 430–499 inclusive: Promoted on Trial
   - 500 and above: Promoted

The stored session average uses two decimal places so rounding cannot push a below-threshold average into a higher band. The term totals already respect Phase 2 Offered/Not Offered rules. Missing, incomplete or unpublished term results require an administrator decision. A print-only block does not invalidate otherwise complete published scores.

## Implemented functionality

- Permission-protected bulk promotion preview, individual decision override, confirmation and cancellation.
- Two-hour previews with per-student source snapshots and stale-data revalidation.
- Automatic class progression where the destination is unambiguous.
- JSS3-to-SS1 arm selection and SS3 graduation routed to administrator review.
- Promoted, Promoted on Trial and Repeat create a destination-session enrolment; Withdrawn, Transferred and Graduated remain audited decisions without an active destination enrolment.
- Existing admission-number allocator reused; new session/class sequence starts at 001 and previous session numbers remain unchanged.
- Existing Phase 2 subject allocation reused for destination enrolments.
- Transactional confirmation with deterministic record locking and rollback on allocation or uniqueness failures.
- Mandatory override reasons, actor/time fields and append-only override audit history.
- HTML preview/final report and formula-safe CSV export.
- `results.manage_promotions` permission; IT result-access permission alone does not grant promotion authority.

## Migrations

- `0014_merge_phase3_branches.py` merges the two pre-existing `0013` migration branches in the base ZIP.
- `0015_studentenrollment_repeating_type.py` adds the repeating enrolment type.
- `0016_alter_promotiondecision_session_average.py` stores average precision to two decimal places.
- `0017_protect_promotion_audit_actors.py` protects audit actor records from deletion.
- `0018_promotion_decision_audit.py` adds append-only override history.

## Validation performed

- Full Django test suite: **119 passed, 3 skipped**.
- The three skipped tests are PostgreSQL-only concurrency/trigger tests already present in the project; this environment used SQLite.
- `manage.py check`: passed.
- `makemigrations --check --dry-run`: no model/migration drift.
- Python compilation: passed.
- SQLite migration path from latest back to `results.0012` and forward to latest: passed.
- Phase 3 tests cover threshold boundaries, unrounded threshold comparisons, term completeness/publication, print-block handling, class progression exceptions, permissions, login routing, manual overrides, audit history, stale snapshots, one-shot confirmation, new admission numbers, subject allocation and full rollback on catalogue failure.

## Outstanding production verification

- PostgreSQL-specific row-lock/concurrency behavior has not been executed. The local SQLite results do not prove PostgreSQL concurrency behavior.
- No live Supabase connection, production migration, Render deployment or production data change was performed.
- Before enabling the workflow in production, verify the migration against a PostgreSQL-compatible test database, back up Supabase, deploy through the normal Render process, and grant `results.manage_promotions` only to authorised administrators.
