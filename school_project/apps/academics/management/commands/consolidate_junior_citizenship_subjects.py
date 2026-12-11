"""Preview or safely consolidate duplicate JSS Citizenship & Social Studies subjects."""
import re
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.academics.models import Subject
from apps.results.models import EnrollmentSubjectOffering, ResultEntry, TermResult


def normalise(value):
    value = value.casefold().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


class Command(BaseCommand):
    help = "Preview or consolidate duplicate junior Citizenship & Social Studies subject records."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Apply the consolidation; default is preview only.")

    def handle(self, *args, **options):
        matches = [
            subject for subject in Subject.objects.filter(level="junior").order_by("pk")
            if normalise(subject.name) == normalise("Citizenship & Social Studies")
        ]
        if len(matches) <= 1:
            self.stdout.write(self.style.SUCCESS(
                f"Found {len(matches)} matching junior subject record(s); no duplicate to consolidate."
            ))
            return

        canonical = next((row for row in matches if row.name == "Citizenship & Social Studies"), matches[0])
        duplicates = [row for row in matches if row.pk != canonical.pk]
        self.stdout.write(f"Canonical subject: id={canonical.pk}, name={canonical.name}, level={canonical.level}")
        for duplicate in duplicates:
            self.stdout.write(f"Duplicate candidate: id={duplicate.pk}, name={duplicate.name}")

        # Preflight every FK relation and unique collision before changing any row.
        moves = []
        for duplicate in duplicates:
            for relation in Subject._meta.related_objects:
                model = relation.related_model
                field = relation.field
                related_rows = list(model.objects.filter(**{field.name: duplicate}))
                for row in related_rows:
                    lookup = {}
                    unique_sets = list(model._meta.unique_together)
                    unique_sets.extend(
                        tuple(constraint.fields)
                        for constraint in model._meta.constraints
                        if getattr(constraint, "fields", None)
                    )
                    for unique_fields in unique_sets:
                        if field.name in unique_fields:
                            lookup = {name: getattr(row, name) for name in unique_fields}
                            lookup[field.name] = canonical
                            break
                    if lookup and model.objects.filter(**lookup).exclude(pk=row.pk).exists():
                        raise CommandError(
                            f"Safety stop: consolidating subject id={duplicate.pk} would collide with "
                            f"an existing {model.__name__} record (id={row.pk}). No changes were made."
                        )
                    if model is ResultEntry and TermResult.objects.filter(
                        student_id=row.student_id, term_id=row.term_id, is_published=True
                    ).exists():
                        raise CommandError(
                            f"Safety stop: duplicate subject id={duplicate.pk} is referenced by a published result. "
                            "Its immutable association must be reviewed manually."
                        )
                    if model is EnrollmentSubjectOffering and TermResult.objects.filter(
                        student_id=row.enrollment.student_id,
                        term__session_id=row.enrollment.academic_session_id,
                        is_published=True,
                    ).exists():
                        raise CommandError(
                            f"Safety stop: duplicate subject id={duplicate.pk} is used by a published enrolment. "
                            "Its frozen offering association must be reviewed manually."
                        )
                    moves.append((model, row.pk, field.name, duplicate.pk))

        # Move subject offerings first so the database's result-entry offering
        # guard can validate result rows when their subject FK is reassigned.
        moves.sort(key=lambda item: (
            0 if item[0] is EnrollmentSubjectOffering else
            1 if item[0] is ResultEntry else 2
        ))
        self.stdout.write(f"References to reassign: {len(moves)}")
        if not options["apply"]:
            self.stdout.write(self.style.WARNING("PREVIEW ONLY. No subjects or references were changed. Re-run with --apply to consolidate."))
            return

        with transaction.atomic():
            for model, row_id, field_name, duplicate_id in moves:
                model.objects.filter(pk=row_id).update(**{field_name: canonical})
            for duplicate in duplicates:
                duplicate.delete()

        self.stdout.write(self.style.SUCCESS(
            f"Consolidated {len(duplicates)} duplicate junior subject record(s) into subject id={canonical.pk}."
        ))
