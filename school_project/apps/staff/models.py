from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class StaffMember(models.Model):
    """
    A single staff member — teaching, non-teaching, or management.

    Design decision: one model with a `category` field, not separate
    Management/Teacher models. Staff Directory and Management Profiles
    (two distinct nav items per the project brief) are just two filtered
    views over this same table — same fields, same admin workflow, less
    duplication than maintaining parallel schemas for what is structurally
    the same kind of record.
    """

    CATEGORY_CHOICES = [
        ("management", "Management"),
        ("teaching", "Teaching Staff"),
        ("non_teaching", "Non-Teaching Staff"),
    ]

    full_name = models.CharField(max_length=150)
    role_title = models.CharField(max_length=150, help_text="e.g. 'Vice Principal (Academics)', 'Mathematics Teacher'.")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    department = models.ForeignKey(
        "academics.Department",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="staff_members",
        help_text="Optional — mainly relevant for teaching staff.",
    )
    bio = models.TextField(blank=True)
    photo = models.ImageField(upload_to="staff/", blank=True, null=True)
    email = models.EmailField(blank=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="staff_profile",
        help_text="Optional login account. Only teaching staff should be linked to a teacher portal account.",
    )

    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first within their category.")
    is_published = models.BooleanField(
        default=True,
        help_text="Uncheck to hide this profile from the public site without deleting it.",
    )

    class Meta:
        ordering = ["category", "order", "full_name"]

    def clean(self):
        if self.user_id:
            if self.category != "teaching":
                raise ValidationError({"user": "Only teaching staff can have a teacher portal account."})
            if self.user.is_staff or self.user.is_superuser:
                raise ValidationError({"user": "Teacher accounts must not have Django staff or superuser access."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} — {self.role_title}"

    @property
    def initials(self):
        """
        Initials shown in the placeholder avatar when no photo is set.
        Strips non-letter characters first (our seed data uses bracketed
        placeholder names like "[Placeholder Teacher]") and falls back to
        "?" if nothing usable is left, rather than surfacing punctuation.
        """
        letters_only = "".join(ch for ch in self.full_name if ch.isalpha() or ch.isspace())
        words = letters_only.split()
        if not words:
            return "?"
        if len(words) == 1:
            return words[0][:2].upper()
        return (words[0][0] + words[1][0]).upper()


class TeachingAssignment(models.Model):
    """Assign one teaching staff member to one subject in a class/session."""

    teacher = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="teaching_assignments"
    )
    academic_session = models.ForeignKey(
        "results.AcademicSession", on_delete=models.PROTECT, related_name="teaching_assignments"
    )
    classroom = models.ForeignKey(
        "results.ClassRoom", on_delete=models.PROTECT, related_name="teaching_assignments"
    )
    subject = models.ForeignKey(
        "academics.Subject", on_delete=models.PROTECT, related_name="teaching_assignments"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["academic_session__start_date", "classroom__order", "classroom__name", "subject__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["academic_session", "classroom", "subject"],
                condition=Q(is_active=True),
                name="unique_teacher_per_session_class_subject",
            ),
        ]
        permissions = [
            ("view_own_teaching_assignments", "Can view own teaching assignments"),
        ]

    def clean(self):
        errors = {}
        if self.teacher_id and self.teacher.category != "teaching":
            errors["teacher"] = "Only teaching staff can receive subject assignments."
        if self.classroom_id and self.subject_id:
            try:
                from apps.results.services import phase2_subject_names_for_classroom
                allowed_names = phase2_subject_names_for_classroom(self.classroom)
            except ValidationError as exc:
                errors["classroom"] = str(exc)
            else:
                expected_level = self.classroom.subject_level
                if self.subject.level != expected_level or self.subject.name not in allowed_names:
                    errors["subject"] = (
                        f"{self.subject.name} is not in the approved subject catalogue for {self.classroom.name}."
                    )
                elif expected_level == "junior" and self.subject.track:
                    errors["subject"] = "Junior Secondary subjects must not have a senior track."
                elif expected_level == "senior" and self.classroom.level.lower() != "ss3":
                    from apps.academics.models import SENIOR_SUBJECT_TRACKS_BY_ARM
                    expected_track = SENIOR_SUBJECT_TRACKS_BY_ARM.get(self.classroom.arm.strip().upper(), {}).get(self.subject.name)
                    if not expected_track or self.subject.track != expected_track:
                        errors["subject"] = "The subject track does not match this senior class arm."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.teacher.full_name} — {self.subject.name} — {self.classroom} ({self.academic_session})"


class ClassTeacherAssignment(models.Model):
    """Session-specific pastoral/class-teacher responsibility."""

    teacher = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="class_teacher_assignments"
    )
    academic_session = models.ForeignKey(
        "results.AcademicSession", on_delete=models.PROTECT, related_name="class_teacher_assignments"
    )
    classroom = models.ForeignKey(
        "results.ClassRoom", on_delete=models.PROTECT, related_name="class_teacher_assignments"
    )
    contact_phone = models.CharField(
        max_length=30, blank=True,
        help_text="Phone number printed on this class's student result sheets.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["academic_session__start_date", "classroom__order", "classroom__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["academic_session", "classroom"],
                condition=Q(is_active=True),
                name="unique_class_teacher_per_session_class",
            ),
        ]

    def clean(self):
        if self.teacher_id and self.teacher.category != "teaching":
            raise ValidationError({"teacher": "Only teaching staff can be assigned as class teachers."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.teacher.full_name} — Class Teacher — {self.classroom} ({self.academic_session})"


class AdminScoreAssignment(models.Model):
    """A subject/class/session the authorised administrator assigned to themself."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="admin_score_assignments",
    )
    academic_session = models.ForeignKey(
        "results.AcademicSession",
        on_delete=models.PROTECT,
        related_name="admin_score_assignments",
    )
    classroom = models.ForeignKey(
        "results.ClassRoom",
        on_delete=models.PROTECT,
        related_name="admin_score_assignments",
    )
    subject = models.ForeignKey(
        "academics.Subject",
        on_delete=models.PROTECT,
        related_name="admin_score_assignments",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["academic_session__start_date", "classroom__order", "classroom__name", "subject__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "academic_session", "classroom", "subject"],
                condition=Q(is_active=True),
                name="unique_active_admin_score_assignment",
            ),
        ]
        permissions = [
            ("manage_admin_score_assignments", "Can self-assign subjects and enter scores as an administrator"),
        ]

    def clean(self):
        errors = {}
        if self.user_id and not (self.user.is_staff or self.user.is_superuser):
            errors["user"] = "Administrator score assignments are restricted to Django staff administrators."
        if self.classroom_id and self.subject_id:
            try:
                from apps.results.services import phase2_subject_names_for_classroom
                allowed_names = phase2_subject_names_for_classroom(self.classroom)
            except ValidationError as exc:
                errors["classroom"] = str(exc)
            else:
                if self.subject.name not in allowed_names or self.subject.level != self.classroom.subject_level:
                    errors["subject"] = "This subject is not in the approved catalogue for the selected class."
                elif self.classroom.subject_level == "junior" and self.subject.track:
                    errors["subject"] = "Junior Secondary subjects must not have a senior track."
                elif self.classroom.subject_level == "senior":
                    from apps.academics.models import SENIOR_SUBJECT_TRACKS_BY_ARM
                    expected = SENIOR_SUBJECT_TRACKS_BY_ARM.get(self.classroom.arm.strip().upper(), {}).get(self.subject.name)
                    if not expected or self.subject.track != expected:
                        errors["subject"] = "The subject track does not match the selected senior class arm."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user} — {self.subject} — {self.classroom} ({self.academic_session})"
