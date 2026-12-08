"""Allow the authorised publisher to publish incomplete results when approved.

The previous database-level completeness trigger contradicted the streamlined
publication policy. Completeness remains visible as information, but it is no
longer a database-level publication veto.
"""
from django.db import migrations


def remove_incomplete_publication_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_termresult")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS incomplete_term_result_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS incomplete_term_result_update")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS incomplete_term_result_publication ON {table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_incomplete_term_result_publication()"
        )


def restore_incomplete_publication_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_termresult")
    if vendor == "sqlite":
        for name, event in (("incomplete_term_result_insert", "INSERT"),
                            ("incomplete_term_result_update", "UPDATE")):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {table} "
                "FOR EACH ROW WHEN NEW.is_published=1 AND NEW.is_incomplete=1 BEGIN "
                "SELECT RAISE(ABORT, 'incomplete term results cannot be published'); END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_incomplete_term_result_publication() "
            "RETURNS TRIGGER AS $$ BEGIN "
            "IF NEW.is_published=TRUE AND NEW.is_incomplete=TRUE THEN "
            "RAISE EXCEPTION 'incomplete term results cannot be published' USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"CREATE TRIGGER incomplete_term_result_publication BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_incomplete_term_result_publication()"
        )


class Migration(migrations.Migration):
    dependencies = [("results", "0027_remove_verification_publication_gate")]
    operations = [migrations.RunPython(
        remove_incomplete_publication_guard, restore_incomplete_publication_guard
    )]
