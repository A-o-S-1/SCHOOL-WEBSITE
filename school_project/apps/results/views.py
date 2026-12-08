from functools import wraps
import csv
import io
import secrets
import datetime
import hashlib
import json

from django.contrib import messages
from django.contrib.auth.views import LoginView, LogoutView, redirect_to_login
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.db.models.functions import Upper
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import TemplateView
from django.http import Http404, HttpResponse

from . import services
from .forms import (
    MasterSheetForm,
    PromotionResultForm,
    StaffDashboardFilterForm,
    StudentEnrollmentForm,
    StudentCSVRegistrationForm,
    PromotionPreviewForm,
    PromotionDecisionOverrideForm,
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
    GradeBand,
    PromotionBatch,
    PromotionDecision,
    PromotionDecisionAudit,
)
from apps.academics.models import Subject

IT_STAFF_PERMISSION = "results.access_student_results"

# Printed-only assessment grids: teachers mark one A-D box by hand.
PSYCHOMOTOR_PRINT_SKILLS = (
    "Handwriting", "Drawing", "Handwork / Craft", "Sports / Physical Skills",
    "Hand-Eye Coordination", "Use of Tools", "Practical Skills", "Musical Skills",
)
BEHAVIOURAL_PRINT_ITEMS = (
    "Aesthetic Appreciation", "Attendance at Class", "Creativity", "Honesty",
    "Initiative", "Leadership Role", "Neatness", "Obedience", "Politeness",
    "Punctuality", "Self-Control", "Sense of Responsibility", "Sociability",
    "Organizational Ability", "Perseverance", "Spirit of Co-operation",
)


def _student_csv_snapshot(student):
    """Canonical existing-student state captured during CSV preview."""
    return {
        "pk": student.pk,
        "school_student_id": (student.school_student_id or "").strip().upper(),
        "first_name": (student.first_name or "").strip(),
        "middle_name": (student.middle_name or "").strip(),
        "last_name": (student.last_name or "").strip(),
        "gender": (student.gender or "").strip().upper(),
        "date_of_birth": student.date_of_birth.isoformat() if student.date_of_birth else "",
        "guardian_name": (student.guardian_name or "").strip(),
        "guardian_phone": (student.guardian_phone or "").strip(),
        "is_active": bool(student.is_active),
    }


def _csv_session_snapshot(session):
    return {
        "pk": session.pk,
        "label": session.label,
        "start_date": session.start_date.isoformat(),
        "end_date": session.end_date.isoformat(),
    }


def _csv_classroom_snapshot(classroom):
    return {
        "pk": classroom.pk,
        "name": classroom.name,
        "level": classroom.level,
        "arm": classroom.arm.strip().upper(),
    }


def _csv_enrollment_snapshot(enrollment):
    if enrollment is None:
        return None
    return {
        "pk": enrollment.pk,
        "classroom_id": enrollment.classroom_id,
        "admission_number": enrollment.admission_number,
        "sequence": enrollment.sequence,
        "status": enrollment.status,
        "enrollment_type": enrollment.enrollment_type,
    }


def _csv_existing_student_conflicts(row, snapshot):
    """Return supplied CSV fields that disagree with the previewed student."""
    field_map = {
        "surname": "last_name",
        "first_name": "first_name",
        "middle_name": "middle_name",
        "gender": "gender",
        "date_of_birth": "date_of_birth",
        "guardian_name": "guardian_name",
        "guardian_phone": "guardian_phone",
    }
    conflicts = []
    for csv_field, student_field in field_map.items():
        supplied = (row.get(csv_field) or "").strip()
        if not supplied:
            continue
        if csv_field == "gender":
            supplied = supplied.upper()
        elif csv_field == "date_of_birth":
            try:
                supplied = datetime.date.fromisoformat(supplied).isoformat()
            except ValueError:
                conflicts.append(csv_field)
                continue
        elif csv_field != "guardian_phone":
            supplied = supplied.casefold()
            expected = (snapshot.get(student_field) or "").strip().casefold()
            if supplied != expected:
                conflicts.append(csv_field)
            continue
        expected = (snapshot.get(student_field) or "").strip()
        if supplied != expected:
            conflicts.append(csv_field)
    return conflicts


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


def promotion_manager_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), login_url=reverse("results:staff_login"))
        if request.user.is_active and (request.user.is_superuser or request.user.has_perm("results.manage_promotions")):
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
        if self.request.user.is_active and self.request.user.has_perm("results.manage_promotions"):
            return reverse("results:promotion_workflow")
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
        offerings = list(
            EnrollmentSubjectOffering.objects.filter(
                enrollment=enrollment
            ).select_related("subject")
        )
        try:
            with transaction.atomic():
                for offering in offerings:
                    status = request.POST.get(f"offering_{offering.pk}")
                    if status not in {"offered", "not_offered"}:
                        continue
                    if offering.status != status:
                        offering.status = status
                        offering.save(update_fields=["status", "updated_at"])
        except ValidationError as exc:
            return render(request, self.template_name, {
                "enrollment": enrollment,
                "offerings": EnrollmentSubjectOffering.objects.filter(
                    enrollment=enrollment
                ).select_related("subject"),
                "errors": exc.messages,
            }, status=400)
        except IntegrityError:
            return render(request, self.template_name, {
                "enrollment": enrollment,
                "offerings": EnrollmentSubjectOffering.objects.filter(
                    enrollment=enrollment
                ).select_related("subject"),
                "errors": ["Subject allocation could not be changed because the enrollment has published results."],
            }, status=400)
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

        parsed_entries = []
        candidate_ids = []
        seen_ids = set()
        row_count = 0

        for row_number, raw_row in enumerate(reader, start=2):
            row_count += 1
            if row_count > 500:
                parsed_entries.append(("error", "CSV exceeds the 500-row limit."))
                break
            row = {
                str(key).strip().lower().replace("-", "_").replace(" ", "_"):
                str(value).strip() if value is not None else ""
                for key, value in raw_row.items()
                if key is not None
            }
            student_id = row.get("school_student_id", "").strip().upper()
            if not student_id:
                parsed_entries.append(("error", f"Row {row_number}: School Student ID is required."))
                continue
            row_gender = row.get("gender", "").upper()
            if row_gender and row_gender not in {"M", "F"}:
                parsed_entries.append(("error", f"Row {row_number}: gender must be M or F."))
                continue
            if row.get("date_of_birth"):
                try:
                    datetime.date.fromisoformat(row["date_of_birth"])
                except ValueError:
                    parsed_entries.append(("error", f"Row {row_number}: invalid date_of_birth."))
                    continue
            if student_id in seen_ids:
                parsed_entries.append(("error", f"Row {row_number}: duplicate School Student ID '{student_id}'."))
                continue
            seen_ids.add(student_id)
            candidate_ids.append(student_id)
            parsed_entries.append(("row", row_number, student_id, row))

        students_by_upper_id = {}
        if candidate_ids:
            for student in (
                Student.objects.annotate(upper_school_student_id=Upper("school_student_id"))
                .filter(upper_school_student_id__in=candidate_ids)
                .order_by("pk")
            ):
                key = (student.school_student_id or "").upper()
                students_by_upper_id.setdefault(key, []).append(student)

        unique_student_pks = [
            matches[0].pk
            for matches in students_by_upper_id.values()
            if len(matches) == 1
        ]
        enrollments_by_student_id = {}
        if unique_student_pks:
            enrollments_by_student_id = {
                enrollment.student_id: enrollment
                for enrollment in StudentEnrollment.objects.filter(
                    student_id__in=unique_student_pks,
                    academic_session=session,
                )
            }

        preview_rows = []
        errors = []
        next_number = 1
        sequence_state = services.AdmissionNumberSequence.objects.filter(
            academic_session=session,
            classroom=classroom,
        ).first()
        if sequence_state:
            next_number = sequence_state.next_number
        class_code = None

        for entry in parsed_entries:
            if entry[0] == "error":
                errors.append(entry[1])
                continue
            _, row_number, student_id, row = entry
            surname = row.get("surname", "").strip()
            first_name = row.get("first_name", "").strip()

            matches = students_by_upper_id.get(student_id, [])
            if len(matches) > 1:
                errors.append(
                    f"Row {row_number}: School Student ID '{student_id}' is ambiguous."
                )
                continue

            student = matches[0] if matches else None
            student_snapshot = None
            if student:
                student_snapshot = _student_csv_snapshot(student)
                if not student_snapshot["is_active"]:
                    errors.append(
                        f"Row {row_number}: Student '{student_id}' is inactive; review before enrollment."
                    )
                    continue
                conflicts = _csv_existing_student_conflicts(row, student_snapshot)
                if conflicts:
                    errors.append(
                        f"Row {row_number}: {', '.join(conflicts)} conflict with existing Student ID '{student_id}'."
                    )
                    continue
                existing_enrollment = enrollments_by_student_id.get(student.pk)
                if existing_enrollment and existing_enrollment.classroom_id != classroom.pk:
                    errors.append(
                        f"Row {row_number}: Student '{student_id}' already has an enrollment in another class for this session."
                    )
                    continue
                enrollment_snapshot = _csv_enrollment_snapshot(existing_enrollment)
                if existing_enrollment:
                    preview_number = existing_enrollment.admission_number
                    action = "reuse"
                else:
                    if next_number > 999:
                        errors.append(
                            f"Row {row_number}: admission-number sequence is exhausted."
                        )
                        continue
                    if class_code is None:
                        class_code = services.classroom_name_to_code(classroom)
                    preview_number = f"MDS{class_code}{next_number:03d}"
                    next_number += 1
                    action = "existing student"
            else:
                enrollment_snapshot = None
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
                if class_code is None:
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
                "existing_student_snapshot": student_snapshot,
                "existing_enrollment_snapshot": enrollment_snapshot,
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
        session_snapshot = _csv_session_snapshot(session)
        classroom_snapshot = _csv_classroom_snapshot(classroom)
        starting_next_number = (
            sequence_state.next_number if sequence_state else 1
        )
        canonical_preview = json.dumps(
            {
                "session_id": session.pk,
                "classroom_id": classroom.pk,
                "session_snapshot": session_snapshot,
                "classroom_snapshot": classroom_snapshot,
                "starting_next_number": starting_next_number,
                "rows": preview_rows,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        request.session[f"student_csv_preview_{token}"] = {
            "session_id": session.pk,
            "classroom_id": classroom.pk,
            "session_snapshot": session_snapshot,
            "classroom_snapshot": classroom_snapshot,
            "starting_next_number": starting_next_number,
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
                "session_snapshot": payload["session_snapshot"],
                "classroom_snapshot": payload["classroom_snapshot"],
                "starting_next_number": payload["starting_next_number"],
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
        if (
            _csv_session_snapshot(session) != payload.get("session_snapshot")
            or _csv_classroom_snapshot(classroom) != payload.get("classroom_snapshot")
        ):
            return render(request, "results/staff/bulk_register.html", {
                "form": StudentCSVRegistrationForm(),
                "errors": ["The selected academic session or class changed after preview. Upload and preview the CSV again."],
            })
        errors = []
        created_count = 0
        enrollment_count = 0
        try:
            with transaction.atomic():
                # Serialize CSV registration with promotion roster confirmation.
                AcademicSession.objects.select_for_update().get(pk=session.pk)
                ClassRoom.objects.select_for_update().get(pk=classroom.pk)
                rows = payload["rows"]
                seen_student_ids = set()
                snapshot_pks = []
                all_student_ids = []
                for row in rows:
                    student_id = row["school_student_id"]
                    if student_id in seen_student_ids:
                        raise ValidationError(
                            f"Duplicate School Student ID '{student_id}' in the confirmed preview."
                        )
                    seen_student_ids.add(student_id)
                    all_student_ids.append(student_id)
                    snapshot = row.get("existing_student_snapshot")
                    if snapshot is not None and snapshot.get("pk") is not None:
                        snapshot_pks.append(snapshot["pk"])

                needs_admission_numbers = any(
                    row.get("action") != "reuse" for row in rows
                )
                sequence_state = None
                class_code = None
                taken_admission_numbers = set()
                taken_sequences = set()
                next_seq = 1
                if needs_admission_numbers:
                    sequence_state = services.AdmissionNumberSequence.objects.select_for_update().filter(
                        academic_session=session,
                        classroom=classroom,
                    ).first()
                    if sequence_state is None:
                        sequence_state, _ = services.AdmissionNumberSequence.objects.get_or_create(
                            academic_session=session,
                            classroom=classroom,
                        )
                        sequence_state = services.AdmissionNumberSequence.objects.select_for_update().get(
                            pk=sequence_state.pk
                        )
                    if sequence_state.next_number != payload["starting_next_number"]:
                        raise ValidationError(
                            "The class admission-number sequence changed after preview. Upload and preview the CSV again."
                        )
                    class_code = services.classroom_name_to_code(classroom)
                    for adm_no, seq in StudentEnrollment.objects.filter(
                        academic_session=session,
                        classroom=classroom,
                    ).values_list("admission_number", "sequence"):
                        if adm_no:
                            taken_admission_numbers.add(adm_no)
                        if seq is not None:
                            taken_sequences.add(seq)
                    next_seq = sequence_state.next_number

                locked_students = []
                if all_student_ids or snapshot_pks:
                    student_filter = Q(upper_school_student_id__in=all_student_ids)
                    if snapshot_pks:
                        student_filter |= Q(pk__in=snapshot_pks)
                    locked_students = list(
                        Student.objects.select_for_update()
                        .annotate(upper_school_student_id=Upper("school_student_id"))
                        .filter(student_filter)
                        .order_by("pk")
                    )
                students_by_pk = {student.pk: student for student in locked_students}
                students_by_upper_id = {}
                for student in locked_students:
                    if student.school_student_id:
                        students_by_upper_id.setdefault(
                            student.school_student_id.upper(), []
                        ).append(student)

                existing_student_pks = [
                    row["existing_student_snapshot"]["pk"]
                    for row in rows
                    if row.get("existing_student_snapshot") is not None
                    and row["existing_student_snapshot"].get("pk") is not None
                    and row["existing_student_snapshot"]["pk"] in students_by_pk
                ]
                existing_session_enrollments = {}
                students_with_prior_enrollment = set()
                if existing_student_pks:
                    for enrollment in (
                        StudentEnrollment.objects.select_for_update()
                        .filter(student_id__in=existing_student_pks, academic_session=session)
                        .order_by("pk")
                    ):
                        existing_session_enrollments[enrollment.student_id] = enrollment
                    students_with_prior_enrollment = set(
                        StudentEnrollment.objects.filter(student_id__in=existing_student_pks)
                        .values_list("student_id", flat=True)
                    )

                def _allocate_next_number():
                    nonlocal next_seq
                    if sequence_state is None or class_code is None:
                        raise ValidationError(
                            "The class admission-number sequence changed after preview. Upload and preview the CSV again."
                        )
                    if next_seq > 999:
                        raise ValidationError(
                            f"Admission-number sequence for {classroom.name} in {session.label} is full (001–999)."
                        )
                    adm_no = f"MDS{class_code}{next_seq:03d}"
                    while adm_no in taken_admission_numbers or next_seq in taken_sequences:
                        next_seq += 1
                        if next_seq > 999:
                            raise ValidationError(
                                f"Admission-number sequence for {classroom.name} in {session.label} is full (001–999)."
                            )
                        adm_no = f"MDS{class_code}{next_seq:03d}"
                    allocated_seq = next_seq
                    taken_admission_numbers.add(adm_no)
                    taken_sequences.add(allocated_seq)
                    next_seq += 1
                    return adm_no, allocated_seq

                new_students_pending = []
                new_enrollments_existing_students = []
                reused_enrollments = []
                students_to_update = []

                for row in rows:
                    student_id = row["school_student_id"]
                    snapshot = row.get("existing_student_snapshot")
                    if snapshot is not None:
                        student = students_by_pk.get(snapshot.get("pk"))
                        if student is None:
                            raise ValidationError(
                                f"Row {row['row_number']}: the existing student record changed or was removed after preview."
                            )
                        current_snapshot = _student_csv_snapshot(student)
                        if current_snapshot != snapshot:
                            raise ValidationError(
                                f"Row {row['row_number']}: existing student details changed after preview. Upload and preview the CSV again."
                            )
                        if current_snapshot["school_student_id"] != student_id:
                            raise ValidationError(
                                f"Row {row['row_number']}: Student ID changed after preview. Upload and preview the CSV again."
                            )
                        matches = students_by_upper_id.get(student_id.upper(), [])
                        if len(matches) != 1 or matches[0].pk != student.pk:
                            raise ValidationError(
                                f"Row {row['row_number']}: Student ID '{student_id}' became ambiguous or changed after preview."
                            )
                        conflicts = _csv_existing_student_conflicts(row, current_snapshot)
                        if conflicts:
                            raise ValidationError(
                                f"Row {row['row_number']}: {', '.join(conflicts)} conflict with the existing student record."
                            )
                        current_enrollment = existing_session_enrollments.get(student.pk)
                        if _csv_enrollment_snapshot(current_enrollment) != row.get(
                            "existing_enrollment_snapshot"
                        ):
                            raise ValidationError(
                                f"Row {row['row_number']}: the student's session enrollment changed after preview. Upload and preview the CSV again."
                            )
                        if not student.is_active:
                            raise ValidationError(
                                f"Row {row['row_number']}: Student ID '{student_id}' is inactive."
                            )
                        if current_enrollment is not None:
                            if current_enrollment.classroom_id != classroom.pk:
                                raise ValidationError(
                                    "This student already has an enrollment in this academic session. "
                                    "Use an explicit correction workflow to change placement."
                                )
                            reused_enrollments.append(current_enrollment)
                        else:
                            adm_no, seq = _allocate_next_number()
                            new_enrollments_existing_students.append(
                                StudentEnrollment(
                                    student=student,
                                    academic_session=session,
                                    classroom=classroom,
                                    admission_number=adm_no,
                                    sequence=seq,
                                    enrollment_type="imported",
                                    created_by=request.user,
                                )
                            )
                            if student.pk not in students_with_prior_enrollment:
                                student.current_class = classroom
                                student.admission_number = adm_no
                                students_to_update.append(student)
                    else:
                        if students_by_upper_id.get(student_id.upper()):
                            raise ValidationError(
                                f"Row {row['row_number']}: Student ID '{student_id}' was registered after preview. Upload and preview the CSV again."
                            )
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
                        adm_no, seq = _allocate_next_number()
                        student = Student(
                            school_student_id=student_id,
                            first_name=row["first_name"],
                            middle_name=row["middle_name"],
                            last_name=row["surname"],
                            gender=gender,
                            date_of_birth=dob,
                            guardian_name=row["guardian_name"],
                            guardian_phone=row["guardian_phone"],
                            current_class=classroom,
                            admission_number=adm_no,
                        )
                        new_students_pending.append((student, adm_no, seq))

                if new_students_pending:
                    Student.objects.bulk_create(
                        [student for student, _, _ in new_students_pending],
                        batch_size=500,
                    )
                    created_count = len(new_students_pending)

                new_enrollments_new_students = [
                    StudentEnrollment(
                        student=student,
                        academic_session=session,
                        classroom=classroom,
                        admission_number=adm_no,
                        sequence=seq,
                        enrollment_type="imported",
                        created_by=request.user,
                    )
                    for student, adm_no, seq in new_students_pending
                ]
                all_new_enrollments = (
                    new_enrollments_existing_students + new_enrollments_new_students
                )
                if sequence_state is not None and all_new_enrollments:
                    sequence_state.next_number = next_seq
                    sequence_state.save(update_fields=["next_number"])

                if all_new_enrollments:
                    StudentEnrollment.objects.bulk_create(
                        all_new_enrollments,
                        batch_size=500,
                    )
                    enrollment_count = len(all_new_enrollments)

                if students_to_update:
                    Student.objects.bulk_update(
                        students_to_update,
                        ["current_class", "admission_number"],
                        batch_size=500,
                    )

                all_enrollments = reused_enrollments + all_new_enrollments
                services.allocate_enrollments_subjects_bulk(all_enrollments, classroom)

                existing_student_enrollments = (
                    reused_enrollments + new_enrollments_existing_students
                )
                if existing_student_enrollments:
                    services.reconcile_enrollment_issues_bulk(
                        existing_student_enrollments,
                        resolved_by=request.user,
                    )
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
        from apps.staff.models import ClassTeacherAssignment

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
                "class_teacher": ClassTeacherAssignment.objects.filter(
                    academic_session=session, classroom=classroom, is_active=True
                ).select_related("teacher").first(),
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
                    is_incomplete=False,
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
                "class_teacher": ClassTeacherAssignment.objects.filter(
                    academic_session=term.session, classroom=classroom, is_active=True
                ).select_related("teacher").first(),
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
            TermResult, student=student, term=term,
            is_published=True, is_blocked=False, is_incomplete=False,
        )
        enrollment = StudentEnrollment.objects.filter(
            student=student, academic_session=term.session
        ).select_related("classroom").first()
        from apps.staff.models import ClassTeacherAssignment
        class_teacher_assignment = ClassTeacherAssignment.objects.filter(
            academic_session=term.session, classroom=enrollment.classroom,
            is_active=True,
        ).select_related("teacher").first() if enrollment else None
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
            "class_teacher": class_teacher_assignment.teacher if class_teacher_assignment else None,
            "class_teacher_phone": class_teacher_assignment.contact_phone if class_teacher_assignment else "",
            "psychomotor_print_skills": PSYCHOMOTOR_PRINT_SKILLS,
            "behavioural_print_items": BEHAVIOURAL_PRINT_ITEMS,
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
                student__in=students, term=term,
                is_published=True, is_blocked=False, is_incomplete=False,
            )
        }
        result_entries = []
        for student in students:
            result_entries.extend(
                services.eligible_result_entries(student, term).select_related("subject")
            )
        # Resolve the grading scale once for the whole batch. ResultEntry.grade_code
        # and .remark are both used by the result-sheet template; without this
        # preload each property performs another GradeBand query per subject row.
        grade_bands = list(GradeBand.objects.all())
        for entry in result_entries:
            score = entry.total_score
            entry._prefetched_grade_band = next(
                (band for band in grade_bands if band.min_score <= score <= band.max_score),
                None,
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

        from apps.staff.models import ClassTeacherAssignment
        class_teacher_assignment = ClassTeacherAssignment.objects.filter(
            academic_session=term.session, classroom=classroom, is_active=True
        ).select_related("teacher").first()
        class_teacher = class_teacher_assignment.teacher if class_teacher_assignment else None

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
                "class_teacher": class_teacher,
                "class_teacher_phone": class_teacher_assignment.contact_phone if class_teacher_assignment else "",
                "psychomotor_print_skills": PSYCHOMOTOR_PRINT_SKILLS,
                "behavioural_print_items": BEHAVIOURAL_PRINT_ITEMS,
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


@method_decorator(promotion_manager_required, name="dispatch")
class PromotionWorkflowView(View):
    template_name = "results/staff/promotion_workflow.html"

    def get(self, request):
        form = PromotionPreviewForm()
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        from .promotion_services import create_promotion_preview
        form = PromotionPreviewForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)
        try:
            batch = create_promotion_preview(
                source_session=form.cleaned_data["source_session"],
                source_classroom=form.cleaned_data["source_classroom"],
                destination_session=form.cleaned_data["destination_session"],
                user=request.user,
            )
        except ValidationError as exc:
            form.add_error(None, exc.messages)
            return render(request, self.template_name, {"form": form}, status=400)
        return redirect("results:promotion_batch_detail", batch_id=batch.pk)


@method_decorator(promotion_manager_required, name="dispatch")
class PromotionBatchDetailView(View):
    template_name = "results/staff/promotion_batch_detail.html"

    def get(self, request, batch_id):
        batch = get_object_or_404(
            PromotionBatch.objects.select_related("source_session", "source_classroom", "destination_session"),
            pk=batch_id,
        )
        decisions = batch.decisions.select_related(
            "student", "source_enrollment", "destination_classroom"
        ).prefetch_related(
            Prefetch("audit_events", queryset=PromotionDecisionAudit.objects.select_related("actor"))
        ).order_by("student__last_name", "student__first_name")
        rows = []
        for item in decisions:
            override_form = PromotionDecisionOverrideForm(initial={
                "outcome": item.final_outcome if item.final_outcome != "attention" else item.original_outcome,
                "destination_classroom": item.destination_classroom_id,
            })
            rows.append((item, override_form))
        return render(request, self.template_name, {
            "batch": batch, "decisions": decisions, "rows": rows,
            "can_confirm": batch.status == "preview" and batch.expires_at > timezone.now() and not batch.decisions.filter(requires_attention=True).exists(),
            "is_expired": batch.expires_at <= timezone.now(),
        })


@method_decorator(transaction.atomic, name="dispatch")
@method_decorator(promotion_manager_required, name="dispatch")
class PromotionDecisionOverrideView(View):
    def post(self, request, batch_id, decision_id):
        batch = get_object_or_404(PromotionBatch.objects.select_for_update(), pk=batch_id)
        decision = get_object_or_404(PromotionDecision.objects.select_for_update(), pk=decision_id, batch=batch)
        if batch.status != "preview" or batch.expires_at <= timezone.now():
            messages.error(request, "This preview is no longer editable. Create a new promotion preview.")
            return redirect("results:promotion_batch_detail", batch_id=batch.pk)
        form = PromotionDecisionOverrideForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Please provide a valid outcome, destination class and override reason.")
            return redirect("results:promotion_batch_detail", batch_id=batch.pk)
        outcome = form.cleaned_data["outcome"]
        destination = form.cleaned_data["destination_classroom"]
        if outcome == "graduated" and batch.source_classroom.level.lower() != "ss3":
            messages.error(request, "Graduation can only be recorded for students completing SS 3.")
            return redirect("results:promotion_batch_detail", batch_id=batch.pk)
        if outcome == "repeat" and destination.pk != batch.source_classroom_id:
            messages.error(request, "A Repeat decision must retain the student's current class.")
            return redirect("results:promotion_batch_detail", batch_id=batch.pk)
        if outcome in {"promoted", "promoted_on_trial"}:
            source_level = batch.source_classroom.level
            if source_level == "jss3":
                valid_destination = destination.level == "ss1" and destination.arm.strip().upper() in {"A", "B"}
            elif source_level == "ss3":
                valid_destination = False
            else:
                expected = {"jss1": "jss2", "jss2": "jss3", "ss1": "ss2", "ss2": "ss3"}.get(source_level)
                valid_destination = destination.level == expected and destination.arm.strip().upper() == batch.source_classroom.arm.strip().upper()
            if not valid_destination:
                messages.error(request, "The selected destination class is not a valid progression from the source class.")
                return redirect("results:promotion_batch_detail", batch_id=batch.pk)
            if destination.level.startswith("ss") and destination.arm.strip().upper() == "C":
                messages.error(request, "Senior Secondary arm C is not configured.")
                return redirect("results:promotion_batch_detail", batch_id=batch.pk)
        else:
            destination = None
        previous_outcome = decision.final_outcome
        previous_destination = decision.destination_classroom.name if decision.destination_classroom_id else ""
        new_destination = destination.name if destination else ""
        decision.final_outcome = outcome
        decision.destination_classroom = destination
        decision.requires_attention = False
        decision.attention_reason = ""
        decision.is_overridden = True
        decision.override_reason = form.cleaned_data["reason"].strip()
        decision.decided_by = request.user
        decision.decided_at = timezone.now()
        decision.save()
        PromotionDecisionAudit.objects.create(
            decision=decision,
            previous_outcome=previous_outcome,
            new_outcome=outcome,
            previous_destination=previous_destination,
            new_destination=new_destination,
            reason=decision.override_reason,
            actor=request.user,
        )
        from .promotion_services import refresh_promotion_counts
        refresh_promotion_counts(batch)
        messages.success(request, f"Updated {decision.student.full_name}'s promotion decision.")
        return redirect("results:promotion_batch_detail", batch_id=batch.pk)


@method_decorator(promotion_manager_required, name="dispatch")
class PromotionBatchConfirmView(View):
    def post(self, request, batch_id):
        from .promotion_services import confirm_promotion_batch
        try:
            batch = confirm_promotion_batch(batch_id=batch_id, user=request.user)
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("results:promotion_batch_detail", batch_id=batch_id)
        except PromotionBatch.DoesNotExist:
            raise Http404
        except DatabaseError:
            messages.error(request, "A database conflict prevented the promotion batch from completing. No changes were committed. Review the records and create a fresh preview.")
            return redirect("results:promotion_batch_detail", batch_id=batch_id)
        messages.success(request, f"Promotion batch confirmed. {batch.total_students} student decisions were processed.")
        return redirect("results:promotion_batch_detail", batch_id=batch.pk)


@method_decorator(transaction.atomic, name="dispatch")
@method_decorator(promotion_manager_required, name="dispatch")
class PromotionBatchCancelView(View):
    def post(self, request, batch_id):
        batch = get_object_or_404(PromotionBatch.objects.select_for_update(), pk=batch_id)
        if batch.status == "preview":
            batch.status = "cancelled"
            batch.save(update_fields=["status"])
            messages.success(request, "Promotion preview cancelled.")
        return redirect("results:promotion_workflow")


@method_decorator(promotion_manager_required, name="dispatch")
class PromotionBatchCSVView(View):
    def get(self, request, batch_id):
        batch = get_object_or_404(PromotionBatch, pk=batch_id)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="promotion-batch-{batch.pk}.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "Student", "Permanent Student ID", "Source Class", "Previous Admission Number",
            "First Term Total", "Second Term Total", "Third Term Total", "Cumulative Total",
            "Session Average", "Calculated Outcome", "Approved Outcome", "Destination Class",
            "New Admission Number", "Override Reason", "Decision By", "Decision At",
            "Batch Confirmed By", "Batch Confirmed At",
        ])
        def safe(value):
            text = "" if value is None else str(value)
            if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                return "'" + text
            return text
        decisions = batch.decisions.select_related(
            "student", "source_enrollment__classroom", "destination_classroom", "decided_by"
        ).order_by("student__last_name", "student__first_name")
        for item in decisions:
            writer.writerow([safe(value) for value in [
                item.student.full_name,
                item.student.school_student_id,
                batch.source_classroom.name,
                item.source_admission_number,
                item.first_term_total,
                item.second_term_total,
                item.third_term_total,
                item.cumulative_total,
                item.session_average,
                item.get_original_outcome_display(),
                item.get_final_outcome_display(),
                item.destination_classroom.name if item.destination_classroom_id else "",
                item.destination_admission_number,
                item.override_reason,
                item.decided_by.username if item.decided_by_id else "",
                item.decided_at.isoformat() if item.decided_at else "",
                batch.confirmed_by.username if batch.confirmed_by_id else "",
                batch.confirmed_at.isoformat() if batch.confirmed_at else "",
            ]])
        return response
