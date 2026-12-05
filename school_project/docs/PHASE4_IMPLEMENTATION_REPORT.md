# Phase 4 Implementation Report — Teacher Accounts and Assignments

## Status

Phase 4 implementation is complete on the current Phase 3 project baseline. The independent audit is intentionally deferred, per the project owner's instruction, until after the online score input phase.

## Delivered functionality

1. Added an optional one-to-one Django User link on `StaffMember`.
2. Restricted teacher portal accounts to `teaching` category profiles and ordinary Django users (`is_staff=False`, `is_superuser=False`).
3. Added a `Teachers` auth group. Linking a user to a teaching profile through Django Admin adds that user to the group; unlinking removes the group membership.
4. Added `TeachingAssignment`, scoped by teacher, academic session, classroom and subject.
5. Added `ClassTeacherAssignment`, scoped by teacher, academic session and classroom.
6. Added database partial unique constraints so only one active subject teacher can be assigned per session/class/subject and only one active class teacher per session/class. Inactive historical assignment rows are retained and may be replaced.
7. Validated assignments against the Phase 2 class/arm subject catalogue and senior subject tracks. JSS arms A/B/C are supported; Senior Science A and Humanities B are supported; Senior arm C is rejected.
8. Added teacher login, a teacher dashboard showing only the logged-in teacher's active current-session assignments, and a password-change page.
9. Added Teacher Login / Teacher Portal navigation links.
10. Kept the legacy `ClassRoom.class_teacher` field for compatibility but made it read-only in Django Admin. Session-specific class-teacher responsibility is managed through `ClassTeacherAssignment`.
11. Preserved the existing public staff directory, management profiles, IT staff dashboard, registration, promotion and result-printing routes.

## How administrators create teacher access

1. Create a normal Django User in Django Admin. Do not enable Staff status or Superuser status.
2. Create or edit the Staff Member profile, set its category to Teaching Staff, and link the User.
3. Save the Staff Member. Django Admin adds the linked user to the `Teachers` group.
4. Create the teacher's subject assignments and class-teacher responsibilities for the appropriate academic session.
5. Give the teacher the account credentials through the school's approved secure channel. The teacher can change the password in the portal.

## Routes

- `/teacher/login/`
- `/teacher/dashboard/`
- `/teacher/password-change/`

The portal currently displays assignment information only. It does not expose student lists, score records, score-entry forms, result verification, IT staff tools or Django Admin.

## New migrations

- `staff.0002_staffmember_user_classteacherassignment_and_more`
- `staff.0003_remove_classteacherassignment_unique_class_teacher_per_session_class_and_more`

The migrations were applied on a disposable SQLite database, reversed to `staff.0001`, and reapplied successfully. No production database was accessed.

## Validation results

- Full Django test suite: **137 tests discovered; 134 passed; 3 skipped; 0 failed**.
- Focused staff tests: 18 tests passed.
- Django system check: passed.
- `makemigrations --check --dry-run`: no changes detected.
- Python compilation: passed.
- SQLite migration forward / reverse / reapply: passed.
- PostgreSQL-specific execution: not performed in this environment. Three existing PostgreSQL-gated tests remained skipped.
- Independent audit: deferred until after Phase 5, as requested.

## Phase 5 requirements to preserve

When online score input is implemented:

- Enforce active `TeachingAssignment` scope server-side on every score-entry GET and POST; never rely on hidden controls.
- A teacher may enter scores only for the assigned session, classroom and subject.
- Also verify each student's `StudentEnrollment` belongs to that exact session and classroom.
- Also verify the subject is marked `Offered` for that student's enrolment; `Not Offered` students must not receive a score entry for that subject.
- A zero score is valid for an Offered subject.
- Teachers must not access another teacher's assignments or IT/admin workflows.
- Do not add score upload, BROADSHEET import or term-result spreadsheet import routes.
- Preserve result completeness, publication and historical-result guards already present.

## Known boundaries

- Teacher accounts and assignments are managed through Django Admin; no separate teacher-management CRUD dashboard was added.
- Assignment rows must be created by an authorised administrator; existing class teacher values are not automatically copied into session-specific assignments because their historical session context is not reliably known.
- Teachers without a linked account can be assigned in advance, but cannot sign in until an account is linked.
- Senior Secondary arm C remains unsupported pending the school's approved subject catalogue.
- PostgreSQL concurrency and partial-index execution should be included in the deferred combined audit before production sign-off.

## Production safety

No Render deployment, Supabase connection, production migration, production data modification, credential change or Git push was performed.
