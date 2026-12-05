from django.db import migrations, models


def block_invalid_resolved_issues(apps, schema_editor):
    Issue = apps.get_model("results", "EnrollmentReconciliationIssue")
    violations = 0
    for issue in Issue.objects.using(schema_editor.connection.alias).filter(
        is_resolved=True
    ).select_related("verified_enrollment"):
        enrollment = issue.verified_enrollment
        if (
            enrollment is None
            or issue.academic_session_id is None
            or issue.legacy_classroom_id is None
            or issue.resolved_at is None
            or issue.resolved_by_id is None
            or enrollment.student_id != issue.student_id
            or enrollment.academic_session_id != issue.academic_session_id
            or enrollment.classroom_id != issue.legacy_classroom_id
            or (
                issue.legacy_admission_number
                and issue.legacy_admission_number.strip().upper()
                != enrollment.admission_number.strip().upper()
            )
        ):
            violations += 1
    if violations:
        raise RuntimeError(
            "Migration 0008 cannot safely proceed: "
            f"{violations} resolved reconciliation issue(s) do not match a verified student, "
            "session, class, and/or admission-number context. Restore is_resolved=False or "
            "link the exact verified enrollment before retrying."
        )


def replace_with_strong_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    issue_table = schema_editor.quote_name("results_enrollmentreconciliationissue")

    if vendor == "sqlite":
        for name in (
            "reconciliation_issue_resolved_insert",
            "reconciliation_issue_resolved_update",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")

        valid_link = (
            "(NEW.academic_session_id IS NOT NULL "
            "AND NEW.legacy_classroom_id IS NOT NULL "
            "AND NEW.resolved_at IS NOT NULL "
            "AND NEW.resolved_by_id IS NOT NULL "
            "AND NEW.verified_enrollment_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM results_studentenrollment e "
            "WHERE e.id = NEW.verified_enrollment_id "
            "AND e.student_id = NEW.student_id "
            "AND e.academic_session_id = NEW.academic_session_id "
            "AND e.classroom_id = NEW.legacy_classroom_id "
            "AND (NEW.legacy_admission_number = '' "
            "OR NEW.legacy_admission_number IS NULL "
            "OR UPPER(TRIM(NEW.legacy_admission_number)) = UPPER(TRIM(e.admission_number)))))"
        )
        for trigger_name, event in (
            ("strict_reconciliation_issue_insert", "INSERT"),
            ("strict_reconciliation_issue_update", "UPDATE"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {trigger_name} "
                f"BEFORE {event} ON {issue_table} "
                "FOR EACH ROW "
                f"WHEN NEW.is_resolved = 1 AND NOT {valid_link} "
                "BEGIN "
                "SELECT RAISE(ABORT, 'resolved reconciliation issue must match verified identity and context'); "
                "END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS reconciliation_issue_resolution_trigger ON {issue_table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS enforce_reconciliation_issue_resolution()"
        )
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION enforce_reconciliation_issue_resolution() "
            "RETURNS TRIGGER AS $$ "
            "BEGIN "
            "IF NEW.is_resolved THEN "
            "IF NEW.academic_session_id IS NULL "
            "OR NEW.legacy_classroom_id IS NULL "
            "OR NEW.resolved_at IS NULL "
            "OR NEW.resolved_by_id IS NULL "
            "OR NEW.verified_enrollment_id IS NULL "
            "OR NOT EXISTS ("
            "SELECT 1 FROM results_studentenrollment e "
            "WHERE e.id = NEW.verified_enrollment_id "
            "AND e.student_id = NEW.student_id "
            "AND e.academic_session_id = NEW.academic_session_id "
            "AND e.classroom_id = NEW.legacy_classroom_id "
            "AND (COALESCE(BTRIM(NEW.legacy_admission_number), '') = '' "
            "OR UPPER(BTRIM(NEW.legacy_admission_number)) = UPPER(BTRIM(e.admission_number)))"
            ") THEN "
            "RAISE EXCEPTION 'resolved reconciliation issue must match verified identity and context'; "
            "END IF; "
            "END IF; "
            "RETURN NEW; "
            "END; "
            "$$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER reconciliation_issue_resolution_trigger "
            f"BEFORE INSERT OR UPDATE ON {issue_table} "
            "FOR EACH ROW EXECUTE FUNCTION enforce_reconciliation_issue_resolution()"
        )


def restore_legacy_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    issue_table = schema_editor.quote_name("results_enrollmentreconciliationissue")

    if vendor == "sqlite":
        for name in (
            "strict_reconciliation_issue_insert",
            "strict_reconciliation_issue_update",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")

        valid_link = (
            "(NEW.verified_enrollment_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM results_studentenrollment e "
            "WHERE e.id = NEW.verified_enrollment_id "
            "AND e.student_id = NEW.student_id "
            "AND (NEW.academic_session_id IS NULL "
            "OR e.academic_session_id = NEW.academic_session_id)))"
        )
        for trigger_name, event in (
            ("reconciliation_issue_resolved_insert", "INSERT"),
            ("reconciliation_issue_resolved_update", "UPDATE"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {trigger_name} "
                f"BEFORE {event} ON {issue_table} "
                "FOR EACH ROW "
                f"WHEN NEW.is_resolved = 1 AND NOT {valid_link} "
                "BEGIN "
                "SELECT RAISE(ABORT, 'resolved reconciliation issue requires matching verified enrollment'); "
                "END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS reconciliation_issue_resolution_trigger ON {issue_table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS enforce_reconciliation_issue_resolution()"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("results", "0007_reconciliation_resolution_constraint"),
    ]

    operations = [
        migrations.RunPython(
            block_invalid_resolved_issues,
            migrations.RunPython.noop,
        ),
        migrations.RemoveConstraint(
            model_name="enrollmentreconciliationissue",
            name="resolved_issue_requires_verified_enrollment",
        ),
        migrations.AddConstraint(
            model_name="enrollmentreconciliationissue",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(is_resolved=False)
                    | (
                        models.Q(verified_enrollment__isnull=False)
                        & models.Q(academic_session__isnull=False)
                        & models.Q(legacy_classroom__isnull=False)
                        & models.Q(resolved_at__isnull=False)
                        & models.Q(resolved_by__isnull=False)
                    )
                ),
                name="resolved_issue_requires_verified_context",
            ),
        ),
        migrations.RunPython(
            replace_with_strong_triggers,
            restore_legacy_trigger,
        ),
    ]
