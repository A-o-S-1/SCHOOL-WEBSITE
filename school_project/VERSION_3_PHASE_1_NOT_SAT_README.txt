VERSION 3 PHASE 1 — NOT-SAT RULE (CORRECTED)
===========================================

This is a ZIP overlay for the existing Django project. Extract it directly into
the project root folder that contains manage.py. The archive paths begin with
apps/ and will merge into the existing apps/ directory.

Implemented rule
----------------
A subject is NOT SAT only when both CA and Examination are blank or zero.
Because ResultEntry stores numeric values, submitting both fields blank now
records an explicit 0/0 row. That row records that the offered subject was
considered and the student did not sit it.

If either CA or Examination is greater than zero, the student sat that subject.
Only sat subjects are included in totals, averages, subject rankings, and
verification requirements. NOT-SAT subjects remain in the student's original
subject-offering allocation and are not removed from the score-entry roster.

Important distinction:
- An explicit 0/0 row means NOT SAT and is not treated as missing work.
- An offered subject with no ResultEntry row is still missing. The term result
  remains incomplete until staff record a score or explicitly record 0/0.
- A student with no sat subject at all is incomplete / not rankable and cannot
  be published. The publication blocker message is:
  "No examination scores recorded for this student."

Database protection
-------------------
Migration 0025 contains the original NOT-SAT publication guard. Migration
0026 adds the missing-offered-subject guard for SQLite and PostgreSQL without
rewriting an already-applied migration. It permits unverified 0/0 rows, requires
verification only for sat subjects, and blocks publication when an offered
subject has no recorded score or explicit NOT-SAT status. Do not edit or delete
previously applied migrations.

Local verification
------------------
From the project directory, activate your virtual environment and run:

    python manage.py check
    python manage.py test apps.results.test_phase6_verification
    python manage.py test

Review the migration and test output before committing. This ZIP does not
commit to GitHub, create branches, deploy, or connect to production.
