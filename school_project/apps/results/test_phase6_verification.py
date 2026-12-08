import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import Department, Subject
from apps.results import services
from apps.results.models import (
    AcademicSession,
    ClassRoom,
    EnrollmentSubjectOffering,
    ResultEntry,
    ResultEntryVerificationAudit,
    Student,
    StudentEnrollment,
    Term,
    TermResult,
)
from apps.results.admin import TermResultAdmin
from apps.staff.models import ClassTeacherAssignment, StaffMember, TeachingAssignment


class Phase6VerificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
        )
        cls.term = Term.objects.create(session=cls.session, name="first", is_current=True)
        cls.classroom = ClassRoom.objects.create(name="JSS1A-P6", level="jss1", arm="A")
        department = Department.objects.create(name="Phase 6 Verification Tests")
        cls.math = Subject.objects.create(
            name="Mathematics", department=department, level="junior"
        )
        cls.english = Subject.objects.create(
            name="English Studies", department=department, level="junior"
        )

        cls.teacher_user = User.objects.create_user(
            username="phase6-teacher", password="Strong-pass-123"
        )
        cls.teacher_user.groups.add(Group.objects.get_or_create(name="Teachers")[0])
        cls.teacher = StaffMember.objects.create(
            full_name="Phase Six Teacher",
            role_title="Mathematics Teacher",
            category="teaching",
            user=cls.teacher_user,
        )
        cls.math_assignment = TeachingAssignment.objects.create(
            teacher=cls.teacher,
            academic_session=cls.session,
            classroom=cls.classroom,
            subject=cls.math,
        )
        cls.class_teacher_assignment = ClassTeacherAssignment.objects.create(
            teacher=cls.teacher,
            academic_session=cls.session,
            classroom=cls.classroom,
        )

        cls.it_user = User.objects.create_user(
            username="phase6-it", password="Strong-pass-123"
        )
        cls.it_user.groups.add(Group.objects.get(name="IT Staff"))
        cls.admin_user = User.objects.create_superuser(
            username="phase6-admin",
            email="phase6-admin@example.test",
            password="Strong-pass-123",
        )

        cls.student = Student.objects.create(
            first_name="Phase", last_name="Learner", current_class=cls.classroom
        )
        cls.enrollment = StudentEnrollment.objects.create(
            student=cls.student,
            academic_session=cls.session,
            classroom=cls.classroom,
            admission_number="P6-001",
            sequence=1,
        )
        EnrollmentSubjectOffering.objects.create(
            enrollment=cls.enrollment, subject=cls.math, status="offered"
        )
        EnrollmentSubjectOffering.objects.create(
            enrollment=cls.enrollment, subject=cls.english, status="offered"
        )
        cls.math_entry = ResultEntry.objects.create(
            student=cls.student, term=cls.term, subject=cls.math,
            ca_score=20, exam_score=50,
        )
        cls.english_entry = ResultEntry.objects.create(
            student=cls.student, term=cls.term, subject=cls.english,
            ca_score=21, exam_score=51,
        )
        cls.term_result = TermResult.objects.create(
            student=cls.student, term=cls.term, is_incomplete=False
        )

    def test_teacher_dashboard_shows_only_assigned_subject_scores(self):
        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse("results:verification_dashboard"), {
            "term": self.term.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mathematics")
        self.assertNotContains(response, "English Studies")

    def test_teacher_can_verify_only_assigned_subject(self):
        self.client.force_login(self.teacher_user)
        response = self.client.post(reverse(
            "results:verify_result_entry", args=[self.math_entry.pk]
        ))
        self.assertEqual(response.status_code, 302)
        self.math_entry.refresh_from_db()
        self.assertEqual(self.math_entry.verified_by, self.teacher_user)
        self.assertIsNotNone(self.math_entry.verified_at)
        self.assertTrue(ResultEntryVerificationAudit.objects.filter(
            result_entry=self.math_entry, actor=self.teacher_user, action="verified"
        ).exists())

        denied = self.client.post(reverse(
            "results:verify_result_entry", args=[self.english_entry.pk]
        ))
        self.assertEqual(denied.status_code, 403)
        self.english_entry.refresh_from_db()
        self.assertIsNone(self.english_entry.verified_at)

    def test_administrator_approval_role_does_not_grant_it_verification(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(reverse(
            "results:verify_result_entry", args=[self.math_entry.pk]
        ))
        self.assertEqual(response.status_code, 403)
        self.math_entry.refresh_from_db()
        self.assertIsNone(self.math_entry.verified_at)

    def test_it_staff_can_verify_any_offered_subject(self):
        self.client.force_login(self.it_user)
        response = self.client.post(reverse(
            "results:verify_result_entry", args=[self.english_entry.pk]
        ))
        self.assertEqual(response.status_code, 302)
        self.english_entry.refresh_from_db()
        self.assertEqual(self.english_entry.verified_by, self.it_user)

    def test_score_edit_invalidates_existing_verification(self):
        self.math_entry.verified_by = self.teacher_user
        self.math_entry.verified_at = datetime.datetime.now(datetime.timezone.utc)
        self.math_entry.save(update_fields=["verified_by", "verified_at"])

        self.client.force_login(self.teacher_user)
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.math_assignment.pk]),
            {
                "term_id": str(self.term.pk),
                "scores-TOTAL_FORMS": "1",
                "scores-INITIAL_FORMS": "1",
                "scores-MIN_NUM_FORMS": "0",
                "scores-MAX_NUM_FORMS": "500",
                "scores-0-student_id": str(self.student.pk),
                "scores-0-ca_score": "22",
                "scores-0-exam_score": "52",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.math_entry.refresh_from_db()
        self.assertEqual(str(self.math_entry.ca_score), "22.0")
        self.assertIsNone(self.math_entry.verified_by_id)
        self.assertIsNone(self.math_entry.verified_at)
        self.assertTrue(ResultEntryVerificationAudit.objects.filter(
            result_entry=self.math_entry, actor=self.teacher_user, action="invalidated"
        ).exists())


    def test_blank_score_submission_clears_existing_subject_to_not_sat_zeroes(self):
        self.client.force_login(self.teacher_user)
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.math_assignment.pk]),
            {
                "term_id": str(self.term.pk),
                "scores-TOTAL_FORMS": "1",
                "scores-INITIAL_FORMS": "1",
                "scores-MIN_NUM_FORMS": "0",
                "scores-MAX_NUM_FORMS": "500",
                "scores-0-student_id": str(self.student.pk),
                "scores-0-ca_score": "",
                "scores-0-exam_score": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.math_entry.refresh_from_db()
        self.assertEqual(self.math_entry.ca_score, 0)
        self.assertEqual(self.math_entry.exam_score, 0)

    def test_historical_score_entry_uses_session_enrollment_not_current_class(self):
        historic_session = AcademicSession.objects.create(
            label="2025/2026",
            start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        historic_term = Term.objects.create(session=historic_session, name="second")
        historic_class = ClassRoom.objects.create(
            name="JSS1B-P6-HIST", level="jss1", arm="B"
        )
        historic_enrollment = StudentEnrollment.objects.create(
            student=self.student,
            academic_session=historic_session,
            classroom=historic_class,
            admission_number="HIST-001",
            sequence=1,
            status="completed",
        )
        EnrollmentSubjectOffering.objects.create(
            enrollment=historic_enrollment, subject=self.math, status="offered"
        )
        assignment = TeachingAssignment.objects.create(
            teacher=self.teacher,
            academic_session=historic_session,
            classroom=historic_class,
            subject=self.math,
        )
        self.student.is_active = False
        self.student.save(update_fields=["is_active"])

        self.client.force_login(self.teacher_user)
        response = self.client.get(
            reverse("staff:teacher_score_entry", args=[assignment.pk]),
            {"term_id": historic_term.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HIST-001")
        self.assertContains(response, historic_class.name)

        saved = self.client.post(
            reverse("staff:teacher_score_entry", args=[assignment.pk]),
            {
                "term_id": str(historic_term.pk),
                "scores-TOTAL_FORMS": "1",
                "scores-INITIAL_FORMS": "0",
                "scores-MIN_NUM_FORMS": "0",
                "scores-MAX_NUM_FORMS": "500",
                "scores-0-student_id": str(self.student.pk),
                "scores-0-ca_score": "15",
                "scores-0-exam_score": "45",
            },
        )
        self.assertEqual(saved.status_code, 302)
        historic_entry = ResultEntry.objects.get(
            student=self.student, term=historic_term, subject=self.math
        )
        self.assertEqual(str(historic_entry.ca_score), "15.0")
        self.math_entry.refresh_from_db()
        self.assertEqual(str(self.math_entry.ca_score), "20.0")


    def test_zero_zero_offered_subject_is_not_sat_and_needs_no_verification(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])

        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertFalse(ready)  # Mathematics is still sat and unverified.
        self.assertIn("Mathematics", missing)
        self.assertNotIn("English Studies", missing)

        self.math_entry.verified_by = self.it_user
        self.math_entry.verified_at = datetime.datetime.now(datetime.timezone.utc)
        self.math_entry.save(update_fields=["verified_by", "verified_at"])
        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertTrue(ready)
        self.assertEqual(missing, [])

    def test_either_positive_component_means_student_sat_subject(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 35
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertFalse(ready)
        self.assertIn("English Studies", missing)

        self.english_entry.ca_score = 20
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertFalse(ready)
        self.assertIn("English Studies", missing)

    def test_student_with_no_sat_subjects_is_blocked_with_clear_message(self):
        ResultEntry.objects.filter(student=self.student, term=self.term).update(
            ca_score=0, exam_score=0
        )
        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertFalse(ready)
        self.assertEqual(missing, ["No examination scores recorded for this student."])

        summary = services.recalculate_term_result_totals(self.student, self.term)
        self.assertTrue(summary.is_incomplete)
        self.assertIsNone(summary.overall_total)
        self.assertIsNone(summary.average)

    def test_totals_average_and_subject_ranking_exclude_not_sat_entries(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        summary = services.recalculate_term_result_totals(self.student, self.term)
        self.assertFalse(summary.is_incomplete)
        self.assertEqual(summary.overall_total, 70)
        self.assertEqual(summary.average, 70.0)
        eligible_ids = set(
            services.eligible_result_entries(self.student, self.term).values_list("pk", flat=True)
        )
        self.assertEqual(eligible_ids, {self.math_entry.pk})


    def test_missing_result_entry_is_not_sat_but_keeps_offered_subject_incomplete(self):
        ResultEntry.objects.filter(student=self.student, term=self.term).delete()
        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertFalse(ready)
        self.assertEqual(missing, ["No examination scores recorded for this student."])
        summary = services.recalculate_term_result_totals(self.student, self.term)
        self.assertTrue(summary.is_incomplete)
        self.assertIsNone(summary.overall_total)
        self.assertIsNone(summary.average)

    def test_bulk_recalculation_uses_only_sat_subjects_and_blocks_zero_sat_student(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        summaries = services.recalculate_term_result_totals_bulk([self.student], self.term)
        self.assertEqual(len(summaries), 1)
        self.assertFalse(summaries[0].is_incomplete)
        self.assertEqual(summaries[0].overall_total, 70)
        self.assertEqual(summaries[0].average, 70.0)

        ResultEntry.objects.filter(student=self.student, term=self.term).update(
            ca_score=0, exam_score=0
        )
        summaries = services.recalculate_term_result_totals_bulk([self.student], self.term)
        self.assertTrue(summaries[0].is_incomplete)
        self.assertIsNone(summaries[0].overall_total)
        self.assertIsNone(summaries[0].average)

    def test_verification_dashboard_hides_not_sat_subjects(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        self.client.force_login(self.it_user)
        response = self.client.get(reverse("results:verification_dashboard"), {
            "term": self.term.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mathematics")
        self.assertNotContains(response, "English Studies")

    def test_not_sat_subject_cannot_be_verified_or_audited(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        self.client.force_login(self.it_user)
        response = self.client.post(reverse(
            "results:verify_result_entry", args=[self.english_entry.pk]
        ))
        self.assertEqual(response.status_code, 302)
        self.english_entry.refresh_from_db()
        self.assertIsNone(self.english_entry.verified_by_id)
        self.assertFalse(ResultEntryVerificationAudit.objects.filter(
            result_entry=self.english_entry, action="verified"
        ).exists())

    def test_class_teacher_can_publish_after_broadsheet_confirmation(self):
        self.client.force_login(self.teacher_user)
        response = self.client.post(
            reverse("staff:class_teacher_publish", args=[self.class_teacher_assignment.pk]),
            {"term_id": str(self.term.pk), "confirm_broadsheet": "yes"},
        )
        self.assertEqual(response.status_code, 302)
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)
        self.assertEqual(self.term_result.approved_by, self.teacher_user)

    def test_admin_can_publish_without_subject_verification(self):
        request = SimpleNamespace(user=self.admin_user)
        model_admin = TermResultAdmin(TermResult, None)
        with patch.object(model_admin, "message_user"):
            model_admin.publish_results(
                request, TermResult.objects.filter(pk=self.term_result.pk)
            )
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)
        self.assertEqual(self.term_result.approved_by, self.admin_user)
        self.assertIsNotNone(self.term_result.approved_at)

    def test_admin_publication_also_succeeds_after_verification(self):
        for entry in (self.math_entry, self.english_entry):
            entry.verified_by = self.it_user
            entry.verified_at = datetime.datetime.now(datetime.timezone.utc)
            entry.save(update_fields=["verified_by", "verified_at"])

        ready, missing = services.result_verification_readiness(self.student, self.term)
        self.assertTrue(ready)
        self.assertEqual(missing, [])

        request = SimpleNamespace(user=self.admin_user)
        model_admin = TermResultAdmin(TermResult, None)
        with patch.object(model_admin, "message_user"):
            model_admin.publish_results(
                request, TermResult.objects.filter(pk=self.term_result.pk)
            )
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)
        self.assertEqual(self.term_result.approved_by, self.admin_user)
        self.assertIsNotNone(self.term_result.approved_at)


    def test_database_allows_publication_when_only_sat_subjects_are_verified(self):
        self.english_entry.ca_score = 0
        self.english_entry.exam_score = 0
        self.english_entry.save(update_fields=["ca_score", "exam_score"])
        self.math_entry.verified_by = self.it_user
        self.math_entry.verified_at = datetime.datetime.now(datetime.timezone.utc)
        self.math_entry.save(update_fields=["verified_by", "verified_at"])
        self.term_result.approved_by = self.admin_user
        self.term_result.approved_at = datetime.datetime.now(datetime.timezone.utc)
        self.term_result.save(update_fields=["approved_by", "approved_at"])
        with transaction.atomic():
            TermResult.objects.filter(pk=self.term_result.pk).update(is_published=True)
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)

    def test_admin_database_allows_publication_when_student_has_no_sat_scores(self):
        ResultEntry.objects.filter(student=self.student, term=self.term).update(
            ca_score=0, exam_score=0
        )
        self.term_result.approved_by = self.admin_user
        self.term_result.approved_at = datetime.datetime.now(datetime.timezone.utc)
        self.term_result.save(update_fields=["approved_by", "approved_at"])
        with transaction.atomic():
            TermResult.objects.filter(pk=self.term_result.pk).update(is_published=True)
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)

    def test_database_allows_publication_when_an_offered_subject_has_no_entry(self):
        self.math_entry.verified_by = self.it_user
        self.math_entry.verified_at = datetime.datetime.now(datetime.timezone.utc)
        self.math_entry.save(update_fields=["verified_by", "verified_at"])
        self.english_entry.delete()
        self.term_result.approved_by = self.admin_user
        self.term_result.approved_at = datetime.datetime.now(datetime.timezone.utc)
        self.term_result.save(update_fields=["approved_by", "approved_at"])
        # Administrator publication is no longer blocked by the old trigger.
        TermResult.objects.filter(pk=self.term_result.pk).update(is_incomplete=False)
        with transaction.atomic():
            TermResult.objects.filter(pk=self.term_result.pk).update(is_published=True)
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)

    def test_database_no_longer_requires_subject_verification_for_publication(self):
        self.term_result.approved_by = self.admin_user
        self.term_result.approved_at = datetime.datetime.now(datetime.timezone.utc)
        self.term_result.save(update_fields=["approved_by", "approved_at"])
        with transaction.atomic():
            TermResult.objects.filter(pk=self.term_result.pk).update(is_published=True)
        self.term_result.refresh_from_db()
        self.assertTrue(self.term_result.is_published)
