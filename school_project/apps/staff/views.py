from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeDoneView, PasswordChangeView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.forms import formset_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.generic import ListView

from apps.results.models import (
    AcademicSession, EnrollmentSubjectOffering, ResultEntry, ResultEntryAudit,
    ResultEntryVerificationAudit, StudentEnrollment, Term, TermResult,
)
from apps.results.services import recalculate_term_result_totals_bulk, recalculate_positions_for_term
from .forms import AdminSelfAssignmentForm, BulkTeachingAssignmentForm, ScoreInputForm, TeacherAuthenticationForm
from .models import (
    AdminScoreAssignment, ClassTeacherAssignment, StaffMember, TeachingAssignment,
)


class StaffDirectoryView(ListView):
    """Teaching + non-teaching staff — the general Staff Directory page."""
    template_name = "staff/directory.html"
    context_object_name = "staff_members"

    def get_queryset(self):
        return StaffMember.objects.filter(
            is_published=True,
            category__in=["teaching", "non_teaching"],
        ).select_related("department")


class ManagementView(ListView):
    """School leadership — the separate Management Profiles page."""
    template_name = "staff/management.html"
    context_object_name = "staff_members"

    def get_queryset(self):
        return StaffMember.objects.filter(is_published=True, category="management")


class TeacherLoginView(LoginView):
    template_name = "staff/teacher_login.html"
    authentication_form = TeacherAuthenticationForm

    def get_success_url(self):
        return reverse_lazy("staff:teacher_dashboard")

    def form_invalid(self, form):
        # Do not let a logged-in non-teacher remain authenticated through this portal.
        if self.request.user.is_authenticated:
            logout(self.request)
        return super().form_invalid(form)


def _teacher_profile(request):
    if not request.user.is_authenticated:
        return None
    if request.user.is_staff or request.user.is_superuser:
        raise PermissionDenied
    if not request.user.groups.filter(name="Teachers").exists():
        raise PermissionDenied
    profile = StaffMember.objects.filter(
        user=request.user, category="teaching"
    ).first()
    if profile is None:
        raise PermissionDenied
    return profile


@login_required(login_url="staff:teacher_login")
def teacher_dashboard(request):
    profile = _teacher_profile(request)
    teaching_assignments = TeachingAssignment.objects.filter(
        teacher=profile, is_active=True, 
    ).select_related("academic_session", "classroom", "subject")
    class_assignments = ClassTeacherAssignment.objects.filter(
        teacher=profile, is_active=True, 
    ).select_related("academic_session", "classroom")
    return render(request, "staff/teacher_dashboard.html", {
        "teacher": profile,
        "teaching_assignments": teaching_assignments,
        "class_assignments": class_assignments,
    })


@login_required(login_url="staff:teacher_login")
def class_teacher_publish(request, assignment_id):
    """Class teacher confirms the term broadsheet against the handwritten copy."""
    profile = _teacher_profile(request)
    assignment = get_object_or_404(
        ClassTeacherAssignment.objects.select_related("academic_session", "classroom"),
        pk=assignment_id, teacher=profile, is_active=True,
    )
    terms = Term.objects.filter(session=assignment.academic_session).order_by("name")
    term_id = request.POST.get("term_id") or request.GET.get("term_id")
    term = get_object_or_404(terms, pk=term_id) if term_id else (
        terms.filter(is_current=True).first() or terms.first()
    )
    if term is None:
        messages.error(request, "No terms are configured for this class session.")
        return redirect("staff:teacher_dashboard")

    enrollments = StudentEnrollment.objects.filter(
        academic_session=assignment.academic_session,
        classroom=assignment.classroom,
        status__in=("active", "completed"),
    ).select_related("student").order_by("student__last_name", "student__first_name")
    student_ids = list(enrollments.values_list("student_id", flat=True))
    summaries = list(TermResult.objects.filter(
        term=term, student_id__in=student_ids
    ).select_related("student").order_by("student__last_name", "student__first_name"))

    if request.method == "POST":
        if request.POST.get("confirm_broadsheet") != "yes":
            messages.error(request, "Confirm that you checked the results against the handwritten broadsheet.")
        else:
            approved_at = timezone.now()
            count = 0
            with transaction.atomic():
                locked = list(TermResult.objects.select_for_update().filter(
                    pk__in=[row.pk for row in summaries]
                ).order_by("pk"))
                for result in locked:
                    result.is_published = True
                    result.is_blocked = False
                    result.approved_by = request.user
                    result.approved_at = approved_at
                    result.save(update_fields=[
                        "is_published", "is_blocked", "approved_by", "approved_at", "generated_at"
                    ])
                    count += 1
            messages.success(request, f"Broadsheet confirmed. Published {count} result(s) for {assignment.classroom}.")
            return redirect("staff:teacher_dashboard")

    entries = ResultEntry.objects.filter(
        term=term, student_id__in=student_ids
    ).select_related("student", "subject").order_by("student__last_name", "subject__name")
    return render(request, "staff/class_teacher_publish.html", {
        "assignment": assignment,
        "terms": terms,
        "term": term,
        "summaries": summaries,
        "entries": entries,
        "missing_summary_count": max(0, len(student_ids) - len(summaries)),
    })


@method_decorator(login_required(login_url="staff:teacher_login"), name="dispatch")
class TeacherPasswordChangeView(PasswordChangeView):
    template_name = "staff/teacher_password_change.html"
    success_url = reverse_lazy("staff:teacher_password_change_done")

    def dispatch(self, request, *args, **kwargs):
        _teacher_profile(request)
        return super().dispatch(request, *args, **kwargs)


@method_decorator(login_required(login_url="staff:teacher_login"), name="dispatch")
class TeacherPasswordChangeDoneView(PasswordChangeDoneView):
    template_name = "staff/teacher_password_change_done.html"

    def dispatch(self, request, *args, **kwargs):
        _teacher_profile(request)
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Phase 5 — online score entry
# ---------------------------------------------------------------------------

ScoreInputFormSet = formset_factory(
    ScoreInputForm, extra=0, max_num=500, validate_max=True,
)


def _admin_score_entry_allowed(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and user.is_staff
        and user.has_perm("staff.manage_admin_score_assignments")
    )


def _resolve_score_assignment(request, assignment_kind, assignment_id, lock=False):
    """Resolve an assignment on every request; never trust a posted assignment scope."""
    if assignment_kind == "teacher":
        profile = _teacher_profile(request)
        queryset = TeachingAssignment.objects.filter(
            pk=assignment_id, teacher=profile, is_active=True,
        ).select_related("academic_session", "classroom", "subject", "teacher")
    else:
        if not _admin_score_entry_allowed(request.user):
            raise PermissionDenied
        queryset = AdminScoreAssignment.objects.filter(
            pk=assignment_id, user=request.user, is_active=True,
        ).select_related("academic_session", "classroom", "subject", "user")
    if lock:
        queryset = queryset.select_for_update()
    return get_object_or_404(queryset)


def _score_roster(assignment, term):
    """Use active current-session or active/completed historical enrolments with Offered rows."""
    enrollment_filters = {
        "academic_session": assignment.academic_session,
        "classroom": assignment.classroom,
        "status__in": (["active"] if assignment.academic_session.is_current else ["active", "completed"]),
    }
    if assignment.academic_session.is_current:
        enrollment_filters["student__is_active"] = True
    enrollments = StudentEnrollment.objects.filter(
        **enrollment_filters
    ).select_related("student").order_by("student__last_name", "student__first_name")
    if assignment.classroom.level.lower() == "ss3":
        # Every SS3 student appears for every assigned senior subject. Their
        # actual subject combination is inferred from the scores entered.
        offered_enrollments = list(enrollments)
    else:
        offered_ids = EnrollmentSubjectOffering.objects.filter(
            enrollment__in=enrollments,
            subject=assignment.subject,
            status="offered",
        ).values_list("enrollment_id", flat=True)
        offered_enrollments = list(enrollments.filter(pk__in=offered_ids))
    published_student_ids = set(TermResult.objects.filter(
        term=term,
        student_id__in=[row.student_id for row in offered_enrollments],
        is_published=True,
    ).values_list("student_id", flat=True))
    # Published students remain visible so authorised staff can correct
    # existing CA/Exam entries. New subject rows remain prohibited below.
    return offered_enrollments, len(published_student_ids)


def _score_entry_page(request, assignment_kind, assignment_id):
    assignment = _resolve_score_assignment(request, assignment_kind, assignment_id)
    terms = Term.objects.filter(session=assignment.academic_session).order_by("name")
    requested_term_id = request.POST.get("term_id") if request.method == "POST" else request.GET.get("term_id")
    if requested_term_id:
        term = get_object_or_404(terms, pk=requested_term_id)
    else:
        term = terms.filter(is_current=True).first() or terms.first()
    if term is None:
        messages.error(request, "No terms have been configured for this academic session.")
        return redirect("staff:teacher_dashboard" if assignment_kind == "teacher" else "staff:admin_score_assignments")

    roster, published_count = _score_roster(assignment, term)
    existing = {
        entry.student_id: entry
        for entry in ResultEntry.objects.filter(
            term=term, subject=assignment.subject,
            student_id__in=[row.student_id for row in roster],
        )
    }
    initial = [{
        "student_id": enrollment.student_id,
        "ca_score": existing[enrollment.student_id].ca_score if enrollment.student_id in existing else None,
        "exam_score": existing[enrollment.student_id].exam_score if enrollment.student_id in existing else None,
    } for enrollment in roster]

    if request.method == "POST":
        formset = ScoreInputFormSet(request.POST, initial=initial, prefix="scores")
        if formset.is_valid():
            expected_ids = {row.student_id for row in roster}
            submitted_ids = [form.cleaned_data["student_id"] for form in formset.forms]
            if len(submitted_ids) != len(set(submitted_ids)) or set(submitted_ids) != expected_ids:
                formset._non_form_errors = formset.error_class([
                    "The student list changed or was altered. Reload the page and try again."
                ])
            else:
                try:
                    saved_count = 0
                    with transaction.atomic():
                        # Lock and re-check the assignment scope at commit time.
                        assignment = _resolve_score_assignment(
                            request, assignment_kind, assignment_id, lock=True
                        )
                        # Lock the exact session enrolments before revalidating the roster.
                        locked_enrollment_filters = {
                            "academic_session": assignment.academic_session,
                            "classroom": assignment.classroom,
                            "student_id__in": expected_ids,
                            "status__in": (["active"] if assignment.academic_session.is_current else ["active", "completed"]),
                        }
                        if assignment.academic_session.is_current:
                            locked_enrollment_filters["student__is_active"] = True
                        locked_enrollments = list(StudentEnrollment.objects.select_for_update().filter(
                            **locked_enrollment_filters
                        ).select_related("student", "classroom").order_by("student_id"))
                        current_roster, _ = _score_roster(assignment, term)
                        current_ids = {row.student_id for row in current_roster}
                        if current_ids != expected_ids:
                            raise ValidationError("The class roster or publication state changed. Reload before saving.")

                        # Create missing summary rows, then lock every affected
                        # TermResult in deterministic order. The Admin publication
                        # action uses the same lock protocol.
                        existing_summary_ids = set(TermResult.objects.filter(
                            term=term, student_id__in=expected_ids
                        ).values_list("student_id", flat=True))
                        missing_summaries = [
                            TermResult(student_id=student_id, term=term)
                            for student_id in expected_ids - existing_summary_ids
                        ]
                        if missing_summaries:
                            TermResult.objects.bulk_create(
                                missing_summaries, ignore_conflicts=True, batch_size=500
                            )
                        locked_summaries = list(TermResult.objects.select_for_update().filter(
                            term=term, student_id__in=expected_ids
                        ).order_by("student_id"))
                        published_summary_ids = {
                            row.student_id for row in locked_summaries if row.is_published
                        }
                        existing_entries = {row.student_id: row for row in ResultEntry.objects.select_for_update().filter(
                            term=term, subject=assignment.subject, student_id__in=expected_ids
                        ).order_by("student_id")}
                        enrollment_by_student = {row.student_id: row for row in locked_enrollments}
                        existing_ss3_offerings = {
                            row.enrollment_id: row
                            for row in EnrollmentSubjectOffering.objects.filter(
                                enrollment__in=locked_enrollments,
                                subject=assignment.subject,
                            )
                        } if assignment.classroom.level.lower() == "ss3" else {}
                        changed_entries, audit_events, new_entries, updated_entries, invalidation_events = [], [], [], [], []
                        for form in formset.forms:
                            data = form.cleaned_data
                            ca, exam = data["ca_score"], data["exam_score"]
                            student_id = data["student_id"]
                            entry = existing_entries.get(student_id)
                            if ca is None and exam is None:
                                ca, exam = 0, 0
                            enrollment = enrollment_by_student[student_id]
                            is_ss3 = enrollment.classroom.level.lower() == "ss3"
                            existing_offering = existing_ss3_offerings.get(enrollment.pk) if is_ss3 else None
                            has_score = ca > 0 or exam > 0
                            if is_ss3 and not existing_offering and not has_score:
                                # A blank/0-0 row cannot identify a subject the
                                # student offers. Do not create a false offering.
                                continue
                            if is_ss3 and existing_offering and existing_offering.status != "offered":
                                if not has_score:
                                    continue
                                existing_offering.status = "offered"
                                existing_offering.save(update_fields=["status", "updated_at"])
                            if is_ss3 and not existing_offering:
                                if TermResult.objects.filter(
                                    student_id=student_id, term__session=term.session,
                                    is_published=True,
                                ).exists():
                                    raise ValidationError(
                                        f"Cannot add {assignment.subject.name} to {enrollment.student.full_name}: a result for this session has already been published. Reopen the published result first."
                                    )
                                existing_ss3_offerings[enrollment.pk] = EnrollmentSubjectOffering.objects.create(
                                    enrollment=enrollment, subject=assignment.subject,
                                    status="offered",
                                )
                            if entry is None:
                                if student_id in published_summary_ids:
                                    raise ValidationError(
                                        f"Cannot add a new {assignment.subject.name} result for {enrollment.student.full_name} after publication. Existing scores may be corrected."
                                    )
                                entry = ResultEntry(
                                    student_id=student_id, term=term, subject=assignment.subject,
                                    ca_score=ca, exam_score=exam,
                                )
                                new_entries.append(entry)
                                action, previous_ca, previous_exam = "created", None, None
                            else:
                                previous_ca, previous_exam = entry.ca_score, entry.exam_score
                                if previous_ca == ca and previous_exam == exam:
                                    continue
                                if entry.verified_by_id:
                                    invalidation_events.append(ResultEntryVerificationAudit(
                                        result_entry=entry, actor=request.user, action="invalidated",
                                    ))
                                    entry.verified_by = None
                                    entry.verified_at = None
                                entry.ca_score, entry.exam_score = ca, exam
                                updated_entries.append(entry)
                                action = "updated"
                            changed_entries.append(entry)
                            audit_events.append(ResultEntryAudit(
                                result_entry=entry, actor=request.user, action=action,
                                source=assignment_kind, previous_ca_score=previous_ca,
                                previous_exam_score=previous_exam, new_ca_score=ca,
                                new_exam_score=exam,
                            ))

                        if new_entries:
                            ResultEntry.objects.bulk_create(new_entries, batch_size=500)
                        if updated_entries:
                            ResultEntry.objects.bulk_update(
                                updated_entries,
                                ["ca_score", "exam_score", "verified_by", "verified_at"],
                                batch_size=500,
                            )
                        if invalidation_events:
                            ResultEntryVerificationAudit.objects.bulk_create(
                                invalidation_events, batch_size=500
                            )
                        if audit_events:
                            ResultEntryAudit.objects.bulk_create(audit_events, batch_size=500)
                        if changed_entries:
                            recalculate_term_result_totals_bulk(
                                [enrollment_by_student[row.student_id].student for row in changed_entries],
                                term,
                            )
                            recalculate_positions_for_term(term)
                        saved_count = len(changed_entries)
                    if saved_count:
                        messages.success(request, f"Saved or corrected scores for {saved_count} student(s). Totals, averages and positions were recalculated; existing publication status was preserved.")
                    else:
                        messages.info(request, "No scores were changed. Enter both CA and Exam scores for at least one student.")
                    target = reverse(
                        "staff:teacher_score_entry" if assignment_kind == "teacher" else "staff:admin_score_entry",
                        kwargs={"assignment_id": assignment_id},
                    )
                    return redirect(f"{target}?term_id={term.pk}")
                except (ValidationError, PermissionDenied) as exc:
                    messages.error(request, str(exc))
                except IntegrityError:
                    messages.error(request, "The score save conflicted with a concurrent update or a protected result. No changes were committed; reload and try again.")
        else:
            messages.error(request, "Please correct the score-entry errors below. No scores were saved.")
    else:
        formset = ScoreInputFormSet(initial=initial, prefix="scores")

    rows = [{"enrollment": enrollment, "form": form}
            for enrollment, form in zip(roster, formset.forms)]
    return render(request, "staff/score_entry.html", {
        "assignment": assignment,
        "terms": terms,
        "selected_term": term,
        "rows": rows,
        "formset": formset,
        "published_count": published_count,
        "excluded_count": StudentEnrollment.objects.filter(
    academic_session=assignment.academic_session,
    classroom=assignment.classroom,
    status__in=(
        ["active"]
        if assignment.academic_session.is_current
        else ["active", "completed"]
    ),
    **(
        {"student__is_active": True}
        if assignment.academic_session.is_current
        else {}
    ),
).count() - len(roster),
        "is_admin_entry": assignment_kind == "admin",
    })


@login_required(login_url="staff:teacher_login")
def teacher_score_entry(request, assignment_id):
    if request.user.is_staff or request.user.is_superuser:
        raise PermissionDenied
    return _score_entry_page(request, "teacher", assignment_id)


@login_required(login_url="admin:login")
def admin_score_assignments(request):
    if not _admin_score_entry_allowed(request.user):
        raise PermissionDenied
    if request.method == "POST" and request.POST.get("deactivate_id"):
        assignment = get_object_or_404(
            AdminScoreAssignment, pk=request.POST["deactivate_id"], user=request.user, is_active=True
        )
        assignment.is_active = False
        assignment.save(update_fields=["is_active", "updated_at"])
        messages.success(request, "Your score-entry assignment has been deactivated.")
        return redirect("staff:admin_score_assignments")

    form = AdminSelfAssignmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        assignment = form.save(commit=False)
        assignment.user = request.user
        assignment.full_clean()
        assignment.save()
        messages.success(request, "You have assigned this class and subject to yourself for score entry.")
        return redirect("staff:admin_score_assignments")
    assignments = AdminScoreAssignment.objects.filter(
        user=request.user, is_active=True, 
    ).select_related("academic_session", "classroom", "subject")
    return render(request, "staff/admin_score_assignments.html", {
        "form": form, "assignments": assignments,
    })


@login_required(login_url="admin:login")
def admin_score_entry(request, assignment_id):
    return _score_entry_page(request, "admin", assignment_id)


@login_required
def bulk_teaching_assignments(request):
    """Authorized bulk assignment UI; teachers are limited to their own class-teacher scope."""
    from django.core.exceptions import ValidationError
    from apps.academics.models import Subject
    from apps.results.models import AcademicSession, ClassRoom
    from .models import TeachingAssignment

    user = request.user
    profile = None
    is_manager = bool(
        user.is_active and (
            user.is_superuser or user.is_staff
            or user.has_perm("results.access_student_results")
        )
    )
    if not is_manager:
        profile = _teacher_profile(request)
        allowed_class_ids = set(ClassTeacherAssignment.objects.filter(
            teacher=profile, is_active=True
        ).values_list("classroom_id", flat=True))
        if not allowed_class_ids:
            raise PermissionDenied
    else:
        allowed_class_ids = None

    if request.method == "POST":
        form = BulkTeachingAssignmentForm(request.POST, teacher_profile=profile)
        if form.is_valid():
            teacher = form.cleaned_data["teacher"]
            session = form.cleaned_data["academic_session"]
            classrooms = list(form.cleaned_data["classrooms"])
            if allowed_class_ids is not None:
                session_class_ids = set(ClassTeacherAssignment.objects.filter(
                    teacher=profile, academic_session=session, is_active=True,
                    classroom_id__in=[c.pk for c in classrooms],
                ).values_list("classroom_id", flat=True))
                if session_class_ids != {c.pk for c in classrooms}:
                    raise PermissionDenied
            subjects_by_class = {}
            try:
                for classroom in classrooms:
                    if form.cleaned_data["mode"] == "subject":
                        candidates = [form.cleaned_data["subject"]]
                    else:
                        candidates = Subject.objects.filter(level=classroom.subject_level).order_by("name")
                    valid = []
                    for subject in candidates:
                        probe = TeachingAssignment(
                            teacher=teacher, academic_session=session,
                            classroom=classroom, subject=subject,
                        )
                        try:
                            probe.full_clean(validate_constraints=False)
                        except ValidationError:
                            if form.cleaned_data["mode"] == "subject":
                                raise
                            continue
                        valid.append(subject)
                    if not valid:
                        raise ValidationError(f"No valid offered subjects were found for {classroom.name}.")
                    subjects_by_class[classroom.pk] = valid

                created = 0
                unchanged = 0
                with transaction.atomic():
                    for classroom in classrooms:
                        for subject in subjects_by_class[classroom.pk]:
                            current = TeachingAssignment.objects.select_for_update().filter(
                                academic_session=session, classroom=classroom,
                                subject=subject, is_active=True,
                            ).first()
                            if current:
                                if current.teacher_id != teacher.pk:
                                    raise ValidationError(
                                        f"{classroom.name} — {subject.name} is already assigned to "
                                        f"{current.teacher.full_name}. No assignments were changed."
                                    )
                                unchanged += 1
                                continue
                            TeachingAssignment.objects.create(
                                teacher=teacher, academic_session=session,
                                classroom=classroom, subject=subject, is_active=True,
                            )
                            created += 1
                messages.success(
                    request,
                    f"Bulk assignment complete: {created} created; {unchanged} already assigned to this teacher."
                )
                return redirect("staff:bulk_teaching_assignments")
            except (ValidationError, IntegrityError) as exc:
                message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else (
                    "An assignment conflict occurred. No partial assignments were saved."
                )
                form.add_error(None, message)
    else:
        form = BulkTeachingAssignmentForm(teacher_profile=profile)

    if allowed_class_ids is not None:
        form.fields["classrooms"].queryset = ClassRoom.objects.filter(
            pk__in=allowed_class_ids
        ).order_by("order", "name")
    return render(request, "staff/bulk_teaching_assignments.html", {
        "form": form, "is_manager": is_manager,
    })
