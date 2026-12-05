# Phase 4 — Teacher Accounts and Teaching Assignments

## Scope delivered

Phase 4 adds authenticated teacher accounts linked to existing teaching staff profiles, session-specific subject assignments, session-specific class-teacher responsibilities, and a restricted teacher portal. It deliberately does not add score entry or result verification; those belong to Phase 5 and later workflow phases.

## Teacher account setup

1. In Django Admin, create a normal Django user account. Keep `is_staff` and `is_superuser` disabled.
2. Create or edit the corresponding Staff Member record.
3. Set Category to `Teaching Staff` and link the user account.
4. Saving the Staff Member in Django Admin adds the account to the `Teachers` group.
5. Give the teacher their username and a temporary password through the school's approved secure channel. The teacher can change the password from the teacher portal.

A user can be linked to only one Staff Member profile. Non-teaching and management profiles cannot be linked to teacher portal accounts. Teacher accounts cannot be Django staff or superusers.

## Assignments

- `TeachingAssignment` assigns one teaching staff member to one subject in one class and academic session.
- Only one active teacher can own a given class/subject/session combination. Inactive historical assignments remain stored, and a replacement active assignment can be created.
- Subject assignments are checked against the existing Phase 2 subject catalogue and the classroom's level/arm. Junior classes use the shared 16-subject catalogue for arms A/B/C. Senior Science A and Humanities B use their approved catalogues and track values. Senior arm C is rejected until configured.
- `ClassTeacherAssignment` assigns one class teacher to one class in one academic session. It is separate from the legacy `ClassRoom.class_teacher` compatibility field, so historical session assignments do not overwrite one another.
- Only teaching-category Staff Members can receive either assignment.

Assignments are managed through Django Admin under Teaching Assignments and Class Teacher Assignments.

## Teacher portal at Phase 4 delivery

- Login: `/teacher/login/`
- Dashboard: `/teacher/dashboard/`
- Password change: `/teacher/password-change/`

At the end of Phase 4, the dashboard showed only the authenticated teacher's active assignments in the current academic session. Phase 5 extends this portal with the online score-entry workflow documented in `PHASE5_IMPLEMENTATION_REPORT.md`. Teachers still cannot access another teacher's assignments, Django Admin, student registration or IT staff functions.

## Permissions and security

- Teacher portal access requires an active Django user, membership in the `Teachers` group, and a linked teaching-category Staff Member profile.
- Teachers remain `is_staff=False` and `is_superuser=False`.
- IT Staff permissions and login/dashboard checks are unchanged.
- The existing public Staff Directory and Management pages remain available.
- Assignment model validation and database uniqueness constraints enforce supported class/subject/session combinations and prevent duplicate active assignments.

## Validation

Phase 4 tests cover account linking, non-teaching account rejection, teacher login, ordinary-user rejection, teacher/IT separation, password changes, JSS and senior subject/track validation, senior arm C rejection, active assignment uniqueness/history, and class-teacher assignment constraints.

Online score entry, teacher score verification, IT completeness checks and administrator publication are explicitly out of scope until their later phases.
