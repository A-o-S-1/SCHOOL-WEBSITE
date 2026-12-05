import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.academics.models import Department, Subject
from .models import (
    AcademicSession, ClassRoom, EnrollmentSubjectOffering, PromotionDecision,
    Student, StudentEnrollment, Term, TermResult, PromotionDecisionAudit, SessionResult,
)
from .promotion_services import create_promotion_preview, confirm_promotion_batch


JSS_SUBJECTS = [
    "Agricultural Science", "Basic Technology", "Business Studies", "C.C.A",
    "C.R.S", "Catholic Social Teaching", "Digital Technologies", "English Studies",
    "History", "Home Economics", "Intermediate Science", "Literature-in-English",
    "Mathematics", "P.H.E", "Citizenship & Social Studies", "Technical Drawing",
]


class Phase3PromotionServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="promotion-admin", password="test-password")
        cls.source = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        cls.destination = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
        )
        cls.source_terms = [
            Term.objects.create(session=cls.source, name=name)
            for name in ("first", "second", "third")
        ]
        for name in ("first", "second", "third"):
            Term.objects.create(session=cls.destination, name=name)
        cls.source_class = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.next_class = ClassRoom.objects.create(name="JSS2A", level="jss2", arm="A")
        cls.student = Student.objects.create(
            school_student_id="PROMO-001", first_name="Ada", last_name="Nwosu",
            current_class=cls.source_class,
        )
        cls.enrollment = StudentEnrollment.objects.create(
            student=cls.student, academic_session=cls.source,
            classroom=cls.source_class, admission_number="MDSJ1A001", sequence=1,
        )
        cls.department = Department.objects.create(name="General Subjects")
        for subject_name in JSS_SUBJECTS:
            Subject.objects.create(
                name=subject_name, department=cls.department, level="junior"
            )

    def set_term_totals(self, totals):
        for term, total in zip(self.source_terms, totals):
            TermResult.objects.update_or_create(
                student=self.student,
                term=term,
                defaults={
                    "overall_total": Decimal(str(total)),
                    "average": Decimal("70.0"),
                    "is_published": True,
                    "is_blocked": False,
                    "is_incomplete": False,
                },
            )

    def preview(self, totals):
        self.set_term_totals(totals)
        return create_promotion_preview(
            source_session=self.source,
            source_classroom=self.source_class,
            destination_session=self.destination,
            user=self.user,
        )

    def test_promotion_threshold_boundaries_use_average_of_three_term_totals(self):
        cases = [
            (("429.9", "429.9", "429.9"), Decimal("429.9"), "repeat"),
            (("430", "430", "430"), Decimal("430.0"), "promoted_on_trial"),
            (("499", "499", "499"), Decimal("499.0"), "promoted_on_trial"),
            (("500", "500", "500"), Decimal("500.0"), "promoted"),
        ]
        for totals, expected_average, expected_outcome in cases:
            with self.subTest(totals=totals):
                batch = self.preview(totals)
                decision = batch.decisions.get(student=self.student)
                self.assertEqual(decision.session_average, expected_average)
                self.assertEqual(decision.original_outcome, expected_outcome)

    def test_unequal_term_totals_are_added_then_divided_by_three(self):
        batch = self.preview(("400", "500", "600"))
        decision = batch.decisions.get(student=self.student)
        self.assertEqual(decision.cumulative_total, Decimal("1500.0"))
        self.assertEqual(decision.session_average, Decimal("500.0"))
        self.assertEqual(decision.final_outcome, "promoted")

    def test_missing_term_result_requires_attention(self):
        TermResult.objects.create(
            student=self.student, term=self.source_terms[0],
            overall_total=Decimal("500"), is_published=True,
        )
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        self.assertTrue(decision.requires_attention)
        self.assertEqual(decision.final_outcome, "attention")
        self.assertIn("Second Term", decision.attention_reason)

    def test_unpublished_term_result_requires_attention(self):
        self.set_term_totals((500, 500, 500))
        TermResult.objects.filter(student=self.student, term=self.source_terms[1]).update(is_published=False)
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        self.assertTrue(decision.requires_attention)
        self.assertIn("not published", decision.attention_reason)

    def test_confirmation_creates_new_enrollment_and_subject_offerings(self):
        batch = self.preview((500, 500, 500))
        confirmed = confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        decision = confirmed.decisions.get(student=self.student)
        self.assertEqual(confirmed.status, "confirmed")
        self.assertEqual(decision.destination_classroom, self.next_class)
        self.assertEqual(decision.destination_admission_number, "MDSJ2A001")
        new_enrollment = StudentEnrollment.objects.get(
            student=self.student, academic_session=self.destination
        )
        self.assertEqual(new_enrollment.enrollment_type, "promoted")
        self.assertEqual(
            EnrollmentSubjectOffering.objects.filter(enrollment=new_enrollment).count(),
            16,
        )

    def test_confirmation_rejects_stale_published_result_snapshot(self):
        batch = self.preview((500, 500, 500))
        TermResult.objects.filter(student=self.student, term=self.source_terms[0]).update(
            overall_total=Decimal("510.0")
        )
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())

    def test_confirmation_is_one_shot(self):
        batch = self.preview((500, 500, 500))
        confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertEqual(
            StudentEnrollment.objects.filter(student=self.student, academic_session=self.destination).count(),
            1,
        )

    def test_jss3_progression_requires_explicit_senior_arm_selection(self):
        jss3 = ClassRoom.objects.create(name="JSS3A", level="jss3", arm="A")
        StudentEnrollment.objects.filter(student=self.student, academic_session=self.source).update(classroom=jss3)
        self.source_class = jss3
        self.set_term_totals((500, 500, 500))
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=jss3,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        self.assertEqual(decision.original_outcome, "promoted")
        self.assertEqual(decision.final_outcome, "attention")
        self.assertIn("select SS 1", decision.attention_reason)

    def test_ss3_requires_administrator_graduation_decision(self):
        ss3 = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        StudentEnrollment.objects.filter(student=self.student, academic_session=self.source).update(classroom=ss3)
        self.set_term_totals((500, 500, 500))
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=ss3,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        self.assertEqual(decision.original_outcome, "promoted")
        self.assertEqual(decision.final_outcome, "attention")
        self.assertIn("final class", decision.attention_reason)


    def test_confirmation_rejects_student_added_to_source_roster_after_preview(self):
        from django.db import transaction
        batch = self.preview((500, 500, 500))
        late_student = Student.objects.create(
            school_student_id="PROMO-LATE", first_name="Late", last_name="Enrollee",
            current_class=self.source_class,
        )
        StudentEnrollment.objects.create(
            student=late_student, academic_session=self.source,
            classroom=self.source_class, admission_number="MDSJ1A002", sequence=2,
        )
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())
        self.assertFalse(StudentEnrollment.objects.filter(
            student=late_student, academic_session=self.destination
        ).exists())

    def test_confirmation_creates_annual_session_result_snapshot(self):
        batch = self.preview((510, 520, 530))
        confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        annual = SessionResult.objects.get(student=self.student, session=self.source)
        self.assertEqual(annual.first_term_total, Decimal("510.0"))
        self.assertEqual(annual.second_term_total, Decimal("520.0"))
        self.assertEqual(annual.third_term_total, Decimal("530.0"))
        self.assertEqual(annual.cumulative_total, Decimal("1560.0"))
        self.assertEqual(annual.session_average, Decimal("520.0"))
        self.assertEqual(annual.promotion_status, "promoted")
        self.assertFalse(annual.is_published)

    def test_confirmation_rejects_graduation_for_non_ss3_source_class(self):
        batch = self.preview((500, 500, 500))
        decision = batch.decisions.get(student=self.student)
        decision.final_outcome = "graduated"
        decision.destination_classroom = None
        decision.requires_attention = False
        decision.is_overridden = True
        decision.override_reason = "Invalid lower-class graduation attempt"
        decision.save()
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())


    def test_promotion_decision_audit_is_database_append_only(self):
        from django.db import DatabaseError, transaction
        batch = self.preview((500, 500, 500))
        decision = batch.decisions.get(student=self.student)
        event = PromotionDecisionAudit.objects.create(
            decision=decision, previous_outcome="promoted", new_outcome="repeat",
            reason="Audit immutability test", actor=self.user,
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                PromotionDecisionAudit.objects.filter(pk=event.pk).update(reason="tampered")

    def test_staff_permission_is_required_for_promotion_workflow(self):
        from django.contrib.auth.models import Group
        from django.urls import reverse
        from django.test import Client
        it_user = User.objects.create_user(username="it-only", password="test-password")
        it_group, _ = Group.objects.get_or_create(name="IT Staff")
        it_user.groups.add(it_group)
        client = Client()
        client.force_login(it_user)
        response = client.get(reverse("results:promotion_workflow"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("access-denied", response.url)

    def test_authorised_admin_can_override_incomplete_student_to_withdrawn(self):
        from django.contrib.auth.models import Permission
        from django.test import Client
        from django.urls import reverse
        permission = Permission.objects.get(codename="manage_promotions")
        self.user.user_permissions.add(permission)
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        client = Client()
        client.force_login(self.user)
        response = client.get(reverse("results:promotion_batch_detail", args=[batch.pk]))
        self.assertEqual(response.status_code, 200)
        response = client.post(
            reverse("results:promotion_decision_override", args=[batch.pk, decision.pk]),
            {"outcome": "withdrawn", "destination_classroom": "", "reason": "Family relocated."},
        )
        self.assertEqual(response.status_code, 302)
        decision.refresh_from_db()
        self.assertEqual(decision.final_outcome, "withdrawn")
        self.assertTrue(decision.is_overridden)
        self.assertEqual(decision.override_reason, "Family relocated.")
        response = client.post(
            reverse("results:promotion_decision_override", args=[batch.pk, decision.pk]),
            {"outcome": "transferred", "destination_classroom": "", "reason": "Student transferred to another school."},
        )
        decision.refresh_from_db()
        self.assertEqual(decision.final_outcome, "transferred")
        self.assertEqual(decision.audit_events.count(), 2)
        audit_events = list(decision.audit_events.order_by("created_at", "pk"))
        self.assertEqual(audit_events[0].new_outcome, "withdrawn")
        self.assertEqual(audit_events[1].previous_outcome, "withdrawn")
        response = client.post(reverse("results:promotion_batch_confirm", args=[batch.pk]))
        self.assertEqual(response.status_code, 302)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "confirmed")
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())

    def test_authorised_override_can_make_manual_academic_decision_when_terms_are_incomplete(self):
        from django.contrib.auth.models import Permission
        from django.test import Client
        from django.urls import reverse
        permission = Permission.objects.get(codename="manage_promotions")
        self.user.user_permissions.add(permission)
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        client = Client()
        client.force_login(self.user)
        response = client.post(
            reverse("results:promotion_decision_override", args=[batch.pk, decision.pk]),
            {
                "outcome": "promoted",
                "destination_classroom": str(self.next_class.pk),
                "reason": "Head teacher approved promotion after reviewing the student's record.",
            },
        )
        self.assertEqual(response.status_code, 302)
        decision.refresh_from_db()
        self.assertTrue(decision.is_overridden)
        self.assertFalse(decision.requires_attention)
        response = client.post(reverse("results:promotion_batch_confirm", args=[batch.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination,
            classroom=self.next_class, enrollment_type="promoted",
        ).exists())

    def test_missing_result_manual_promotion_requires_and_uses_explicit_override(self):
        from django.contrib.auth.models import Permission
        from django.test import Client
        from django.urls import reverse
        self.user.user_permissions.add(Permission.objects.get(codename="manage_promotions"))
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        client = Client()
        client.force_login(self.user)
        response = client.post(
            reverse("results:promotion_decision_override", args=[batch.pk, decision.pk]),
            {"outcome": "promoted", "destination_classroom": str(self.next_class.pk), "reason": ""},
        )
        decision.refresh_from_db()
        self.assertFalse(decision.is_overridden)
        response = client.post(
            reverse("results:promotion_decision_override", args=[batch.pk, decision.pk]),
            {"outcome": "promoted", "destination_classroom": str(self.next_class.pk), "reason": "Approved by the principal after manual review."},
        )
        decision.refresh_from_db()
        self.assertTrue(decision.is_overridden)
        self.assertEqual(decision.final_outcome, "promoted")
        response = client.post(reverse("results:promotion_batch_confirm", args=[batch.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination, classroom=self.next_class
        ).exists())

    def test_promotion_only_user_lands_on_promotion_workflow_after_login(self):
        from django.contrib.auth.models import Permission
        from django.test import Client
        from django.urls import reverse
        self.user.user_permissions.add(Permission.objects.get(codename="manage_promotions"))
        client = Client()
        response = client.post(reverse("results:staff_login"), {
            "username": self.user.username,
            "password": "test-password",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("results:promotion_workflow"))

    def test_source_class_change_invalidates_promotion_preview(self):
        batch = self.preview((500, 500, 500))
        ClassRoom.objects.filter(pk=self.source_class.pk).update(arm="B")
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())

    def test_destination_class_progression_is_revalidated_at_confirmation(self):
        batch = self.preview((500, 500, 500))
        ClassRoom.objects.filter(pk=self.next_class.pk).update(level="ss3")
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            student=self.student, academic_session=self.destination
        ).exists())

    def test_repeat_creates_new_number_in_same_class_without_renumbering_history(self):
        batch = self.preview((429, 429, 429))
        confirmed = confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        decision = confirmed.decisions.get(student=self.student)
        new_enrollment = StudentEnrollment.objects.get(
            student=self.student, academic_session=self.destination
        )
        self.enrollment.refresh_from_db()
        self.assertEqual(decision.final_outcome, "repeat")
        self.assertEqual(new_enrollment.classroom, self.source_class)
        self.assertEqual(new_enrollment.admission_number, "MDSJ1A001")
        self.assertEqual(new_enrollment.enrollment_type, "repeating")
        self.assertEqual(self.enrollment.admission_number, "MDSJ1A001")

    def test_thresholds_use_unrounded_average_not_rounded_display_value(self):
        batch = self.preview(("429.9", "430.0", "430.0"))
        decision = batch.decisions.get(student=self.student)
        self.assertEqual(decision.session_average, Decimal("429.97"))
        self.assertEqual(decision.final_outcome, "repeat")

    def test_destination_session_must_start_after_source_session_ends(self):
        from django.core.exceptions import ValidationError
        self.destination.start_date = datetime.date(2026, 7, 1)
        self.destination.save(update_fields=["start_date"])
        with self.assertRaises(ValidationError):
            create_promotion_preview(
                source_session=self.source, source_classroom=self.source_class,
                destination_session=self.destination, user=self.user,
            )

    def test_print_block_does_not_invalidate_published_promotion_score(self):
        self.set_term_totals((500, 500, 500))
        TermResult.objects.filter(student=self.student, term=self.source_terms[1]).update(is_blocked=True)
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        decision = batch.decisions.get(student=self.student)
        self.assertFalse(decision.requires_attention)
        self.assertEqual(decision.final_outcome, "promoted")

    def test_subject_catalogue_failure_rolls_back_entire_promotion_batch(self):
        from django.core.exceptions import ValidationError
        second_student = Student.objects.create(
            school_student_id="PROMO-002", first_name="Tunde", last_name="Adebayo",
            current_class=self.source_class,
        )
        StudentEnrollment.objects.create(
            student=second_student, academic_session=self.source,
            classroom=self.source_class, admission_number="MDSJ1A002", sequence=2,
        )
        self.set_term_totals((500, 500, 500))
        for term in self.source_terms:
            TermResult.objects.create(
                student=second_student, term=term, overall_total=Decimal("500.0"),
                average=Decimal("70.0"), is_published=True,
            )
        batch = create_promotion_preview(
            source_session=self.source, source_classroom=self.source_class,
            destination_session=self.destination, user=self.user,
        )
        Subject.objects.filter(name="Technical Drawing", level="junior").delete()
        with self.assertRaises(ValidationError):
            confirm_promotion_batch(batch_id=batch.pk, user=self.user)
        self.assertFalse(StudentEnrollment.objects.filter(
            academic_session=self.destination,
            student__in=[self.student, second_student],
        ).exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "preview")
