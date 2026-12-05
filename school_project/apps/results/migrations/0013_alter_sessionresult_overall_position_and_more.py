from django.db import migrations, models


def drop_legacy_published_entry_triggers(apps, schema_editor):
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


def restore_legacy_published_entry_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    entry_table = schema_editor.quote_name("results_resultentry")
    if vendor == "sqlite":
        for name, event, reference in (
            ("published_result_entry_insert", "INSERT", "NEW"),
            ("published_result_entry_update", "UPDATE", "NEW"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {entry_table} "
                "FOR EACH ROW WHEN EXISTS (SELECT 1 FROM results_termresult tr "
                f"WHERE tr.student_id={reference}.student_id "
                f"AND tr.term_id={reference}.term_id AND tr.is_published=1) BEGIN "
                "SELECT RAISE(ABORT, 'published term result cannot be modified'); END;"
            )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete BEFORE DELETE ON "
            f"{entry_table} FOR EACH ROW WHEN EXISTS ("
            "SELECT 1 FROM results_termresult tr WHERE tr.student_id=OLD.student_id "
            "AND tr.term_id=OLD.term_id AND tr.is_published=1) BEGIN "
            "SELECT RAISE(ABORT, 'published term result entry cannot be deleted'); END;"
        )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_change() "
            "RETURNS TRIGGER AS $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=NEW.student_id AND tr.term_id=NEW.term_id "
            "AND tr.is_published=TRUE) THEN "
            "RAISE EXCEPTION 'published term result cannot be modified'; END IF; "
            "RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_trigger "
            f"BEFORE INSERT OR UPDATE ON {entry_table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_change()"
        )
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_delete() "
            "RETURNS TRIGGER AS $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=OLD.student_id AND tr.term_id=OLD.term_id "
            "AND tr.is_published=TRUE) THEN "
            "RAISE EXCEPTION 'published term result entry cannot be deleted'; END IF; "
            "RETURN OLD; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete_trigger "
            f"BEFORE DELETE ON {entry_table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_delete()"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("results", "0011_incomplete_result_and_published_result_guard"),
    ]

    operations = [
        migrations.RunPython(
            drop_legacy_published_entry_triggers,
            restore_legacy_published_entry_triggers,
        ),
        migrations.AlterField(
            model_name="sessionresult",
            name="overall_position",
            field=models.CharField(
                blank=True,
                help_text="e.g. 2nd out of 41",
                max_length=30,
            ),
        ),
        migrations.AlterField(
            model_name="termresult",
            name="position_in_class",
            field=models.CharField(
                blank=True,
                help_text="e.g. 1st out of 40",
                max_length=30,
            ),
        ),
        migrations.RunPython(
            restore_legacy_published_entry_triggers,
            drop_legacy_published_entry_triggers,
        ),
    ]
