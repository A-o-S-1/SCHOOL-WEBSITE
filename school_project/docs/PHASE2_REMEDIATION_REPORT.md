# Phase 2 Remediation Report

## Scope completed

This package contains the Phase 2 fixes and regression coverage for student registration, subject allocation, result completeness, publication protection and registration CSV confirmation.

### Result and publication safeguards

- A published `ResultEntry` cannot be edited, deleted or reassigned from its original student/term context. Model validation and database triggers protect ordinary saves, queryset/bulk updates and direct SQL.
- Result entries are rejected unless their subject is Offered for the student's session enrollment. Legacy enrollments with no offering rows retain their compatibility behavior.
- Subject offerings are validated against class level, JSS arm, senior arm and the explicit subject track. JSS is limited to arms A, B and C; senior Business arm C remains unconfigured.
- Subject offerings are frozen once any term result for the student/session is published.
- Incomplete term results have no aggregate, average or class position, are excluded from subject and class ranking, and are excluded from individual, class and term master-sheet printing.
- Incomplete term results cannot be published through model saves or direct database writes. The Admin publish action skips incomplete records.
- Published result entries and offerings are not changed by the ranking service. Ranking must be completed before publication.
- Term and annual position fields were expanded to support full strings such as `1st out of 40` without PostgreSQL `varchar(10)` overflow.

### Catalogue and CSV safeguards

- `Digital Technology` and `Livestock Farming` now have the explicit `shared` senior track and are available to Science A and Humanities B.
- Common Core, Science-only, Humanities-only and shared tracks are checked by model validation and database triggers.
- CSV preview captures the existing student record, existing session enrollment, selected session/class context and initial admission sequence.
- Confirmation rejects changed student details, reassigned IDs, changed session/class context, changed enrollments and stale admission sequences.
- Confirmation remains one atomic transaction and does not overwrite existing student details or results.
- CSV remains limited to student registration. Score, workbook and BROADSHEET upload templates/documentation were removed.

## Migrations added

- `academics.0005_shared_senior_subject_tracks`
- `academics.0006_alter_subject_track`
- `results.0013_alter_sessionresult_overall_position_and_more`
- `results.0012_strengthen_phase2_database_guards`

Django's migration dependency graph intentionally applies `results.0013` before `results.0012`, even though its filename is numerically higher. `0013` temporarily removes and restores the existing published-entry triggers while expanding the position fields; `0012` then installs the strengthened guards.

## Validation performed

- Full Django test suite: **91 passed, 1 skipped**.
- The skipped test is the PostgreSQL-only concurrent admission-number allocation test; the local test database was SQLite.
- Focused Phase 2, CSV, ranking and print tests passed.
- Django system check: passed.
- `makemigrations --check --dry-run`: no changes detected.
- Python compilation: passed.
- SQLite migration forward, reverse to `results.0011`, and forward again: passed.
- Changed-file whitespace scan: clean.

The test environment used Django 6.0.8, matching the installed version in the supplied project environment.

## PostgreSQL and production status

The production website's Supabase PostgreSQL connection was not accessed. PostgreSQL-specific trigger functions have been authored for PostgreSQL and use check-violation SQLSTATE `23514`, but they have **not been executed against a PostgreSQL test database in this remediation session**. The skipped PostgreSQL concurrency test also remains to be run against PostgreSQL.

The fact that the live site currently connects to Supabase confirms the existing production connection works; it does not independently validate these new migrations and triggers. Before production rollout, apply the migrations and run the PostgreSQL trigger/concurrency tests against a disposable PostgreSQL database or a separate Supabase staging project. Do not use the live production database as a test database.

No production database, Render service, Supabase storage, production data, Git commit, push or deployment was changed during this work.

## Package contents

This is a cleaned source package. It includes application code, migrations, templates, static source assets, tests, requirements and documentation. It excludes virtual environments, collected `staticfiles`, media files, SQLite databases/backups, Git metadata and secrets. Existing media stored in Supabase is not part of this code package and is not affected.
