# Phase 3 — Student Promotion and New-Session Enrolment

## Approved school policy

The school's annual cumulative broadsheet calculates each student's term overall total, adds the three term totals, then divides by three:

- `cumulative_total = first_term_total + second_term_total + third_term_total`
- `session_average = cumulative_total / 3`

Promotion bands apply to `session_average`:

- Below 430: **Repeat**
- 430–499 inclusive: **Promoted on Trial**
- 500 and above: **Promoted**

The three term totals are read from `TermResult.overall_total`. Phase 2's offering-aware term calculation determines which subjects contribute to those totals: Offered subjects count, Not Offered subjects do not, a valid zero counts, and missing Offered scores make a term result incomplete.

Automatic promotion requires all three term results to exist, be complete and published. Missing, incomplete or unpublished results require administrator review. A result blocked only for printing remains eligible if its scores are complete and published; the print/access hold does not invalidate the score. An authorised administrator may record an individual override, but a reason is mandatory and the original calculated outcome remains stored.

## Class progression

- JSS1 → JSS2; JSS2 → JSS3; SS1 → SS2; SS2 → SS3, retaining the same arm when the destination class exists.
- Repeat students receive a new enrolment in the same class for the destination session.
- JSS3 → SS1 requires an administrator to choose Science A or Humanities B. The system does not infer a senior specialty from the JSS arm.
- SS3 is terminal; an administrator must explicitly record Graduated or another outcome.
- Senior Secondary arm C remains unsupported.
- Withdrawn, Transferred and Graduated decisions are audited but do not create an active destination-session enrolment.

## Permissions

Only superusers and users/groups granted `results.manage_promotions` can preview, override or confirm promotions. The separate IT result-access permission does not grant promotion authority. Assign the permission through Django Admin to the approved promotion administrators.

## Workflow

1. An administrator with `results.manage_promotions` selects a completed source session, source class and destination session. The destination session must start after the source session ends and must have all three terms configured.
2. The system creates a two-hour preview containing each student's three term totals, cumulative total, average, calculated outcome, proposed destination and any attention reason.
3. The administrator resolves exceptions. Every override requires a reason and records the user and timestamp.
4. Confirmation rechecks the source enrolment and result snapshot, locks records in a deterministic order, creates destination enrolments, allocates Phase 2 subject offerings and marks the batch confirmed in one transaction.
5. The final report is available as an HTML review and a formula-safe CSV export.

## Data safeguards

- Uses the existing `StudentEnrollment` and admission-number allocator.
- New session/class admission sequences start at 001; old admission numbers are not changed.
- Repeat, promoted and promoted-on-trial enrolments are distinguished by `enrollment_type`.
- New enrolments receive the existing JSS or Senior A/B subject catalogue; previous session offerings are not rewritten.
- Duplicate confirmation, stale preview data, invalid progression, admission collisions and subject-catalogue errors abort the transaction.
- Historical term results and source-session enrolments are not modified.

## Implementation files

- `apps/results/models.py`: `PromotionBatch`, `PromotionDecision`, append-only `PromotionDecisionAudit`, and repeating enrolment type.
- `apps/results/promotion_services.py`: cumulative calculation, preview snapshots, class progression, confirmation and audit counts.
- `apps/results/forms.py`, `views.py`, `urls.py`: authorised preview, per-student override, confirmation, cancellation and CSV report.
- `templates/results/staff/promotion_workflow.html`
- `templates/results/staff/promotion_batch_detail.html`
- `apps/results/migrations/0014_merge_phase3_branches.py`
- `apps/results/migrations/0015_studentenrollment_repeating_type.py`
- `apps/results/migrations/0016_alter_promotiondecision_session_average.py`
- `apps/results/migrations/0017_protect_promotion_audit_actors.py`
- `apps/results/migrations/0018_promotion_decision_audit.py`
- `apps/results/test_phase3_promotions.py`

## Verification limitations

SQLite migration and service tests run locally. PostgreSQL row-lock concurrency, live Supabase migration execution and Render deployment have not been performed. Those remain mandatory pre-production verification items; do not treat local SQLite success as proof of PostgreSQL concurrency behavior.
