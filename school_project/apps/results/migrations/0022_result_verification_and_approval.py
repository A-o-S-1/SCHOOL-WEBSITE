
# Generated for Phase 6 result verification and approval.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def drop_legacy_result_guards(apps, schema_editor):
    """
    Temporarily remove SQLite triggers that reference results_termresult.

    SQLite can fail when Django rebuilds tables during schema migrations
    while these triggers are still installed.
    """
    if schema_editor.connection.vendor != "sqlite":
        return

    trigger_names = (
        # Published result-entry protection.
        "published_result_entry_insert",
        "published_result_entry_update",
        "published_result_entry_delete",

        # Published enrollment-offering protection.
        "published_enrollment_offering_insert",
        "published_enrollment_offering_update",
        "published_enrollment_offering_delete",

        # Incomplete result publication protection.
        "incomplete_term_result_insert",
        "incomplete_term_result_update",
    )

    with schema_editor.connection.cursor() as cursor:
        for trigger in trigger_names:
            cursor.execute(
                f'DROP TRIGGER IF EXISTS "{trigger}"'
            )


def restore_legacy_result_guards(apps, schema_editor):
    """
    Restore the original SQLite database protections after schema changes.
    """
    if schema_editor.connection.vendor != "sqlite":
        return

    from importlib import import_module

    migration_module = import_module(
        "apps.results.migrations.0012_strengthen_phase2_database_guards"
    )

    # Restore published result-entry protection.
    migration_module._install_published_entry_trigger(
        apps,
        schema_editor,
        protect_original=True,
    )

    # Restore published enrollment-offering protection.
    migration_module._install_offering_publication_freeze(
        schema_editor,
    )

    # Restore incomplete-result publication protection.
    migration_module._install_incomplete_publication_trigger(
        schema_editor,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("results", "0021_serialize_published_score_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Remove SQLite triggers before changing the schema.
        # On rollback, the reverse operation restores them after
        # the schema has been reversed.
        migrations.RunPython(
            drop_legacy_result_guards,
            restore_legacy_result_guards,
        ),

        migrations.AddField(
            model_name="resultentry",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="verified_result_entries",
                to=settings.AUTH_USER_MODEL,
            ),
        ),

        migrations.AddField(
            model_name="resultentry",
            name="verified_at",
            field=models.DateTimeField(
                blank=True,
                null=True,
            ),
        ),

        migrations.AddField(
            model_name="termresult",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="approved_term_results",
                to=settings.AUTH_USER_MODEL,
            ),
        ),

        migrations.AddField(
            model_name="termresult",
            name="approved_at",
            field=models.DateTimeField(
                blank=True,
                null=True,
            ),
        ),

        migrations.CreateModel(
            name="ResultEntryVerificationAudit",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("verified", "Verified"),
                            (
                                "invalidated",
                                "Verification invalidated by score change",
                            ),
                        ],
                        max_length=12,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="result_verification_audit_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "result_entry",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="verification_audit_events",
                        to="results.resultentry",
                    ),
                ),
            ],
            options={
                "ordering": ["created_at", "pk"],
            },
        ),

        # Restore all original SQLite protections after schema changes.
        # When rolling back, this operation removes them again before
        # the schema reversal begins.
        migrations.RunPython(
            restore_legacy_result_guards,
            drop_legacy_result_guards,
        ),
    ]
