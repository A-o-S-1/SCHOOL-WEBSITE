from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    AcademicSession, ClassRoom, PromotionBatch, PromotionDecision,
    SessionResult, Student, StudentEnrollment, Term, TermResult,
)
from .services import create_student_enrollment, allocate_enrollments_subjects_bulk

PROMOTION_PASS_MARK = Decimal("500")
TRIAL_PASS_MARK = Decimal("430")
TERM_NAMES = ("first", "second", "third")


def _progression_classroom(source_classroom):
    level = source_classroom.level.lower()
    arm = source_classroom.arm.strip().upper()
    progression = {
        "jss1": "jss2", "jss2": "jss3", "ss1": "ss2", "ss2": "ss3",
    }
    if level == "jss3":
        return None, "JSS 3 promotion requires an administrator to select SS 1 Science A or Humanities B."
    if level == "ss3":
        return None, "SS 3 is the final class; an administrator must record graduation or another outcome."
    target_level = progression.get(level)
    if not target_level:
        return None, "Unsupported source class level."
    target = ClassRoom.objects.filter(level=target_level, arm=arm).first()
    if target is None:
        return None, f"Destination class {target_level.upper()} {arm} does not exist."
    if target_level.startswith("ss") and arm == "C":
        return None, "Senior Secondary arm C is not configured."
    return target, ""


def _term_snapshot(student, session, classroom=None):
    terms = {term.name: term for term in Term.objects.filter(session=session)}
    snapshot = {
        "student": student.pk,
        "session": session.pk,
        "session_label": session.label,
        "session_start": session.start_date.isoformat(),
        "session_end": session.end_date.isoformat(),
        "active": bool(student.is_active),
        "classroom": ({
            "pk": classroom.pk, "name": classroom.name,
            "level": classroom.level, "arm": classroom.arm.strip().upper(),
        } if classroom else None),
        "terms": [],
    }
    totals = []
    reason = ""
    if set(terms) != set(TERM_NAMES):
        reason = "The source session must contain First, Second and Third Term."
    else:
        for name in TERM_NAMES:
            term = terms[name]
            result = TermResult.objects.filter(student=student, term=term).first()
            snapshot_row = {"term": term.pk, "result": result.pk if result else None}
            if result is None:
                snapshot_row.update({"total": None, "published": False, "blocked": False, "incomplete": True, "generated_at": None})
                if not reason:
                    reason = f"{name.title()} Term result is missing."
            else:
                snapshot_row.update({
                    "total": str(result.overall_total) if result.overall_total is not None else None,
                    "published": result.is_published,
                    "blocked": result.is_blocked,
                    "incomplete": result.is_incomplete,
                    "generated_at": result.generated_at.isoformat() if result.generated_at else None,
                })
                if not reason and not result.is_published:
                    reason = f"{name.title()} Term result is not published."
                elif not reason and (result.is_incomplete or result.overall_total is None):
                    reason = f"{name.title()} Term result is incomplete."
                # is_blocked is a print/access hold, not a score-validity flag.
                if result.is_published and not result.is_incomplete and result.overall_total is not None:
                    totals.append(Decimal(result.overall_total))
            snapshot["terms"].append(snapshot_row)
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    if reason:
        return None, digest, reason
    if len(totals) != 3:
        return None, digest, "One or more term results are incomplete."
    cumulative = sum(totals, Decimal("0.0"))
    # Classify using the unrounded arithmetic mean. Persist two decimal places
    # so a value such as 429.9667 is not displayed as 430.0 while classified
    # below the 430 threshold.
    average = cumulative / Decimal("3")
    return (totals, cumulative, average), digest, ""


def _calculate_outcome(average):
    if average >= PROMOTION_PASS_MARK:
        return "promoted"
    if average >= TRIAL_PASS_MARK:
        return "promoted_on_trial"
    return "repeat"


def create_promotion_preview(*, source_session, source_classroom, destination_session, user):
    if source_session.pk == destination_session.pk:
        raise ValidationError("Source and destination sessions must be different.")
    if destination_session.start_date <= source_session.end_date:
        raise ValidationError("Destination session must start after the completed source session ends.")
    if not Term.objects.filter(session=destination_session, name__in=TERM_NAMES).count() == 3:
        raise ValidationError("Destination session must have First, Second and Third Term configured.")
    enrollments = list(StudentEnrollment.objects.filter(
        academic_session=source_session,
        classroom=source_classroom,
        status="active",
    ).select_related("student", "classroom").order_by("student_id"))
    if not enrollments:
        raise ValidationError("There are no active student enrollments in the selected source class.")

    with transaction.atomic():
        batch = PromotionBatch.objects.create(
            source_session=source_session,
            source_classroom=source_classroom,
            destination_session=destination_session,
            created_by=user,
            expires_at=timezone.now() + timedelta(hours=2),
            total_students=len(enrollments),
        )
        decisions = []
        for enrollment in enrollments:
            student = enrollment.student
            result_data, digest, attention_reason = _term_snapshot(student, source_session, enrollment.classroom)
            original = "attention"
            final = "attention"
            first = second = third = cumulative = average = None
            destination = None
            if result_data:
                totals, cumulative, average = result_data
                first, second, third = totals
                original = _calculate_outcome(average)
                final = original
                if not student.is_active:
                    final = "attention"
                    attention_reason = "Student record is inactive; administrator review is required."
                elif original == "repeat":
                    destination = source_classroom
                else:
                    destination, attention_reason = _progression_classroom(source_classroom)
                    if destination is None:
                        final = "attention"
            decision = PromotionDecision(
                batch=batch,
                student=student,
                source_enrollment=enrollment,
                source_admission_number=enrollment.admission_number,
                first_term_total=first,
                second_term_total=second,
                third_term_total=third,
                cumulative_total=cumulative,
                session_average=average.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if average is not None else None,
                original_outcome=original,
                final_outcome=final,
                requires_attention=(final == "attention"),
                attention_reason=attention_reason,
                destination_classroom=destination,
                snapshot_digest=digest or "",
            )
            decisions.append(decision)
        PromotionDecision.objects.bulk_create(decisions)
        batch.preview_digest = hashlib.sha256("|".join(
            f"{item.student_id}:{item.snapshot_digest}:{item.original_outcome}:{item.destination_classroom_id or ''}"
            for item in decisions
        ).encode()).hexdigest()
        batch.attention_count = sum(1 for item in decisions if item.requires_attention)
        batch.promoted_count = sum(1 for item in decisions if item.final_outcome == "promoted")
        batch.trial_count = sum(1 for item in decisions if item.final_outcome == "promoted_on_trial")
        batch.repeat_count = sum(1 for item in decisions if item.final_outcome == "repeat")
        batch.save(update_fields=["attention_count", "promoted_count", "trial_count", "repeat_count"])
    return batch


def refresh_promotion_counts(batch):
    from django.db.models import Count
    counts = {key: 0 for key in ("promoted", "promoted_on_trial", "repeat", "withdrawn", "transferred", "graduated", "attention")}
    for row in batch.decisions.values("final_outcome").annotate(total=Count("pk")):
        counts[row["final_outcome"]] = row["total"]
    batch.promoted_count = counts["promoted"]
    batch.trial_count = counts["promoted_on_trial"]
    batch.repeat_count = counts["repeat"]
    batch.withdrawn_count = counts["withdrawn"]
    batch.transferred_count = counts["transferred"]
    batch.graduated_count = counts["graduated"]
    batch.attention_count = counts["attention"]
    batch.save(update_fields=["promoted_count", "trial_count", "repeat_count", "withdrawn_count", "transferred_count", "graduated_count", "attention_count"])


def _validate_destination_for_decision(source_classroom, outcome, destination_classroom):
    if outcome not in {"promoted", "promoted_on_trial", "repeat"}:
        return destination_classroom is None
    if destination_classroom is None:
        return False
    if outcome == "repeat":
        return destination_classroom.pk == source_classroom.pk
    source_level = source_classroom.level.lower()
    source_arm = source_classroom.arm.strip().upper()
    destination_level = destination_classroom.level.lower()
    destination_arm = destination_classroom.arm.strip().upper()
    if source_level == "jss3":
        return destination_level == "ss1" and destination_arm in {"A", "B"}
    if source_level == "ss3":
        return False
    expected = {"jss1": "jss2", "jss2": "jss3", "ss1": "ss2", "ss2": "ss3"}.get(source_level)
    if not expected or destination_level != expected or destination_arm != source_arm:
        return False
    return not (destination_level.startswith("ss") and destination_arm == "C")


@transaction.atomic
def confirm_promotion_batch(*, batch_id, user):
    batch = PromotionBatch.objects.select_for_update().select_related(
        "source_session", "source_classroom", "destination_session"
    ).get(pk=batch_id)
    # Shared lock with all supported enrollment-creation paths. This prevents
    # a new source-class enrolment appearing after the roster is revalidated.
    AcademicSession.objects.select_for_update().get(pk=batch.source_session_id)
    ClassRoom.objects.select_for_update().get(pk=batch.source_classroom_id)
    if batch.status != "preview":
        raise ValidationError("This promotion batch is no longer awaiting confirmation.")
    if batch.expires_at <= timezone.now():
        raise ValidationError("This promotion preview has expired. Create a new preview.")
    if batch.destination_session.start_date <= batch.source_session.end_date or Term.objects.filter(session=batch.destination_session, name__in=TERM_NAMES).count() != 3:
        raise ValidationError("The destination academic session is no longer valid or does not have all three terms configured.")
    decisions = list(batch.decisions.select_related(
        "student", "source_enrollment", "destination_classroom"
    ).order_by("student_id"))
    if not decisions:
        raise ValidationError("This promotion batch contains no student decisions.")
    if any(item.requires_attention or item.final_outcome == "attention" for item in decisions):
        raise ValidationError("Resolve every student requiring attention before confirming this batch.")

    # Re-query the entire source roster after acquiring the shared class lock.
    # A student added since preview invalidates the whole batch; never silently
    # omit that student from a successful bulk promotion.
    current_source_rows = list(StudentEnrollment.objects.select_for_update().filter(
        academic_session=batch.source_session,
        classroom=batch.source_classroom,
        status="active",
    ).order_by("student_id", "pk"))
    decision_source_ids = {item.source_enrollment_id for item in decisions}
    current_source_ids = {row.pk for row in current_source_rows}
    if current_source_ids != decision_source_ids:
        raise ValidationError(
            "The active source-class roster changed after preview. Create a fresh promotion preview before confirming."
        )

    # Lock students and source enrollments in deterministic order to reduce deadlock risk.
    student_ids = [item.student_id for item in decisions]
    students = {student.pk: student for student in Student.objects.select_for_update().filter(pk__in=student_ids).order_by("pk")}
    locked_sources = {row.pk: row for row in StudentEnrollment.objects.select_for_update().filter(
        pk__in=[item.source_enrollment_id for item in decisions]
    ).order_by("student_id")}
    for item in decisions:
        student = students.get(item.student_id)
        locked_source = locked_sources.get(item.source_enrollment_id)
        if student is None:
            raise ValidationError(f"{item.student.full_name}: student record no longer exists.")
        if locked_source is None or locked_source.academic_session_id != batch.source_session_id or locked_source.classroom_id != batch.source_classroom_id or locked_source.status != "active" or locked_source.admission_number != item.source_admission_number:
            raise ValidationError(f"{item.student.full_name}: source enrollment has changed since preview.")
        result_data, digest, reason = _term_snapshot(student, batch.source_session, batch.source_classroom)
        if digest != item.snapshot_digest:
            raise ValidationError(f"{item.student.full_name}: source result or enrolment context changed since preview ({reason or 'snapshot mismatch'}). Create a new preview.")
        if item.final_outcome in {"promoted", "promoted_on_trial", "repeat"}:
            if not student.is_active:
                raise ValidationError(f"{item.student.full_name}: student is no longer active.")
            if not result_data and not (item.is_overridden and item.override_reason.strip()):
                raise ValidationError(f"{item.student.full_name}: complete published term results are required unless an authorised manual override is recorded ({reason}).")
        if item.final_outcome == "graduated" and batch.source_classroom.level.lower() != "ss3":
            raise ValidationError(f"{item.student.full_name}: graduation is only valid for SS 3 students.")
        if item.final_outcome in {"promoted", "promoted_on_trial", "repeat"} and not item.destination_classroom_id:
            raise ValidationError(f"{item.student.full_name}: choose a destination class before confirmation.")
        if not _validate_destination_for_decision(batch.source_classroom, item.final_outcome, item.destination_classroom):
            raise ValidationError(f"{item.student.full_name}: destination class no longer matches the approved class progression for this outcome.")

    created_enrollments = []
    try:
        # Keep the legacy annual-result record in sync with the approved
        # promotion calculation. It remains unpublished until an administrator
        # explicitly publishes it through the existing annual-result workflow.
        for item in decisions:
            if item.first_term_total is None or item.second_term_total is None or item.third_term_total is None:
                continue
            annual, _ = SessionResult.objects.select_for_update().get_or_create(
                student_id=item.student_id, session=batch.source_session
            )
            expected = {
                "first_term_total": item.first_term_total,
                "second_term_total": item.second_term_total,
                "third_term_total": item.third_term_total,
                "cumulative_total": item.cumulative_total,
                "session_average": item.session_average.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP),
                "promotion_status": (
                    item.final_outcome
                    if item.final_outcome in {"promoted", "promoted_on_trial", "repeat"}
                    else ""
                ),
            }
            if annual.is_published:
                if any(getattr(annual, field) != value for field, value in expected.items()):
                    raise ValidationError(
                        f"{item.student.full_name}: the published annual result differs from this promotion decision. Resolve the discrepancy before confirmation."
                    )
            else:
                for field, value in expected.items():
                    setattr(annual, field, value)
                annual.save(update_fields=[*expected.keys(), "updated_at"])

        for item in decisions:
            if item.final_outcome not in {"promoted", "promoted_on_trial", "repeat"}:
                continue
            enrollment_type = "repeating" if item.final_outcome == "repeat" else "promoted"
            new_enrollment, created = create_student_enrollment(
                item.student,
                batch.destination_session,
                item.destination_classroom,
                enrollment_type=enrollment_type,
                created_by=user,
            )
            if not created:
                raise ValidationError(f"{item.student.full_name} already has a destination-session enrollment.")
            created_enrollments.append(new_enrollment)
            item.destination_enrollment = new_enrollment
            item.destination_admission_number = new_enrollment.admission_number
            item.save(update_fields=["destination_enrollment", "destination_admission_number"])
        # Allocate per-class in batches, preserving any existing offering rows (new enrollments should have none).
        by_class = {}
        for enrollment in created_enrollments:
            by_class.setdefault(enrollment.classroom_id, []).append(enrollment)
        for class_id in sorted(by_class):
            class_enrollments = by_class[class_id]
            classroom = class_enrollments[0].classroom
            allocate_enrollments_subjects_bulk(class_enrollments, classroom)
    except IntegrityError as exc:
        raise ValidationError("Promotion could not be completed because an enrollment or admission-number conflict occurred. No changes were committed.") from exc

    batch.status = "confirmed"
    batch.confirmed_by = user
    batch.confirmed_at = timezone.now()
    batch.save(update_fields=["status", "confirmed_by", "confirmed_at"])
    refresh_promotion_counts(batch)
    return batch
