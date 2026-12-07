from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import StaffMember


class TeacherAuthenticationForm(AuthenticationForm):
    """Allow only active users linked to an active teaching profile and Teachers group."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.is_staff or user.is_superuser:
            raise forms.ValidationError("Use the administrator login for this account.", code="invalid_login")
        if not user.groups.filter(name="Teachers").exists():
            raise forms.ValidationError("This account does not have teacher portal access.", code="invalid_login")
        profile = StaffMember.objects.filter(
            user=user, category="teaching"
        ).first()
        if profile is None:
            raise forms.ValidationError("No active teaching profile is linked to this account.", code="invalid_login")

from django.core.exceptions import ValidationError
from apps.results.models import AcademicSession, ClassRoom
from apps.academics.models import Subject
from .models import AdminScoreAssignment


class AdminSelfAssignmentForm(forms.ModelForm):
    """Choose any approved class/subject for the logged-in admin's own score access."""

    class Meta:
        model = AdminScoreAssignment
        fields = ("academic_session", "classroom", "subject")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["academic_session"].queryset = AcademicSession.objects.all().order_by("-start_date")
        self.fields["classroom"].queryset = ClassRoom.objects.all()
        self.fields["subject"].queryset = Subject.objects.all()
        self.fields["classroom"].help_text = "Select any class you are authorised to administer."
        self.fields["subject"].help_text = "The list is validated against the selected class's approved Phase 2 subject catalogue."

    def clean(self):
        cleaned = super().clean()
        classroom = cleaned.get("classroom")
        subject = cleaned.get("subject")
        if classroom and subject:
            from apps.results.services import phase2_subject_names_for_classroom
            try:
                allowed = phase2_subject_names_for_classroom(classroom)
            except ValidationError as exc:
                self.add_error("classroom", exc)
            else:
                if subject.name not in allowed or subject.level != classroom.subject_level:
                    self.add_error("subject", "Choose a subject in the approved catalogue for this class.")
        return cleaned


class ScoreInputForm(forms.Form):
    student_id = forms.IntegerField(widget=forms.HiddenInput)
    ca_score = forms.DecimalField(
        required=False, min_value=0, max_value=30, max_digits=5, decimal_places=1,
        widget=forms.NumberInput(attrs={"step": "0.1", "min": "0", "max": "30"}),
        label="CA (30)",
    )
    exam_score = forms.DecimalField(
        required=False, min_value=0, max_value=70, max_digits=5, decimal_places=1,
        widget=forms.NumberInput(attrs={"step": "0.1", "min": "0", "max": "70"}),
        label="Exam (70)",
    )

    def clean(self):
        cleaned = super().clean()
        ca = cleaned.get("ca_score")
        exam = cleaned.get("exam_score")
        if (ca is None) != (exam is None):
            raise ValidationError("Enter both CA and Exam scores, or leave both blank to save this student later.")
        return cleaned


class BulkTeachingAssignmentForm(forms.Form):
    """Create one-subject/many-class or all-subjects/many-class-arm assignments."""
    MODE_CHOICES = (
        ("subject", "One subject across selected classes"),
        ("all_subjects", "All offered subjects across selected classes"),
    )
    mode = forms.ChoiceField(choices=MODE_CHOICES)
    teacher = forms.ModelChoiceField(queryset=StaffMember.objects.filter(category="teaching").order_by("full_name"))
    academic_session = forms.ModelChoiceField(queryset=AcademicSession.objects.all().order_by("-start_date"))
    classrooms = forms.ModelMultipleChoiceField(
        queryset=ClassRoom.objects.all().order_by("order", "name"),
        widget=forms.SelectMultiple(attrs={"size": "8"}),
        help_text="Select one or more class arms. Different levels may be selected together.",
    )
    subject = forms.ModelChoiceField(
        queryset=Subject.objects.all().order_by("name"),
        required=False,
        help_text="Required only for the one-subject option.",
    )

    def __init__(self, *args, teacher_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.teacher_profile = teacher_profile
        if teacher_profile is not None:
            self.fields["teacher"].queryset = StaffMember.objects.filter(pk=teacher_profile.pk)
            self.fields["teacher"].initial = teacher_profile.pk

    def clean(self):
        cleaned = super().clean()
        mode = cleaned.get("mode")
        subject = cleaned.get("subject")
        classrooms = cleaned.get("classrooms")
        if mode == "subject" and not subject:
            self.add_error("subject", "Choose a subject for this assignment.")
        if mode == "all_subjects" and subject:
            cleaned["subject"] = None
        if classrooms and subject:
            for classroom in classrooms:
                try:
                    from apps.results.services import phase2_subject_names_for_classroom
                    allowed = phase2_subject_names_for_classroom(classroom)
                except ValidationError as exc:
                    self.add_error("classrooms", str(exc))
                    continue
                if subject.name not in allowed or subject.level != classroom.subject_level:
                    self.add_error("subject", f"{subject.name} is not offered in {classroom.name}.")
        return cleaned
