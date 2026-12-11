"""Safely remove the three explicitly identified 2025/2026 demo students.

Preview only by default. Run with --apply after reviewing the counts.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models.deletion import ProtectedError

from apps.results.models import (
    AcademicSession,
    PsychomotorRating,
    ResultEntry,
    ResultEntryAudit,
    ResultEntryVerificationAudit,
    Student,
    StudentEnrollment,
    TermResult,
)


TARGETS = (
    ("MDS/2025/0001", "Adaeze", "Nwosu"),
    ("MDS/2025/0002", "Emeka", "Okafor"),
    ("MDS/2025/0003", "Chiamaka", "Eze"),
)


class Command(BaseCommand):
    help = "Preview or remove only the three named demo students from 2025/2026."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="Perform deletion. Without this flag the command only previews.",
        )

    def handle(self, *args, **options):
        session = AcademicSession.objects.filter(label="2025/2026").first()
        if session is None:
            raise CommandError("Academic session 2025/2026 was not found; nothing was changed.")

        targets = []
        for admission, first, last in TARGETS:
            by_admission = Student.objects.filter(admission_number=admission)
            student = by_admission.first()
            if student is None:
                self.stdout.write(f"Already absent: {first} {last} ({admission})")
                continue
            if student.first_name != first or student.last_name != last:
                raise CommandError(
                    f"Safety stop: {admission} belongs to {student.full_name}, not {first} {last}."
                )

            other_enrollments = student.enrollments.exclude(academic_session=session)
            other_results = student.term_results.exclude(term__session=session)
            other_entries = student.result_entries.exclude(term__session=session)
            other_ratings = student.psychomotor_ratings.exclude(term__session=session)
            if other_enrollments.exists() or other_results.exists() or other_entries.exists() or other_ratings.exists():
                raise CommandError(
                    f"Safety stop: {student.full_name} has records outside 2025/2026. "
                    "No records were deleted; preserve the student's other-session history and review manually."
                )

            entries = ResultEntry.objects.filter(student=student, term__session=session)
            if ResultEntryAudit.objects.filter(result_entry__in=entries).exists():
                raise CommandError(
                    f"Safety stop: {student.full_name} has score-audit history. "
                    "The append-only audit must be reviewed before deletion."
                )
            if ResultEntryVerificationAudit.objects.filter(result_entry__in=entries).exists():
                raise CommandError(
                    f"Safety stop: {student.full_name} has verification-audit history. "
                    "The append-only audit must be reviewed before deletion."
                )

            targets.append((student, session))

        if not targets:
            self.stdout.write(self.style.SUCCESS("No matching demo students remain. Nothing to do."))
            return

        for student, _ in targets:
            self.stdout.write(
                f"{student.full_name} ({student.admission_number}): "
                f"{student.enrollments.filter(academic_session=session).count()} enrolment(s), "
                f"{student.result_entries.filter(term__session=session).count()} subject result(s), "
                f"{student.term_results.filter(term__session=session).count()} term summary(ies), "
                f"{student.psychomotor_ratings.filter(term__session=session).count()} assessment(s)."
            )

        if not options["apply"]:
            self.stdout.write(self.style.WARNING(
                "PREVIEW ONLY. No records were changed. Re-run with --apply to remove only these three identities."
            ))
            return

        try:
            with transaction.atomic():
                for student, _ in targets:
                    # Remove the published summary first so the result-entry delete
                    # guard no longer treats the demo scores as immutable. This is
                    # safe only because the exact demo identities were confirmed.
                    TermResult.objects.filter(student=student, term__session=session).delete()
                    PsychomotorRating.objects.filter(student=student, term__session=session).delete()
                    ResultEntry.objects.filter(student=student, term__session=session).delete()
                    StudentEnrollment.objects.filter(student=student, academic_session=session).delete()
                    student.delete()
        except ProtectedError as exc:
            raise CommandError(
                "Deletion was rolled back because another protected record references a demo student. "
                "Review the protected relationship before retrying."
            ) from exc

        self.stdout.write(self.style.SUCCESS(
            f"Removed {len(targets)} confirmed demo student record(s) from 2025/2026. "
            "No other student was selected for deletion."
        ))
