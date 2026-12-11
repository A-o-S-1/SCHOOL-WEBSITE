from django.db import migrations


def install_published_entry_update_guard(apps, schema_editor):
    """Permit score/ranking updates while keeping published associations fixed."""
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_resultentry")

    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS published_result_entry_update")
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_update BEFORE UPDATE ON "
            f"{table} FOR EACH ROW WHEN ("
            "(EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=OLD.student_id AND tr.term_id=OLD.term_id AND tr.is_published=1) "
            "OR EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=NEW.student_id AND tr.term_id=NEW.term_id AND tr.is_published=1)) "
            "AND (NEW.student_id IS NOT OLD.student_id "
            "OR NEW.term_id IS NOT OLD.term_id "
            "OR NEW.subject_id IS NOT OLD.subject_id)"
            ") BEGIN "
            "SELECT RAISE(ABORT, 'published result student, term, and subject associations are immutable'); "
            "END;"
        )
    elif vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION prevent_published_result_entry_change()
            RETURNS TRIGGER AS $$
            DECLARE old_published BOOLEAN := FALSE;
            DECLARE new_published BOOLEAN := FALSE;
            BEGIN
                IF TG_OP = 'UPDATE' THEN
                    SELECT COALESCE(is_published, FALSE) INTO old_published
                    FROM results_termresult
                    WHERE student_id = OLD.student_id AND term_id = OLD.term_id
                    FOR UPDATE;

                    SELECT COALESCE(is_published, FALSE) INTO new_published
                    FROM results_termresult
                    WHERE student_id = NEW.student_id AND term_id = NEW.term_id
                    FOR UPDATE;

                    IF (old_published OR new_published) AND (
                        NEW.student_id IS DISTINCT FROM OLD.student_id OR
                        NEW.term_id IS DISTINCT FROM OLD.term_id OR
                        NEW.subject_id IS DISTINCT FROM OLD.subject_id
                    ) THEN
                        RAISE EXCEPTION 'published result student, term, and subject associations are immutable'
                        USING ERRCODE = '23514';
                    END IF;
                ELSE
                    SELECT COALESCE(is_published, FALSE) INTO new_published
                    FROM results_termresult
                    WHERE student_id = NEW.student_id AND term_id = NEW.term_id
                    FOR UPDATE;
                    IF new_published THEN
                        RAISE EXCEPTION 'new result entries cannot be added after publication'
                        USING ERRCODE = '23514';
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
        """)
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_result_entry_trigger ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_trigger "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_change()"
        )



def install_published_term_result_identity_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_termresult")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS published_term_result_identity_update")
        schema_editor.execute(
            "CREATE TRIGGER published_term_result_identity_update BEFORE UPDATE ON "
            f"{table} FOR EACH ROW WHEN ((OLD.is_published=1 OR NEW.is_published=1) "
            "AND (NEW.student_id IS NOT OLD.student_id OR NEW.term_id IS NOT OLD.term_id)) BEGIN "
            "SELECT RAISE(ABORT, 'published term result student and term associations are immutable'); "
            "END;"
        )
    elif vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION prevent_published_term_result_reassignment()
            RETURNS TRIGGER AS $$
            BEGIN
                IF (OLD.is_published OR NEW.is_published) AND (
                    NEW.student_id IS DISTINCT FROM OLD.student_id OR
                    NEW.term_id IS DISTINCT FROM OLD.term_id
                ) THEN
                    RAISE EXCEPTION 'published term result student and term associations are immutable'
                    USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
        """)
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_term_result_identity_update ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_term_result_identity_update "
            f"BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_term_result_reassignment()"
        )


def restore_previous_term_result_identity_guard(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_termresult")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS published_term_result_identity_update")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_term_result_identity_update ON {table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_published_term_result_reassignment()"
        )

def restore_previous_guard(apps, schema_editor):
    from importlib import import_module

    previous = import_module(
        "apps.results.migrations.0012_strengthen_phase2_database_guards"
    )
    previous._install_published_entry_trigger(
        apps, schema_editor, protect_original=True
    )


class Migration(migrations.Migration):
    dependencies = [("results", "0029_ss3_combined_subject_catalogue")]
    operations = [
        migrations.RunPython(install_published_entry_update_guard, restore_previous_guard),
        migrations.RunPython(
            install_published_term_result_identity_guard,
            restore_previous_term_result_identity_guard,
        ),
    ]
