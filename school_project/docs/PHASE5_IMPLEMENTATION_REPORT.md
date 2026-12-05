# Phase 5 Implementation Report — Online Score Input

## Status

Phase 5 implementation has been added to the Phase 4 working baseline. The requested combined independent audit of Phases 1–5 remains pending and is not claimed as complete.

## Delivered functionality

1. Added online class/subject score-entry grids for teachers with active `TeachingAssignment` rows in the current academic session.
2. Added a separate administrator self-assignment workflow. An authorised administrator can assign any subject that is valid for a configured class under the Phase 2 subject catalogue, then enter scores for that assignment.
3. Added the `Score Entry Administrators` group and the `staff.manage_admin_score_assignments` permission. Add authorised Django staff administrator accounts to this group in Django Admin. Superusers already pass Django's permission checks.
4. Teachers remain ordinary non-staff Django users and can only enter scores through their own teacher assignments. Admin score assignments are tied to the logged-in administrator; one administrator cannot use another administrator's assignment.
5. Every GET and POST re-resolves the assignment server-side. The selected term must belong to the assignment's session, and the session must be current.
6. The roster is built from active `StudentEnrollment` rows for the exact session and classroom, and includes only students with an explicit `EnrollmentSubjectOffering(status="offered")` for the assigned subject.
7. `Not Offered` students and students without a matching Offered record are excluded. A score of zero is accepted as a valid score.
8. CA is validated from 0 to 30 and Exam from 0 to 70. Both values must be supplied together; leaving both blank skips that student so teachers can save a class in multiple passes without turning blanks into zeros.
9. A single POST validates the complete submitted student list before writing. It rejects duplicate, missing or tampered student IDs and rechecks assignment, enrolment roster, offering and publication state inside a transaction.
10. Saves use the existing `ResultEntry` model and `recalculate_term_result_totals()` service. Incomplete Offered-subject results remain incomplete; scores are not published or ranked by this phase.
11. Published student term results are excluded from the editable roster. Existing model and database publication guards remain in place as a second line of protection.
12. Added immutable `ResultEntryAudit` records capturing actor, teacher/admin source, create/update action, previous values and new values.
13. Disabled add/change/delete operations for `ResultEntry` in Django Admin so the dedicated online score-entry path is the supported write path and score changes cannot bypass actor/source auditing. Result entries remain viewable where the user has view permission.
14. Added read-only Django Admin access to score-entry audit records.
15. No score CSV upload, spreadsheet upload, BROADSHEET import or term-result import was added.

## Administrator setup

1. Open Django Admin and edit the relevant administrator's User account.
2. Add the user to the `Score Entry Administrators` group. The group is created by the Phase 5 migration and carries `staff.manage_admin_score_assignments`.
3. The administrator must be a Django staff user (`is_staff=True`) or a superuser.
4. While logged in with that account, open `/staff/admin-score-assignments/`.
5. Select the current academic session, a class and any subject valid for that class. Save the assignment to themself.
6. Use the assignment's **Enter scores** link to open the score grid.

Teacher score entry is available from the teacher dashboard using each active subject assignment's **Enter scores** link.

## New migrations

- `staff.0004_adminscoreassignment` — administrator self-assignments, conditional uniqueness and the `Score Entry Administrators` permission group.
- `results.0019_resultentryaudit` — score-entry actor/source audit events.

These migrations have been authored but were not applied to the live database. No production database was accessed.

## Tests added

New tests cover:
- Teacher score entry within their own assignment.
- Rejection of another teacher's assignment.
- Zero scores as valid values.
- CA/Exam bounds and paired-field validation.
- Not Offered roster exclusion.
- Term total recalculation and unpublished state.
- Administrator self-assignment with explicit permission.
- Administrator score entry and actor/source audit data.
- Previous score snapshots on updates.
- Denial of administrator score entry without the custom permission.

## Validation actually performed in this environment

- Python source compilation: passed.
- ZIP archive integrity: passed for the Phase 4 source baseline before edits; the Phase 5 output archive is generated after the changes.
- Django test suite, Django system checks, migration graph/drift checks and SQLite migration forward/reverse execution: **not run**. Django is not installed in this execution environment and package installation could not reach the package index. No test counts are claimed.
- PostgreSQL-specific execution: not performed.

The implementation should therefore be treated as ready for the requested combined audit, not as independently verified or approved for production deployment.

## Production safety

No Render deployment, Supabase connection, production migration, production data modification, credential change, Git push or deployment was performed.
