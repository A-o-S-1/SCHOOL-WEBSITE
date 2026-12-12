"""
Shared result-calculation logic.

Pulled into its own module because it is called from result administration
and the `recalculate_positions` management command. Keeping the ranking rules in
one place means a future change to how ties are handled, for example,
only has to happen once.
"""
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    AdmissionNumberSequence,
    AcademicSession,
    ClassRoom,
    EnrollmentSubjectOffering,
    ResultEntry,
    Student,
    StudentEnrollment,
    TermResult,
)


def normalize_subject_text(text):
    """Strip periods/slashes/ampersands and collapse whitespace, for
    loose matching between a workbook's abbreviated column headers
    (e.g. 'AGRIC. SCI.') and the canonical Subject.name in the database."""
    text = (text or "").upper()
    text = re.sub(r"[.\-/&]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# Known abbreviations used in the school's actual scoresheet column headers,
# mapped to the canonical Subject.name. Extend this if a future workbook
# uses a header we haven't seen yet — the importer reports any header it
# can't resolve rather than silently guessing.
SUBJECT_HEADER_ALIASES = {
    "ENGLISH STUDIES": "English Studies",
    "MATHEMATICS": "Mathematics",
    "INTERMEDIATE SCI": "Intermediate Science",
    "DIGITAL TECH": "Digital Technologies",  # per-level lookup below resolves junior vs senior
    "AGRIC SCI": "Agricultural Science",
    "TECH DRAWING": "Technical Drawing",
    "BUSINESS STD": "Business Studies",
    "P H E": "P.H.E",
    "SOS CIT STD": "Social and Citizenship Studies",
    "C R S": "C.R.S",
    "HOME ECONS": "Home Economics",
    "LITERATURE": "Literature-in-English",  # junior; senior workbooks use 'Literature' directly
    "C C A": "C.C.A",
    "HISTORY": "History",
    "CITIZENSHIP HERITAGE STUDIES": "Citizenship & Heritage Studies",
    "HEALTH SCIENCE": "Health Science",
    "LIVESTOCK FARMING": "Livestock Farming",
    "FINANCIAL ACCOUNTING": "Financial Accounting",
    "COMMERCE": "Commerce",
    "GEOGRAPHY": "Geography",
    "GOVERNMENT": "Government",
    "ECONOMICS": "Economics",
    "PHYSICS": "Physics",
    "CHEMISTRY": "Chemistry",
    "BIOLOGY": "Biology",
}


JUNIOR_PHASE2_SUBJECTS = [
    "Agricultural Science",
    "Basic Technology",
    "Business Studies",
    "C.C.A",
    "C.R.S",
    "Catholic Social Teaching",
    "Digital Technologies",
    "English Studies",
    "History",
    "Home Economics",
    "Intermediate Science",
    "Literature-in-English",
    "Mathematics",
    "P.H.E",
    "Citizenship & Social Studies",
    "Technical Drawing",
]

SCIENCE_PHASE2_SUBJECTS = [
    "English Studies",
    "Mathematics",
    "Biology",
    "Chemistry",
    "Physics",
    "Agricultural Science",
    "Digital Technology",
    "Citizenship & Heritage Studies",
    "C.R.S",
    "Geography",
    "Health Science",
    "Livestock Farming",
    "Catholic Social Teaching",
]

HUMANITIES_PHASE2_SUBJECTS = [
    "English Studies",
    "Mathematics",
    "Economics",
    "Government",
    "C.R.S",
    "Literature",
    "Commerce",
    "Financial Accounting",
    "History",
    "Livestock Farming",
    "Digital Technology",
    "Citizenship & Heritage Studies",
    "Catholic Social Teaching",
    "Marketing",
]


def resolve_subject(header_text, level):
    """
    Matches a workbook column header (e.g. 'AGRIC. SCI.') to a real Subject
    at the given level ('junior'/'senior'). Tries, in order: exact name
    match, known alias, then a loose prefix match — reports failure rather
    than guessing wrong, since silently attaching a score to the wrong
    subject is worse than rejecting the row. Scoping by level from the
    start also avoids the "which Mathematics?" ambiguity from Step 4 by
    construction — a workbook belongs to one class, hence one level.
    """
    from apps.academics.models import Subject

    normalized_header = normalize_subject_text(header_text)

    exact = Subject.objects.filter(name__iexact=(header_text or "").strip(), level=level).first()
    if exact:
        return exact

    alias_name = SUBJECT_HEADER_ALIASES.get(normalized_header)
    if alias_name:
        aliased = Subject.objects.filter(name__iexact=alias_name, level=level).first()
        if aliased:
            return aliased

    for subject in Subject.objects.filter(level=level):
        if normalize_subject_text(subject.name).startswith(normalized_header):
            return subject

    return None


def classroom_code_to_name(code):
    """
    Converts the school's class code (e.g. 'J1A', 'S2B') to our ClassRoom
    naming convention ('JSS1A', 'SS2B') and level ('junior'/'senior').
    Returns (classroom_name, level) or (None, None) if the code doesn't
    match the expected pattern.
    """
    code = (code or "").strip().upper()
    match = re.match(r"^([JS])(\d)([A-Z])$", code)
    if not match:
        return None, None
    prefix, grade, arm = match.groups()
    if prefix == "J":
        return f"JSS{grade}{arm}", "junior"
    return f"SS{grade}{arm}", "senior"


def classroom_name_to_code(classroom):
    """Convert a stored class (for example JSS1A) to its admission code J1A."""
    match = re.fullmatch(r"(jss|ss)([1-3])", classroom.level.lower())
    if not match:
        raise ValidationError(f"Unsupported classroom level: {classroom.level}")
    prefix = "J" if match.group(1) == "jss" else "S"
    arm = classroom.arm.strip().upper()
    if not re.fullmatch(r"[A-Z]", arm):
        raise ValidationError(f"Unsupported classroom arm: {classroom.arm}")
    return f"{prefix}{match.group(2)}{arm}"


def phase2_subject_names_for_classroom(classroom):
    """Return the approved catalogue; SS3 uses the combined senior catalogue."""
    level = classroom.level.lower()
    arm = classroom.arm.strip().upper()
    if level == "ss3":
        return list(dict.fromkeys(SCIENCE_PHASE2_SUBJECTS + HUMANITIES_PHASE2_SUBJECTS))
    if level.startswith("jss") and arm in {"A", "B", "C"}:
        return JUNIOR_PHASE2_SUBJECTS
    if level.startswith("jss"):
        raise ValidationError(
            "Junior Secondary subject allocation is limited to arms A, B and C."
        )
    if level.startswith("ss") and arm == "A":
        return SCIENCE_PHASE2_SUBJECTS
    if level.startswith("ss") and arm == "B":
        return HUMANITIES_PHASE2_SUBJECTS
    if level.startswith("ss") and arm == "C":
        raise ValidationError(
            "Senior Secondary arm C is not yet configured; subject allocation is not allowed."
        )
    raise ValidationError(
        f"Unsupported subject allocation for classroom {classroom.name}."
    )


def _resolve_phase2_subjects(classroom):
    """Validate classroom support and return ordered Phase 2 Subject rows."""
    from apps.academics.models import Subject

    names = phase2_subject_names_for_classroom(classroom)
    level = "junior" if classroom.level.lower().startswith("jss") else "senior"
    subjects = list(
        Subject.objects.filter(
            name__in=names,
            level=level,
        ).distinct()
    )
    found_names = {subject.name for subject in subjects}
    missing = [name for name in names if name not in found_names]
    if missing:
        raise ValidationError(
            "The subject catalogue is incomplete. Missing: " + ", ".join(missing)
        )
    by_name = {subject.name: subject for subject in subjects}
    return [by_name[name] for name in names]


@transaction.atomic
def allocate_enrollment_subjects(enrollment):
    """Allocate fixed catalogues; SS3 offerings are inferred from entered scores."""
    from .models import EnrollmentSubjectOffering

    if enrollment.classroom.level.lower() == "ss3":
        # Do not pre-allocate all 20 subjects. Score entry creates an offering
        # only when at least one component score is greater than zero.
        return list(EnrollmentSubjectOffering.objects.filter(
            enrollment=enrollment
        ).select_related("subject"))

    existing = EnrollmentSubjectOffering.objects.filter(
        enrollment=enrollment
    ).exists()
    if existing:
        return list(
            EnrollmentSubjectOffering.objects.filter(
                enrollment=enrollment
            ).select_related("subject")
        )

    ordered_subjects = _resolve_phase2_subjects(enrollment.classroom)
    offerings = [
        EnrollmentSubjectOffering(
            enrollment=enrollment,
            subject=subject,
            status="offered",
        )
        for subject in ordered_subjects
    ]
    EnrollmentSubjectOffering.objects.bulk_create(
        offerings,
        ignore_conflicts=True,
    )
    return list(
        EnrollmentSubjectOffering.objects.filter(
            enrollment=enrollment
        ).select_related("subject")
    )


@transaction.atomic
def allocate_enrollments_subjects_bulk(enrollments, classroom):
    """Allocate fixed catalogues in bulk; SS3 is score-inferred."""
    if not enrollments or classroom.level.lower() == "ss3":
        return 0

    for enrollment in enrollments:
        if enrollment.classroom_id != classroom.pk:
            raise ValidationError(
                "Bulk subject allocation requires all enrollments to belong to the selected class."
            )

    enrollment_ids = [enrollment.pk for enrollment in enrollments]
    already_allocated_ids = set(
        EnrollmentSubjectOffering.objects.filter(
            enrollment_id__in=enrollment_ids
        )
        .order_by()
        .values_list("enrollment_id", flat=True)
        .distinct()
    )
    target_enrollments = [
        enrollment
        for enrollment in enrollments
        if enrollment.pk not in already_allocated_ids
    ]
    if not target_enrollments:
        return 0

    ordered_subjects = _resolve_phase2_subjects(classroom)
    if TermResult.objects.filter(
        student_id__in=[enrollment.student_id for enrollment in target_enrollments],
        term__session_id=target_enrollments[0].academic_session_id,
        is_published=True,
    ).exists():
        raise ValidationError(
            "Subject offerings are frozen after a term result for an enrollment is published."
        )

    offerings = [
        EnrollmentSubjectOffering(
            enrollment=enrollment,
            subject=subject,
            status="offered",
        )
        for enrollment in target_enrollments
        for subject in ordered_subjects
    ]
    EnrollmentSubjectOffering.objects.bulk_create(
        offerings,
        ignore_conflicts=True,
        batch_size=500,
    )
    return len(offerings)


def _sequence_from_admission_number(admission_number, class_code):
    match = re.fullmatch(rf"MDS{re.escape(class_code)}(\d{{3}})", admission_number.upper())
    return int(match.group(1)) if match else None


@transaction.atomic
def create_student_enrollment(
    student,
    academic_session,
    classroom,
    *,
    enrollment_type="new",
    created_by=None,
    admission_number=None,
):
    """Create one immutable session placement and reserve its class sequence.

    Lock the session/class scope as well as the student. Promotion confirmation
    takes the same class lock before comparing its complete roster, preventing
    supported enrolment writers from adding a phantom student mid-confirmation.
    """
    AcademicSession.objects.select_for_update().get(pk=academic_session.pk)
    ClassRoom.objects.select_for_update().get(pk=classroom.pk)
    Student.objects.select_for_update().get(pk=student.pk)
    existing = StudentEnrollment.objects.select_for_update().filter(
        student=student, academic_session=academic_session
    ).first()
    if existing:
        if existing.classroom_id != classroom.id:
            raise ValidationError(
                "This student already has an enrollment in this academic session. "
                "Use an explicit correction workflow to change placement."
            )
        if admission_number and existing.admission_number != admission_number:
            raise ValidationError(
                "This student already has an admission number for this session; it will not be changed."
            )
        return existing, False

    class_code = classroom_name_to_code(classroom)
    sequence_state, _ = AdmissionNumberSequence.objects.get_or_create(
        academic_session=academic_session,
        classroom=classroom,
    )
    sequence_state = AdmissionNumberSequence.objects.select_for_update().get(pk=sequence_state.pk)

    if admission_number:
        admission_number = admission_number.strip().upper()
        sequence = _sequence_from_admission_number(admission_number, class_code)
        if sequence is None:
            raise ValidationError(
                f"Admission number '{admission_number}' does not match class code {class_code}."
            )
        if sequence == 0:
            raise ValidationError("Admission number sequence must start at 001.")
        if sequence != sequence_state.next_number:
            raise ValidationError(
                f"Admission number sequence {sequence:03d} conflicts with the next available "
                f"number {sequence_state.next_number:03d} for {classroom.name} in "
                f"{academic_session.label}. Use the next available number or reconcile the conflict."
            )
        if StudentEnrollment.objects.filter(
            academic_session=academic_session,
            classroom=classroom,
            admission_number=admission_number,
        ).exists():
            raise ValidationError("That admission number is already assigned in this session and class.")
        if sequence is not None and StudentEnrollment.objects.filter(
            academic_session=academic_session,
            classroom=classroom,
            sequence=sequence,
        ).exists():
            raise ValidationError(
                f"Admission-number sequence {sequence:03d} is already reserved in this session and class."
            )
        if sequence is not None and sequence >= sequence_state.next_number:
            sequence_state.next_number = sequence + 1
            sequence_state.save(update_fields=["next_number"])
    else:
        sequence = sequence_state.next_number
        if sequence > 999:
            raise ValidationError(
                f"Admission-number sequence for {classroom.name} in {academic_session.label} is full (001–999)."
            )
        admission_number = f"MDS{class_code}{sequence:03d}"
        while StudentEnrollment.objects.filter(
            academic_session=academic_session,
            classroom=classroom,
            admission_number=admission_number,
        ).exists():
            sequence += 1
            if sequence > 999:
                raise ValidationError(
                    f"Admission-number sequence for {classroom.name} in {academic_session.label} is full (001–999)."
                )
            admission_number = f"MDS{class_code}{sequence:03d}"
        sequence_state.next_number = sequence + 1
        sequence_state.save(update_fields=["next_number"])

    enrollment = StudentEnrollment.objects.create(
        student=student,
        academic_session=academic_session,
        classroom=classroom,
        admission_number=admission_number,
        sequence=sequence,
        enrollment_type=enrollment_type,
        created_by=created_by,
    )

    return enrollment, True


def _resolve_matching_issue(issue, enrollment, resolved_at, resolved_by):
    if issue.academic_session_id is None:
        return False
    if issue.academic_session_id != enrollment.academic_session_id:
        return False
    if issue.legacy_classroom_id is None:
        return False
    if issue.legacy_classroom_id != enrollment.classroom_id:
        return False
    if (
        issue.legacy_admission_number
        and issue.legacy_admission_number.strip().upper()
        != enrollment.admission_number.strip().upper()
    ):
        return False
    issue.verified_enrollment = enrollment
    issue.is_resolved = True
    issue.resolved_at = resolved_at
    issue.resolved_by = resolved_by
    issue.save(update_fields=[
        "verified_enrollment",
        "is_resolved",
        "resolved_at",
        "resolved_by",
    ])
    return True


def reconcile_enrollment_issue(enrollment, resolved_by=None):
    """Link a verified session enrollment to its reconciliation issue and
    record the actor and resolution time. It never creates or guesses an
    enrollment for an unresolved issue."""
    if not enrollment or resolved_by is None:
        return
    from .models import EnrollmentReconciliationIssue

    now = timezone.now()
    issues = EnrollmentReconciliationIssue.objects.filter(
        student=enrollment.student,
        is_resolved=False,
    ).select_related(
        "academic_session",
        "legacy_classroom",
    )
    for issue in issues:
        _resolve_matching_issue(issue, enrollment, now, resolved_by)


def reconcile_enrollment_issues_bulk(enrollments, resolved_by=None):
    """Link verified session enrollments to any matching unresolved issues in one query."""
    if not enrollments or resolved_by is None:
        return 0
    from .models import EnrollmentReconciliationIssue

    enrollments_by_student = {
        enrollment.student_id: enrollment for enrollment in enrollments
    }
    now = timezone.now()
    resolved_count = 0
    issues = EnrollmentReconciliationIssue.objects.filter(
        student_id__in=enrollments_by_student.keys(),
        is_resolved=False,
    ).select_related(
        "academic_session",
        "legacy_classroom",
    )
    for issue in issues:
        enrollment = enrollments_by_student.get(issue.student_id)
        if enrollment and _resolve_matching_issue(issue, enrollment, now, resolved_by):
            resolved_count += 1
    return resolved_count


def ordinal(n):
    """1 -> '1st', 2 -> '2nd', 3 -> '3rd', 11 -> '11th', ..."""
    if 11 <= n % 100 <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def eligible_result_entries(student, term):
    """Return offered subject entries for which the student sat the exam.

    A subject is NOT SAT only when both CA and examination scores are blank
    or zero. Missing ResultEntry rows remain incomplete until staff record
    either a score or an explicit 0/0 NOT SAT status. The underlying
    subject-offering records are deliberately left unchanged.
    """
    from django.db.models import Q

    entries = ResultEntry.objects.filter(student=student, term=term).filter(
        Q(ca_score__gt=0) | Q(exam_score__gt=0)
    )
    enrollment = StudentEnrollment.objects.filter(
        student=student,
        academic_session=term.session,
    ).select_related("classroom").first()
    if enrollment is None or enrollment.classroom.level.lower() == "ss3":
        return entries
    offerings_exist = EnrollmentSubjectOffering.objects.filter(
        enrollment=enrollment
    ).exists()
    if not offerings_exist:
        return entries
    offered_subject_ids = EnrollmentSubjectOffering.objects.filter(
        enrollment=enrollment,
        status="offered",
    ).values_list("subject_id", flat=True)
    return entries.filter(subject_id__in=offered_subject_ids)


def result_verification_readiness(student, term):
    """Only sat subjects require verification; students with no sat scores are blocked."""
    from django.db.models import Q

    enrollment = StudentEnrollment.objects.filter(
        student=student,
        academic_session=term.session,
    ).first()
    if enrollment is None:
        return False, ["No enrolment exists for this student in the selected session."]

    if enrollment.classroom.level.lower() == "ss3":
        entries = ResultEntry.objects.filter(student=student, term=term).filter(
            Q(ca_score__gt=0) | Q(exam_score__gt=0)
        )
        return (entries.exists(), [] if entries.exists() else ["No examination scores recorded for this student."])

    offerings_exist = EnrollmentSubjectOffering.objects.filter(
        enrollment=enrollment
    ).exists()
    entries = ResultEntry.objects.filter(student=student, term=term).filter(
        Q(ca_score__gt=0) | Q(exam_score__gt=0)
    )
    if offerings_exist:
        offered_ids = EnrollmentSubjectOffering.objects.filter(
            enrollment=enrollment,
            status="offered",
        ).values_list("subject_id", flat=True)
        entries = entries.filter(subject_id__in=offered_ids)

    if not entries.exists():
        return False, ["No examination scores recorded for this student."]

    unverified = entries.filter(
        Q(verified_by__isnull=True) | Q(verified_at__isnull=True)
    )
    if unverified.exists():
        from apps.academics.models import Subject
        missing_ids = unverified.values_list("subject_id", flat=True).distinct()
        missing = list(
            Subject.objects.filter(pk__in=missing_ids)
            .order_by("name").values_list("name", flat=True)
        )
        return False, missing or ["One or more examination scores remain unverified."]
    return True, []


def recalculate_term_result_totals(student, term):
    """Recompute totals and average using only subjects the student sat."""
    from decimal import Decimal
    from django.db.models import Sum, Count, F, Value, DecimalField
    from django.db.models.functions import Coalesce

    score_field = DecimalField(max_digits=5, decimal_places=1)
    zero_score = Value(Decimal("0.0"), output_field=score_field)
    entries = eligible_result_entries(student, term)
    aggregate = entries.aggregate(
        total=Sum(
            Coalesce(F("ca_score"), zero_score, output_field=score_field)
            + Coalesce(F("exam_score"), zero_score, output_field=score_field),
            output_field=score_field,
        ),
        count=Count("id"),
    )
    count = aggregate["count"] or 0
    total = aggregate["total"] or 0
    term_result, created = TermResult.objects.get_or_create(student=student, term=term)

    # An explicit 0/0 row marks an offered subject as NOT SAT. A completely
    # missing row is different: staff have not recorded a status for that
    # offered subject yet, so the term result remains incomplete.
    enrollment = StudentEnrollment.objects.filter(
        student=student, academic_session=term.session
    ).first()
    missing_offered_subjects = False
    if enrollment and enrollment.classroom.level.lower() == "ss3":
        missing_offered_subjects = False
    elif enrollment and EnrollmentSubjectOffering.objects.filter(enrollment=enrollment).exists():
        offered_ids = set(EnrollmentSubjectOffering.objects.filter(
            enrollment=enrollment, status="offered"
        ).values_list("subject_id", flat=True))
        recorded_ids = set(ResultEntry.objects.filter(
            student=student, term=term, subject_id__in=offered_ids
        ).values_list("subject_id", flat=True))
        missing_offered_subjects = bool(offered_ids - recorded_ids)
    is_incomplete = count == 0 or missing_offered_subjects
    term_result.overall_total = None if is_incomplete else total
    term_result.average = None if is_incomplete else round(total / count, 1)
    term_result.is_incomplete = is_incomplete
    term_result.save(update_fields=["overall_total", "average", "is_incomplete"])
    return term_result


def recalculate_term_result_totals_bulk(students, term):
    """Recalculate a group of term summaries with bounded aggregate queries.

    Caller must hold row locks for these students' TermResult records.
    """
    from decimal import Decimal
    from django.db.models import Count, Exists, F, OuterRef, Q, Sum, Value, DecimalField
    from django.db.models.functions import Coalesce

    score_field = DecimalField(max_digits=5, decimal_places=1)
    zero_score = Value(Decimal("0.0"), output_field=score_field)
    from .models import TermResult

    student_ids = sorted({student.pk for student in students})
    if not student_ids:
        return []

    existing_ids = set(TermResult.objects.filter(
        term=term, student_id__in=student_ids
    ).values_list("student_id", flat=True))
    missing = [
        TermResult(student_id=student_id, term=term)
        for student_id in student_ids if student_id not in existing_ids
    ]
    if missing:
        TermResult.objects.bulk_create(missing, ignore_conflicts=True, batch_size=500)

    summaries = list(TermResult.objects.select_for_update().filter(
        term=term, student_id__in=student_ids
    ).order_by("student_id"))
    ss3_student_ids = set(StudentEnrollment.objects.filter(
        academic_session=term.session, student_id__in=student_ids,
        classroom__level="ss3",
    ).values_list("student_id", flat=True))
    enrollment_has_offerings = EnrollmentSubjectOffering.objects.filter(
        enrollment__academic_session=term.session,
        enrollment__student_id=OuterRef("student_id"),
    )
    matching_offered_subject = EnrollmentSubjectOffering.objects.filter(
        enrollment__academic_session=term.session,
        enrollment__student_id=OuterRef("student_id"),
        subject_id=OuterRef("subject_id"), status="offered",
    )
    eligible_entries = ResultEntry.objects.filter(
        term=term, student_id__in=student_ids,
    ).annotate(
        _has_offerings=Exists(enrollment_has_offerings),
        _is_offered=Exists(matching_offered_subject),
    ).filter(
        (Q(student_id__in=ss3_student_ids) | Q(_has_offerings=False) | Q(_is_offered=True))
        & (Q(ca_score__gt=0) | Q(exam_score__gt=0))
    )
    score_totals = {row["student_id"]: row for row in eligible_entries.values(
        "student_id"
    ).annotate(
        total=Sum(
            Coalesce(F("ca_score"), zero_score, output_field=score_field)
            + Coalesce(F("exam_score"), zero_score, output_field=score_field),
            output_field=score_field,
        ),
        count=Count("pk")
    )}
    # Track subject-row coverage separately from score eligibility. A recorded
    # 0/0 row is an explicit NOT SAT decision; an absent row for an offered
    # subject is still missing work and keeps the result incomplete.
    enrollment_rows = list(StudentEnrollment.objects.filter(
        academic_session=term.session, student_id__in=student_ids
    ).values_list("id", "student_id"))
    enrollment_id_by_student = {student_id: enrollment_id for enrollment_id, student_id in enrollment_rows}
    offering_rows = list(EnrollmentSubjectOffering.objects.filter(
        enrollment_id__in=list(enrollment_id_by_student.values())
    ).values_list("enrollment__student_id", "subject_id", "status"))
    has_offerings = set()
    offered_subjects_by_student = {}
    for student_id, subject_id, status in offering_rows:
        has_offerings.add(student_id)
        if status == "offered":
            offered_subjects_by_student.setdefault(student_id, set()).add(subject_id)
    recorded_subjects_by_student = {}
    if offered_subjects_by_student:
        coverage_rows = ResultEntry.objects.filter(
            term=term, student_id__in=student_ids,
            subject_id__in={subject_id for ids in offered_subjects_by_student.values() for subject_id in ids},
        ).values_list("student_id", "subject_id")
        for student_id, subject_id in coverage_rows:
            recorded_subjects_by_student.setdefault(student_id, set()).add(subject_id)

    for summary in summaries:
        aggregate = score_totals.get(summary.student_id, {})
        count = aggregate.get("count", 0) or 0
        total = aggregate.get("total") or 0
        offered_ids = offered_subjects_by_student.get(summary.student_id, set())
        missing_offered_subjects = (
            summary.student_id not in ss3_student_ids
            and summary.student_id in has_offerings
            and bool(offered_ids - recorded_subjects_by_student.get(summary.student_id, set()))
        )
        incomplete = count == 0 or missing_offered_subjects
        summary.overall_total = None if incomplete else total
        summary.average = None if incomplete else round(total / count, 1)
        summary.is_incomplete = incomplete
    TermResult.objects.bulk_update(
        summaries, ["overall_total", "average", "is_incomplete"], batch_size=500
    )
    return summaries


def _recalculate_combined_ss3_positions(term):
    """Rank the whole SS3 cohort for one session/term, independent of SS3 arms.

    A saved average is the overall-ranking eligibility criterion for combined
    SS3. In particular, an incomplete flag must not suppress an already
    calculated average imported or retained on a published result.
    """
    from django.db.models import Q

    student_ids = set(StudentEnrollment.objects.filter(
        academic_session=term.session,
        classroom__level__iexact="ss3",
    ).values_list("student_id", flat=True))
    if not student_ids:
        return 0, 0

    summaries = list(TermResult.objects.filter(term=term, student_id__in=student_ids))
    rankable = [row for row in summaries if row.average is not None]
    unrankable = [row for row in summaries if row.average is None]
    for row in unrankable:
        row.position_in_class = ""
    if unrankable:
        TermResult.objects.bulk_update(unrankable, ["position_in_class"], batch_size=500)

    # Subject ranking is based on actual sat score rows, not the student's
    # overall incomplete flag or a legacy per-arm subject offering record.
    entries = list(ResultEntry.objects.filter(
        term=term,
        student_id__in=student_ids,
    ).filter(Q(ca_score__gt=0) | Q(exam_score__gt=0)).select_related("subject"))
    by_subject = {}
    for entry in entries:
        by_subject.setdefault(entry.subject_id, []).append(entry)

    entries_updated = 0
    for subject_entries in by_subject.values():
        subject_entries.sort(key=lambda row: row.total_score, reverse=True)
        class_average = round(
            sum(row.total_score for row in subject_entries) / len(subject_entries), 1
        )
        rank, previous_score = 0, None
        for index, entry in enumerate(subject_entries):
            if entry.total_score != previous_score:
                rank = index + 1
                previous_score = entry.total_score
            entry.position_in_subject = ordinal(rank)
            entry.subject_class_average = class_average
        ResultEntry.objects.bulk_update(
            subject_entries,
            ["position_in_subject", "subject_class_average"],
            batch_size=500,
        )
        entries_updated += len(subject_entries)

    rankable.sort(key=lambda row: row.average, reverse=True)
    cohort_size = len(rankable)
    rank, previous_average = 0, None
    for index, result in enumerate(rankable):
        if result.average != previous_average:
            rank = index + 1
            previous_average = result.average
        result.position_in_class = f"{ordinal(rank)} out of {cohort_size}"
    if rankable:
        TermResult.objects.bulk_update(
            rankable, ["position_in_class"], batch_size=500
        )
    return entries_updated, len(rankable) + len(unrankable)


def recalculate_positions_for_term(term):
    """Recalculate rankings using the policy configured for the term's session."""
    from django.db.models import Q

    combined_ss3 = getattr(term.session, "ss3_ranking_mode", "combined") == "combined"
    if combined_ss3:
        ss3_entries, ss3_summaries = _recalculate_combined_ss3_positions(term)
    else:
        ss3_entries, ss3_summaries = 0, 0

    entries_updated = ss3_entries
    term_results_updated = ss3_summaries

    # SS3 is handled by the dedicated session policy above. The ordinary
    # classroom ranking path remains unchanged for JSS, SS1 and SS2.
    classrooms = (
        ClassRoom.objects.exclude(level__iexact="ss3")
        if combined_ss3 else ClassRoom.objects.all()
    )
    for classroom in classrooms:
        enrollment_scope = StudentEnrollment.objects.filter(
            academic_session=term.session,
            classroom=classroom,
            student__is_active=True,
        )
        student_ids = list(enrollment_scope.values_list("student_id", flat=True))
        if not student_ids:
            continue

        term_results = list(TermResult.objects.filter(term=term, student_id__in=student_ids))
        rankable_results = [
            result for result in term_results
            if not result.is_incomplete and result.average is not None
        ]
        rankable_student_ids = {result.student_id for result in rankable_results}
        unrankable_results = [
            result for result in term_results
            if result.student_id not in rankable_student_ids
        ]
        for result in unrankable_results:
            result.position_in_class = ""
        if unrankable_results:
            TermResult.objects.bulk_update(
                unrankable_results, ["position_in_class"], batch_size=500
            )
            unrankable_entries = list(ResultEntry.objects.filter(
                student_id__in={row.student_id for row in unrankable_results}, term=term
            ))
            for entry in unrankable_entries:
                entry.position_in_subject = ""
            if unrankable_entries:
                ResultEntry.objects.bulk_update(
                    unrankable_entries, ["position_in_subject"], batch_size=500
                )

        enrollment_ids = list(StudentEnrollment.objects.filter(
            academic_session=term.session, student_id__in=rankable_student_ids
        ).values_list("id", flat=True))
        offering_rows = list(EnrollmentSubjectOffering.objects.filter(
            enrollment_id__in=enrollment_ids
        ).values_list("enrollment__student_id", "subject_id", "status"))
        students_with_offerings = set()
        offered_subjects_by_student = {}
        for sid, subject_id, status in offering_rows:
            students_with_offerings.add(sid)
            if status == "offered":
                offered_subjects_by_student.setdefault(sid, set()).add(subject_id)

        entries = []
        for entry in ResultEntry.objects.filter(
            term=term, student_id__in=rankable_student_ids
        ).filter(Q(ca_score__gt=0) | Q(exam_score__gt=0)).select_related("subject"):
            sid = entry.student_id
            if sid not in students_with_offerings or entry.subject_id in offered_subjects_by_student.get(sid, set()):
                entries.append(entry)

        by_subject = {}
        for entry in entries:
            by_subject.setdefault(entry.subject_id, []).append(entry)
        for subject_entries in by_subject.values():
            subject_entries.sort(key=lambda row: row.total_score, reverse=True)
            average = round(sum(row.total_score for row in subject_entries) / len(subject_entries), 1)
            rank, previous_score = 0, None
            for index, entry in enumerate(subject_entries):
                if entry.total_score != previous_score:
                    rank = index + 1
                    previous_score = entry.total_score
                entry.position_in_subject = ordinal(rank)
                entry.subject_class_average = average
            ResultEntry.objects.bulk_update(
                subject_entries, ["position_in_subject", "subject_class_average"], batch_size=500
            )
            entries_updated += len(subject_entries)

        rankable_results.sort(key=lambda row: row.average, reverse=True)
        cohort_size = len(rankable_results)
        rank, previous_average = 0, None
        for index, result in enumerate(rankable_results):
            if result.average != previous_average:
                rank = index + 1
                previous_average = result.average
            result.position_in_class = f"{ordinal(rank)} out of {cohort_size}"
        if rankable_results:
            TermResult.objects.bulk_update(
                rankable_results, ["position_in_class"], batch_size=500
            )
            term_results_updated += len(rankable_results)
        term_results_updated += len(unrankable_results)

    return entries_updated, term_results_updated
