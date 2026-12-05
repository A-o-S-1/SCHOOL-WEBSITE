from django.db import migrations, models


def install_published_result_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    entry_table = schema_editor.quote_name("results_resultentry")

    if vendor == "sqlite":
        published = (
            "EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id = NEW.student_id "
            "AND tr.term_id = NEW.term_id "
            "AND tr.is_published = 1)"
        )
        for name, event in (
            ("published_result_entry_insert", "INSERT"),
            ("published_result_entry_update", "UPDATE"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {entry_table} "
                "FOR EACH ROW WHEN " + published + " "
                "BEGIN "
                "SELECT RAISE(ABORT, 'published term result cannot be modified'); "
                "END;"
            )
        delete_published = (
            "EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id = OLD.student_id "
            "AND tr.term_id = OLD.term_id "
            "AND tr.is_published = 1)"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete "
            f"BEFORE DELETE ON {entry_table} "
            "FOR EACH ROW WHEN " + delete_published + " "
            "BEGIN "
            "SELECT RAISE(ABORT, 'published term result entry cannot be deleted'); "
            "END;"
        )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_change() "
            "RETURNS TRIGGER AS $$ "
            "BEGIN "
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id = NEW.student_id "
            "AND tr.term_id = NEW.term_id "
            "AND tr.is_published = TRUE) THEN "
            "RAISE EXCEPTION 'published term result cannot be modified'; "
            "END IF; "
            "RETURN NEW; "
            "END; "
            "$$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_trigger "
            f"BEFORE INSERT OR UPDATE ON {entry_table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_change()"
        )
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_delete() "
            "RETURNS TRIGGER AS $$ "
            "BEGIN "
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id = OLD.student_id "
            "AND tr.term_id = OLD.term_id "
            "AND tr.is_published = TRUE) THEN "
            "RAISE EXCEPTION 'published term result entry cannot be deleted'; "
            "END IF; "
            "RETURN OLD; "
            "END; "
            "$$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete_trigger "
            f"BEFORE DELETE ON {entry_table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_delete()"
        )


def remove_published_result_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    entry_table = schema_editor.quote_name("results_resultentry")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS published_result_entry_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS published_result_entry_update")
        schema_editor.execute("DROP TRIGGER IF EXISTS published_result_entry_delete")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_result_entry_trigger ON {entry_table}"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_result_entry_delete_trigger ON {entry_table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_published_result_entry_change()"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_published_result_entry_delete()"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("results", "0010_subject_offering_database_validation"),
    ]

    operations = [
        migrations.AddField(
            model_name="termresult",
            name="is_incomplete",
            field=models.BooleanField(
                default=False,
                help_text="Offered subjects are missing scores; result is not complete.",
            ),
        ),
        migrations.RunPython(
            install_published_result_trigger,
            remove_published_result_trigger,
        ),
    ]
