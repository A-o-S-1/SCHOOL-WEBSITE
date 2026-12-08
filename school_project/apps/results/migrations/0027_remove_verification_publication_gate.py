"""Remove mandatory subject verification from result publication."""
from importlib import import_module

from django.db import migrations


def remove_publication_guard(apps, schema_editor):
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute("DROP TRIGGER IF EXISTS results_termresult_verified_publish_update")
        elif connection.vendor == "postgresql":
            cursor.execute(
                "DROP TRIGGER IF EXISTS results_termresult_verified_publish_guard "
                "ON results_termresult"
            )


def restore_previous_guard(apps, schema_editor):
    migration = import_module(
        "apps.results.migrations.0026_require_offered_subject_status"
    )
    migration.install_missing_offered_guard(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("results", "0026_require_offered_subject_status")]
    operations = [migrations.RunPython(remove_publication_guard, restore_previous_guard)]
