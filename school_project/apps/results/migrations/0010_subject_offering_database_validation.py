from django.db import migrations


def install_offering_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    offering_table = schema_editor.quote_name("results_enrollmentsubjectoffering")

    if vendor == "sqlite":
        valid = (
            "EXISTS ("
            "SELECT 1 FROM results_studentenrollment e "
            "JOIN results_classroom c ON c.id = e.classroom_id "
            "JOIN academics_subject s ON s.id = NEW.subject_id "
            "WHERE e.id = NEW.enrollment_id "
            "AND s.level = CASE WHEN c.level LIKE 'jss%' THEN 'junior' ELSE 'senior' END "
            "AND ("
            "(c.level LIKE 'jss%' AND s.name IN "
            "('Agricultural Science','Basic Technology','Business Studies','C.C.A','C.R.S','Catholic Social Teaching','Digital Technologies','English Studies','History','Home Economics','Intermediate Science','Literature-in-English','Mathematics','P.H.E','Citizenship & Social Studies','Technical Drawing')) "
            "OR (c.level LIKE 'ss%' AND UPPER(c.arm)='A' AND s.name IN "
            "('English Studies','Mathematics','Biology','Chemistry','Physics','Agricultural Science','Digital Technology','Citizenship & Heritage Studies','C.R.S','Geography','Health Science','Livestock Farming','Catholic Social Teaching')) "
            "OR (c.level LIKE 'ss%' AND UPPER(c.arm)='B' AND s.name IN "
            "('English Studies','Mathematics','Economics','Government','C.R.S','Literature','Commerce','Financial Accounting','History','Livestock Farming','Digital Technology','Citizenship & Heritage Studies','Catholic Social Teaching','Marketing'))"
            "))"
        )
        for name, event in (
            ("strict_subject_offering_insert", "INSERT"),
            ("strict_subject_offering_update", "UPDATE"),
        ):
            schema_editor.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON {offering_table} "
                "FOR EACH ROW WHEN NOT " + valid + " "
                "BEGIN "
                "SELECT RAISE(ABORT, 'subject offering is invalid for enrollment class and arm'); "
                "END;"
            )
    elif vendor == "postgresql":
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION enforce_subject_offering_context() "
            "RETURNS TRIGGER AS $$ "
            "DECLARE valid_enrollment BOOLEAN; "
            "BEGIN "
            "SELECT EXISTS ("
            "SELECT 1 FROM results_studentenrollment e "
            "JOIN results_classroom c ON c.id = e.classroom_id "
            "JOIN academics_subject s ON s.id = NEW.subject_id "
            "WHERE e.id = NEW.enrollment_id "
            "AND s.level = CASE WHEN c.level LIKE 'jss%%' THEN 'junior' ELSE 'senior' END "
            "AND ("
            "(c.level LIKE 'jss%%' AND s.name IN "
            "('Agricultural Science','Basic Technology','Business Studies','C.C.A','C.R.S','Catholic Social Teaching','Digital Technologies','English Studies','History','Home Economics','Intermediate Science','Literature-in-English','Mathematics','P.H.E','Citizenship & Social Studies','Technical Drawing')) "
            "OR (c.level LIKE 'ss%%' AND UPPER(c.arm)='A' AND s.name IN "
            "('English Studies','Mathematics','Biology','Chemistry','Physics','Agricultural Science','Digital Technology','Citizenship & Heritage Studies','C.R.S','Geography','Health Science','Livestock Farming','Catholic Social Teaching')) "
            "OR (c.level LIKE 'ss%%' AND UPPER(c.arm)='B' AND s.name IN "
            "('English Studies','Mathematics','Economics','Government','C.R.S','Literature','Commerce','Financial Accounting','History','Livestock Farming','Digital Technology','Citizenship & Heritage Studies','Catholic Social Teaching','Marketing'))"
            ")) INTO valid_enrollment; "
            "IF NOT valid_enrollment THEN "
            "RAISE EXCEPTION 'subject offering is invalid for enrollment class and arm'; "
            "END IF; "
            "RETURN NEW; "
            "END; "
            "$$ LANGUAGE plpgsql"
        )
        schema_editor.execute(
            "CREATE TRIGGER subject_offering_context_trigger "
            f"BEFORE INSERT OR UPDATE ON {offering_table} "
            "FOR EACH ROW EXECUTE FUNCTION enforce_subject_offering_context()"
        )


def remove_offering_trigger(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    offering_table = schema_editor.quote_name("results_enrollmentsubjectoffering")
    if vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS strict_subject_offering_insert")
        schema_editor.execute("DROP TRIGGER IF EXISTS strict_subject_offering_update")
    elif vendor == "postgresql":
        schema_editor.execute(
            f"DROP TRIGGER IF EXISTS subject_offering_context_trigger ON {offering_table}"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS enforce_subject_offering_context()"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0004_correct_phase2_subject_tracks_v2"),
        ("results", "0009_enrollment_subject_offering"),
    ]

    operations = [
        migrations.RunPython(
            install_offering_trigger,
            remove_offering_trigger,
        ),
    ]
