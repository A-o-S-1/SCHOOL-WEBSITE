from django.db import migrations


def install_postgresql_locking_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    # The trigger locks the TermResult row before allowing a ResultEntry write.
    # Admin publication locks the same row first. Whichever transaction gets
    # the lock first completes first; the other sees the committed state.
    schema_editor.execute("""
        CREATE OR REPLACE FUNCTION prevent_published_result_entry_change()
        RETURNS TRIGGER AS $$
        DECLARE published_state BOOLEAN;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                SELECT is_published INTO published_state
                FROM results_termresult
                WHERE student_id = OLD.student_id AND term_id = OLD.term_id
                FOR UPDATE;
                IF COALESCE(published_state, FALSE) THEN
                    RAISE EXCEPTION 'published term result entry is immutable'
                    USING ERRCODE = '23514';
                END IF;
            END IF;

            SELECT is_published INTO published_state
            FROM results_termresult
            WHERE student_id = NEW.student_id AND term_id = NEW.term_id
            FOR UPDATE;
            IF COALESCE(published_state, FALSE) THEN
                RAISE EXCEPTION 'published term result cannot be modified'
                USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """)
    schema_editor.execute("""
        CREATE OR REPLACE FUNCTION prevent_published_result_entry_delete()
        RETURNS TRIGGER AS $$
        DECLARE published_state BOOLEAN;
        BEGIN
            SELECT is_published INTO published_state
            FROM results_termresult
            WHERE student_id = OLD.student_id AND term_id = OLD.term_id
            FOR UPDATE;
            IF COALESCE(published_state, FALSE) THEN
                RAISE EXCEPTION 'published term result entry cannot be deleted'
                USING ERRCODE = '23514';
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql
    """)


def noop_reverse(apps, schema_editor):
    # Keep the safer locking implementation when reversing application code;
    # removing the row-lock protocol would reopen a publication race.
    pass


class Migration(migrations.Migration):
    dependencies = [("results", "0020_append_only_audit_guards")]
    operations = [migrations.RunPython(install_postgresql_locking_guards, noop_reverse)]
