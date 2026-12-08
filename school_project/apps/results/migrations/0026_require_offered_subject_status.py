"""Require an explicit ResultEntry row for every offered subject."""

from importlib import import_module

from django.db import migrations


def install_missing_offered_guard(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor == "sqlite":
        statements = [
            "DROP TRIGGER IF EXISTS results_termresult_verified_publish_update",
            """CREATE TRIGGER results_termresult_verified_publish_update
            BEFORE UPDATE OF is_published ON results_termresult
            WHEN NEW.is_published = 1 AND OLD.is_published = 0 AND (
                NEW.approved_by_id IS NULL OR NEW.approved_at IS NULL OR
                NEW.is_incomplete = 1 OR
                NOT EXISTS (
                    SELECT 1 FROM results_studentenrollment e
                    JOIN results_term t ON t.id = NEW.term_id
                    WHERE e.student_id = NEW.student_id
                      AND e.academic_session_id = t.session_id
                ) OR
                (
                    EXISTS (
                        SELECT 1 FROM results_enrollmentsubjectoffering o
                        JOIN results_studentenrollment e ON e.id = o.enrollment_id
                        JOIN results_term t ON t.id = NEW.term_id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = t.session_id
                          AND o.status = 'offered'
                    )
                    AND (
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
                              )
                        ) OR NOT EXISTS (
                            SELECT 1 FROM results_enrollmentsubjectoffering o
                            JOIN results_studentenrollment e ON e.id = o.enrollment_id
                            JOIN results_term t ON t.id = NEW.term_id
                            JOIN results_resultentry r ON r.student_id = NEW.student_id
                                AND r.term_id = NEW.term_id AND r.subject_id = o.subject_id
                            WHERE e.student_id = NEW.student_id
                              AND e.academic_session_id = t.session_id
                              AND o.status = 'offered'
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                        ) OR EXISTS (
                            SELECT 1 FROM results_enrollmentsubjectoffering o
                            JOIN results_studentenrollment e ON e.id = o.enrollment_id
                            JOIN results_term t ON t.id = NEW.term_id
                            JOIN results_resultentry r ON r.student_id = NEW.student_id
                                AND r.term_id = NEW.term_id AND r.subject_id = o.subject_id
                            WHERE e.student_id = NEW.student_id
                              AND e.academic_session_id = t.session_id
                              AND o.status = 'offered'
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        )
                    )
                ) OR (
                    NOT EXISTS (
                        SELECT 1 FROM results_enrollmentsubjectoffering o
                        JOIN results_studentenrollment e ON e.id = o.enrollment_id
                        JOIN results_term t ON t.id = NEW.term_id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = t.session_id
                          AND o.status = 'offered'
                    )
                    AND (
                        NOT EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                        ) OR EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        )
                    )
                )
            )
            BEGIN SELECT RAISE(ABORT, 'Cannot publish: student has no examination scores or a sat subject is not verified'); END""",
        ]
    elif connection.vendor == "postgresql":
        statements = [
            """CREATE OR REPLACE FUNCTION results_require_verified_subjects_before_publish()
            RETURNS trigger AS $$
            DECLARE
                session_id bigint;
                has_enrollment boolean;
                has_offerings boolean;
            BEGIN
                IF NEW.is_published AND NOT OLD.is_published THEN
                    IF NEW.approved_by_id IS NULL OR NEW.approved_at IS NULL THEN
                        RAISE EXCEPTION 'Publication requires administrator approval metadata'
                        USING ERRCODE = '23514';
                    END IF;
                    IF NEW.is_incomplete THEN
                        RAISE EXCEPTION 'Cannot publish an incomplete result'
                        USING ERRCODE = '23514';
                    END IF;
                    SELECT t.session_id INTO session_id
                    FROM results_term t WHERE t.id = NEW.term_id;
                    SELECT EXISTS (
                        SELECT 1 FROM results_studentenrollment e
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = session_id
                    ) INTO has_enrollment;
                    IF NOT has_enrollment THEN
                        RAISE EXCEPTION 'Cannot publish without a session-specific student enrolment'
                        USING ERRCODE = '23514';
                    END IF;
                    SELECT EXISTS (
                        SELECT 1 FROM results_studentenrollment e
                        JOIN results_enrollmentsubjectoffering o ON o.enrollment_id = e.id
                        WHERE e.student_id = NEW.student_id
                          AND e.academic_session_id = session_id
                          AND o.status = 'offered'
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
                              )
                        ) THEN
                            RAISE EXCEPTION 'Cannot publish while an offered subject has no recorded score or NOT SAT status'
                            USING ERRCODE = '23514';
                        END IF;
                        IF NOT EXISTS (
                            SELECT 1 FROM results_studentenrollment e
                            JOIN results_enrollmentsubjectoffering o ON o.enrollment_id = e.id
                            JOIN results_resultentry r ON r.student_id = NEW.student_id
                                AND r.term_id = NEW.term_id AND r.subject_id = o.subject_id
                            WHERE e.student_id = NEW.student_id
                              AND e.academic_session_id = session_id
                              AND o.status = 'offered'
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                        ) THEN
                            RAISE EXCEPTION 'No examination scores recorded for this student'
                            USING ERRCODE = '23514';
                        END IF;
                        IF EXISTS (
                            SELECT 1 FROM results_studentenrollment e
                            JOIN results_enrollmentsubjectoffering o ON o.enrollment_id = e.id
                            JOIN results_resultentry r ON r.student_id = NEW.student_id
                                AND r.term_id = NEW.term_id AND r.subject_id = o.subject_id
                            WHERE e.student_id = NEW.student_id
                              AND e.academic_session_id = session_id
                              AND o.status = 'offered'
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        ) THEN
                            RAISE EXCEPTION 'Cannot publish until every sat subject score is verified'
                            USING ERRCODE = '23514';
                        END IF;
                    ELSE
                        IF NOT EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                        ) THEN
                            RAISE EXCEPTION 'No examination scores recorded for this student'
                            USING ERRCODE = '23514';
                        END IF;
                        IF EXISTS (
                            SELECT 1 FROM results_resultentry r
                            WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
                              AND (COALESCE(r.ca_score, 0) > 0 OR COALESCE(r.exam_score, 0) > 0)
                              AND (r.verified_by_id IS NULL OR r.verified_at IS NULL)
                        ) THEN
                            RAISE EXCEPTION 'Cannot publish until every sat subject score is verified'
                            USING ERRCODE = '23514';
                        END IF;
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql""",
        ]
    else:
        return

    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)
        if connection.vendor == "postgresql":
            cursor.execute(
                """DROP TRIGGER IF EXISTS results_termresult_verified_publish_guard
                ON results_termresult"""
            )
            cursor.execute(
                """CREATE TRIGGER results_termresult_verified_publish_guard
                BEFORE UPDATE OF is_published ON results_termresult
                FOR EACH ROW EXECUTE FUNCTION results_require_verified_subjects_before_publish()"""
            )


def restore_not_sat_guards(apps, schema_editor):
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute("DROP TRIGGER IF EXISTS results_termresult_verified_publish_update")
        elif connection.vendor == "postgresql":
            cursor.execute(
                "DROP TRIGGER IF EXISTS results_termresult_verified_publish_guard ON results_termresult"
            )
    previous = import_module(
        "apps.results.migrations.0025_not_sat_publication_guards"
    )
    previous.install_not_sat_guards(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("results", "0025_not_sat_publication_guards")]

    operations = [
        migrations.RunPython(install_missing_offered_guard, restore_not_sat_guards, atomic=False),
    ]
