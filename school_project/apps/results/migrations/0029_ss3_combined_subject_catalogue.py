"""Allow SS3's combined Science/Humanities catalogue at the database layer.

SS3 subject offerings are inferred from recorded scores, so the existing
subject-offering trigger must permit every Senior Secondary catalogue subject
for SS3 while retaining the existing restrictions for SS1 and SS2.
"""
from importlib import import_module

from django.db import migrations


def update_ss3_offering_trigger(apps, schema_editor):
    migration = import_module(
        "apps.results.migrations.0012_strengthen_phase2_database_guards"
    )
    valid = migration._offering_valid_sql(require_tracks=True)
    # Keep the old SS1/SS2 track restrictions. SS3 is a single combined class,
    # so any valid senior subject (with its catalogue track retained) is valid.
    valid = valid.replace(
        "(LOWER(c.level) LIKE 'ss%%' AND s.level='senior' AND ",
        "((LOWER(c.level)='ss3' AND s.level='senior') OR "
        "(LOWER(c.level) LIKE 'ss%%' AND s.level='senior' AND ",
        1,
    )
    # The inserted OR branch adds one opening parenthesis; close it at the end.
    valid = valid + ")"

    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_enrollmentsubjectoffering")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS strict_subject_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS strict_subject_offering_update")
        for name, event in (
            ("strict_subject_offering_insert", "INSERT"),
            ("strict_subject_offering_update", "UPDATE"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {table} "
                f"FOR EACH ROW WHEN NOT ({valid}) BEGIN "
                "SELECT RAISE(ABORT, 'subject offering is invalid for enrollment class, arm, or track'); END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION enforce_subject_offering_context() "
            "RETURNS TRIGGER AS $$ BEGIN "
            f"IF NOT ({valid}) THEN "
            "RAISE EXCEPTION 'subject offering is invalid for enrollment class, arm, or track' USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS subject_offering_context_trigger ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER subject_offering_context_trigger "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION enforce_subject_offering_context()"
        )


def update_ss3_result_entry_trigger(apps, schema_editor):
    """Require an Offered row for SS3 score rows, even before first offering."""
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_resultentry")
    invalid_entry = (
        "EXISTS (SELECT 1 FROM results_studentenrollment e "
        "JOIN results_classroom c ON c.id=e.classroom_id "
        "JOIN results_term t ON t.session_id=e.academic_session_id "
        "WHERE e.student_id=NEW.student_id AND t.id=NEW.term_id "
        "AND (LOWER(c.level)='ss3' OR EXISTS ("
        "SELECT 1 FROM results_enrollmentsubjectoffering any_o "
        "WHERE any_o.enrollment_id=e.id)) "
        "AND NOT EXISTS (SELECT 1 FROM results_enrollmentsubjectoffering offered_o "
        "WHERE offered_o.enrollment_id=e.id AND offered_o.subject_id=NEW.subject_id "
        "AND offered_o.status='offered'))"
    )
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_update")
        for name, event in (("result_entry_offering_insert", "INSERT"),
                            ("result_entry_offering_update", "UPDATE")):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {table} "
                f"FOR EACH ROW WHEN {invalid_entry} BEGIN "
                "SELECT RAISE(ABORT, 'result entry subject is not Offered for this enrollment'); END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION enforce_result_entry_offering() "
            "RETURNS TRIGGER AS $$ BEGIN "
            f"IF {invalid_entry} THEN "
            "RAISE EXCEPTION 'result entry subject is not Offered for this enrollment' USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(f"DROP TRIGGER IF EXISTS result_entry_offering_guard ON {table}")
        schema_editor.execute(
            "CREATE TRIGGER result_entry_offering_guard "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION enforce_result_entry_offering()"
        )


def restore_previous_result_entry_trigger(apps, schema_editor):
    migration = import_module(
        "apps.results.migrations.0012_strengthen_phase2_database_guards"
    )
    migration._install_result_entry_offering_trigger(schema_editor)


def restore_previous_offering_trigger(apps, schema_editor):
    migration = import_module(
        "apps.results.migrations.0012_strengthen_phase2_database_guards"
    )
    migration._install_offering_trigger(apps, schema_editor, require_tracks=True)


class Migration(migrations.Migration):
    dependencies = [("results", "0028_remove_incomplete_publication_gate")]
    operations = [
        migrations.RunPython(update_ss3_offering_trigger, restore_previous_offering_trigger),
        migrations.RunPython(update_ss3_result_entry_trigger, restore_previous_result_entry_trigger),
    ]
