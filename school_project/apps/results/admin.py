import csv

from django.contrib import admin, messages
from django.db import transaction
from django.db.models import F, Prefetch
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone

from . import services
from .models import (
    AdmissionNumberSequence,
    AcademicSession,
    ClassRoom,
    EnrollmentReconciliationIssue,
    EnrollmentSubjectOffering,
    GradeBand,
    PsychomotorRating,
    PsychomotorSkill,
    ResultEntry,
    ResultEntryAudit,
    ResultEntryVerificationAudit,
    SessionResult,
    Student,
    StudentEnrollment,
    Term,
    TermResult,
    PromotionBatch,
    PromotionDecision,
    PromotionDecisionAudit,
)


class EnrollmentSessionFilter(admin.SimpleListFilter):
    title = "academic session"
    parameter_name = "enrollment_session"

    def lookups(self, request, model_admin):
        return AcademicSession.objects.order_by("-start_date").values_list("pk", "label")

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(enrollments__academic_session_id=self.value()).distinct()
        return queryset


class EnrollmentClassFilter(admin.SimpleListFilter):
    title = "enrolled class"
    parameter_name = "enrollment_class"

    def lookups(self, request, model_admin):
        return ClassRoom.objects.order_by("order", "name").values_list("pk", "name")

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        filters = {"enrollments__classroom_id": self.value()}
        session_id = request.GET.get(EnrollmentSessionFilter.parameter_name)
        if session_id:
            filters["enrollments__academic_session_id"] = session_id
        return queryset.filter(**filters).distinct()


class TermEnrollmentClassFilter(admin.SimpleListFilter):
    title = "enrolled class"
    parameter_name = "result_class"

    def lookups(self, request, model_admin):
        return ClassRoom.objects.order_by("order", "name").values_list("pk", "name")

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                student__enrollments__classroom_id=self.value(),
                student__enrollments__academic_session_id=F("term__session_id"),
            ).distinct()
        return queryset


class SessionEnrollmentClassFilter(admin.SimpleListFilter):
    title = "enrolled class"
    parameter_name = "result_class"

    def lookups(self, request, model_admin):
        return ClassRoom.objects.order_by("order", "name").values_list("pk", "name")

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                student__enrollments__classroom_id=self.value(),
                student__enrollments__academic_session_id=F("session_id"),
            ).distinct()
        return queryset


@admin.register(AcademicSession)
class AcademicSessionAdmin(admin.ModelAdmin):
    list_display = ("label", "start_date", "end_date", "is_current")
    list_editable = ("is_current",)


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ("__str__", "is_current", "next_term_begins", "next_term_fees")
    list_filter = ("session", "name")
    list_editable = ("is_current",)


@admin.register(ClassRoom)
class ClassRoomAdmin(admin.ModelAdmin):
    search_fields = ("name",)
    list_display = ("name", "level", "arm", "legacy_class_teacher", "student_count")
    list_filter = ("level",)
    readonly_fields = ("class_teacher",)
    ordering = ("order", "name")

    @admin.display(description="Legacy class teacher (not session-specific)")
    def legacy_class_teacher(self, obj):
        return obj.class_teacher

    def student_count(self, obj):
        session = AcademicSession.objects.filter(is_current=True).first()
        if not session:
            return 0
        return StudentEnrollment.objects.filter(
            academic_session=session,
            classroom=obj,
            status="active",
            student__is_active=True,
        ).count()


class ExportCsvMixin:
    """
    Shared "Export selected as CSV" admin action — used by Student and
    ClassRoom admins. Matches "View and/or Export Combined Population" and
    "View and Export Class-By-Class List" from the original admin panel,
    without needing a separate custom view for each.
    """
    def export_as_csv(self, request, queryset):
        meta = self.model._meta
        field_names = self.csv_fields
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f"attachment; filename={meta.model_name}_export.csv"
        writer = csv.writer(response)
        writer.writerow(field_names)
        for obj in queryset:
            writer.writerow([getattr(obj, field, "") for field in field_names])
        return response

    export_as_csv.short_description = "Export selected as CSV"


def neutralize_csv_formula(value):
    """Prefix formula-leading text with an apostrophe while exporting."""
    if value is None:
        return ""
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@admin.register(Student)
class StudentAdmin(ExportCsvMixin, admin.ModelAdmin):
    list_display = (
        "latest_admission_number", "full_name", "latest_enrollment_class", "gender", "is_active"
    )
    list_filter = (EnrollmentSessionFilter, EnrollmentClassFilter, "gender", "is_active")
    search_fields = ("school_student_id", "enrollments__admission_number", "first_name", "last_name")
    actions = ["export_as_csv"]

    def get_queryset(self, request):
        enrollments = StudentEnrollment.objects.select_related(
            "academic_session", "classroom"
        ).order_by("-academic_session__start_date")
        session_id = request.GET.get(EnrollmentSessionFilter.parameter_name)
        classroom_id = request.GET.get(EnrollmentClassFilter.parameter_name)
        if session_id:
            enrollments = enrollments.filter(academic_session_id=session_id)
        if classroom_id:
            enrollments = enrollments.filter(classroom_id=classroom_id)
        return super().get_queryset(request).prefetch_related(Prefetch(
            "enrollments",
            queryset=enrollments,
            to_attr="admin_enrollments",
        ))

    @admin.display(description="Session Admission Number")
    def latest_admission_number(self, obj):
        enrollments = getattr(obj, "admin_enrollments", [])
        return enrollments[0].admission_number if enrollments else "—"

    @admin.display(description="Session Class")
    def latest_enrollment_class(self, obj):
        enrollments = getattr(obj, "admin_enrollments", [])
        return enrollments[0].classroom if enrollments else "—"

    def export_as_csv(self, request, queryset):
        session_id = request.GET.get(EnrollmentSessionFilter.parameter_name)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = "attachment; filename=student_export.csv"
        writer = csv.writer(response)
        writer.writerow([
            "School Student ID",
            "Academic Session",
            "Admission Number",
            "First Name",
            "Last Name",
            "Class",
            "Gender",
            "Guardian Name",
            "Guardian Phone",
            "Active",
        ])
        for student in queryset:
            enrollments = getattr(student, "admin_enrollments", [])
            enrollment = next(
                (item for item in enrollments if str(item.academic_session_id) == str(session_id)),
                None,
            ) if session_id else (enrollments[0] if enrollments else None)
            writer.writerow([
                neutralize_csv_formula(student.school_student_id),
                neutralize_csv_formula(enrollment.academic_session.label if enrollment else ""),
                neutralize_csv_formula(enrollment.admission_number if enrollment else ""),
                neutralize_csv_formula(student.first_name),
                neutralize_csv_formula(student.last_name),
                neutralize_csv_formula(enrollment.classroom.name if enrollment else ""),
                neutralize_csv_formula(student.gender),
                neutralize_csv_formula(student.guardian_name),
                neutralize_csv_formula(student.guardian_phone),
                neutralize_csv_formula(student.is_active),
            ])
        return response

    export_as_csv.short_description = "Export selected as CSV"


@admin.register(EnrollmentReconciliationIssue)
class EnrollmentReconciliationIssueAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "academic_session",
        "legacy_classroom",
        "legacy_admission_number",
        "is_resolved",
    )
    list_filter = ("academic_session", "is_resolved")
    search_fields = (
        "student__first_name",
        "student__last_name",
        "student__school_student_id",
        "legacy_admission_number",
    )
    readonly_fields = (
        "student",
        "academic_session",
        "legacy_classroom",
        "legacy_admission_number",
        "reason",
        "is_resolved",
        "verified_enrollment",
        "resolved_at",
        "resolved_by",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EnrollmentSubjectOffering)
class EnrollmentSubjectOfferingAdmin(admin.ModelAdmin):
    list_display = ("enrollment", "subject", "status", "updated_at")
    list_filter = ("status", "subject__level", "subject__track")
    search_fields = (
        "enrollment__student__first_name",
        "enrollment__student__last_name",
        "subject__name",
    )
    list_editable = ("status",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.has_perm("results.register_students")

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.has_perm("results.register_students")


@admin.register(AdmissionNumberSequence)
class AdmissionNumberSequenceAdmin(admin.ModelAdmin):
    list_display = ("academic_session", "classroom", "next_number")
    list_filter = ("academic_session", "classroom")
    readonly_fields = ("academic_session", "classroom", "next_number")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentEnrollment)
class StudentEnrollmentAdmin(admin.ModelAdmin):
    list_display = (
        "student_name", "academic_session", "classroom", "admission_number",
        "sequence", "status", "enrollment_type",
    )
    list_filter = ("academic_session", "classroom", "status", "enrollment_type")
    search_fields = (
        "student__first_name", "student__last_name", "student__school_student_id", "admission_number"
    )
    readonly_fields = ("admission_number", "sequence", "created_by", "created_at", "updated_at")

    @admin.display(description="Student")
    def student_name(self, obj):
        return obj.student.full_name

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return self.readonly_fields + ("student", "academic_session", "classroom", "enrollment_type")
        return self.readonly_fields

    def has_add_permission(self, request):
        return request.user.is_superuser or request.user.has_perm("results.register_students")

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.has_perm("results.register_students")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.has_perm("results.register_students")

    def save_model(self, request, obj, form, change):
        if change:
            obj.save(update_fields=["status", "updated_at"])
            return

        enrollment, _ = services.create_student_enrollment(
            obj.student,
            obj.academic_session,
            obj.classroom,
            enrollment_type=obj.enrollment_type,
            created_by=request.user,
        )
        services.reconcile_enrollment_issue(enrollment, resolved_by=request.user)
        services.allocate_enrollment_subjects(enrollment)
        for field in self.model._meta.concrete_fields:
            setattr(obj, field.attname, getattr(enrollment, field.attname))


@admin.register(GradeBand)
class GradeBandAdmin(admin.ModelAdmin):
    list_display = ("grade_code", "min_score", "max_score", "remark", "order")
    list_editable = ("min_score", "max_score", "remark", "order")
    ordering = ("order",)


@admin.register(PsychomotorSkill)
class PsychomotorSkillAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "order")
    list_filter = ("category",)
    list_editable = ("order",)


@admin.register(PsychomotorRating)
class PsychomotorRatingAdmin(admin.ModelAdmin):
    list_display = ("student_name", "session_admission_number", "term", "skill", "rating")
    list_filter = ("term", TermEnrollmentClassFilter, "skill__category")
    search_fields = ("student__school_student_id", "student__first_name", "student__last_name")

    @admin.display(description="Student")
    def student_name(self, obj):
        return obj.student.full_name

    @admin.display(description="Session Admission Number")
    def session_admission_number(self, obj):
        return obj.student.enrollments.filter(
            academic_session_id=obj.term.session_id
        ).values_list("admission_number", flat=True).first() or "—"


@admin.register(ResultEntry)
class ResultEntryAdmin(admin.ModelAdmin):
    change_list_template = "admin/results_tools_link.html"
    list_display = (
        "student_name", "session_admission_number", "subject", "term",
        "ca_score", "exam_score", "total_display", "grade_display", "verified_by", "verified_at",
    )
    list_filter = ("term", "subject", TermEnrollmentClassFilter)
    search_fields = (
        "student__school_student_id", "student__enrollments__admission_number",
        "student__first_name", "student__last_name",
    )
    autocomplete_fields = ["student", "subject"]

    def has_add_permission(self, request):
        # Online score entry is the sole supported write path so actor/source
        # audit events cannot be bypassed through the Django admin form.
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Student")
    def student_name(self, obj):
        return obj.student.full_name

    @admin.display(description="Session Admission Number")
    def session_admission_number(self, obj):
        return obj.student.enrollments.filter(
            academic_session_id=obj.term.session_id
        ).values_list("admission_number", flat=True).first() or "—"

    def total_display(self, obj):
        return obj.total_score
    total_display.short_description = "Total"

    def grade_display(self, obj):
        return f"{obj.grade_code} — {obj.remark}"
    grade_display.short_description = "Grade"


@admin.register(TermResult)
class TermResultAdmin(admin.ModelAdmin):
    readonly_fields = ("is_published", "approved_by", "approved_at")
    change_list_template = "admin/results_tools_link.html"
    list_display = (
        "student_name", "session_admission_number", "term", "average",
        "position_in_class", "verification_status", "is_published", "approved_by", "approved_at", "is_blocked", "print_link",
    )
    list_filter = ("term", TermEnrollmentClassFilter, "is_published", "is_blocked")
    search_fields = (
        "student__school_student_id", "student__enrollments__admission_number",
        "student__first_name", "student__last_name",
    )
    list_editable = ("is_blocked",)
    actions = ["publish_results", "unpublish_results", "recalculate_summary", "recalculate_positions"]

    def _can_approve_results(self, request):
        user = request.user
        if not user.is_authenticated or not user.is_active:
            return False
        return user.is_superuser or (
            user.has_perm("results.approve_term_results")
            and user.has_perm("results.change_termresult")
        )

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not self._can_approve_results(request):
            actions.pop("publish_results", None)
            actions.pop("unpublish_results", None)
        return actions

    def _deny_approval_action(self, request):
        if self._can_approve_results(request):
            return False
        self.message_user(
            request,
            "You do not have permission to approve or publish term results.",
            messages.ERROR,
        )
        return True

    @admin.display(description="Student")
    def student_name(self, obj):
        return obj.student.full_name

    @admin.display(description="Session Admission Number")
    def session_admission_number(self, obj):
        return obj.student.enrollments.filter(
            academic_session_id=obj.term.session_id
        ).values_list("admission_number", flat=True).first() or "—"

    @admin.display(description="Verification status")
    def verification_status(self, obj):
        ready, missing = services.result_verification_readiness(obj.student, obj.term)
        if ready:
            return "All sat subjects verified"
        return f"{len(missing)} pending / missing"

    def print_link(self, obj):
        url = reverse("results:staff_result_print", args=[obj.student_id, obj.term_id])
        return format_html('<a href="{}" target="_blank">Print &rarr;</a>', url)
    print_link.short_description = "Print"

    @transaction.atomic
    def publish_results(self, request, queryset):
        if self._deny_approval_action(request):
            return
        # Keep the same summary-row lock order as online score entry.
        locked = list(queryset.select_for_update().select_related("student", "term").order_by("pk"))
        published = 0
        incomplete_count = 0
        unverified_count = 0
        no_scores_count = 0
        for row in locked:
            if row.is_published:
                continue
            ready, missing_subjects = services.result_verification_readiness(row.student, row.term)
            if not ready:
                if missing_subjects == ["No examination scores recorded for this student."]:
                    no_scores_count += 1
                else:
                    unverified_count += 1
                continue
            if row.is_incomplete:
                incomplete_count += 1
                continue
            row.is_published = True
            row.approved_by = request.user
            row.approved_at = timezone.now()
            row.save(update_fields=["is_published", "approved_by", "approved_at", "generated_at"])
            published += 1
        message = f"Approved and published {published} result(s)."
        if incomplete_count:
            message += f" {incomplete_count} incomplete result(s) were blocked."
        if unverified_count:
            message += f" {unverified_count} result(s) were blocked because one or more sat subject scores are not verified."
        if no_scores_count:
            message += f" {no_scores_count} result(s) were blocked: No examination scores recorded for this student."
        self.message_user(
            request, message,
            messages.WARNING if incomplete_count or unverified_count or no_scores_count else messages.SUCCESS,
        )
    publish_results.short_description = "Approve and publish selected verified results"

    @transaction.atomic
    def unpublish_results(self, request, queryset):
        if self._deny_approval_action(request):
            return
        locked = list(queryset.select_for_update().order_by("pk"))
        updated = 0
        for row in locked:
            if row.is_published:
                row.is_published = False
                row.approved_by = None
                row.approved_at = None
                row.save(update_fields=["is_published", "approved_by", "approved_at", "generated_at"])
                updated += 1
        self.message_user(request, f"Unpublished {updated} result(s) and cleared their approval metadata.", messages.SUCCESS)
    unpublish_results.short_description = "Unpublish selected results"

    def recalculate_summary(self, request, queryset):
        """Recomputes overall_total/average from each selected student's ResultEntry rows."""
        count = 0
        for term_result in queryset:
            services.recalculate_term_result_totals(term_result.student, term_result.term)
            count += 1
        self.message_user(request, f"Recalculated totals for {count} result(s).", messages.SUCCESS)
    recalculate_summary.short_description = "Recalculate totals from result entries"

    def recalculate_positions(self, request, queryset):
        """
        Recalculates per-subject positions/class-averages and per-class
        overall position for every TERM represented in the selection —
        this ranks the WHOLE class, not just the rows you selected, since
        a position only makes sense relative to all of a student's
        classmates.
        """
        terms = {tr.term for tr in queryset}
        total_entries, total_term_results = 0, 0
        for term in terms:
            entries, term_results = services.recalculate_positions_for_term(term)
            total_entries += entries
            total_term_results += term_results
        self.message_user(
            request,
            f"Recalculated positions across {len(terms)} term(s): "
            f"{total_entries} subject entries, {total_term_results} student summaries.",
            messages.SUCCESS,
        )
    recalculate_positions.short_description = "Recalculate positions & class averages (whole class)"

@admin.register(SessionResult)
class SessionResultAdmin(admin.ModelAdmin):
    change_list_template = "admin/results_tools_link.html"
    list_display = (
        "student_name", "session_admission_number", "session",
        "cumulative_total", "session_average", "overall_position",
        "promotion_status", "is_published",
    )
    list_filter = ("session", SessionEnrollmentClassFilter, "promotion_status", "is_published")
    search_fields = (
        "student__school_student_id", "student__enrollments__admission_number",
        "student__first_name", "student__last_name",
    )
    list_editable = ("is_published",)
    actions = ["publish_session_results", "unpublish_session_results"]

    @admin.display(description="Student")
    def student_name(self, obj):
        return obj.student.full_name

    @admin.display(description="Session Admission Number")
    def session_admission_number(self, obj):
        return obj.student.enrollments.filter(
            academic_session=obj.session
        ).values_list("admission_number", flat=True).first() or "—"

    def publish_session_results(self, request, queryset):
        updated = queryset.update(is_published=True)
        self.message_user(request, f"Published {updated} session result(s).", messages.SUCCESS)
    publish_session_results.short_description = "Publish selected session results"

    def unpublish_session_results(self, request, queryset):
        updated = queryset.update(is_published=False)
        self.message_user(request, f"Unpublished {updated} session result(s).", messages.SUCCESS)
    unpublish_session_results.short_description = "Unpublish selected session results"


@admin.register(PromotionBatch)
class PromotionBatchAdmin(admin.ModelAdmin):
    list_display = ("id", "source_session", "source_classroom", "destination_session", "status", "total_students", "attention_count", "created_at", "confirmed_at")
    list_filter = ("status", "source_session", "destination_session")
    readonly_fields = ("preview_digest", "created_by", "confirmed_by", "created_at", "confirmed_at")
    actions = []

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PromotionDecision)
class PromotionDecisionAdmin(admin.ModelAdmin):
    list_display = ("student", "batch", "original_outcome", "final_outcome", "session_average", "destination_classroom", "is_overridden")
    list_filter = ("final_outcome", "is_overridden", "requires_attention")
    search_fields = ("student__first_name", "student__last_name", "student__school_student_id", "source_admission_number")
    readonly_fields = ("batch", "student", "source_enrollment", "source_admission_number", "first_term_total", "second_term_total", "third_term_total", "cumulative_total", "session_average", "original_outcome", "snapshot_digest", "destination_enrollment", "destination_admission_number", "decided_by", "decided_at")
    actions = []

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PromotionDecisionAudit)
class PromotionDecisionAuditAdmin(admin.ModelAdmin):
    list_display = ("decision", "previous_outcome", "new_outcome", "previous_destination", "new_destination", "actor", "created_at")
    list_filter = ("new_outcome", "created_at")
    search_fields = ("decision__student__first_name", "decision__student__last_name", "reason", "actor__username")
    readonly_fields = ("decision", "previous_outcome", "new_outcome", "previous_destination", "new_destination", "reason", "actor", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ResultEntryAudit)
class ResultEntryAuditAdmin(admin.ModelAdmin):
    list_display = ("result_entry", "actor", "source", "action", "previous_ca_score", "previous_exam_score", "new_ca_score", "new_exam_score", "created_at")
    list_filter = ("source", "action", "created_at")
    search_fields = ("actor__username", "result_entry__student__first_name", "result_entry__student__last_name", "result_entry__subject__name")
    readonly_fields = ("result_entry", "actor", "action", "source", "previous_ca_score", "previous_exam_score", "new_ca_score", "new_exam_score", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ResultEntryVerificationAudit)
class ResultEntryVerificationAuditAdmin(admin.ModelAdmin):
    list_display = ("result_entry", "action", "actor", "created_at")
    list_filter = ("action", "created_at")
    search_fields = (
        "actor__username",
        "result_entry__student__first_name",
        "result_entry__student__last_name",
        "result_entry__subject__name",
    )
    readonly_fields = ("result_entry", "action", "actor", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False