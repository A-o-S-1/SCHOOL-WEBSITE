from django.db import migrations


def install_guards(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor == "sqlite":
        statements = [
            """CREATE TRIGGER IF NOT EXISTS results_verificationaudit_no_update
            BEFORE UPDATE ON results_resultentryverificationaudit
            BEGIN SELECT RAISE(ABORT, 'Result verification audit records are append-only'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_verificationaudit_no_delete
            BEFORE DELETE ON results_resultentryverificationaudit
            BEGIN SELECT RAISE(ABORT, 'Result verification audit records are append-only'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_termresult_verified_publish_insert
            BEFORE INSERT ON results_termresult
            WHEN NEW.is_published = 1 AND (
                NEW.is_incomplete = 1 OR
                EXISTS (
                    SELECT 1 FROM results_enrollmentsubjectoffering o
                    JOIN results_studentenrollment e ON e.id = o.enrollment_id
                    JOIN results_term t ON t.id = NEW.term_id
                    WHERE e.student_id = NEW.student_id
                      AND e.academic_session_id = t.session_id
                      AND o.status = 'offered'
                      AND NOT EXISTS (
                          SELECT 1 FROM results_resultentry r
                          WHERE r.student_id = NEW.student_id
                            AND r.term_id = NEW.term_id
                            AND r.subject_id = o.subject_id
                            AND r.verified_by_id IS NOT NULL
                            AND r.verified_at IS NOT NULL
                      )
                ) OR (
                    NOT EXISTS (
                        SELECT 1 FROM results_enrollmentsubjectoffering o
                        JOIN results_studentenrollment e ON e.id = o.enrollment_id
                        JOIN results_term t ON t.id = NEW.term_id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = t.session_id
                    )
                    AND (
                        NOT EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                        ) OR EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        )
                    )
                )
            )
            BEGIN SELECT RAISE(ABORT, 'Cannot publish until every offered subject score is verified'); END""",
            """CREATE TRIGGER IF NOT EXISTS results_termresult_verified_publish_update
            BEFORE UPDATE OF is_published ON results_termresult
            WHEN NEW.is_published = 1 AND OLD.is_published = 0 AND (
                NEW.is_incomplete = 1 OR
                EXISTS (
                    SELECT 1 FROM results_enrollmentsubjectoffering o
                    JOIN results_studentenrollment e ON e.id = o.enrollment_id
                    JOIN results_term t ON t.id = NEW.term_id
                    WHERE e.student_id = NEW.student_id
                      AND e.academic_session_id = t.session_id
                      AND o.status = 'offered'
                      AND NOT EXISTS (
                          SELECT 1 FROM results_resultentry r
                          WHERE r.student_id = NEW.student_id
                            AND r.term_id = NEW.term_id
                            AND r.subject_id = o.subject_id
                            AND r.verified_by_id IS NOT NULL
                            AND r.verified_at IS NOT NULL
                      )
                ) OR (
                    NOT EXISTS (
                        SELECT 1 FROM results_enrollmentsubjectoffering o
                        JOIN results_studentenrollment e ON e.id = o.enrollment_id
                        JOIN results_term t ON t.id = NEW.term_id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = t.session_id
                    )
                    AND (
                        NOT EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                        ) OR EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        )
                    )
                )
            )
            BEGIN SELECT RAISE(ABORT, 'Cannot publish until every offered subject score is verified'); END""",
        ]
    elif connection.vendor == "postgresql":
        statements = [
            """CREATE OR REPLACE FUNCTION results_reject_verification_audit_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Result verification audit records are append-only'
                USING ERRCODE = '23514';
            END;
            $$ LANGUAGE plpgsql""",
            """CREATE TRIGGER results_verificationaudit_append_only
            BEFORE UPDATE OR DELETE ON results_resultentryverificationaudit
            FOR EACH ROW EXECUTE FUNCTION results_reject_verification_audit_mutation()""",
            """CREATE OR REPLACE FUNCTION results_require_verified_subjects_before_publish()
            RETURNS trigger AS $$
            DECLARE session_id bigint;
            DECLARE has_offerings boolean;
            BEGIN
                IF NEW.is_published AND (TG_OP = 'INSERT' OR NOT OLD.is_published) THEN
                    IF NEW.is_incomplete THEN
                        RAISE EXCEPTION 'Cannot publish an incomplete result'
                        USING ERRCODE = '23514';
                    END IF;
                    SELECT t.session_id INTO session_id
                    FROM results_term t WHERE t.id = NEW.term_id;
                    SELECT EXISTS (
                        SELECT 1 FROM results_studentenrollment e
                        JOIN results_enrollmentsubjectoffering o ON o.enrollment_id = e.id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = session_id
                    ) INTO has_offerings;
                    IF has_offerings THEN
                        IF EXISTS (
                            SELECT 1 FROM results_studentenrollment e
                            JOIN results_enrollmentsubjectoffering o ON o.enrollment_id = e.id
                            WHERE e.student_id = NEW.student_id
                              AND e.academic_session_id = session_id
                              AND o.status = 'offered'
                              AND NOT EXISTS (
                                  SELECT 1 FROM results_resultentry r
                                  WHERE r.student_id = NEW.student_id
                                    AND r.term_id = NEW.term_id
                                    AND r.subject_id = o.subject_id
                                    AND r.verified_by_id IS NOT NULL
                                    AND r.verified_at IS NOT NULL
                              )
                        ) THEN
                            RAISE EXCEPTION 'Cannot publish until every offered subject score is verified'
                            USING ERRCODE = '23514';
                        END IF;
                    ELSE
                        IF NOT EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                        ) OR EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        ) THEN
                            RAISE EXCEPTION 'Cannot publish until every entered subject score is verified'
                            USING ERRCODE = '23514';
                        END IF;
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql""",
            """CREATE TRIGGER results_termresult_verified_publish_guard
            BEFORE INSERT OR UPDATE OF is_published ON results_termresult
            FOR EACH ROW EXECUTE FUNCTION results_require_verified_subjects_before_publish()""",
        ]
    else:
        return
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def remove_guards(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor == "sqlite":
        statements = [
            "DROP TRIGGER IF EXISTS results_verificationaudit_no_update",
            "DROP TRIGGER IF EXISTS results_verificationaudit_no_delete",
            "DROP TRIGGER IF EXISTS results_termresult_verified_publish_insert",
            "DROP TRIGGER IF EXISTS results_termresult_verified_publish_update",
        ]
    elif connection.vendor == "postgresql":
        statements = [
            "DROP TRIGGER IF EXISTS results_verificationaudit_append_only ON results_resultentryverificationaudit",
            "DROP TRIGGER IF EXISTS results_termresult_verified_publish_guard ON results_termresult",
            "DROP FUNCTION IF EXISTS results_reject_verification_audit_mutation()",
            "DROP FUNCTION IF EXISTS results_require_verified_subjects_before_publish()",
        ]
    else:
        return
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("results", "0022_result_verification_and_approval")]
    operations = [migrations.RunPython(install_guards, remove_guards)]
