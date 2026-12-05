from django.db import migrations, models


def block_unreconciled_resolutions(apps, schema_editor):
    Issue = apps.get_model("results", "EnrollmentReconciliationIssue")
    violations = Issue.objects.using(schema_editor.connection.alias).filter(
        is_resolved=True,
        verified_enrollment__isnull=True,
    ).count()
    if violations:
        raise RuntimeError(
            "Migration 0007 cannot safely proceed: "
            f"{violations} reconciliation issue(s) are marked resolved without a verified enrollment. "
            "Resolve them by linking a verified StudentEnrollment or restore is_resolved=False "
            "before retrying this migration."
        )


def install_reconciliation_database_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    issue_table = schema_editor.quote_name("results_enrollmentreconciliationissue")
    enrollment_table = schema_editor.quote_name("results_studentenrollment")

    if vendor == "sqlite":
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
            "CREATE OR REPLACE FUNCTION enforce_reconciliation_issue_resolution() "
            "RETURNS TRIGGER AS $$ "
            "BEGIN "
            "IF NEW.is_resolved THEN "
            "IF NEW.verified_enrollment_id IS NULL "
            "OR NOT EXISTS ("
            "SELECT 1 FROM results_studentenrollment e "
            "WHERE e.id = NEW.verified_enrollment_id "
            "AND e.student_id = NEW.student_id "
            "AND (NEW.academic_session_id IS NULL "
            "OR e.academic_session_id = NEW.academic_session_id)"
            ") THEN "
            "RAISE EXCEPTION 'resolved reconciliation issue requires matching verified enrollment'; "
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


def remove_reconciliation_database_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    issue_table = schema_editor.quote_name("results_enrollmentreconciliationissue")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS reconciliation_issue_resolved_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS reconciliation_issue_resolved_update")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS reconciliation_issue_resolution_trigger ON {issue_table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS enforce_reconciliation_issue_resolution()"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("results", "0006_enrollment_reconciliation_audit"),
    ]

    operations = [
        migrations.RunPython(
            block_unreconciled_resolutions,
            migrations.RunPython.noop,
        ),
        migrations.AddConstraint(
            model_name="enrollmentreconciliationissue",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(is_resolved=False)
                    | models.Q(verified_enrollment__isnull=False)
                ),
                name="resolved_issue_requires_verified_enrollment",
            ),
        ),
        migrations.RunPython(
            install_reconciliation_database_trigger,
            remove_reconciliation_database_trigger,
        ),
    ]
