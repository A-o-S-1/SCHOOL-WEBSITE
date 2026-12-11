"""Seed shared academic setup without creating fictional student records.

Usage:
    python manage.py seed_results_demo_data
"""
import datetime

from django.core.management.base import BaseCommand

from apps.results.models import (
    AcademicSession,
    ClassRoom,
    GradeBand,
    PsychomotorSkill,
    Term,
)
from apps.staff.models import StaffMember


class Command(BaseCommand):
    help = "Seed shared calendar, grading scale, assessment skills and classrooms only."

    def handle(self, *args, **options):
        self.seed_calendar()
        self.seed_grade_bands()
        self.seed_psychomotor_skills()
        self.seed_classrooms()
        self.stdout.write(self.style.SUCCESS(
            "Academic calendar, grading bands, assessment skills and classrooms seeded. "
            "No fictional students or sample results were created."
        ))

    # ----------------------------------------------------------------
    def seed_calendar(self):
        session, _ = AcademicSession.objects.get_or_create(
            label="2025/2026",
            defaults={
                "start_date": datetime.date(2025, 9, 8),
                "end_date": datetime.date(2026, 7, 24),
                "is_current": True,
            },
        )
        terms = [
            ("first", datetime.date(2026, 1, 12), 45000),
            ("second", datetime.date(2026, 4, 20), 45000),
            ("third", None, 45000),
        ]
        for i, (name, next_begins, fees) in enumerate(terms):
            Term.objects.get_or_create(
                session=session,
                name=name,
                defaults={
                    "is_current": i == 0,
                    "next_term_begins": next_begins,
                    "next_term_fees": fees,
                    "vacation_date": datetime.date(2025, 12, 19) if name == "first" else None,
                },
            )

    def seed_grade_bands(self):
        # Replaces our earlier guess (read off a low-resolution report card
        # photo) with the REAL scale, reverse-engineered directly from the
        # school's actual scoresheet data (every (score, grade) pair in the
        # workbook was checked against these boundaries — exact match).
        # Editable any time from /admin/results/gradeband/ without touching code.
        GradeBand.objects.all().delete()
        bands = [
            (70, 100, "A", "Excellent", 0),
            (60, 69, "B", "Very Good", 1),
            (50, 59, "C", "Good", 2),
            (45, 49, "D", "Pass", 3),
            (40, 44, "E", "Weak Pass", 4),
            (0, 39, "F", "Fail", 5),
        ]
        for min_score, max_score, code, remark, order in bands:
            GradeBand.objects.get_or_create(
                grade_code=code,
                defaults={"min_score": min_score, "max_score": max_score, "remark": remark, "order": order},
            )

    def seed_psychomotor_skills(self):
        psychomotor = [
            "Handwriting", "Fluency", "Games", "Sports", "Drawing", "Craft", "Music",
        ]
        social = [
            "Attitude to School", "Punctuality", "Reliability", "Attendance", "Neatness",
            "Sense of Responsibility", "Attentiveness", "Initiative", "Organisation", "Perseverance",
        ]
        for i, name in enumerate(psychomotor):
            PsychomotorSkill.objects.get_or_create(name=name, category="psychomotor", defaults={"order": i})
        for i, name in enumerate(social):
            PsychomotorSkill.objects.get_or_create(name=name, category="social", defaults={"order": i})

    def seed_classrooms(self):
        teachers = list(StaffMember.objects.filter(category="teaching"))
        classes = [
            ("JSS1A", "jss1", "A", 0), ("JSS1B", "jss1", "B", 1),
            ("JSS2A", "jss2", "A", 2), ("JSS3A", "jss3", "A", 3),
            ("SS1A", "ss1", "A", 4), ("SS2A", "ss2", "A", 5), ("SS3A", "ss3", "A", 6),
        ]
        for i, (name, level, arm, order) in enumerate(classes):
            teacher = teachers[i % len(teachers)] if teachers else None
            ClassRoom.objects.get_or_create(
                name=name, defaults={"level": level, "arm": arm, "order": order, "class_teacher": teacher}
            )
