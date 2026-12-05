from django import forms

from .models import AcademicSession, ClassRoom, Student, StudentEnrollment


class StaffDashboardFilterForm(forms.Form):
    search = forms.CharField(label="Student", required=False)
    classroom = forms.ChoiceField(label="Class", required=False)
    session = forms.ChoiceField(label="Academic session", required=False)
    term = forms.ChoiceField(label="Term", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import AcademicSession, ClassRoom, Term

        self.fields["classroom"].choices = [("", "All classes")] + [
            (classroom.pk, classroom.name) for classroom in ClassRoom.objects.all()
        ]
        self.fields["session"].choices = [("", "All sessions")] + [
            (session.pk, session.label) for session in AcademicSession.objects.all()
        ]

        session_id = self.data.get("session") or self.initial.get("session")
        terms = Term.objects.select_related("session")
        if session_id:
            terms = terms.filter(session_id=session_id)
        self.fields["term"].choices = [("", "Select a term")] + [
            (term.pk, str(term)) for term in terms
        ]

    def clean(self):
        cleaned_data = super().clean()
        session_id = cleaned_data.get("session")
        term_id = cleaned_data.get("term")
        if session_id and term_id:
            from .models import Term
            if not Term.objects.filter(pk=term_id, session_id=session_id).exists():
                self.add_error("term", "Choose a term from the selected academic session.")
        return cleaned_data


class StudentEnrollmentForm(forms.Form):
    academic_session = forms.ChoiceField(label="Academic session")
    classroom = forms.ChoiceField(label="Class")
    student = forms.ModelChoiceField(
        label="Existing student (returning or promoted)",
        queryset=None,
        required=False,
        empty_label="New student",
    )
    school_student_id = forms.CharField(label="Permanent school Student ID", max_length=50, required=False)
    first_name = forms.CharField(label="First name", max_length=100, required=False)
    middle_name = forms.CharField(label="Other / middle name", max_length=100, required=False)
    last_name = forms.CharField(label="Surname", max_length=100, required=False)
    gender = forms.ChoiceField(label="Gender", choices=[("", "Select"), *Student.GENDER_CHOICES], required=False)
    date_of_birth = forms.DateField(
        label="Date of birth", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    guardian_name = forms.CharField(label="Guardian name", max_length=150, required=False)
    guardian_phone = forms.CharField(label="Guardian phone", max_length=30, required=False)
    enrollment_type = forms.ChoiceField(label="Enrollment type", choices=StudentEnrollment.ENROLLMENT_TYPE_CHOICES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import AcademicSession, ClassRoom

        self.fields["academic_session"].choices = [
            (session.pk, session.label) for session in AcademicSession.objects.all()
        ]
        self.fields["classroom"].choices = [
            (classroom.pk, classroom.name) for classroom in ClassRoom.objects.all()
        ]
        self.fields["student"].queryset = Student.objects.filter(is_active=True).order_by(
            "last_name", "first_name", "pk"
        )

    def clean(self):
        cleaned = super().clean()
        student = cleaned.get("student")
        school_student_id = (cleaned.get("school_student_id") or "").strip()
        school_student_id = school_student_id.upper()
        cleaned["school_student_id"] = school_student_id
        session_id = cleaned.get("academic_session")

        if student:
            existing_enrollment = StudentEnrollment.objects.filter(
                student=student, academic_session_id=session_id
            ).first()
            if existing_enrollment and str(existing_enrollment.classroom_id) != str(
                cleaned.get("classroom")
            ):
                self.add_error(
                    "student",
                    "This student already has an enrollment in a different class for that session.",
                )
            enrollment_type = cleaned.get("enrollment_type")
            if enrollment_type == "new":
                self.add_error("enrollment_type", "Choose Returning, Promoted, or Manual placement for an existing student.")
            if school_student_id:
                if student.school_student_id and school_student_id != student.school_student_id:
                    self.add_error("school_student_id", "Use the selected student's existing permanent ID.")
                elif not student.school_student_id and Student.objects.filter(
                    school_student_id=school_student_id
                ).exclude(pk=student.pk).exists():
                    self.add_error("school_student_id", "That permanent school Student ID is already in use.")
        else:
            if not school_student_id:
                self.add_error("school_student_id", "A permanent school Student ID is required for a new student.")
            elif Student.objects.filter(school_student_id=school_student_id).exists():
                self.add_error("school_student_id", "That permanent school Student ID is already in use.")
            if cleaned.get("enrollment_type") != "new":
                self.add_error("enrollment_type", "New students must use the New admission enrollment type.")
            if not cleaned.get("first_name"):
                self.add_error("first_name", "Enter a first name for a new student.")
            if not cleaned.get("last_name"):
                self.add_error("last_name", "Enter a surname for a new student.")

        return cleaned


class StudentCSVRegistrationForm(forms.Form):
    academic_session = forms.ChoiceField(label="Academic session")
    classroom = forms.ChoiceField(label="Class")
    csv_file = forms.FileField(label="Student registration CSV")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import AcademicSession, ClassRoom

        self.fields["academic_session"].choices = [
            (session.pk, session.label) for session in AcademicSession.objects.all()
        ]
        self.fields["classroom"].choices = [
            (classroom.pk, classroom.name) for classroom in ClassRoom.objects.all()
        ]

    def clean_csv_file(self):
        uploaded = self.cleaned_data["csv_file"]
        if not uploaded.name.lower().endswith(".csv"):
            raise forms.ValidationError("Upload a CSV file with a .csv extension.")
        if uploaded.size > 2 * 1024 * 1024:
            raise forms.ValidationError("CSV file is too large; the maximum size is 2 MB.")
        return uploaded


class MasterSheetForm(forms.Form):
    RESULT_TYPE_CHOICES = [
        ("term", "Single Term"),
        ("session_cumulative", "Session Cumulative (Annual Broadsheet)"),
    ]

    result_type = forms.ChoiceField(label="Result Type", choices=RESULT_TYPE_CHOICES, initial="term")
    term = forms.ChoiceField(label="Term", required=False)
    session = forms.ChoiceField(label="Session", required=False)
    classroom = forms.ChoiceField(label="Class")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import AcademicSession, ClassRoom, Term
        self.fields["term"].choices = [
            (t.id, str(t)) for t in Term.objects.select_related("session").all()
        ]
        self.fields["session"].choices = [
            (s.id, s.label) for s in AcademicSession.objects.all()
        ]
        self.fields["classroom"].choices = [
            (c.id, c.name) for c in ClassRoom.objects.all()
        ]


class PromotionResultForm(forms.Form):
    """Form for selecting a class and session to print promotion results."""
    session = forms.ChoiceField(label="Academic Session")
    classroom = forms.ChoiceField(label="Class")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import AcademicSession, ClassRoom
        self.fields["session"].choices = [
            (s.id, s.label) for s in AcademicSession.objects.all()
        ]
        self.fields["classroom"].choices = [
            (c.id, c.name) for c in ClassRoom.objects.all()
        ]


class PromotionPreviewForm(forms.Form):
    source_session = forms.ModelChoiceField(queryset=AcademicSession.objects.none(), label="Completed academic session")
    source_classroom = forms.ModelChoiceField(queryset=ClassRoom.objects.none(), label="Source class")
    destination_session = forms.ModelChoiceField(queryset=AcademicSession.objects.none(), label="New academic session")

    def __init__(self, *args, **kwargs):
        from .models import AcademicSession, ClassRoom
        super().__init__(*args, **kwargs)
        self.fields["source_session"].queryset = AcademicSession.objects.order_by("-start_date")
        self.fields["destination_session"].queryset = AcademicSession.objects.order_by("-start_date")
        self.fields["source_classroom"].queryset = ClassRoom.objects.order_by("order", "name")

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source_session")
        destination = cleaned.get("destination_session")
        if source and destination and destination.start_date <= source.end_date:
            self.add_error("destination_session", "Choose a session that starts after the completed session ends.")
        return cleaned


class PromotionDecisionOverrideForm(forms.Form):
    outcome = forms.ChoiceField(choices=[
        ("", "Select an outcome"),
        ("promoted", "Promoted"),
        ("promoted_on_trial", "Promoted on Trial"),
        ("repeat", "Repeat"),
        ("withdrawn", "Withdrawn"),
        ("transferred", "Transferred"),
        ("graduated", "Graduated"),
    ])
    destination_classroom = forms.ModelChoiceField(queryset=ClassRoom.objects.none(), required=False, label="Destination class")
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), label="Reason for override")

    def __init__(self, *args, **kwargs):
        from .models import ClassRoom
        super().__init__(*args, **kwargs)
        self.fields["destination_classroom"].queryset = ClassRoom.objects.order_by("order", "name")

    def clean(self):
        cleaned = super().clean()
        outcome = cleaned.get("outcome")
        destination = cleaned.get("destination_classroom")
        if outcome in {"promoted", "promoted_on_trial", "repeat"} and destination is None:
            self.add_error("destination_classroom", "Select a destination class for this student.")
        if outcome in {"withdrawn", "transferred", "graduated"} and destination is not None:
            self.add_error("destination_classroom", "This outcome does not create an in-school destination enrollment.")
        if not (cleaned.get("reason") or "").strip():
            self.add_error("reason", "An override reason is required.")
        return cleaned
