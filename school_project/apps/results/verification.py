"""Phase 6 subject-score verification workflow.

Teachers may verify only subjects assigned to them for the student's
session-specific classroom. IT staff may verify any entered subject score.
"""
from functools import wraps

from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.staff.models import StaffMember, TeachingAssignment
from .models import (
    EnrollmentSubjectOffering,
    ResultEntry,
    ResultEntryVerificationAudit,
    StudentEnrollment,
    Term,
    TermResult,
)

IT_STAFF_PERMISSION = "results.access_student_results"


def _is_it_staff(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and user.groups.filter(name="IT Staff").exists()
        and user.has_perm(IT_STAFF_PERMISSION)
    )


def _teacher_profile(user):
    if not user.is_authenticated or not user.is_active or user.is_staff or user.is_superuser:
        return None
    if not user.groups.filter(name="Teachers").exists():
        return None
    return StaffMember.objects.filter(user=user, category="teaching").first()


def _verification_access(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("results:verification_login")
        if not _is_it_staff(request.user) and _teacher_profile(request.user) is None:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return wrapped


def verification_login(request):
    if request.user.is_authenticated:
        return redirect("results:verification_dashboard")
    return render(request, "results/staff/verification_login.html")


def _teacher_can_verify(user, entry):
    profile = _teacher_profile(user)
    if profile is None:
        return False
    enrollment = StudentEnrollment.objects.filter(
        student_id=entry.student_id,
        academic_session_id=entry.term.session_id,
    ).first()
    if enrollment is None:
        return False
    return TeachingAssignment.objects.filter(
        teacher=profile,
        academic_session_id=entry.term.session_id,
        classroom_id=enrollment.classroom_id,
        subject_id=entry.subject_id,
        is_active=True,
    ).exists()


@_verification_access
def verification_dashboard(request):
    is_it_staff = _is_it_staff(request.user)
    teacher = None if is_it_staff else _teacher_profile(request.user)
    terms = Term.objects.select_related("session").order_by("-session__start_date", "name")
    selected_term_id = request.GET.get("term", "")
    selected_term = terms.filter(pk=selected_term_id).first() if selected_term_id.isdigit() else (
        terms.filter(is_current=True).first() or terms.first()
    )
    entries = ResultEntry.objects.none()
    classrooms = []
    subjects = []
    published_student_ids = set()
    if selected_term:
        published_student_ids = set(TermResult.objects.filter(
            term=selected_term, is_published=True
        ).values_list("student_id", flat=True))
        from django.db.models import Q
        entries = ResultEntry.objects.filter(term=selected_term).filter(
            Q(ca_score__gt=0) | Q(exam_score__gt=0)
        ).select_related(
            "student", "subject", "verified_by"
        ).order_by("student__last_name", "student__first_name", "subject__name")
        if is_it_staff:
            classroom_id = request.GET.get("classroom")
            subject_id = request.GET.get("subject")
            if classroom_id and classroom_id.isdigit():
                entries = entries.filter(
                    student__enrollments__academic_session=selected_term.session,
                    student__enrollments__classroom_id=classroom_id,
                )
            if subject_id and subject_id.isdigit():
                entries = entries.filter(subject_id=subject_id)
            classrooms = list(
                StudentEnrollment.objects.filter(
                    academic_session=selected_term.session
                ).values_list("classroom_id", "classroom__name").distinct().order_by("classroom__name")
            )
            subjects = list(
                entries.order_by("subject__name").values_list("subject_id", "subject__name").distinct()
            )
        else:
            assignments = TeachingAssignment.objects.filter(
                teacher=teacher,
                academic_session=selected_term.session,
                is_active=True,
            ).values_list("classroom_id", "subject_id")
            from django.db.models import Q
            allowed_scope = Q(pk__in=[])
            for classroom_id, subject_id in assignments:
                allowed_scope |= Q(
                    subject_id=subject_id,
                    student__enrollments__academic_session=selected_term.session,
                    student__enrollments__classroom_id=classroom_id,
                )
            entries = entries.filter(allowed_scope)
    entries_page = Paginator(entries, 100).get_page(request.GET.get("page"))
    return render(request, "results/staff/verification_dashboard.html", {
        "terms": terms,
        "selected_term": selected_term,
        "entries": entries_page,
        "entries_page": entries_page,
        "is_it_staff": is_it_staff,
        "classrooms": classrooms,
        "subjects": subjects,
        "published_student_ids": published_student_ids,
        "selected_classroom": request.GET.get("classroom", ""),
        "selected_subject": request.GET.get("subject", ""),
    })


@_verification_access
@transaction.atomic
def verify_result_entry(request, entry_id):
    if request.method != "POST":
        raise PermissionDenied
    entry_scope = ResultEntry.objects.filter(pk=entry_id).values(
        "student_id", "term_id"
    ).first()
    if entry_scope is None:
        from django.http import Http404
        raise Http404
    # Lock the summary first, matching score-entry and publication lock order.
    summary = TermResult.objects.select_for_update().filter(
        student_id=entry_scope["student_id"],
        term_id=entry_scope["term_id"],
    ).first()
    if summary and summary.is_published:
        messages.error(request, "This result has already been published and cannot be re-verified.")
        return redirect(f"{reverse('results:verification_dashboard')}?term={entry_scope['term_id']}")
    entry = get_object_or_404(
        ResultEntry.objects.select_for_update().select_related("term", "subject", "student"),
        pk=entry_id,
    )
    if not _is_it_staff(request.user) and not _teacher_can_verify(request.user, entry):
        raise PermissionDenied
    enrollment = StudentEnrollment.objects.filter(
        student_id=entry.student_id,
        academic_session_id=entry.term.session_id,
    ).first()
    if enrollment is None:
        messages.error(request, "No session-specific student enrolment was found; verification is blocked.")
        return redirect(f"{reverse('results:verification_dashboard')}?term={entry.term_id}")
    offerings_exist = EnrollmentSubjectOffering.objects.filter(enrollment=enrollment).exists()
    if offerings_exist and not EnrollmentSubjectOffering.objects.filter(
        enrollment=enrollment, subject_id=entry.subject_id, status="offered"
    ).exists():
        messages.error(request, "This subject is not marked Offered for the student's selected session.")
        return redirect(f"{reverse('results:verification_dashboard')}?term={entry.term_id}")
    if not ((entry.ca_score or 0) > 0 or (entry.exam_score or 0) > 0):
        messages.error(
            request,
            "This subject is marked NOT SAT because both CA and Examination scores are blank or zero.",
        )
        return redirect(f"{reverse('results:verification_dashboard')}?term={entry.term_id}")
    if entry.verified_at and entry.verified_by_id:
        messages.info(request, "This subject score has already been verified.")
    else:
        entry.verified_by = request.user
        entry.verified_at = timezone.now()
        entry.save(update_fields=["verified_by", "verified_at"])
        ResultEntryVerificationAudit.objects.create(
            result_entry=entry, actor=request.user, action="verified"
        )
        messages.success(request, f"{entry.subject.name} score verified for {entry.student.full_name}.")
    return redirect(f"{reverse('results:verification_dashboard')}?term={entry.term_id}")
