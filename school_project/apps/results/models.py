"""
Result Portal models.

Split across this file for readability, in the order a result actually
gets built: calendar (session/term) -> people (classroom/student) ->
grading rules -> the result itself. Legacy scratch-card and lookup-log
records remain in the schema for deployed-data compatibility; staff login
is now the only result-access path.
"""
import secrets
import string

from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import models
from django.utils import timezone


# ==============================================================================
# School calendar
# ==============================================================================
class AcademicSession(models.Model):
    """A school year, e.g. '2025/2026'. Only one should be marked current at a time."""

    label = models.CharField(max_length=20, unique=True, help_text="e.g. 2025/2026")
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(
        default=False,
        help_text="The session currently in progress. Only one session should be current — "
        "saving this as current automatically un-marks any other session.",
    )
    SS3_RANKING_MODE_CHOICES = [
        ("combined", "Combined SS3 — rank all SS3 students together"),
        ("separate", "Separate SS3 arms — use normal classroom rankings"),
    ]
    ss3_ranking_mode = models.CharField(
        max_length=12,
        choices=SS3_RANKING_MODE_CHOICES,
        default="combined",
        help_text=(
            "Controls SS3 ranking for this academic session. Combined is the default; "
            "select Separate SS3 arms only when SS3 has been split into distinct arms."
        ),
    )

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return self.label

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_current:
            # Enforce "only one current session" here rather than in a form/admin
            # validator, so it holds true no matter how the row gets saved.
            AcademicSession.objects.exclude(pk=self.pk).update(is_current=False)


class Term(models.Model):
    """One of the three terms within an academic session."""

    TERM_CHOICES = [
        ("first", "First Term"),
        ("second", "Second Term"),
        ("third", "Third Term"),
    ]

    session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE, related_name="terms")
    name = models.CharField(max_length=10, choices=TERM_CHOICES)
    is_current = models.BooleanField(
        default=False,
        help_text="The term currently in progress. Only one term should be current.",
    )
    next_term_begins = models.DateField(
        blank=True, null=True, help_text="Shown on the result sheet as the resumption date."
    )
    next_term_fees = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True,
        help_text="Optional — shown on the result sheet if set.",
    )
    vacation_date = models.DateField(blank=True, null=True)

    class Meta:
        ordering = ["session__start_date", "name"]
        unique_together = ["session", "name"]

    def __str__(self):
        return f"{self.get_name_display()} — {self.session.label}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_current:
            Term.objects.exclude(pk=self.pk).update(is_current=False)

    @classmethod
    def get_current(cls):
        return cls.objects.filter(is_current=True).first()


# ==============================================================================
# People
# ==============================================================================
class ClassRoom(models.Model):
    """
    A specific class arm, e.g. 'JSS1A', 'SS2B'. Kept as its own model (rather
    than a free-text field on Student) so results can be aggregated and
    ranked per class, and so a class teacher can be assigned.
    """

    LEVEL_CHOICES = [
        ("jss1", "JSS 1"), ("jss2", "JSS 2"), ("jss3", "JSS 3"),
        ("ss1", "SS 1"), ("ss2", "SS 2"), ("ss3", "SS 3"),
    ]

    name = models.CharField(max_length=20, unique=True, help_text="e.g. JSS1A")
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    arm = models.CharField(max_length=5, help_text="e.g. A, B, C")
    class_teacher = models.ForeignKey(
        "staff.StaffMember", on_delete=models.SET_NULL, blank=True, null=True, related_name="classes_taught"
    )
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    @property
    def subject_level(self):
        """
        Maps this classroom's level ('jss1'..'ss3') to the vocabulary used
        by academics.Subject.level ('junior'/'senior') — needed because
        subject names like 'Mathematics' exist at BOTH levels, and score
        upload needs to know which one a given class's students take.
        """
        return "junior" if self.level.startswith("jss") else "senior"


class Student(models.Model):
    """A student's permanent identity; enrolments hold session-specific IDs and classes."""

    GENDER_CHOICES = [("M", "Male"), ("F", "Female")]

    admission_number = models.CharField(
        max_length=20,
        blank=True,
        help_text="Legacy admission-number snapshot; session-specific numbers are stored in enrolments.",
    )
    school_student_id = models.CharField(
        max_length=50,
        blank=True,
        db_index=True,
        help_text="Optional stable identifier from the school's register workbook.",
    )
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(blank=True, null=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True)
    current_class = models.ForeignKey(ClassRoom, on_delete=models.SET_NULL, null=True, related_name="students")
    passport_photo = models.ImageField(upload_to="students/", blank=True, null=True)
    guardian_name = models.CharField(max_length=150, blank=True)
    guardian_phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True, help_text="Unchecking this hides the student from new result entry without deleting their records.")
    admitted_date = models.DateField(default=timezone.now)

    class Meta:
        ordering = ["last_name", "first_name"]
        permissions = [
            ("access_student_results", "Can access student results dashboard"),
            ("register_students", "Can register students and manage session enrollments"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["school_student_id"],
                condition=~models.Q(school_student_id=""),
                name="unique_nonblank_school_student_id",
            ),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.admission_number})"

    @property
    def full_name(self):
        parts = [self.last_name, self.first_name, self.middle_name]
        return " ".join(p for p in parts if p)


class AdmissionNumberSequence(models.Model):
    """Atomic counter scoped to one classroom in one academic session."""

    academic_session = models.ForeignKey(
        AcademicSession, on_delete=models.PROTECT, related_name="admission_sequences"
    )
    classroom = models.ForeignKey(
        ClassRoom, on_delete=models.PROTECT, related_name="admission_sequences"
    )
    next_number = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["academic_session", "classroom"],
                name="unique_admission_sequence_per_session_class",
            ),
        ]

    def __str__(self):
        return f"{self.academic_session} — {self.classroom}: {self.next_number:03d}"


class StudentEnrollment(models.Model):
    """A student's class placement and admission number for one session."""

    ENROLLMENT_TYPE_CHOICES = [
        ("new", "New admission"),
        ("returning", "Returning student"),
        ("promoted", "Promoted"),
        ("repeating", "Repeating student"),
        ("manual", "Manual placement"),
        ("imported", "Workbook import"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("transferred", "Transferred"),
        ("withdrawn", "Withdrawn"),
    ]

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="enrollments")
    academic_session = models.ForeignKey(
        AcademicSession, on_delete=models.PROTECT, related_name="enrollments"
    )
    classroom = models.ForeignKey(ClassRoom, on_delete=models.PROTECT, related_name="enrollments")
    admission_number = models.CharField(max_length=32)
    sequence = models.PositiveIntegerField(blank=True, null=True)
    enrollment_type = models.CharField(
        max_length=12, choices=ENROLLMENT_TYPE_CHOICES, default="new"
    )
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="active")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="student_enrollments_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["academic_session__start_date", "classroom__order", "sequence", "student__last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_session"],
                name="unique_student_enrollment_per_session",
            ),
            models.UniqueConstraint(
                fields=["academic_session", "classroom", "admission_number"],
                name="unique_admission_number_per_session_class",
            ),
            models.UniqueConstraint(
                fields=["academic_session", "classroom", "sequence"],
                name="unique_admission_sequence_number_per_session_class",
            ),
        ]

    def __str__(self):
        return f"{self.student.full_name} — {self.classroom} ({self.academic_session})"


class EnrollmentReconciliationIssue(models.Model):
    """Legacy placement data that requires verification before enrollment."""

    student = models.ForeignKey(
        Student, on_delete=models.PROTECT, related_name="enrollment_reconciliation_issues"
    )
    academic_session = models.ForeignKey(
        AcademicSession,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="enrollment_reconciliation_issues",
    )
    legacy_classroom = models.ForeignKey(
        ClassRoom, on_delete=models.SET_NULL, blank=True, null=True
    )
    legacy_admission_number = models.CharField(max_length=20, blank=True)
    reason = models.TextField()
    is_resolved = models.BooleanField(default=False)
    verified_enrollment = models.ForeignKey(
        "StudentEnrollment",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="reconciliation_issue",
    )
    resolved_at = models.DateTimeField(blank=True, null=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="resolved_enrollment_reconciliation_issues",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_resolved", "student__last_name", "student__first_name"]
        verbose_name = "Enrollment reconciliation issue"
        verbose_name_plural = "Enrollment reconciliation issues"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(is_resolved=False)
                    | (
                        models.Q(verified_enrollment__isnull=False)
                        & models.Q(academic_session__isnull=False)
                        & models.Q(legacy_classroom__isnull=False)
                        & models.Q(resolved_at__isnull=False)
                        & models.Q(resolved_by__isnull=False)
                    )
                ),
                name="resolved_issue_requires_verified_context",
            ),
        ]

    def __str__(self):
        return f"{self.student.full_name} — {self.academic_session or 'No current session'}"

    def clean(self):
        super().clean()
        if self.is_resolved:
            if not self.verified_enrollment_id:
                raise ValidationError(
                    "A reconciliation issue can be resolved only after it is linked to a verified enrollment."
                )
            if not self.academic_session_id:
                raise ValidationError(
                    "A reconciliation issue cannot be resolved without a known academic session."
                )
            if not self.legacy_classroom_id:
                raise ValidationError(
                    "A reconciliation issue cannot be resolved without a known legacy classroom."
                )
            if not self.resolved_at or not self.resolved_by_id:
                raise ValidationError(
                    "A resolved reconciliation issue must record its resolution user and timestamp."
                )
            verified = self.verified_enrollment
            if (
                verified.student_id != self.student_id
                or verified.academic_session_id != self.academic_session_id
                or verified.classroom_id != self.legacy_classroom_id
            ):
                raise ValidationError(
                    "The verified enrollment must match the issue's student, academic session, and legacy classroom."
                )
            if (
                self.legacy_admission_number
                and self.legacy_admission_number.strip().upper()
                != verified.admission_number.strip().upper()
            ):
                raise ValidationError(
                    "The verified enrollment must match the issue's legacy admission number."
                )

    def save(self, *args, **kwargs):
        if self.is_resolved:
            if not self.verified_enrollment_id:
                raise ValidationError(
                    "A reconciliation issue can be resolved only after it is linked to a verified enrollment."
                )
            if not self.academic_session_id:
                raise ValidationError(
                    "A reconciliation issue cannot be resolved without a known academic session."
                )
            if not self.legacy_classroom_id:
                raise ValidationError(
                    "A reconciliation issue cannot be resolved without a known legacy classroom."
                )
            if not self.resolved_at or not self.resolved_by_id:
                raise ValidationError(
                    "A resolved reconciliation issue must record its resolution user and timestamp."
                )
            verified = self.verified_enrollment
            if (
                verified.student_id != self.student_id
                or verified.academic_session_id != self.academic_session_id
                or verified.classroom_id != self.legacy_classroom_id
            ):
                raise ValidationError(
                    "The verified enrollment must match the issue's student, academic session, and legacy classroom."
                )
            if (
                self.legacy_admission_number
                and self.legacy_admission_number.strip().upper()
                != verified.admission_number.strip().upper()
            ):
                raise ValidationError(
                    "The verified enrollment must match the issue's legacy admission number."
                )
        super().save(*args, **kwargs)


class EnrollmentSubjectOffering(models.Model):
    """Subject-offering status frozen for one student's session enrollment."""

    STATUS_CHOICES = [
        ("offered", "Offered"),
        ("not_offered", "Not Offered"),
    ]

    enrollment = models.ForeignKey(
        StudentEnrollment,
        on_delete=models.CASCADE,
        related_name="subject_offerings",
    )
    subject = models.ForeignKey(
        "academics.Subject",
        on_delete=models.PROTECT,
        related_name="enrollment_offerings",
    )
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default="offered",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["subject__level", "subject__track", "subject__name"]
        constraints = [
                models.UniqueConstraint(
                    fields=["enrollment", "subject"],
                    name="unique_subject_offering_per_enrollment",
                ),
        ]

    def __str__(self):
        return f"{self.enrollment.student.full_name} — {self.subject.name}: {self.get_status_display()}"

    def clean(self):
        super().clean()
        if not self.enrollment_id or not self.subject_id:
            return

        if TermResult.objects.filter(
            student_id=self.enrollment.student_id,
            term__session_id=self.enrollment.academic_session_id,
            is_published=True,
        ).exists():
            raise ValidationError(
                "Subject offerings are frozen after a term result for this enrollment is published."
            )

        from apps.academics.models import SENIOR_SUBJECT_TRACKS_BY_ARM

        classroom = self.enrollment.classroom
        level = "junior" if classroom.level.lower().startswith("jss") else "senior"
        if self.subject.level != level:
            raise ValidationError(
                "A subject must match the student's Junior or Senior class level."
            )

        subject_name = self.subject.name
        if level == "junior":
            if classroom.arm.strip().upper() not in {"A", "B", "C"}:
                raise ValidationError("Junior Secondary subject allocation is limited to arms A, B and C.")
            allowed = {
                "Agricultural Science", "Basic Technology", "Business Studies",
                "C.C.A", "C.R.S", "Catholic Social Teaching",
                "Digital Technologies", "English Studies", "History",
                "Home Economics", "Intermediate Science",
                "Literature-in-English", "Mathematics", "P.H.E",
                "Citizenship & Social Studies", "Technical Drawing",
            }
            if subject_name not in allowed:
                raise ValidationError("This subject is not in the approved JSS catalogue.")
            if self.subject.track:
                raise ValidationError("Junior Secondary subjects must not have a senior track.")
            return

        if classroom.level.lower() == "ss3":
            from apps.results.services import phase2_subject_names_for_classroom
            if subject_name not in phase2_subject_names_for_classroom(classroom):
                raise ValidationError("This subject is not in the combined SS3 senior catalogue.")
            if not self.subject.track:
                raise ValidationError("SS3 senior subjects must retain their catalogue track.")
            return

        arm = classroom.arm.strip().upper()
        expected_track = SENIOR_SUBJECT_TRACKS_BY_ARM.get(arm, {}).get(subject_name)
        if expected_track is None:
            if arm == "C":
                raise ValidationError("Senior Secondary arm C has no approved subject catalogue.")
            raise ValidationError("This subject is not in the approved catalogue for this senior arm.")
        if self.subject.track != expected_track:
            raise ValidationError(
                f"{subject_name} must use the '{expected_track}' track for Senior Secondary arm {arm}."
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


# ==============================================================================
# Grading rules
# ==============================================================================
class GradeBand(models.Model):
    """
    One row of the grading scale, e.g. '70-100 = A, Excellent'.

    Design decision: this is a database table, not a hardcoded Python dict —
    seeded with our best reading of the school's existing report card, but
    fully editable from /admin/ if any boundary needs correcting, with zero
    code changes or redeployment required.
    """

    min_score = models.PositiveSmallIntegerField()
    max_score = models.PositiveSmallIntegerField()
    grade_code = models.CharField(max_length=5, help_text="e.g. A, B, C")
    remark = models.CharField(max_length=50, help_text="e.g. Excellent, Credit, Fail")
    order = models.PositiveIntegerField(default=0, help_text="Display order, highest grade first.")

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return f"{self.grade_code} ({self.min_score}-{self.max_score}): {self.remark}"

    def clean(self):
        if self.min_score > self.max_score:
            raise ValidationError("Minimum score cannot be greater than maximum score.")

    @classmethod
    def for_score(cls, score):
        """Returns the matching GradeBand for a given score, or None if the
        scale has a gap (which would itself indicate a data-entry mistake
        worth fixing in the admin rather than crashing the result page)."""
        return cls.objects.filter(min_score__lte=score, max_score__gte=score).first()


class PsychomotorSkill(models.Model):
    """One rated skill on the report card, e.g. 'Handwriting' or 'Punctuality'."""

    CATEGORY_CHOICES = [
        ("psychomotor", "Psychomotor Skills"),
        ("social", "Social Behaviour"),
    ]

    name = models.CharField(max_length=100)
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["category", "order"]
        unique_together = ["name", "category"]

    def __str__(self):
        return self.name


class PsychomotorRating(models.Model):
    """A student's 1-5 rating for one skill, for one term."""

    RATING_CHOICES = [(5, "5 — Excellent"), (4, "4 — Good"), (3, "3 — Fair"), (2, "2 — Poor"), (1, "1 — Very Poor")]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="psychomotor_ratings")
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="psychomotor_ratings")
    skill = models.ForeignKey(PsychomotorSkill, on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField(choices=RATING_CHOICES)

    class Meta:
        unique_together = ["student", "term", "skill"]
        ordering = ["skill__category", "skill__order"]

    def __str__(self):
        return f"{self.student} — {self.skill}: {self.rating}"


# ==============================================================================
# Results
# ==============================================================================
class ResultEntry(models.Model):
    """
    One subject's score for one student in one term: CA + Exam = Total.

    Design decision: grade/remark are NOT stored — they're computed from
    GradeBand.for_score() at render/save time. Storing them would risk them
    silently going stale if someone edits the grading scale later; computing
    them live guarantees the report always reflects the current scale.
    """

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="result_entries")
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="result_entries")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="result_entries")

    ca_score = models.DecimalField(max_digits=5, decimal_places=1, default=0, help_text="Continuous assessment score (out of 30).")
    exam_score = models.DecimalField(max_digits=5, decimal_places=1, default=0, help_text="Examination score (out of 70).")

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="verified_result_entries",
    )
    verified_at = models.DateTimeField(blank=True, null=True)


    position_in_subject = models.CharField(
        max_length=10, blank=True,
        help_text="e.g. 1st, 2nd — recalculated by the 'Recalculate positions' admin action.",
    )
    subject_class_average = models.DecimalField(
        max_digits=5, decimal_places=1, blank=True, null=True,
        help_text="Recalculated by the 'Recalculate positions' admin action.",
    )

    class Meta:
        unique_together = ["student", "term", "subject"]
        ordering = ["subject__name"]
        verbose_name_plural = "Result entries"

    def __str__(self):
        return f"{self.student} — {self.subject} ({self.term})"

    def clean(self):
        if self.ca_score is not None and self.ca_score > 30:
            raise ValidationError({"ca_score": "CA score cannot exceed 30."})
        if self.exam_score is not None and self.exam_score > 70:
            raise ValidationError({"exam_score": "Exam score cannot exceed 70."})

        if bool(self.verified_by_id) != bool(self.verified_at):
            raise ValidationError(
                "A verified score must record both the verifying staff member and timestamp."
            )

        original = None
        if self.pk and not self._state.adding:
            original = type(self)._base_manager.using(self._state.db or "default").filter(
                pk=self.pk
            ).values("student_id", "term_id", "subject_id").first()

        if self.student_id and self.term_id:
            published_now = TermResult.objects.filter(
                student_id=self.student_id, term_id=self.term_id, is_published=True
            ).exists()
            published_before = bool(original and TermResult.objects.filter(
                student_id=original["student_id"],
                term_id=original["term_id"],
                is_published=True,
            ).exists())
            association_changed = bool(original and (
                original["student_id"] != self.student_id
                or original["term_id"] != self.term_id
                or original["subject_id"] != self.subject_id
            ))
            if (published_before or published_now) and association_changed:
                raise ValidationError(
                    "Student, term, and subject associations cannot be changed after publication."
                )
            if published_now and original is None:
                raise ValidationError(
                    "A new subject result cannot be added after publication; only existing scores may be corrected."
                )

            enrollment = StudentEnrollment.objects.filter(
                student_id=self.student_id,
                academic_session_id=self.term.session_id,
            ).first()
            if enrollment is not None:
                offerings_exist = EnrollmentSubjectOffering.objects.filter(
                    enrollment=enrollment
                ).exists()
                if enrollment.classroom.level.lower() == "ss3":
                    offering = EnrollmentSubjectOffering.objects.filter(
                        enrollment=enrollment, subject_id=self.subject_id, status="offered"
                    ).first()
                    if not offering:
                        raise ValidationError({"subject": "This SS3 subject must be identified by a recorded score before saving a result row."})
                elif offerings_exist:
                    offering = EnrollmentSubjectOffering.objects.filter(
                        enrollment=enrollment,
                        subject_id=self.subject_id,
                    ).first()
                    if offering is None:
                        raise ValidationError(
                            {"subject": "This subject is not offered by the student's session enrollment."}
                        )
                    if offering.status != "offered":
                        raise ValidationError(
                            {"subject": "This subject is marked Not Offered for the student's session enrollment."}
                        )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def total_score(self):
        return (self.ca_score or 0) + (self.exam_score or 0)

    @property
    def grade_band(self):
        # Bulk print views may attach the already-loaded grading band to avoid
        # one database query per score row while rendering an entire class.
        if hasattr(self, "_prefetched_grade_band"):
            return self._prefetched_grade_band
        return GradeBand.for_score(self.total_score)

    @property
    def grade_code(self):
        band = self.grade_band
        return band.grade_code if band else "—"

    @property
    def remark(self):
        band = self.grade_band
        return band.remark if band else "Ungraded"


class TermResult(models.Model):
    """
    Per-student, per-term summary — the "cover sheet" of a result: overall
    total/average, class position, remarks, and staff-managed release/hold
    flags.

    Publication does not expose a result publicly. The IT dashboard remains
    authenticated, and blocked results are withheld from print actions.
    """

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="term_results")
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="term_results")

    overall_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    average = models.DecimalField(max_digits=5, decimal_places=1, blank=True, null=True)
    position_in_class = models.CharField(max_length=30, blank=True, help_text="e.g. 1st out of 40")
    overall_performance = models.CharField(max_length=50, blank=True, help_text="e.g. Excellent, Good")
    promotion_status = models.CharField(max_length=100, blank=True, default="As in cumulative result")

    class_teacher_remark = models.TextField(blank=True)
    administrator_remark = models.TextField(blank=True)

    is_published = models.BooleanField(
        default=False,
        help_text="Marks this result approved for release; access remains staff-only.",
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="approved_term_results",
    )
    approved_at = models.DateTimeField(blank=True, null=True)

    is_blocked = models.BooleanField(
        default=False,
        help_text="Withholds this result from IT dashboard print actions (e.g. a fees hold).",
    )
    is_incomplete = models.BooleanField(
        default=False,
        help_text="Offered subjects are missing scores; result is not complete.",
    )

    generated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["student", "term"]
        ordering = ["-term__session__start_date", "position_in_class"]
        permissions = [
            (
                "approve_term_results",
                "Can approve, publish, and unpublish term results",
            ),
        ]

    def clean(self):
        super().clean()
        original = None
        if self.pk and not self._state.adding:
            original = type(self)._base_manager.using(self._state.db or "default").filter(
                pk=self.pk
            ).values("student_id", "term_id", "is_published").first()
        if original and (original["is_published"] or self.is_published) and (
            original["student_id"] != self.student_id
            or original["term_id"] != self.term_id
        ):
            raise ValidationError(
                "Student and term associations cannot be changed after publication."
            )
        # Publication eligibility is controlled by staff permissions and the
        # approval workflow. Incomplete results may be published when an
        # authorised administrator or designated class teacher approves them.
        if bool(self.approved_by_id) != bool(self.approved_at):
            raise ValidationError(
                "A result approval must record both the approving administrator and timestamp."
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student} — {self.term}"

# ==============================================================================
# Legacy scratch-card records. Kept for deployed-data compatibility only;
# result access is now restricted to authenticated staff accounts.
# ==============================================================================
def generate_pin():
    """12-digit numeric PIN — matches the WAEC/NECO-style scratch card format
    parents already recognize, generated with the `secrets` module (not
    `random`) since this is a security credential, not cosmetic data."""
    return "".join(secrets.choice(string.digits) for _ in range(12))


def generate_serial():
    """A human-typeable serial number, e.g. MDS-7F3K9Q2R."""
    alphabet = string.ascii_uppercase + string.digits
    return "MDS-" + "".join(secrets.choice(alphabet) for _ in range(8))


class ScratchCardBatch(models.Model):
    """
    Tracks one bulk-generation run of scratch cards, e.g. "500 cards for
    First Term 2025/2026". Not sold or activated itself — just groups the
    ScratchCards it created so an admin can find/export/print them together.
    """

    label = models.CharField(max_length=150, help_text="e.g. First Term 2025/2026 Batch 1")
    quantity = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True, help_text="Informational only — price charged per card when sold offline.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Scratch card batches"

    def __str__(self):
        return f"{self.label} ({self.quantity} cards)"


class ScratchCard(models.Model):
    """
    One PIN+Serial pair. A card is single-use: once a lookup with this
    card succeeds, it's marked used and can never unlock a result again —
    exactly like a physical WAEC scratch card. An admin can manually
    reactivate one (e.g. "Activate Supplementary Scratch Card" from the
    original admin panel) for a legitimate re-check.
    """

    batch = models.ForeignKey(ScratchCardBatch, on_delete=models.SET_NULL, null=True, related_name="cards")
    pin = models.CharField(max_length=12, unique=True, default=generate_pin)
    serial_number = models.CharField(max_length=20, unique=True, default=generate_serial)
    is_used = models.BooleanField(default=False)
    used_at = models.DateTimeField(blank=True, null=True)
    used_for_student = models.ForeignKey(Student, on_delete=models.SET_NULL, blank=True, null=True, related_name="scratch_cards_used")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.serial_number} ({'used' if self.is_used else 'active'})"

    def mark_used(self, student):
        self.is_used = True
        self.used_at = timezone.now()
        self.used_for_student = student
        self.save(update_fields=["is_used", "used_at", "used_for_student"])


# ==============================================================================
# Audit logging
# ==============================================================================
class ResultCheckLog(models.Model):
    """
    Every result-lookup attempt, successful or not. Exists for two reasons:
    security auditing (spotting brute-force patterns against admission
    numbers or PINs) and rate limiting (the lookup view checks recent rows
    from this table before allowing another attempt from the same IP).

    Deliberately does NOT store the raw PIN that was attempted — only
    whether it succeeded — so this table can't itself become a source of
    leaked valid PINs if it were ever exposed.
    """

    admission_number_attempted = models.CharField(max_length=20)
    ip_address = models.GenericIPAddressField()
    was_successful = models.BooleanField(default=False)
    attempted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-attempted_at"]
        indexes = [
            models.Index(fields=["ip_address", "attempted_at"]),
            models.Index(fields=["admission_number_attempted", "attempted_at"]),
        ]

    def __str__(self):
        status = "OK" if self.was_successful else "FAILED"
        return f"{self.admission_number_attempted} from {self.ip_address} — {status}"


# ==============================================================================
# Session-level cumulative summary (the "annual broadsheet")
# ==============================================================================
class SessionResult(models.Model):
    """
    One student's cumulative record for a whole ACADEMIC SESSION (all three
    terms combined) — matches the school's own "Annual Cumulative Broadsheet"
    sheet. This is a separate concept from TermResult: a term result is
    entered by staff as scores come in; a session result is finalized once
    at year-end and carries the promotion decision, which is a staff
    judgment call, not something derivable purely from the numbers.

    Design decision: term totals are STORED here (copied from the school's
    own broadsheet at import time) rather than always summing the three
    TermResult rows live. The school's broadsheet is the authoritative
    record of what was decided — recomputing it silently from possibly
    incomplete TermResult data could disagree with what was actually
    published to parents and staff at the time.

    IT printing is allowed only after administrative publication. This model
    has no separate blocked flag, so its print gate is is_published.
    """

    PROMOTION_CHOICES = [
        ("promoted", "Promoted"),
        ("promoted_on_trial", "Promoted on Trial"),
        ("repeat", "Repeat"),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="session_results")
    session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE, related_name="session_results")

    first_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    second_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    third_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    cumulative_total = models.DecimalField(max_digits=8, decimal_places=1, blank=True, null=True)
    session_average = models.DecimalField(max_digits=5, decimal_places=1, blank=True, null=True)
    overall_position = models.CharField(max_length=30, blank=True, help_text="e.g. 2nd out of 41")
    promotion_status = models.CharField(max_length=20, choices=PROMOTION_CHOICES, blank=True)

    is_published = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["student", "session"]
        ordering = ["-session__start_date"]
        verbose_name = "Session Result (Annual Broadsheet)"

    def __str__(self):
        return f"{self.student} — {self.session}"


# ==============================================================================
# Phase 3: Student promotion and new-session enrolment
# ==============================================================================
class PromotionBatch(models.Model):
    """Audited preview/confirmation batch for end-of-session class promotion."""

    STATUS_CHOICES = [
        ("preview", "Preview"),
        ("confirmed", "Confirmed"),
        ("cancelled", "Cancelled"),
    ]

    source_session = models.ForeignKey(
        AcademicSession,
        on_delete=models.PROTECT,
        related_name="outgoing_promotion_batches",
    )
    source_classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.PROTECT,
        related_name="outgoing_promotion_batches",
    )
    destination_session = models.ForeignKey(
        AcademicSession,
        on_delete=models.PROTECT,
        related_name="incoming_promotion_batches",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default="preview",
    )
    preview_digest = models.CharField(max_length=64, blank=True)
    expires_at = models.DateTimeField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="created_promotion_batches",
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="confirmed_promotion_batches",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(blank=True, null=True)

    total_students = models.PositiveIntegerField(default=0)
    promoted_count = models.PositiveIntegerField(default=0)
    trial_count = models.PositiveIntegerField(default=0)
    repeat_count = models.PositiveIntegerField(default=0)
    withdrawn_count = models.PositiveIntegerField(default=0)
    transferred_count = models.PositiveIntegerField(default=0)
    graduated_count = models.PositiveIntegerField(default=0)
    attention_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Promotion batch"
        verbose_name_plural = "Promotion batches"
        permissions = [
            ("manage_promotions", "Can preview, approve, and confirm student promotions"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(source_session=models.F("destination_session")),
                name="promotion_batch_distinct_sessions",
            ),
        ]

    def __str__(self):
        return (
            f"{self.source_classroom} ({self.source_session} → {self.destination_session}) "
            f"[{self.get_status_display()}]"
        )


class PromotionDecision(models.Model):
    """Per-student promotion calculation, optional override, and destination enrolment."""

    OUTCOME_CHOICES = [
        ("promoted", "Promoted"),
        ("promoted_on_trial", "Promoted on Trial"),
        ("repeat", "Repeat"),
        ("withdrawn", "Withdrawn"),
        ("transferred", "Transferred"),
        ("graduated", "Graduated"),
        ("attention", "Requires Attention"),
    ]

    batch = models.ForeignKey(
        PromotionBatch,
        on_delete=models.CASCADE,
        related_name="decisions",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="promotion_decisions",
    )
    source_enrollment = models.ForeignKey(
        StudentEnrollment,
        on_delete=models.PROTECT,
        related_name="outgoing_promotion_decisions",
    )
    source_admission_number = models.CharField(max_length=32)

    first_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    second_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    third_term_total = models.DecimalField(max_digits=7, decimal_places=1, blank=True, null=True)
    cumulative_total = models.DecimalField(max_digits=8, decimal_places=1, blank=True, null=True)
    session_average = models.DecimalField(max_digits=9, decimal_places=2, blank=True, null=True)

    original_outcome = models.CharField(
        max_length=24,
        choices=OUTCOME_CHOICES,
        blank=True,
    )
    final_outcome = models.CharField(
        max_length=24,
        choices=OUTCOME_CHOICES,
        blank=True,
    )
    requires_attention = models.BooleanField(default=False)
    attention_reason = models.TextField(blank=True)

    is_overridden = models.BooleanField(default=False)
    override_reason = models.TextField(blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="promotion_decisions_made",
    )
    decided_at = models.DateTimeField(blank=True, null=True)

    destination_classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="incoming_promotion_decisions",
    )
    destination_enrollment = models.ForeignKey(
        StudentEnrollment,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="incoming_promotion_decision",
    )
    destination_admission_number = models.CharField(max_length=32, blank=True)
    snapshot_digest = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "student"],
                name="unique_student_per_promotion_batch",
            ),
            models.UniqueConstraint(
                fields=["batch", "source_enrollment"],
                name="unique_source_enrollment_per_promotion_batch",
            ),
            models.CheckConstraint(
                condition=models.Q(is_overridden=False) | ~models.Q(override_reason=""),
                name="promotion_override_requires_reason",
            ),
        ]

    def clean(self):
        super().clean()
        if self.is_overridden and not (self.override_reason or "").strip():
            raise ValidationError("An override reason is required when overriding a promotion outcome.")
        if self.source_enrollment_id and self.student_id and self.source_enrollment.student_id != self.student_id:
            raise ValidationError("Promotion decision student must match the source enrollment student.")
        if (
            self.destination_enrollment_id
            and self.student_id
            and self.destination_enrollment.student_id != self.student_id
        ):
            raise ValidationError("Promotion decision student must match the destination enrollment student.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.full_name} — {self.get_final_outcome_display() or self.final_outcome}"


class PromotionDecisionAudit(models.Model):
    """Append-only history of administrator overrides to a promotion decision."""

    decision = models.ForeignKey(
        PromotionDecision, on_delete=models.PROTECT, related_name="audit_events"
    )
    previous_outcome = models.CharField(max_length=24, blank=True)
    new_outcome = models.CharField(max_length=24)
    previous_destination = models.CharField(max_length=40, blank=True)
    new_destination = models.CharField(max_length=40, blank=True)
    reason = models.TextField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="promotion_override_audits"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Promotion decision audit events are append-only.")
        if not (self.reason or "").strip():
            raise ValidationError("An audit reason is required.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Promotion decision audit events cannot be deleted.")

    def __str__(self):
        return f"{self.decision_id}: {self.previous_outcome} → {self.new_outcome} ({self.created_at})"


class ResultEntryAudit(models.Model):
    """Immutable record of who entered or changed an online score."""

    ACTION_CHOICES = [("created", "Created"), ("updated", "Updated")]
    SOURCE_CHOICES = [("teacher", "Teacher Portal"), ("admin", "Administrator Portal")]

    result_entry = models.ForeignKey(
        ResultEntry, on_delete=models.PROTECT, related_name="score_audit_events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="score_entry_audit_events"
    )
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    previous_ca_score = models.DecimalField(max_digits=5, decimal_places=1, blank=True, null=True)
    previous_exam_score = models.DecimalField(max_digits=5, decimal_places=1, blank=True, null=True)
    new_ca_score = models.DecimalField(max_digits=5, decimal_places=1)
    new_exam_score = models.DecimalField(max_digits=5, decimal_places=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Score-entry audit records are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Score-entry audit records cannot be deleted.")

    def __str__(self):
        return f"{self.result_entry} — {self.action} by {self.actor}"


class ResultEntryVerificationAudit(models.Model):
    """Append-only history of subject-score verification and invalidation."""

    ACTION_CHOICES = [
        ("verified", "Verified"),
        ("invalidated", "Verification invalidated by score change"),
    ]

    result_entry = models.ForeignKey(
        ResultEntry,
        on_delete=models.PROTECT,
        related_name="verification_audit_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="result_verification_audit_events",
    )
    action = models.CharField(max_length=12, choices=ACTION_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Result verification audit events are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Result verification audit events cannot be deleted.")

    def __str__(self):
        return f"{self.result_entry_id}: {self.action} ({self.created_at})"