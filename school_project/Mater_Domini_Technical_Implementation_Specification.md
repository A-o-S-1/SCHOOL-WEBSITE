**MATER DOMINI SCHOOL**

# Student Registration & Online Result Management

**Technical Implementation Specification**

Version 1.0  |  4 November 2026\
Prepared for the existing Django website deployed on Render with Supabase PostgreSQL

|  |
| --- |
| Purpose: provide a safe, phased blueprint for extending the current Mater Domini School website. The specification is designed to preserve the deployed website, existing student/result data, I.T. staff portal, Django Admin and current result-printing restrictions. |

# Document control and how to use this specification

| **Item** | **Details** |
| --- | --- |
| Project | Mater Domini School website — student registration and online result management |
| Baseline source | The supplied school_project.zip snapshot and MDS_JSS1A_2026_2027 WORKBOOK.xlsx |
| Target stack | Existing Django application, PostgreSQL on Supabase, Render hosting |
| Audience | School administrator, I.T. staff, developer and GitHub Copilot |
| Implementation approach | Incremental changes, one phase per branch/commit, with tests and deployment checks |

This document distinguishes existing functionality from proposed changes. Copilot must inspect the repository before editing and must not assume that a proposed model or page already exists.

## Important baseline findings

- The supplied project places AcademicSession, Term, ClassRoom, Student, ResultEntry, TermResult and SessionResult in apps/results/models.py.
- Student currently has one current_class compatibility field, session-specific admission numbers are held in StudentEnrollment, and the record contains names, gender, optional date of birth, guardian details, passport photo, is_active and admitted_date.
- There is no separate academic-session enrolment/history model in the supplied snapshot. A historical enrolment model is a proposed addition.
- StaffMember in apps/staff/models.py is a public staff-directory profile. It is not, by itself, an authenticated teacher account or a subject/class teaching assignment.
- The existing IT Staff group and results.access_student_results permission protect the staff dashboard. The IT Staff group is created by migration 0004_it_staff_dashboard_permission.py.
- ResultEntry is unique per student, term and subject; TermResult is unique per student and term. ResultEntry currently stores CA and exam scores, with CA maximum 30 and exam maximum 70.
- The supplied result-printing rule is that I.T. staff may print only results that are published and not blocked. Verify the deployed code and tests before changing this behaviour.
- The supplied snapshot is a code baseline, not a live database dump. Never infer production student counts or live records from it.

# 1. Project goals and scope

## 1.1 Goals

- Provide individual student registration and bulk registration from the school's class-specific Excel workbooks.
- Maintain one permanent student identity and preserve class/session history.
- Support both automatic promotion proposals and manual class placement for returning students.
- Allow I.T. staff and teachers to enter scores by class and subject using a spreadsheet-like interface.
- Require teacher verification, I.T. completeness checks and administrator final approval before publication.
- Preserve the existing website, Django Admin, staff login, result printing and historical records.
- Retain Excel import as a supported route even after online entry is introduced.

## 1.2 Out of scope for the first release

- Parent/student self-service portals or public result checking.
- Online fee payment, attendance, timetable, payroll or learning-management features.
- Automatic promotion based solely on the current broadsheet thresholds until the school formally confirms those rules.
- Changing existing admission numbers for current students.
- Replacing the current result-printing templates unless required by an approved feature.

# 2. Confirmed school policies and decisions

| **Area** | **Confirmed decision** |
| --- | --- |
| Workbook structure | Each class has its own workbook using the same general template/format. |
| Registration | Both I.T. staff and administrators may register new students directly. |
| Registration approval | No mandatory approval queue for normal new-student registration; actions must be audited. |
| Returning students | Support both automatic promotion and manual class assignment each session. |
| Admission number | Class-coded pattern: MDS + class code + three-digit sequence, e.g. MDSJ1A001. |
| Admission number lifecycle | Session-specific and immutable within that session. A promoted student receives a new destination-class number in the new session. |
| Result entry users | Both teachers and I.T. staff enter scores. |
| Entry method | Class-based, subject-by-subject table. |
| Result verification | Teachers verify subject scores; I.T. staff check completeness and data quality. |
| Final approval | Administrator has final approval and publication authority. |
| Printing | I.T. staff may print only published and unblocked results. |
| Spreadsheet handling | CSV is allowed only for bulk student registration. Score, term-result and BROADSHEET uploads are retired; preserve legitimate report exports. |

## 2.1 Policies requiring school confirmation

- The workbook filename indicates 2026/2027, while term worksheet headings in the supplied file indicate 2025/2026. Academic session labels must come from database selection, not hardcoded worksheet text.
- The admission sequence is confirmed to be separate for each academic session and class; it starts at 001 for every new session/class.
- Confirm exact teacher access boundaries: assigned class only, assigned subject only, or both. This specification recommends both class and subject assignment.
- Confirm whether school policy permits a student to be enrolled in more than one class within one academic session (normally no).

# 3. Existing application architecture to preserve

| **Existing area** | **Observed responsibility** | **Implementation instruction** |
| --- | --- | --- |
| apps/results/models.py | Calendar, class, student, grading, result and legacy result-access models. | Extend carefully; avoid duplicate Student/Term/Result models. |
| apps/academics/models.py | Department and Subject, including junior/senior level and senior tracks. | Reuse Subject; do not create another subject catalogue. |
| apps/staff/models.py | StaffMember directory profiles. | Do not treat this profile model as an authenticated teacher account. |
| apps/results/views.py | IT staff login/dashboard, individual registration, master sheet and print views. | Preserve student/result functionality; spreadsheet upload URLs are retired. |
| apps/results/forms.py | Dashboard filters, student registration, master-sheet and promotion forms. | Spreadsheet upload forms must not exist. |
| apps/results/services.py | Subject-header matching, class-code conversion, result totals and rankings. | Reuse and test calculation/import helpers. |
| apps/results/admin.py | Django Admin management for results and publication flags. | Preserve admin workflows and permissions. |
| apps/results/tests.py | IT portal, permissions, registration, result printing and reconciliation tests. | Verify retired spreadsheet URLs and preserve publication restrictions. |

The supplied code snapshot includes routes for staff login/dashboard, master sheet, promotion results and individual/class result printing. Spreadsheet upload routes are retired.

## 3.1 Existing model facts

- Student.admission_number remains a legacy compatibility snapshot and is not the authoritative session-specific identifier; Student.current_class is a nullable compatibility foreign key to ClassRoom.
- AcademicSession has a unique label, dates and is_current flag. Term belongs to an AcademicSession and has a unique session/name pair.
- ClassRoom has a unique name, level, arm and optional class_teacher reference to StaffMember.
- Subject belongs to Department and has junior/senior level plus senior track choices.
- ResultEntry has student, term, subject, ca_score and exam_score, with uniqueness across student/term/subject.
- TermResult stores the per-student term summary and is_published/is_blocked flags.
- SessionResult exists for annual/cumulative result data. Inspect its exact fields and services before extending it.

# 4. Target data model and relationships

The target model should separate a student's permanent identity from their session-specific class placement. This is the central architectural change.

| **Proposed entity** | **Key fields / relationships** | **Purpose** |
| --- | --- | --- |
| Student (existing) | Keep legacy admission_number snapshot for compatibility; names, gender and existing optional profile fields. | Permanent identity; do not duplicate this model. |
| StudentEnrollment (new) | student FK; academic_session FK; classroom FK; status; start/end dates; enrollment_type; created_by; timestamps. | One student's class placement in one academic session; supports history and promotion. |
| AdmissionNumberSequence (new or equivalent safe service) | class_code; next_number; unique class_code. | Atomic reservation of class-specific sequential numbers. |
| TeacherAccount/assignment (new design) | Django User link; staff profile link; active flag; class/subject assignments. | Authenticated teacher access; StaffMember remains directory profile. |
| TeachingAssignment (new) | teacher user/staff; academic_session; classroom; subject; active dates. | Defines which teacher may enter/verify which subject for which class. |
| RegistrationImportBatch (new) | file metadata; session; class; uploaded_by; status; counts; timestamps. | Traceable bulk import and review report. |
| RegistrationImportRow (optional) | batch; row number; source values; validation status; linked student; error text. | Detailed row-level import diagnostics; can be omitted if batch report stores sufficient details. |
| Result workflow fields/model (extend existing) | Draft/submitted/teacher_verified/it_checked/approved/published state, actors and timestamps. | Explicit approval lifecycle; choose one canonical state design. |
| AuditEvent (new) | actor; action; object type/id; timestamp; before/after snapshot or safe structured details. | Accountability for registration, placement, scores and approval. |

## 4.1 Database constraints

- Student.admission_number is not globally session-unique in the final design. Admission-number uniqueness is enforced on `(academic_session, classroom, admission_number)` in StudentEnrollment.
- StudentEnrollment should have a unique constraint on (student, academic_session), unless the school explicitly approves multiple concurrent class enrolments.
- StudentEnrollment must reference a valid class and session; active enrolment should be unambiguous.
- Admission-number generation must be atomic using a database transaction and row lock (or an equivalent sequence-safe mechanism). Never calculate the next number by counting rows or relying on spreadsheet row order.
- ResultEntry uniqueness remains one row per student, term and subject.
- Validate CA in the range 0–30 and examination score in the range 0–70, including lower bounds. Enforce validation server-side and, where practical, with database constraints.
- Prevent a result entry if the student is not enrolled in the selected class for the term's academic session, unless an authorised correction workflow explicitly permits it.
- Use PROTECT/soft-archive strategies where deleting a student, session, class or subject could destroy academic history.

## 4.2 Current class field transition

Student.current_class currently exists and is used by existing dashboard, imports and result services. Do not remove it in the first migration. Introduce StudentEnrollment, backfill the current active session/class where reliable, and maintain a compatibility strategy while existing code is migrated. Only remove or deprecate current_class after all consumers have been updated, tests pass and production data has been reconciled.

# 5. Student registration module

## 5.1 Individual registration screen

Suggested fields: surname/last_name, first_name, other/middle_name, gender, date_of_birth (optional if school policy allows), guardian_name, guardian_phone, admitted_date, academic_session and initial_class. The system generates the internal student ID and admission number; full name is displayed from name fields rather than stored redundantly unless existing templates require it.

On successful registration, create the Student and first StudentEnrollment atomically. Show the generated admission number and a confirmation summary. Do not expose sensitive student/guardian information to users without permission.

## 5.2 Spreadsheet registration (retired)

Spreadsheet-based student registration, workbook uploads, CSV score uploads, and BROADSHEET imports are not supported in Phase 1. Use the authorised individual student-registration interface or existing Django Admin workflows. Do not reintroduce hidden import routes or alternate upload endpoints.

## 5.3 Import report

Spreadsheet import reports are removed. Individual registrations and Admin actions must report normal validation or database errors without implying that an import occurred.

# 6. Admission number generation

Agreed display pattern: MDS + class code + three-digit sequence. Examples include MDSJ1A001 and MDSS1A001.

- The sequence is separately scoped by academic session and class.
- Every new academic session starts a class sequence at 001.
- A promoted student receives a new number in the destination class.
- Second- and Third-Term admissions receive the next available number for that class and session.
- The number remains unchanged across all terms of the same session.
- Existing session enrolments and historical numbers are immutable and must not be renumbered.
- Conflicting imported sequences must be rejected or flagged for reconciliation; they must not be silently renumbered.

- Use the class code mapping already present in apps/results/services.py where applicable: J1A → JSS1A; S2B → SS2B. Extend only with explicit tests for all valid class/arm combinations.
- Maintain a per-class counter or equivalent atomic allocator. Reserve the next value inside transaction.atomic() with select_for_update() or a database-native sequence.
- Check the generated value against StudentEnrollment session/class uniqueness before save; the composite database constraint is the final guard.
- If a collision occurs, retry safely and log the event; never overwrite another student's admission number.
- For existing students whose numbers do not match the new pattern, preserve them. Do not mass-renumber the live database.

# 7. Returning students, promotion and class placement

## 7.1 Manual placement

Authorised I.T. staff and administrators may propose/record a returning student's class for a new academic session. The administrator must be able to review and correct placements. The system should show previous class, proposed class, new session and reason.

## 7.2 Automatic promotion workflow

1. Administrator selects the source academic session and target academic session.
2. System proposes next class based on current class level (JSS1→JSS2, JSS2→JSS3, SS1→SS2, SS2→SS3) and the approved promotion policy.
3. Graduating students at the terminal level are not automatically assigned to a nonexistent next class; mark them as graduated/completed or route to a manual outcome.
4. Administrator reviews proposed placements and can mark repeat, promote, trial, transfer or other approved outcome.
5. Administrator confirms the batch. Create/update StudentEnrollment records for the target session in one transaction.
6. Do not alter previous session enrolments or historical results.
7. Generate a downloadable promotion report and audit the actor, date, source session, target session and decisions.

## 7.3 Promotion thresholds

The school has approved the supplied workbook's BROADSHEET policy: calculate each term's overall total from the student's Offered subjects, add First, Second and Third Term totals to obtain the session cumulative total, then divide by three for the session average. Below 430 = REPEAT; 430–499 inclusive = PROMOTED ON TRIAL; 500 and above = PROMOTED. The thresholds apply to the unrounded session average (the average of three term totals), not to a percentage out of 100 or to the cumulative sum; the stored average is retained to two decimal places to avoid rounding a below-threshold value up into a higher band. All three term results must be complete and published for an automatic decision. Not Offered subjects are excluded; a valid zero score in an Offered subject remains included. Missing, unpublished or incomplete results require an administrator's documented individual decision. A print/access block alone does not invalidate published scores for promotion. JSS3-to-SS1 destination arm selection and SS3 graduation require administrator review; Senior Secondary arm C remains unsupported.

# 8. Teacher accounts and permissions

The supplied apps/staff/models.py contains StaffMember, a directory/profile model. It does not establish an authenticated teacher login or subject/class assignment. Implement teacher authentication by linking a Django user to a staff profile or by using a dedicated profile model; do not assume StaffMember itself provides login.

| **Role** | **Proposed capabilities** |
| --- | --- |
| I.T. staff | Register students; import registers; view student directory; manage session enrolments and class placement if authorised; enter scores; check completeness; print only published/unblocked results. |
| Teacher | View only assigned classes/subjects; enter scores for assigned teaching assignments; edit drafts before submission; verify their own subject score sheet; cannot publish final results. |
| Administrator/principal | Full student/registration oversight; approve promotions; manage sessions/classes/subjects; final result approval and publication; override/reopen with reason; access Django Admin. |

Use Django groups and model/view-level permission checks, but enforce object-level scope in querysets and POST endpoints. Hiding a button is not access control. Do not grant is_staff or is_superuser to I.T. accounts merely to make a link work.

## 8.1 Suggested permission design

- IT Staff group retains results.access_student_results; add narrowly scoped permissions for student registration/import, enrolment management and score entry as needed.
- Create a Teachers group or explicit teacher permissions. Teacher access must be checked against active TeachingAssignment records for the selected session/class/subject.
- Administrator final approval should be a dedicated permission/group or superuser/staff policy approved by the school. Avoid granting broad Django Admin access to all I.T. staff.
- Record who registered a student, who changed enrolment, who entered/edited a score, who verified it and who approved/published it.

# 9. Class-based online result entry

## 9.1 User workflow

8. User opens Enter Results.
9. Select academic session, term, class and subject.
10. Server verifies the user's role and the relevant teaching/class assignment.
11. System loads students enrolled in that class for that session, not simply every Student.current_class value.
12. Render a paginated or virtualised table with admission number, student name, CA (0–30), exam (0–70), total and grade.
13. Allow keyboard navigation between score cells, clear missing-score indicators and save draft/submit actions.
14. Save rows in batches using a transaction and return row-specific validation messages.
15. Display completion progress: entered/expected, missing, invalid and submitted counts.

## 9.2 Score rules

- CA minimum 0, maximum 30; exam minimum 0, maximum 70. Decimal precision follows existing DecimalField definitions.
- Total = CA + examination score; maximum 100.
- Grade is calculated using the approved GradeBand records; do not hardcode workbook grade thresholds in templates or JavaScript.
- The supplied workbook appears to use A=70–100, B=60–69, C=50–59, D=45–49, E=40–44 and F=below 40. Verify GradeBand rows in the live database and school policy before changing them.
- Blank means not yet entered; do not silently convert a missing score to zero unless the school explicitly selects a 'confirmed zero' action.
- Validate on the server for every row. Browser validation is only a usability aid.
- Prevent duplicate score rows using the existing student/term/subject unique constraint.
- Recalculate TermResult totals/averages and class positions through existing services or a tested replacement; avoid N+1 query loops.

## 9.3 Draft and locking behaviour

Introduce a clear result-entry lifecycle. Recommended states: draft → submitted_by_teacher → teacher_verified → it_checked → approved → published. The school may simplify steps for I.T.-entered subjects, but administrator final approval remains mandatory. Once published, score changes require an explicit administrator reopen/correction action with a reason and audit event. is_published/is_blocked flags currently exist on TermResult; reconcile these flags with any new workflow state so there is one authoritative rule and no contradictory combinations.

## 9.4 Autosave and reliability

- Use explicit Save Draft plus optional debounced autosave; always show saved/unsaved/error state.
- Use CSRF protection and POST for all mutations.
- Use idempotent row updates and transaction.atomic() for batch saves.
- Handle concurrent edits: show last-updated information and prevent silent overwrite, using updated_at/version checks or optimistic locking.
- Do not rely on Render's ephemeral local filesystem for uploaded records or student media. Continue using the configured persistent storage strategy where required.

# 10. Result approval, publication and printing

| **Stage** | **Who** | **Allowed action** |
| --- | --- | --- |
| Draft entry | Teacher / I.T. staff | Create and edit unsubmitted scores within scope. |
| Subject verification | Assigned teacher | Confirm subject score sheet; return for correction if needed. |
| Completeness check | I.T. staff | Identify missing subjects/students and resolve data-entry issues. |
| Final approval | Administrator/principal | Approve or reject; require reason for rejection/reopen. |
| Publication | Administrator/principal | Mark approved result as published. |
| Printing | I.T. staff | Only if is_published=True AND is_blocked=False; enforce on the server for individual and class print endpoints. |

The existing code snapshot contains print views and tests for blocked results, but the project summary records a later correction requiring both published and unblocked status. Copilot must inspect the actual latest files in the repository and ensure this exact rule is tested in all print endpoints. Do not rely on template visibility alone.

# 11. Audit, privacy and data protection

- Create an append-only audit trail for sensitive operations: student creation/edit, admission number allocation, enrolment change, promotion, score entry/edit, verification, approval, publication, blocking/unblocking and printing where required.
- Capture actor, timestamp, action, target record, reason where applicable, and a minimal before/after change set. Avoid storing unnecessary sensitive data in logs.
- Restrict student date of birth, guardian contact details and passport photos to authorised users.
- Do not place student personal information in public Supabase Storage buckets. Use private storage and access controls for confidential documents/photos.
- Never commit .env, DATABASE_URL, Supabase service-role keys, AWS-compatible storage secrets or admin passwords to GitHub or this document.
- Use HTTPS, CSRF protection, Django password hashing, secure session settings and least-privilege accounts.
- Define a retention/archive policy with the school; do not delete historical academic records as part of normal student withdrawal.

# 12. User interface and navigation

| **Area** | **Suggested screens** |
| --- | --- |
| I.T. dashboard | Students; Register Student; Bulk Import; Enrolments/Promotion; Enter Results; Result Review; Print Results; Admin Panel link. |
| Teacher portal | My Classes; My Subjects; Enter Scores; Submitted Sheets; Verification History. |
| Administrator | Registration oversight; session/class setup; promotion review; result approval/publication; audit log. |
| Student register | Search by admission number/name; filter by class/session/status; student profile and academic history. |
| Import workflow | Upload; map/validate; preview; commit; batch report and downloadable error list. |
| Score-entry table | Session/term/class/subject selectors; student rows; CA/exam inputs; computed total/grade; save/submit; progress. |

Use responsive layouts but prioritise desktop/tablet for class score entry. Provide keyboard-first navigation, clear focus states and accessible labels. Avoid requiring staff to open one student at a time for routine class marks.

# 13. Phased implementation plan

| **Phase** | **Scope** | **Exit criteria** |
| --- | --- | --- |
| 0 — Repository audit | Inspect actual latest source, migrations, templates, settings and tests; document current production schema assumptions. | Written file map; no code changes; baseline tests/checks recorded. |
| 1 — Registration foundation | Registration form, permanent Student identity, atomic admission number generation, permission checks and audit events. | Individual registration works; duplicates rejected; existing students unchanged; tests pass. |
| 3 — Session enrolment and promotion | StudentEnrollment model, backfill plan, manual placement, promotion proposals and confirmation. | History preserved; no duplicate enrolment; existing dashboard/import/print flows still work. |
| 4 — Teacher accounts and assignments | Authenticated teacher access, links to StaffMember, class/subject assignments and scoped permissions. | Teacher cannot view/edit unassigned class or subject, including direct URL/API attempts. |
| 5 — Online score entry | Class/subject grid, batch save, draft state, validation, totals, grade and progress. | Scores save correctly; missing marks remain distinct from zero; concurrent edits handled. |
| 6 — Verification and approval | Teacher verification, I.T. completeness checks, administrator approval/publication, reopen/correction workflow. | Only authorised administrator publishes; audit trail complete; print rule enforced. |
| 7 — Reporting and rollout | Registration reports, promotion reports, score completion reports, user documentation and production rollout. | Pilot class accepted; backups/migration plan verified; all regression tests pass. |

# 14. Testing and acceptance criteria

## 14.1 Registration tests

- Register a new student manually and verify generated admission number and first session enrolment.
- Two simultaneous registration attempts cannot receive the same admission number.
- Duplicate admission number is rejected without overwriting an existing student.
- Import a valid class register and verify expected student count and field mapping.
- Re-import the same register and verify no duplicate students/enrolments.
- Import rows with missing names, invalid gender, duplicate numbers, unknown class code and blank formula-derived values; confirm actionable row errors.
- Returning student is matched by permanent admission number and receives a new session enrolment without duplicate Student creation.

## 14.2 Promotion tests

- Promote JSS1 to JSS2 and verify previous session enrolment/results remain unchanged.
- Manually place a student in a repeat class and verify history remains correct.
- Terminal-class students are not promoted to a nonexistent class.
- Duplicate target-session enrolment is blocked.
- Only authorised administrator can confirm a promotion batch.

## 14.3 Result-entry and approval tests

- Teacher can enter scores only for assigned class/subject; direct URL tampering is denied.
- I.T. staff can enter scores according to permission policy.
- CA values below 0 or above 30 and exam values below 0 or above 70 are rejected server-side.
- Missing score and explicit zero are treated differently.
- Total and grade match approved GradeBand records.
- Duplicate ResultEntry rows are impossible.
- Teacher verification does not publish results.
- Only administrator can final-approve and publish.
- I.T. staff cannot print draft or blocked results; can print only published and unblocked results.
- Class print endpoint excludes every ineligible student, even when called directly.

## 14.4 Regression checks

- Existing public school website pages still load.
- Existing /staff/login/ and /staff/dashboard/ continue to work.
- Existing student search, class/session/term filters and print links continue to work.
- Django Admin remains available to authorised administrators; I.T. users do not gain admin privileges.
- Master-sheet and promotion-result pages remain functional. Spreadsheet upload pages are retired and must return unavailable/not-found responses.
- Run the full test suite, python manage.py check, python manage.py makemigrations --check --dry-run and git diff --check.

# 15. Safe deployment and data migration

- Work on a feature branch; do not edit production directly.
- Take a verified database backup before schema/data migrations.
- Create additive migrations first. Do not drop Student.current_class or alter admission_number in the first rollout.
- Never infer StudentEnrollment from Student.current_class alone. Produce reconciliation records for unmatched legacy data and require trusted verification before creating an enrolment.
- Test migrations against a copy/staging database before production.
- Deploy code and migrations using the existing Render deployment process; do not depend on Render free-plan Shell access.
- Use a safe release/migration command in deployment. Avoid destructive data operations in the Render start command.
- After deploy, verify admin login, IT login, dashboard counts, student search, class filtering, result views, print restrictions and a small controlled registration test.
- Keep a rollback plan for application code and a restore plan for database backup. Database migrations may not be safely reversible if data has been transformed.

# 16. Instructions to GitHub Copilot

Copilot must work incrementally and must not implement all phases in one change. At the start of each phase:

- Inspect the actual repository files and current branch. Do not rely only on this document or old chat context.
- List the exact files/models/views/templates/migrations that will be changed and explain why.
- Identify compatibility risks for existing production data and existing routes.
- Implement only the requested phase; avoid unrelated refactoring.
- Write/update tests before declaring completion.
- Run the project's tests, Django system checks, migration drift check and diff whitespace check.
- Summarise migrations and data impact. Never run destructive migrations or delete records without explicit approval.
- Do not request or print secrets. Never modify .env or commit credentials.
- Do not claim production deployment succeeded; the project owner deploys through GitHub/Render and verifies the live site.

## 16.1 First Copilot task — audit only

*Read this specification and inspect the existing Django repository. Produce an implementation audit that maps each requirement to the actual models, views, forms, URLs, templates, services, migrations and tests. Spreadsheet upload functionality is retired and must not be reintroduced.*

# 17. Open decisions register

| **Decision** | **Current status** | **Required action** |
| --- | --- | --- |
| Promotion thresholds and calculation basis | Workbook shows 430/500 thresholds; policy not confirmed. | Obtain written school approval and define denominator/missing-mark treatment. |
| Admission sequence reset policy | Confirmed: each academic session and class starts a separate sequence at 001. | Documented in the implementation and covered by tests. |
| Teacher assignment granularity | Class-based entry agreed; exact teacher scope inferred. | Confirm teacher assigned per subject/class/session. |
| Student registration optional fields | Workbook includes gender; model has DOB/guardian fields. | Confirm mandatory vs optional fields and consent/data retention rules. |
| Student withdrawal/archive status | Archive rather than delete recommended. | Confirm school status names and who may archive. |
| Term result completion policy | Missing scores must remain distinguishable from zero. | Confirm whether every subject/student must have a mark before approval. |

# 18. Phase 2 subject registration

Phase 2 adds session-enrollment subject offerings. JSS arms share one 16-subject
catalogue. Senior arm A uses Science subjects and arm B uses Humanities subjects.
Senior arm C remains inactive until an approved catalogue is supplied.

Each enrollment stores an explicit Offered/Not Offered status for each subject.
This state is independent of numeric score values. CSV bulk registration is
registration-only: it supports preview and confirmed transaction registration,
but never imports scores or results.

# 19. Final implementation principle

The system must have one authoritative student identity, one session-specific enrolment history, one consistent result-entry and approval workflow, and a single set of server-enforced permissions. Spreadsheet and direct web entry must not be separate input databases.

Build, test and deploy one phase at a time. Preserve existing production records and working website behaviour unless a change is explicitly approved.
