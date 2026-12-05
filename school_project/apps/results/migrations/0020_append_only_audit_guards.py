from django.db import migrations


def install_guards(apps, schema_editor):
    connection = schema_editor.connection
    vendor = connection.vendor

    if vendor == "sqlite":
        statements = [
            """CREATE TRIGGER IF NOT EXISTS results_resultentryaudit_no_update
            BEFORE UPDATE ON results_resultentryaudit
            BEGIN SELECT RAISE(ABORT, 'ResultEntryAudit records are append-only'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_resultentryaudit_no_delete
            BEFORE DELETE ON results_resultentryaudit
            BEGIN SELECT RAISE(ABORT, 'ResultEntryAudit records are append-only'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_promotiondecisionaudit_no_update
            BEFORE UPDATE ON results_promotiondecisionaudit
            BEGIN SELECT RAISE(ABORT, 'PromotionDecisionAudit records are append-only'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_promotiondecisionaudit_no_delete
            BEFORE DELETE ON results_promotiondecisionaudit
            BEGIN SELECT RAISE(ABORT, 'PromotionDecisionAudit records are append-only'); END""",
        ]
    elif vendor == "postgresql":
        statements = [
            """CREATE OR REPLACE FUNCTION results_reject_audit_mutation() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'Audit records are append-only' USING ERRCODE = '23514'; END;
            $$ LANGUAGE plpgsql""",
            """CREATE TRIGGER results_resultentryaudit_append_only
            BEFORE UPDATE OR DELETE ON results_resultentryaudit
            FOR EACH ROW EXECUTE FUNCTION results_reject_audit_mutation()""",
            """CREATE TRIGGER results_promotiondecisionaudit_append_only
            BEFORE UPDATE OR DELETE ON results_promotiondecisionaudit
            FOR EACH ROW EXECUTE FUNCTION results_reject_audit_mutation()""",
        ]
    else:
        return

    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def remove_guards(apps, schema_editor):
    connection = schema_editor.connection
    vendor = connection.vendor
    if vendor == "sqlite":
        statements = [
            "DROP TRIGGER IF EXISTS results_resultentryaudit_no_update",
            "DROP TRIGGER IF EXISTS results_resultentryaudit_no_delete",
            "DROP TRIGGER IF EXISTS results_promotiondecisionaudit_no_update",
            "DROP TRIGGER IF EXISTS results_promotiondecisionaudit_no_delete",
        ]
    elif vendor == "postgresql":
        statements = [
            "DROP TRIGGER IF EXISTS results_resultentryaudit_append_only ON results_resultentryaudit",
            "DROP TRIGGER IF EXISTS results_promotiondecisionaudit_append_only ON results_promotiondecisionaudit",
            "DROP FUNCTION IF EXISTS results_reject_audit_mutation()",
        ]
    else:
        return
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("results", "0019_resultentryaudit")]
    operations = [migrations.RunPython(install_guards, remove_guards)]
