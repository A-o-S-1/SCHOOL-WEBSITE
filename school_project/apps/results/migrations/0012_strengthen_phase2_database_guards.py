from django.db import migrations


JUNIOR_NAMES = [
    "Agricultural Science", "Basic Technology", "Business Studies", "C.C.A",
    "C.R.S", "Catholic Social Teaching", "Digital Technologies",
    "English Studies", "History", "Home Economics", "Intermediate Science",
    "Literature-in-English", "Mathematics", "P.H.E",
    "Citizenship & Social Studies", "Technical Drawing",
]
SCIENCE_CORE = [
    "English Studies", "Mathematics", "Citizenship & Heritage Studies",
    "C.R.S", "Catholic Social Teaching",
]
SCIENCE_ONLY = [
    "Biology", "Chemistry", "Physics", "Agricultural Science",
    "Geography", "Health Science",
]
HUMANITIES_ONLY = [
    "Economics", "Government", "Literature", "Commerce",
    "Financial Accounting", "History", "Marketing",
]
SHARED = ["Digital Technology", "Livestock Farming"]


def _sql_names(names):
    return "(" + ",".join("'" + name.replace("'", "''") + "'" for name in names) + ")"


def _offering_valid_sql(require_tracks=True):
    junior = _sql_names(JUNIOR_NAMES)
    core = _sql_names(SCIENCE_CORE)
    science = _sql_names(SCIENCE_ONLY)
    humanities = _sql_names(HUMANITIES_ONLY)
    shared = _sql_names(SHARED)

    if require_tracks:
        junior_clause = (
            f"(LOWER(c.level) LIKE 'jss%%' AND UPPER(c.arm) IN ('A','B','C') AND s.level='junior' "
            f"AND COALESCE(s.track,'')='' AND s.name IN {junior})"
        )
        science_subjects = (
            f"((s.name IN {core} AND s.track='core') "
            f"OR (s.name IN {science} AND s.track='science') "
            f"OR (s.name IN {shared} AND s.track='shared'))"
        )
        humanities_subjects = (
            f"((s.name IN {core} AND s.track='core') "
            f"OR (s.name IN {humanities} AND s.track='arts') "
            f"OR (s.name IN {shared} AND s.track='shared'))"
        )
    else:
        junior_clause = (
            f"(LOWER(c.level) LIKE 'jss%%' AND s.level='junior' AND s.name IN {junior})"
        )
        science_subjects = f"(s.name IN {_sql_names(SCIENCE_CORE + SCIENCE_ONLY + SHARED)})"
        humanities_subjects = f"(s.name IN {_sql_names(SCIENCE_CORE + HUMANITIES_ONLY + SHARED)})"

    return (
        "EXISTS (SELECT 1 FROM results_studentenrollment e "
        "JOIN results_classroom c ON c.id=e.classroom_id "
        "JOIN academics_subject s ON s.id=NEW.subject_id "
        "WHERE e.id=NEW.enrollment_id AND ("
        f"{junior_clause} OR "
        "(LOWER(c.level) LIKE 'ss%%' AND s.level='senior' AND "
        f"((UPPER(c.arm)='A' AND {science_subjects}) OR "
        f"(UPPER(c.arm)='B' AND {humanities_subjects}))))"
        ")"
    )


def _install_offering_trigger(apps, schema_editor, require_tracks=True):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_enrollmentsubjectoffering")
    valid = _offering_valid_sql(require_tracks=require_tracks)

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
                "SELECT RAISE(ABORT, 'subject offering is invalid for enrollment class, arm, or track'); "
                "END;"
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


def _install_published_entry_trigger(apps, schema_editor, protect_original=True):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_resultentry")

    if vendor == "sqlite":
        for name in (
            "published_result_entry_insert",
            "published_result_entry_update",
            "published_result_entry_delete",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")

        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_insert BEFORE INSERT ON "
            f"{table} FOR EACH ROW WHEN EXISTS ("
            "SELECT 1 FROM results_termresult tr WHERE tr.student_id=NEW.student_id "
            "AND tr.term_id=NEW.term_id AND tr.is_published=1) BEGIN "
            "SELECT RAISE(ABORT, 'published term result cannot be modified'); END;"
        )
        update_condition = (
            "EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=NEW.student_id AND tr.term_id=NEW.term_id "
            "AND tr.is_published=1)"
        )
        if protect_original:
            update_condition += (
                " OR EXISTS (SELECT 1 FROM results_termresult tr "
                "WHERE tr.student_id=OLD.student_id AND tr.term_id=OLD.term_id "
                "AND tr.is_published=1)"
            )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_update BEFORE UPDATE ON "
            f"{table} FOR EACH ROW WHEN ({update_condition}) BEGIN "
            "SELECT RAISE(ABORT, 'published term result entry is immutable'); END;"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete BEFORE DELETE ON "
            f"{table} FOR EACH ROW WHEN EXISTS ("
            "SELECT 1 FROM results_termresult tr WHERE tr.student_id=OLD.student_id "
            "AND tr.term_id=OLD.term_id AND tr.is_published=1) BEGIN "
            "SELECT RAISE(ABORT, 'published term result entry cannot be deleted'); END;"
        )

    elif vendor == "postgresql":
        if protect_original:
            change_guard = (
                "IF TG_OP='UPDATE' THEN "
                "IF EXISTS (SELECT 1 FROM results_termresult tr "
                "WHERE tr.student_id=OLD.student_id AND tr.term_id=OLD.term_id "
                "AND tr.is_published=TRUE) THEN "
                "RAISE EXCEPTION 'published term result entry is immutable' USING ERRCODE = '23514'; "
                "END IF; END IF; "
            )
            error_message = "published term result entry is immutable"
        else:
            change_guard = ""
            error_message = "published term result cannot be modified"
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_change() "
            "RETURNS TRIGGER AS $$ BEGIN "
            f"{change_guard}"
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=NEW.student_id AND tr.term_id=NEW.term_id "
            "AND tr.is_published=TRUE) THEN "
            f"RAISE EXCEPTION '{error_message}' USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_result_entry_trigger ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_trigger "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_change()"
        )
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_result_entry_delete() "
            "RETURNS TRIGGER AS $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM results_termresult tr "
            "WHERE tr.student_id=OLD.student_id AND tr.term_id=OLD.term_id "
            "AND tr.is_published=TRUE) THEN "
            "RAISE EXCEPTION 'published term result entry cannot be deleted' USING ERRCODE = '23514'; END IF; "
            "RETURN OLD; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_result_entry_delete_trigger ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_result_entry_delete_trigger "
            f"BEFORE DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_result_entry_delete()"
        )


def _install_result_entry_offering_trigger(schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_resultentry")
    invalid_entry = (
        "EXISTS (SELECT 1 FROM results_studentenrollment e "
        "JOIN results_term t ON t.session_id=e.academic_session_id "
        "WHERE e.student_id=NEW.student_id AND t.id=NEW.term_id "
        "AND EXISTS (SELECT 1 FROM results_enrollmentsubjectoffering any_o "
        "WHERE any_o.enrollment_id=e.id) "
        "AND NOT EXISTS (SELECT 1 FROM results_enrollmentsubjectoffering offered_o "
        "WHERE offered_o.enrollment_id=e.id AND offered_o.subject_id=NEW.subject_id "
        "AND offered_o.status='offered'))"
    )
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_update")
        for name, event in (
            ("result_entry_offering_insert", "INSERT"),
            ("result_entry_offering_update", "UPDATE"),
        ):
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
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS result_entry_offering_guard ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER result_entry_offering_guard "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION enforce_result_entry_offering()"
        )


def _remove_result_entry_offering_trigger(schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_resultentry")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS result_entry_offering_update")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS result_entry_offering_guard ON {table}"
        )
        schema_editor.execute("DROP FUNCTION IF EXISTS enforce_result_entry_offering()")


def _install_offering_publication_freeze(schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_enrollmentsubjectoffering")
    published_value = "TRUE" if vendor == "postgresql" else "1"
    published_new = (
        "EXISTS (SELECT 1 FROM results_studentenrollment e "
        "JOIN results_termresult tr ON tr.student_id=e.student_id "
        "JOIN results_term t ON t.id=tr.term_id "
        "WHERE e.id=NEW.enrollment_id AND t.session_id=e.academic_session_id "
        f"AND tr.is_published={published_value})"
    )
    published_old = (
        "EXISTS (SELECT 1 FROM results_studentenrollment e "
        "JOIN results_termresult tr ON tr.student_id=e.student_id "
        "JOIN results_term t ON t.id=tr.term_id "
        "WHERE e.id=OLD.enrollment_id AND t.session_id=e.academic_session_id "
        f"AND tr.is_published={published_value})"
    )
    if vendor == "sqlite":
        for name in (
            "published_enrollment_offering_insert",
            "published_enrollment_offering_update",
            "published_enrollment_offering_delete",
        ):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
        schema_editor.execute(
            "CREATE TRIGGER published_enrollment_offering_insert BEFORE INSERT ON "
            f"{table} FOR EACH ROW WHEN {published_new} BEGIN "
            "SELECT RAISE(ABORT, 'subject offerings are frozen after result publication'); END;"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_enrollment_offering_update BEFORE UPDATE ON "
            f"{table} FOR EACH ROW WHEN ({published_old} OR {published_new}) BEGIN "
            "SELECT RAISE(ABORT, 'subject offerings are frozen after result publication'); END;"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_enrollment_offering_delete BEFORE DELETE ON "
            f"{table} FOR EACH ROW WHEN {published_old} BEGIN "
            "SELECT RAISE(ABORT, 'subject offerings are frozen after result publication'); END;"
        )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_enrollment_offering_change() "
            "RETURNS TRIGGER AS $$ BEGIN "
            "IF TG_OP='UPDATE' THEN "
            f"IF {published_old} THEN "
            "RAISE EXCEPTION 'subject offerings are frozen after result publication' USING ERRCODE = '23514'; "
            "END IF; END IF; "
            f"IF {published_new} THEN "
            "RAISE EXCEPTION 'subject offerings are frozen after result publication' USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_enrollment_offering_change ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_enrollment_offering_change "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_enrollment_offering_change()"
        )
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION prevent_published_enrollment_offering_delete() "
            "RETURNS TRIGGER AS $$ BEGIN "
            f"IF {published_old} THEN "
            "RAISE EXCEPTION 'subject offerings are frozen after result publication' USING ERRCODE = '23514'; "
            "END IF; RETURN OLD; END; $$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_enrollment_offering_delete ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER published_enrollment_offering_delete "
            f"BEFORE DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_published_enrollment_offering_delete()"
        )


def _remove_offering_publication_freeze(schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_enrollmentsubjectoffering")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS published_enrollment_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS published_enrollment_offering_update")
        schema_editor.execute("DROP TRIGGER IF EXISTS published_enrollment_offering_delete")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_enrollment_offering_change ON {table}"
        )
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS published_enrollment_offering_delete ON {table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_published_enrollment_offering_change()"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS prevent_published_enrollment_offering_delete()"
        )


def _install_incomplete_publication_trigger(schema_editor):
    vendor = schema_editor.connection.vendor
    table = schema_editor.quote_name("results_termresult")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS incomplete_term_result_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS incomplete_term_result_update")
        for name, event in (
            ("incomplete_term_result_insert", "INSERT"),
            ("incomplete_term_result_update", "UPDATE"),
        ):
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
            f"DROP TRIGGER IF EXISTS incomplete_term_result_publication ON {table}"
        )
        schema_editor.execute(
            "CREATE TRIGGER incomplete_term_result_publication "
            f"BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_incomplete_term_result_publication()"
        )


def _remove_incomplete_publication_trigger(schema_editor):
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


def install_guards(apps, schema_editor):
    _install_offering_trigger(apps, schema_editor, require_tracks=True)
    _install_published_entry_trigger(apps, schema_editor, protect_original=True)
    _install_result_entry_offering_trigger(schema_editor)
    _install_offering_publication_freeze(schema_editor)
    _install_incomplete_publication_trigger(schema_editor)


def restore_previous_guards(apps, schema_editor):
    _remove_incomplete_publication_trigger(schema_editor)
    _remove_result_entry_offering_trigger(schema_editor)
    _remove_offering_publication_freeze(schema_editor)
    _install_offering_trigger(apps, schema_editor, require_tracks=False)
    _install_published_entry_trigger(apps, schema_editor, protect_original=False)


class Migration(migrations.Migration):
    dependencies = [
        ("academics", "0006_alter_subject_track"),
        ("results", "0013_alter_sessionresult_overall_position_and_more"),
    ]

    operations = [
        migrations.RunPython(install_guards, restore_previous_guards),
    ]
