from functools import wraps
import csv
import io
import secrets
import datetime
import hashlib
import json

from django.contrib.auth.views import LoginView, LogoutView, redirect_to_login
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import TemplateView
from django.http import HttpResponse

from . import services
from .forms import (
    MasterSheetForm,
    PromotionResultForm,
    StaffDashboardFilterForm,
    StudentEnrollmentForm,
    StudentCSVRegistrationForm,
)
from .models import (
    AcademicSession,
    ClassRoom,
    ResultEntry,
    PsychomotorRating,
    SessionResult,
    Student,
    StudentEnrollment,
    EnrollmentSubjectOffering,
    Term,
    TermResult,
)
from apps.academics.models import Subject

IT_STAFF_PERMISSION = "results.access_student_results"


def _session_class_roster(academic_session, classroom):
    enrollments = list(
        StudentEnrollment.objects.filter(
            academic_session=academic_session,
            classroom=classroom,
            student__is_active=True,
        ).select_related("student", "classroom").order_by(
            "student__last_name", "student__first_name"
        )
    )
    if enrollments or StudentEnrollment.objects.filter(academic_session=academic_session).exists():
        return [(enrollment.student, enrollment) for enrollment in enrollments]
    return []


def it_staff_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(
                request.get_full_path(), login_url=reverse("results:staff_login")
            )
        if request.user.is_active and (
            request.user.is_superuser or request.user.has_perm(IT_STAFF_PERMISSION)
        ):
            return view_func(request, *args, **kwargs)
        return redirect("results:access_denied")

    return wrapped


def registrar_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(
                request.get_full_path(), login_url=reverse("results:staff_login")
            )
        if request.user.is_active and (
            request.user.is_superuser
            or request.user.has_perm(IT_STAFF_PERMISSION)
            or request.user.has_perm("results.register_students")
        ):
            return view_func(request, *args, **kwargs)
        return redirect("results:access_denied")

    return wrapped


class StaffLoginView(LoginView):
    template_name = "results/staff/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        if self.request.user.is_active and (
            self.request.user.is_superuser or self.request.user.has_perm(IT_STAFF_PERMISSION)
        ):
            return self.get_redirect_url() or reverse("results:staff_dashboard")
        if self.request.user.is_active and self.request.user.has_perm("results.register_students"):
            return reverse("results:register_student")
        return reverse("results:access_denied")


class StaffLogoutView(LogoutView):
    next_page = "pages:home"


class StaffAccessDeniedView(TemplateView):
    template_name = "results/staff/access_denied.html"

    def get(self, request, *args, **kwargs):
        return self.render_to_response(self.get_context_data(), status=403)


@method_decorator(it_staff_required, name="dispatch")
class StaffDashboardView(View):
    template_name = "results/staff/dashboard.html"

    def get(self, request):
        current_term = Term.objects.filter(is_current=True).select_related("session").first()
        initial = {}
        if current_term:
            initial = {"session": current_term.session_id, "term": current_term.pk}

        form = StaffDashboardFilterForm(request.GET or None, initial=initial)
        if request.GET:
            filters_valid = form.is_valid()
            filters = form.cleaned_data if filters_valid else {}
        else:
            filters_valid = True
            filters = initial

        selected_term_id = filters.get("term")
        selected_term = Term.objects.filter(pk=selected_term_id).select_related("session").first() if selected_term_id else None
        selected_session_id = filters.get("session") or (
            selected_term.session_id if selected_term else None
        )
        selected_session = AcademicSession.objects.filter(pk=selected_session_id).first() if selected_session_id else None
        selected_classroom_id = filters.get("classroom")

        enrollment_queryset = StudentEnrollment.objects.filter(
            academic_session_id=selected_session_id,
            student__is_active=True,
        ) if selected_session_id else StudentEnrollment.objects.none()
        if selected_classroom_id:
            enrollment_queryset = enrollment_queryset.filter(classroom_id=selected_classroom_id)

        session_has_enrollments = bool(
            selected_session_id
            and StudentEnrollment.objects.filter(academic_session_id=selected_session_id).exists()
        )
        if session_has_enrollments:
            students = Student.objects.filter(
                is_active=True,
                enrollments__in=enrollment_queryset,
            ).select_related("current_class").distinct()
        else:
            students = Student.objects.none()

        search = filters.get("search", "")
        if search:
            search_filter = (
                Q(first_name__icontains=search)
                | Q(middle_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(admission_number__icontains=search)
            )
            if selected_session_id:
                search_filter |= Q(
                    enrollments__academic_session_id=selected_session_id,
                    enrollments__admission_number__icontains=search,
                )
            students = students.filter(search_filter).distinct()

        result_queryset = TermResult.objects.none()
        if selected_term:
            result_queryset = TermResult.objects.filter(term=selected_term).select_related("term")

        students = students.prefetch_related(
            Prefetch("term_results", queryset=result_queryset, to_attr="dashboard_term_results"),
            Prefetch(
                "enrollments",
                queryset=enrollment_queryset.select_related("classroom"),
                to_attr="dashboard_enrollments",
            ),
        ).order_by("last_name", "first_name")
        page = Paginator(students, 30).get_page(request.GET.get("page"))
        for student in page.object_list:
            student.dashboard_result = next(iter(student.dashboard_term_results), None)
            student.dashboard_enrollment = next(iter(student.dashboard_enrollments), None)

        return render(request, self.template_name, {
            "form": form,
            "filters_valid": filters_valid,
            "students_page": page,
            "selected_term": selected_term,
            "selected_term_id": selected_term.pk if selected_term else "",
            "selected_session_id": selected_session.pk if selected_session else "",
            "selected_classroom_id": selected_classroom_id or "",
            "active_student_count": Student.objects.filter(is_active=True).count(),
            "class_count": ClassRoom.objects.count(),
            "session_count": AcademicSession.objects.count(),
            "result_count": TermResult.objects.count(),
            "staff_name": request.user.get_full_name() or request.user.get_username(),
        })


@method_decorator(registrar_required, name="dispatch")
class StaffStudentRegistrationView(View):
    template_name = "results/staff/register_student.html"

    def get(self, request):
        enrollment = None
        enrollment_id = request.GET.get("created")
        if enrollment_id:
            enrollment = get_object_or_404(
                StudentEnrollment.objects.select_related("student", "classroom", "academic_session"),
                pk=enrollment_id,
            )
        subject_offerings = (
            enrollment.subject_offerings.select_related("subject").all()
            if enrollment
            else []
        )
        return render(request, self.template_name, {
            "form": StudentEnrollmentForm(),
            "enrollment": enrollment,
            "subject_offerings": subject_offerings,
        })

    def post(self, request):
        form = StudentEnrollmentForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        session = get_object_or_404(AcademicSession, pk=form.cleaned_data["academic_session"])
        classroom = get_object_or_404(ClassRoom, pk=form.cleaned_data["classroom"])
        existing_student = form.cleaned_data.get("student")

        try:
            with transaction.atomic():
                if existing_student:
                    student = existing_student
                    supplied_school_id = form.cleaned_data.get("school_student_id", "").strip().upper()
                    if supplied_school_id and not student.school_student_id:
                        student.school_student_id = supplied_school_id
                        student.save(update_fields=["school_student_id"])
                else:
                    student = Student.objects.create(
                        admission_number="",
                        school_student_id=form.cleaned_data["school_student_id"].strip().upper(),
                        first_name=form.cleaned_data["first_name"].strip(),
                        middle_name=form.cleaned_data["middle_name"].strip(),
                        last_name=form.cleaned_data["last_name"].strip(),
                        gender=form.cleaned_data["gender"],
                        date_of_birth=form.cleaned_data["date_of_birth"],
                        guardian_name=form.cleaned_data["guardian_name"].strip(),
                        guardian_phone=form.cleaned_data["guardian_phone"].strip(),
                    )

                has_prior_enrollment = StudentEnrollment.objects.filter(student=student).exists()
                enrollment, _ = services.create_student_enrollment(
                    student,
                    session,
                    classroom,
                    enrollment_type=form.cleaned_data["enrollment_type"],
                    created_by=request.user,
                )
                subject_offerings = services.allocate_enrollment_subjects(enrollment)
                services.reconcile_enrollment_issue(enrollment, resolved_by=request.user)
                if not has_prior_enrollment:
                    student.current_class = classroom
                    student.admission_number = enrollment.admission_number
                    student.save(update_fields=["current_class", "admission_number"])
        except ValidationError as exc:
            form.add_error(None, exc.messages)
            return render(request, self.template_name, {"form": form})
        except IntegrityError:
            student = form.cleaned_data.get("student")
            if not student:
                student = Student.objects.filter(
                    school_student_id=form.cleaned_data["school_student_id"].strip().upper()
                ).first()
            enrollment = StudentEnrollment.objects.filter(
                student=student, academic_session=session
            ).first() if student else None
            if enrollment and enrollment.classroom_id == classroom.pk:
                return redirect(f"{reverse('results:register_student')}?created={enrollment.pk}")
            form.add_error(
                None,
                "A concurrent registration used this Student ID or session placement. "
                "Refresh the page and review the existing student record.",
            )
            return render(request, self.template_name, {"form": form})

        return redirect(f"{reverse('results:register_student')}?created={enrollment.pk}")


@method_decorator(registrar_required, name="dispatch")
class EnrollmentSubjectOfferingView(View):
    template_name = "results/staff/enrollment_subjects.html"

    def get(self, request, enrollment_id):
        enrollment = get_object_or_404(
            StudentEnrollment.objects.select_related(
                "student", "academic_session", "classroom"
            ),
            pk=enrollment_id,
        )
        offerings = list(
            EnrollmentSubjectOffering.objects.filter(
                enrollment=enrollment
            ).select_related("subject")
        )
        return render(request, self.template_name, {
            "enrollment": enrollment,
            "offerings": offerings,
        })

    def post(self, request, enrollment_id):
        enrollment = get_object_or_404(
            StudentEnrollment,
            pk=enrollment_id,
        )
        offerings = EnrollmentSubjectOffering.objects.filter(
            enrollment=enrollment
        ).select_related("subject")
        for offering in offerings:
            status = request.POST.get(f"offering_{offering.pk}")
            if status not in {"offered", "not_offered"}:
                continue
            if offering.status != status:
                offering.status = status
                offering.save(update_fields=["status", "updated_at"])
        return redirect(
            f"{reverse('results:enrollment_subjects', args=[enrollment.pk])}"
        )


@method_decorator(registrar_required, name="dispatch")
class StudentCSVRegistrationView(View):
    template_name = "results/staff/bulk_register.html"

    def get(self, request):
        return render(request, self.template_name, {
            "form": StudentCSVRegistrationForm(),
        })

    def post(self, request):
        form = StudentCSVRegistrationForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        session = get_object_or_404(
            AcademicSession,
            pk=form.cleaned_data["academic_session"],
        )
        classroom = get_object_or_404(
            ClassRoom,
            pk=form.cleaned_data["classroom"],
        )
        try:
            names = services.phase2_subject_names_for_classroom(classroom)
        except ValidationError as exc:
            form.add_error(None, exc)
            return render(request, self.template_name, {"form": form})
        level = "junior" if classroom.level.lower().startswith("jss") else "senior"
        catalogue_names = set(
            Subject.objects.filter(
                name__in=names,
                level=level,
            ).values_list("name", flat=True)
        )
        missing_subjects = [name for name in names if name not in catalogue_names]
        if missing_subjects:
            form.add_error(
                "csv_file",
                "Subject catalogue is incomplete. Missing: " + ", ".join(missing_subjects),
            )
            return render(request, self.template_name, {"form": form})

        uploaded = form.cleaned_data["csv_file"]
        try:
            text = uploaded.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            form.add_error("csv_file", "CSV must use UTF-8 or UTF-8 with BOM.")
            return render(request, self.template_name, {"form": form})

        reader = csv.DictReader(io.StringIO(text))
        raw_headers = reader.fieldnames or []
        headers = {
            str(header).strip().lower().replace("-", "_").replace(" ", "_")
            for header in raw_headers
        }
        required_headers = {
            "school_student_id",
            "surname",
            "first_name",
        }
        missing_headers = sorted(required_headers - headers)
        if missing_headers:
            form.add_error(
                "csv_file",
                "Missing required columns: " + ", ".join(missing_headers),
            )
            return render(request, self.template_name, {"form": form})

        preview_rows = []
        errors = []
        seen_ids = set()
        row_count = 0
        next_number = 1
        sequence_state = services.AdmissionNumberSequence.objects.filter(
            academic_session=session,
            classroom=classroom,
        ).first()
        if sequence_state:
            next_number = sequence_state.next_number

        for row_number, raw_row in enumerate(reader, start=2):
            row_count += 1
            if row_count > 500:
                errors.append("CSV exceeds the 500-row limit.")
                break
            row = {
                str(key).strip().lower().replace("-", "_").replace(" ", "_"):
                str(value).strip() if value is not None else ""
                for key, value in raw_row.items()
                if key is not None
            }
            student_id = row.get("school_student_id", "").strip().upper()
            surname = row.get("surname", "").strip()
            first_name = row.get("first_name", "").strip()
            if not student_id:
                errors.append(f"Row {row_number}: School Student ID is required.")
                continue
            if student_id in seen_ids:
                errors.append(f"Row {row_number}: duplicate School Student ID '{student_id}'.")
                continue
            seen_ids.add(student_id)

            matches = list(Student.objects.filter(school_student_id=student_id)[:2])
            if len(matches) > 1:
                errors.append(
                    f"Row {row_number}: School Student ID '{student_id}' is ambiguous."
                )
                continue

            student = matches[0] if matches else None
            if student:
                if not student.is_active:
                    errors.append(
                        f"Row {row_number}: Student '{student_id}' is inactive; review before enrollment."
                    )
                    continue
                if surname and student.last_name and surname.lower() != student.last_name.lower():
                    errors.append(
                        f"Row {row_number}: surname conflicts with existing Student ID '{student_id}'."
                    )
                    continue
                if first_name and student.first_name and first_name.lower() != student.first_name.lower():
                    errors.append(
                        f"Row {row_number}: first name conflicts with existing Student ID '{student_id}'."
                    )
                    continue
                existing_enrollment = StudentEnrollment.objects.filter(
                    student=student,
                    academic_session=session,
                ).first()
                preview_number = (
                    existing_enrollment.admission_number
                    if existing_enrollment
                    else ""
                )
                action = "reuse" if existing_enrollment else "existing student"
            else:
                if not surname or not first_name:
                    errors.append(
                        f"Row {row_number}: Surname and First Name are required for a new student."
                    )
                    continue
                if next_number > 999:
                    errors.append(
                        f"Row {row_number}: admission-number sequence is exhausted."
                    )
                    continue
                class_code = services.classroom_name_to_code(classroom)
                preview_number = f"MDS{class_code}{next_number:03d}"
                action = "new student"
                next_number += 1

            preview_rows.append({
                "row_number": row_number,
                "school_student_id": student_id,
                "surname": surname,
                "first_name": first_name,
                "middle_name": row.get("middle_name", ""),
                "gender": row.get("gender", "").upper(),
                "date_of_birth": row.get("date_of_birth", ""),
                "guardian_name": row.get("guardian_name", ""),
                "guardian_phone": row.get("guardian_phone", ""),
                "action": action,
                "preview_admission_number": preview_number,
            })

        if not preview_rows and not errors:
            errors.append("CSV contains no student rows.")

        if errors:
            return render(request, self.template_name, {
                "form": form,
                "preview_rows": preview_rows,
                "errors": errors,
                "session": session,
                "classroom": classroom,
            })

        token = secrets.token_urlsafe(32)
        canonical_preview = json.dumps(
            {
                "session_id": session.pk,
                "classroom_id": classroom.pk,
                "rows": preview_rows,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        request.session[f"student_csv_preview_{token}"] = {
            "session_id": session.pk,
            "classroom_id": classroom.pk,
            "rows": preview_rows,
            "preview_digest": hashlib.sha256(canonical_preview.encode("utf-8")).hexdigest(),
            "expires_at": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=15)).isoformat(),
        }
        return render(request, self.template_name, {
            "form": StudentCSVRegistrationForm(),
            "preview_rows": preview_rows,
            "confirmation_token": token,
            "session": session,
            "classroom": classroom,
            "subject_names": names,
        })


@method_decorator(registrar_required, name="dispatch")
class StudentCSVRegistrationConfirmView(View):
    def post(self, request):
        token = request.POST.get("confirmation_token", "")
        payload = request.session.pop(f"student_csv_preview_{token}", None)
        if not payload:
            return redirect("results:bulk_register")

        canonical_preview = json.dumps(
            {
                "session_id": payload["session_id"],
                "classroom_id": payload["classroom_id"],
                "rows": payload["rows"],
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        if hashlib.sha256(canonical_preview.encode("utf-8")).hexdigest() != payload.get("preview_digest"):
            return render(request, "results/staff/bulk_register.html", {
                "form": StudentCSVRegistrationForm(),
                "errors": ["This preview is invalid or has been altered. Upload and preview the CSV again."],
            })
        try:
            expires_at = datetime.datetime.fromisoformat(payload["expires_at"])
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=datetime.timezone.utc)
            if expires_at < datetime.datetime.now(datetime.timezone.utc):
                return render(request, "results/staff/bulk_register.html", {
                    "form": StudentCSVRegistrationForm(),
                    "errors": ["This preview has expired. Upload and preview the CSV again."],
                })
        except (KeyError, ValueError):
            return render(request, "results/staff/bulk_register.html", {
                "form": StudentCSVRegistrationForm(),
                "errors": ["This preview is invalid. Upload and preview the CSV again."],
            })

        session = get_object_or_404(AcademicSession, pk=payload["session_id"])
        classroom = get_object_or_404(ClassRoom, pk=payload["classroom_id"])
        errors = []
        created_count = 0
        enrollment_count = 0
        seen_student_ids = set()
        try:
            with transaction.atomic():
                for row in payload["rows"]:
                    student_id = row["school_student_id"]
                    if student_id in seen_student_ids:
                        raise ValidationError(
                            f"Duplicate School Student ID '{student_id}' in the confirmed preview."
                        )
                    seen_student_ids.add(student_id)
                    matches = list(
                        Student.objects.select_for_update().filter(
                            school_student_id=student_id
                        )[:2]
                    )
                    if len(matches) > 1:
                        raise ValidationError(
                            f"School Student ID '{student_id}' became ambiguous."
                        )
                    student = matches[0] if matches else None
                    if student is None:
                        if not row["surname"] or not row["first_name"]:
                            raise ValidationError(
                                f"Row {row['row_number']}: Surname and First Name are required."
                            )
                        dob = None
                        if row["date_of_birth"]:
                            try:
                                dob = datetime.date.fromisoformat(row["date_of_birth"])
                            except ValueError:
                                raise ValidationError(
                                    f"Row {row['row_number']}: invalid date_of_birth."
                                )
                        gender = row["gender"] if row["gender"] in {"M", "F"} else ""
                        if row["gender"] and not gender:
                            raise ValidationError(
                                f"Row {row['row_number']}: gender must be M or F."
                            )
                        student = Student.objects.create(
                            school_student_id=student_id,
                            first_name=row["first_name"],
                            middle_name=row["middle_name"],
                            last_name=row["surname"],
                            gender=gender,
                            date_of_birth=dob,
                            guardian_name=row["guardian_name"],
                            guardian_phone=row["guardian_phone"],
                        )
                        created_count += 1
                    elif not student.is_active:
                        raise ValidationError(
                            f"Row {row['row_number']}: Student ID '{student_id}' is inactive."
                        )
                    else:
                        if row["surname"] and student.last_name.lower() != row["surname"].lower():
                            raise ValidationError(
                                f"Row {row['row_number']}: surname conflicts with existing Student ID '{student_id}'."
                            )
                        if row["first_name"] and student.first_name.lower() != row["first_name"].lower():
                            raise ValidationError(
                                f"Row {row['row_number']}: first name conflicts with existing Student ID '{student_id}'."
                            )

                    had_prior_enrollment = StudentEnrollment.objects.filter(
                        student=student
                    ).exists()
                    enrollment, enrollment_created = services.create_student_enrollment(
                        student,
                        session,
                        classroom,
                        enrollment_type="imported",
                        created_by=request.user,
                    )
                    services.allocate_enrollment_subjects(enrollment)
                    services.reconcile_enrollment_issue(
                        enrollment,
                        resolved_by=request.user,
                    )
                    if enrollment_created:
                        enrollment_count += 1
                    if not had_prior_enrollment:
                        student.current_class = classroom
                        student.admission_number = enrollment.admission_number
                        student.save(update_fields=["current_class", "admission_number"])
        except (ValidationError, IntegrityError) as exc:
            if hasattr(exc, "messages"):
                errors.extend(exc.messages)
            else:
                errors.append(str(exc))
            return render(request, "results/staff/bulk_register.html", {
                "form": StudentCSVRegistrationForm(),
                "errors": errors,
            })

        return render(request, "results/staff/bulk_register.html", {
            "form": StudentCSVRegistrationForm(),
            "summary": {
                "students_created": created_count,
                "enrollments_created": enrollment_count,
            },
        })


@method_decorator(registrar_required, name="dispatch")
class StudentCSVTemplateView(View):
    def get(self, request):
        content = (
            "school_student_id,surname,first_name,middle_name,"
            "gender,date_of_birth,guardian_name,guardian_phone\n"
        )
        response = HttpResponse(content, content_type="text/csv")
        response["Content-Disposition"] = "attachment; filename=student_registration_template.csv"
        return response


# ==============================================================================
# Staff-only tools: position recalculation and master sheets
# ==============================================================================
@method_decorator(it_staff_required, name="dispatch")
class MasterSheetView(View):
    """
    Printable class-wide broadsheet for results eligible for IT printing:
    published, unblocked term results or published annual session results.
    """
    template_name = "results/staff/master_sheet.html"

    def get(self, request):
        from .models import AcademicSession, SessionResult
        
        result_type = request.GET.get("result_type", "term")
        classroom_id = request.GET.get("classroom")
        
        form_kwargs = {"initial": {"result_type": result_type}}
        if classroom_id:
            form_kwargs["initial"]["classroom"] = classroom_id

        if result_type == "session_cumulative":
            session_id = request.GET.get("session")
            if session_id:
                form_kwargs["initial"]["session"] = session_id
            
            if not session_id or not classroom_id:
                return render(request, self.template_name, {
                    "form": MasterSheetForm(**form_kwargs),
                    "result_type": "session_cumulative"
                })

            session = AcademicSession.objects.get(pk=session_id)
            classroom = ClassRoom.objects.get(pk=classroom_id)
            roster = _session_class_roster(session, classroom)
            students = [student for student, _ in roster]
            enrollments_by_student = {student.id: enrollment for student, enrollment in roster}
            
            session_results_by_student = {
                result.student_id: result
                for result in SessionResult.objects.filter(
                    student__in=students, session=session, is_published=True
                )
            }
            students = [
                student for student in students
                if student.id in session_results_by_student
            ]

            return render(request, self.template_name, {
                "form": MasterSheetForm(**form_kwargs),
                "result_type": "session_cumulative",
                "session": session,
                "classroom": classroom,
                "students": students,
                "enrollments_by_student": enrollments_by_student,
                "session_results_by_student": session_results_by_student,
            })
        else:
            # Original term-based view
            term_id = request.GET.get("term")
            if term_id:
                form_kwargs["initial"]["term"] = term_id
            
            if not term_id or not classroom_id:
                return render(request, self.template_name, {
                    "form": MasterSheetForm(**form_kwargs),
                    "result_type": "term"
                })

            term = Term.objects.get(pk=term_id)
            classroom = ClassRoom.objects.get(pk=classroom_id)
            roster = _session_class_roster(term.session, classroom)
            roster_students = [student for student, _ in roster]
            enrollments_by_student = {student.id: enrollment for student, enrollment in roster}
            eligible_term_results = {
                result.student_id: result
                for result in TermResult.objects.filter(
                    student__in=roster_students,
                    term=term,
                    is_published=True,
                    is_blocked=False,
                )
            }
            students = [
                student for student in roster_students
                if student.id in eligible_term_results
            ]

            subjects = list(
                Subject.objects.filter(
                    result_entries__student__in=students, result_entries__term=term
                ).distinct().order_by("name")
            )

            entries_by_student = {}
            for student in students:
                entries = {
                    e.subject_id: e
                    for e in services.eligible_result_entries(student, term)
                }
                term_result = eligible_term_results[student.id]
                entries_by_student[student.id] = {"entries": entries, "term_result": term_result}

            return render(request, self.template_name, {
                "form": MasterSheetForm(**form_kwargs),
                "result_type": "term",
                "term": term,
                "classroom": classroom,
                "students": students,
                "enrollments_by_student": enrollments_by_student,
                "subjects": subjects,
                "entries_by_student": entries_by_student,
            })


# Staff-only printing: individual results and whole-class bulk printing,
# without a scratch card — for form teachers/admin who already have
# legitimate access to every student's record, not just their own child's.
# ==============================================================================
@method_decorator(it_staff_required, name="dispatch")
class StaffResultPrintView(View):
    """Print one student's official result sheet for authorized IT staff."""
    template_name = "results/staff/result_print.html"

    def get(self, request, student_id, term_id):
        student = get_object_or_404(Student, pk=student_id)
        term = get_object_or_404(Term, pk=term_id)
        term_result = get_object_or_404(
            TermResult, student=student, term=term, is_published=True, is_blocked=False
        )
        enrollment = StudentEnrollment.objects.filter(
            student=student, academic_session=term.session
        ).select_related("classroom").first()
        result_entries = services.eligible_result_entries(student, term).select_related("subject")
        psychomotor_ratings = PsychomotorRating.objects.filter(
            student=student, term=term
        ).select_related("skill")

        return render(request, self.template_name, {
            "term_result": term_result,
            "student": student,
            "enrollment": enrollment,
            "result_entries": result_entries,
            "psychomotor_ratings": psychomotor_ratings,
        })


@method_decorator(it_staff_required, name="dispatch")
class StaffClassResultsPrintView(View):
    """
    Every active student's result sheet in a class, for one term, stacked
    onto one printable page with a page-break between each — this is what
    a form teacher prints once to have a paper copy of their whole class.
    """
    template_name = "results/staff/class_results_print.html"

    def get(self, request):
        form = StaffDashboardFilterForm(request.GET or None)
        if not request.GET or not form.is_valid():
            return render(request, self.template_name, {"form": form, "sheets": []})

        session_id = form.cleaned_data.get("session")
        term_id = form.cleaned_data.get("term")
        classroom_id = form.cleaned_data.get("classroom")
        if not session_id or not term_id or not classroom_id:
            form.add_error(None, "Select a class, academic session, and term to print class results.")
            return render(request, self.template_name, {"form": form, "sheets": []})

        term = get_object_or_404(Term, pk=term_id, session_id=session_id)
        classroom = get_object_or_404(ClassRoom, pk=classroom_id)
        roster = _session_class_roster(term.session, classroom)
        students = [student for student, _ in roster if student.is_active]
        enrollments_by_student = {student.id: enrollment for student, enrollment in roster}
        term_results = {
            result.student_id: result
            for result in TermResult.objects.filter(
                student__in=students, term=term, is_published=True, is_blocked=False
            )
        }
        result_entries = []
        for student in students:
            result_entries.extend(
                services.eligible_result_entries(student, term).select_related("subject")
            )
        entries_by_student = {}
        for entry in result_entries:
            entries_by_student.setdefault(entry.student_id, []).append(entry)
        ratings = PsychomotorRating.objects.filter(
            student__in=students, term=term
        ).select_related("skill")
        ratings_by_student = {}
        for rating in ratings:
            ratings_by_student.setdefault(rating.student_id, []).append(rating)

        sheets = []
        for student in students:
            term_result = term_results.get(student.id)
            if not term_result:
                continue
            sheets.append({
                "student": student,
                "enrollment": enrollments_by_student.get(student.id),
                "term_result": term_result,
                "result_entries": entries_by_student.get(student.id, []),
                "psychomotor_ratings": ratings_by_student.get(student.id, []),
            })

        return render(request, self.template_name, {
            "form": form,
            "term": term,
            "classroom": classroom,
            "sheets": sheets,
        })


@method_decorator(it_staff_required, name="dispatch")
class PromotionResultView(View):
    """
    Prints promotion results (cumulative annual data) for each student in a class
    at the end of an academic session. Only published SessionResults are shown.
    Displays cumulative score, average, position, and promotion status.
    Optimized for printing with landscape mode and flexible scaling.
    """
    template_name = "results/staff/promotion_result.html"

    def get(self, request):
        session_id = request.GET.get("session")
        classroom_id = request.GET.get("classroom")

        form_kwargs = {}
        if session_id and classroom_id:
            form_kwargs["initial"] = {"session": session_id, "classroom": classroom_id}

        if not session_id or not classroom_id:
            return render(request, self.template_name, {"form": PromotionResultForm(**form_kwargs)})

        session = AcademicSession.objects.get(pk=session_id)
        classroom = ClassRoom.objects.get(pk=classroom_id)
        roster = _session_class_roster(session, classroom)

        promotions = []
        for student, enrollment in roster:
            if not student.is_active:
                continue
            session_result = SessionResult.objects.filter(
                student=student, session=session, is_published=True
            ).first()
            if not session_result:
                continue
            promotions.append({
                "student": student,
                "enrollment": enrollment,
                "session_result": session_result,
            })

        return render(request, self.template_name, {
            "form": PromotionResultForm(**form_kwargs),
            "session": session,
            "classroom": classroom,
            "promotions": promotions,
        })
