import datetime

from django.contrib.auth.models import Group, User
from django.contrib.admin.sites import AdminSite
from types import SimpleNamespace
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import Department, Subject
from apps.results.models import AcademicSession, ClassRoom
from .models import ClassTeacherAssignment, StaffMember, TeachingAssignment


class TeacherAccountAndAssignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31), is_current=True,
        )
        cls.jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.jss1b = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")
        cls.ss1a = ClassRoom.objects.create(name="SS1A", level="ss1", arm="A")
        cls.department = Department.objects.create(name="Teacher Phase 4 Tests")
        cls.math = Subject.objects.create(name="Mathematics", department=cls.department, level="junior")
        cls.english = Subject.objects.create(name="English Studies", department=cls.department, level="junior")
        cls.senior_math = Subject.objects.create(
            name="Mathematics", department=cls.department, level="senior", track="core"
        )
        cls.teacher_user = User.objects.create_user(username="teacher-one", password="Strong-pass-123")
        cls.teacher = StaffMember.objects.create(
            full_name="Ada Teacher", role_title="Mathematics Teacher", category="teaching",
            email="ada@example.test", user=cls.teacher_user,
        )
        cls.teacher_user.groups.add(Group.objects.get(name="Teachers"))
        cls.other_user = User.objects.create_user(username="ordinary", password="Strong-pass-123")

    def test_teacher_account_cannot_be_django_staff_or_superuser(self):
        staff_user = User.objects.create_user(
            username="django-staff-teacher", password="Strong-pass-123", is_staff=True
        )
        profile = StaffMember(
            full_name="Invalid Staff Teacher", role_title="Teacher", category="teaching", user=staff_user
        )
        with self.assertRaises(ValidationError):
            profile.full_clean()

    def test_inactive_user_cannot_login_to_teacher_portal(self):
        inactive = User.objects.create_user(
            username="inactive-teacher", password="Strong-pass-123", is_active=False
        )
        inactive.groups.add(Group.objects.get(name="Teachers"))
        StaffMember.objects.create(
            full_name="Inactive Teacher", role_title="Teacher", category="teaching", user=inactive
        )
        response = self.client.post(reverse("staff:teacher_login"), {
            "username": "inactive-teacher", "password": "Strong-pass-123",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_teacher_profile_can_be_linked_to_non_staff_user(self):
        self.assertEqual(self.teacher.user, self.teacher_user)
        self.assertFalse(self.teacher_user.is_staff)
        self.assertFalse(self.teacher_user.is_superuser)
        self.assertTrue(self.teacher_user.groups.filter(name="Teachers").exists())

    def test_staff_admin_links_teacher_account_to_teachers_group(self):
        from .admin import StaffMemberAdmin
        user = User.objects.create_user(username="admin-linked-teacher", password="Strong-pass-123")
        profile = StaffMember(
            full_name="Admin Linked Teacher", role_title="Teacher", category="teaching", user=user
        )
        model_admin = StaffMemberAdmin(StaffMember, AdminSite())
        model_admin.save_model(SimpleNamespace(user=self.teacher_user), profile, form=None, change=False)
        self.assertTrue(user.groups.filter(name="Teachers").exists())

    def test_unlinking_teacher_account_removes_teachers_group(self):
        from .admin import StaffMemberAdmin
        profile = StaffMember.objects.get(pk=self.teacher.pk)
        profile.user = None
        model_admin = StaffMemberAdmin(StaffMember, AdminSite())
        model_admin.save_model(SimpleNamespace(user=self.teacher_user), profile, form=None, change=True)
        self.assertFalse(self.teacher_user.groups.filter(name="Teachers").exists())

    def test_non_teaching_profile_cannot_have_teacher_login(self):
        user = User.objects.create_user(username="nonteacher", password="Strong-pass-123")
        profile = StaffMember(
            full_name="Office Staff", role_title="Office Assistant", category="non_teaching", user=user
        )
        with self.assertRaises(ValidationError):
            profile.full_clean()

    def test_subject_assignment_is_valid_for_matching_junior_class(self):
        assignment = TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a, subject=self.math
        )
        self.assertEqual(assignment.teacher, self.teacher)

    def test_subject_assignment_rejects_subject_not_in_class_catalogue(self):
        with self.assertRaises(ValidationError):
            TeachingAssignment.objects.create(
                teacher=self.teacher, academic_session=self.session,
                classroom=self.jss1a, subject=self.senior_math,
            )

    def test_senior_subject_assignment_requires_correct_arm_track(self):
        correct = Subject.objects.create(
            name="Biology", department=self.department, level="senior", track="science"
        )
        assignment = TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.ss1a, subject=correct
        )
        self.assertEqual(assignment.subject, correct)
        wrong_track = Subject.objects.create(
            name="Chemistry", department=self.department, level="senior", track="arts"
        )
        with self.assertRaises(ValidationError):
            TeachingAssignment.objects.create(
                teacher=self.teacher, academic_session=self.session,
                classroom=self.ss1a, subject=wrong_track,
            )

    def test_inactive_assignment_can_be_replaced_without_losing_history(self):
        previous = TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session,
            classroom=self.jss1a, subject=self.math, is_active=False,
        )
        replacement = TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session,
            classroom=self.jss1a, subject=self.math, is_active=True,
        )
        self.assertFalse(previous.is_active)
        self.assertTrue(replacement.is_active)

    def test_class_teacher_assignment_rejects_non_teaching_staff(self):
        office_staff = StaffMember.objects.create(
            full_name="Office Staff", role_title="Office Assistant", category="non_teaching"
        )
        with self.assertRaises(ValidationError):
            ClassTeacherAssignment.objects.create(
                teacher=office_staff, academic_session=self.session, classroom=self.jss1a
            )

    def test_subject_assignment_rejects_unconfigured_senior_arm_c(self):
        ss1c = ClassRoom.objects.create(name="SS1C", level="ss1", arm="C")
        with self.assertRaises(ValidationError):
            TeachingAssignment.objects.create(
                teacher=self.teacher, academic_session=self.session,
                classroom=ss1c, subject=self.senior_math,
            )

    def test_one_teacher_assignment_per_session_class_subject(self):
        TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a, subject=self.math
        )
        second_user = User.objects.create_user(username="teacher-two", password="Strong-pass-123")
        second_teacher = StaffMember.objects.create(
            full_name="Bola Teacher", role_title="Mathematics Teacher", category="teaching", user=second_user
        )
        with self.assertRaises(Exception):
            TeachingAssignment.objects.create(
                teacher=second_teacher, academic_session=self.session,
                classroom=self.jss1a, subject=self.math,
            )

    def test_only_one_class_teacher_per_session_class(self):
        ClassTeacherAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a
        )
        with self.assertRaises(Exception):
            ClassTeacherAssignment.objects.create(
                teacher=self.teacher, academic_session=self.session, classroom=self.jss1a
            )

    def test_teacher_can_login_and_only_sees_own_current_assignments(self):
        TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a, subject=self.math
        )
        TeachingAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1b, subject=self.english
        )
        ClassTeacherAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a
        )
        other_teacher_user = User.objects.create_user(username="teacher-other", password="Strong-pass-123")
        other_teacher = StaffMember.objects.create(
            full_name="Other Teacher", role_title="Teacher", category="teaching", user=other_teacher_user
        )
        TeachingAssignment.objects.create(
            teacher=other_teacher, academic_session=self.session, classroom=self.jss1a,
            subject=Subject.objects.create(name="Basic Technology", department=self.department, level="junior"),
        )
        response = self.client.post(reverse("staff:teacher_login"), {
            "username": "teacher-one", "password": "Strong-pass-123",
        })
        self.assertRedirects(response, reverse("staff:teacher_dashboard"))
        dashboard = self.client.get(reverse("staff:teacher_dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "JSS1A")
        self.assertContains(dashboard, "JSS1B")
        self.assertContains(dashboard, "Mathematics")
        self.assertContains(dashboard, "English Studies")
        self.assertContains(dashboard, "Class teacher responsibilities")
        self.assertNotContains(dashboard, "Basic Technology")
        self.assertContains(dashboard, "Enter scores")

    def test_ordinary_user_cannot_login_to_teacher_portal(self):
        response = self.client.post(reverse("staff:teacher_login"), {
            "username": "ordinary", "password": "Strong-pass-123",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not authorised")
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_teacher_cannot_use_it_staff_dashboard(self):
        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse("results:staff_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("results:access_denied"), response["Location"])

    def test_teacher_password_change_requires_authenticated_teacher(self):
        response = self.client.get(reverse("staff:teacher_password_change"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("staff:teacher_login"), response["Location"])
        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse("staff:teacher_password_change"))
        self.assertEqual(response.status_code, 200)


class OnlineScoreEntryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.results.models import Student, StudentEnrollment, EnrollmentSubjectOffering, Term
        cls.session = AcademicSession.objects.create(
            label="2027/2028", start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 7, 31), is_current=True,
        )
        cls.term = Term.objects.create(session=cls.session, name="first", is_current=True)
        cls.classroom = ClassRoom.objects.create(name="JSS1A-SCORE", level="jss1", arm="A")
        department = Department.objects.create(name="Online Score Tests")
        cls.subject = Subject.objects.create(name="Mathematics", department=department, level="junior")
        cls.teacher_user = User.objects.create_user(username="score-teacher", password="Strong-pass-123")
        cls.teacher = StaffMember.objects.create(
            full_name="Score Teacher", role_title="Teacher", category="teaching", user=cls.teacher_user,
        )
        cls.teacher_user.groups.add(Group.objects.get_or_create(name="Teachers")[0])
        cls.assignment = TeachingAssignment.objects.create(
            teacher=cls.teacher, academic_session=cls.session,
            classroom=cls.classroom, subject=cls.subject,
        )
        cls.student = Student.objects.create(
            first_name="Test", last_name="Learner", current_class=cls.classroom,
        )
        cls.enrollment = StudentEnrollment.objects.create(
            student=cls.student, academic_session=cls.session, classroom=cls.classroom,
            admission_number="001", sequence=1, enrollment_type="new", status="active",
        )
        EnrollmentSubjectOffering.objects.create(
            enrollment=cls.enrollment, subject=cls.subject, status="offered",
        )

    def _score_payload(self, ca="0", exam="0"):
        return {
            "term_id": str(self.term.pk),
            "scores-TOTAL_FORMS": "1",
            "scores-INITIAL_FORMS": "1",
            "scores-MIN_NUM_FORMS": "0",
            "scores-MAX_NUM_FORMS": "500",
            "scores-0-student_id": str(self.student.pk),
            "scores-0-ca_score": ca,
            "scores-0-exam_score": exam,
        }

    def test_assigned_teacher_can_save_zero_scores_and_totals_recalculate(self):
        from apps.results.models import ResultEntry, ResultEntryAudit, TermResult
        self.client.login(username="score-teacher", password="Strong-pass-123")
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(),
        )
        self.assertEqual(response.status_code, 302)
        entry = ResultEntry.objects.get(student=self.student, term=self.term, subject=self.subject)
        self.assertEqual(entry.ca_score, 0)
        self.assertEqual(entry.exam_score, 0)
        summary = TermResult.objects.get(student=self.student, term=self.term)
        # 0/0 means the student did not sit this subject. With no other
        # sat subjects, the result has no examination score to total or rank.
        self.assertIsNone(summary.overall_total)
        self.assertTrue(summary.is_incomplete)
        self.assertIsNone(summary.average)
        self.assertFalse(summary.is_published)
        audit = ResultEntryAudit.objects.get(result_entry=entry)
        self.assertEqual(audit.actor, self.teacher_user)
        self.assertEqual(audit.source, "teacher")

    def test_teacher_cannot_open_another_teachers_assignment(self):
        other_user = User.objects.create_user(username="other-score-teacher", password="Strong-pass-123")
        other_teacher = StaffMember.objects.create(
            full_name="Other Teacher", role_title="Teacher", category="teaching", user=other_user,
        )
        other_assignment = TeachingAssignment.objects.create(
            teacher=other_teacher, academic_session=self.session,
            classroom=self.classroom, subject=Subject.objects.create(
                name="English Studies", department=self.subject.department, level="junior"
            ),
        )
        self.client.login(username="score-teacher", password="Strong-pass-123")
        response = self.client.get(reverse("staff:teacher_score_entry", args=[other_assignment.pk]))
        self.assertEqual(response.status_code, 404)

    def test_partial_ca_or_exam_is_rejected_without_writing(self):
        from apps.results.models import ResultEntry
        self.client.login(username="score-teacher", password="Strong-pass-123")
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(ca="12", exam=""),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ResultEntry.objects.filter(student=self.student, term=self.term).exists())

    def test_scores_outside_ca_and_exam_limits_are_rejected(self):
        from apps.results.models import ResultEntry
        self.client.login(username="score-teacher", password="Strong-pass-123")
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(ca="31", exam="71"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ResultEntry.objects.filter(student=self.student, term=self.term).exists())

    def test_admin_can_self_assign_and_enter_scores_with_explicit_permission(self):
        from apps.staff.models import AdminScoreAssignment
        from apps.results.models import ResultEntry, ResultEntryAudit
        admin_user = User.objects.create_user(
            username="score-admin", password="Strong-pass-123", is_staff=True,
        )
        admin_user.groups.add(Group.objects.get(name="Score Entry Administrators"))
        self.client.login(username="score-admin", password="Strong-pass-123")
        response = self.client.post(reverse("staff:admin_score_assignments"), {
            "academic_session": self.session.pk,
            "classroom": self.classroom.pk,
            "subject": self.subject.pk,
        })
        self.assertEqual(response.status_code, 302)
        assignment = AdminScoreAssignment.objects.get(user=admin_user, is_active=True)
        response = self.client.post(
            reverse("staff:admin_score_entry", args=[assignment.pk]),
            self._score_payload(ca="20", exam="60"),
        )
        self.assertEqual(response.status_code, 302)
        entry = ResultEntry.objects.get(student=self.student, term=self.term, subject=self.subject)
        self.assertEqual(entry.ca_score, 20)
        self.assertEqual(entry.exam_score, 60)
        audit = ResultEntryAudit.objects.get(result_entry=entry)
        self.assertEqual(audit.actor, admin_user)
        self.assertEqual(audit.source, "admin")

    def test_published_existing_scores_can_be_corrected_and_rankings_recalculated(self):
        from apps.results.models import ResultEntry, ResultEntryAudit, TermResult
        self.client.login(username="score-teacher", password="Strong-pass-123")
        entry = ResultEntry.objects.create(
            student=self.student, term=self.term, subject=self.subject,
            ca_score=10, exam_score=40,
        )
        summary = TermResult.objects.create(
            student=self.student, term=self.term, overall_total=50, average=50,
            is_published=True, position_in_class="1st out of 1",
        )

        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(ca="20", exam="60"),
        )
        self.assertEqual(response.status_code, 302)
        entry.refresh_from_db()
        summary.refresh_from_db()
        self.assertEqual(entry.ca_score, 20)
        self.assertEqual(entry.exam_score, 60)
        self.assertEqual(summary.overall_total, 80)
        self.assertEqual(summary.average, 80)
        self.assertTrue(summary.is_published)
        audit = ResultEntryAudit.objects.get(result_entry=entry)
        self.assertEqual(audit.previous_ca_score, 10)
        self.assertEqual(audit.previous_exam_score, 40)
        self.assertEqual(audit.new_ca_score, 20)
        self.assertEqual(audit.new_exam_score, 60)

    def test_score_update_records_previous_values(self):
        from apps.results.models import ResultEntry, ResultEntryAudit
        self.client.login(username="score-teacher", password="Strong-pass-123")
        url = reverse("staff:teacher_score_entry", args=[self.assignment.pk])
        self.client.post(url, self._score_payload(ca="10", exam="40"))
        self.client.post(url, self._score_payload(ca="15", exam="45"))
        entry = ResultEntry.objects.get(student=self.student, term=self.term, subject=self.subject)
        self.assertEqual(entry.ca_score, 15)
        audits = list(ResultEntryAudit.objects.filter(result_entry=entry).order_by("pk"))
        self.assertEqual(len(audits), 2)
        self.assertEqual(audits[1].previous_ca_score, 10)
        self.assertEqual(audits[1].previous_exam_score, 40)

    def test_admin_without_score_permission_is_denied(self):
        admin_user = User.objects.create_user(
            username="unpermitted-score-admin", password="Strong-pass-123", is_staff=True,
        )
        self.client.login(username="unpermitted-score-admin", password="Strong-pass-123")
        response = self.client.get(reverse("staff:admin_score_assignments"))
        self.assertEqual(response.status_code, 403)

    def test_not_offered_student_is_not_in_score_entry_roster(self):
        from apps.results.models import EnrollmentSubjectOffering
        EnrollmentSubjectOffering.objects.filter(enrollment=self.enrollment, subject=self.subject).update(
            status="not_offered"
        )
        self.client.login(username="score-teacher", password="Strong-pass-123")
        response = self.client.get(reverse("staff:teacher_score_entry", args=[self.assignment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Test Learner")
        self.assertContains(response, "Not Offered")

    def test_missing_another_offered_subject_keeps_term_result_incomplete(self):
        from apps.results.models import EnrollmentSubjectOffering, TermResult
        english = Subject.objects.create(
            name="English Studies", department=self.subject.department, level="junior"
        )
        EnrollmentSubjectOffering.objects.create(
            enrollment=self.enrollment, subject=english, status="offered",
        )
        self.client.login(username="score-teacher", password="Strong-pass-123")
        self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(ca="20", exam="50"),
        )
        summary = TermResult.objects.get(student=self.student, term=self.term)
        self.assertTrue(summary.is_incomplete)
        self.assertIsNone(summary.overall_total)
        self.assertIsNone(summary.average)


    def test_bulk_score_save_query_count_is_bounded_for_class_roster(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        from apps.results.models import Student, StudentEnrollment, EnrollmentSubjectOffering, ResultEntry
        extra_students = []
        for index in range(2, 22):
            student = Student.objects.create(
                school_student_id=f"SCORE-BULK-{index:03d}",
                first_name=f"Learner{index}", last_name="Bulk", current_class=self.classroom,
            )
            enrollment = StudentEnrollment.objects.create(
                student=student, academic_session=self.session, classroom=self.classroom,
                admission_number=f"BULK{index:03d}", sequence=index, enrollment_type="new", status="active",
            )
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment, subject=self.subject, status="offered",
            )
            extra_students.append(student)

        self.client.login(username="score-teacher", password="Strong-pass-123")
        students = [self.student, *extra_students]
        payload = {
            "term_id": str(self.term.pk),
            "scores-TOTAL_FORMS": str(len(students)),
            "scores-INITIAL_FORMS": str(len(students)),
            "scores-MIN_NUM_FORMS": "0",
            "scores-MAX_NUM_FORMS": "500",
        }
        for index, student in enumerate(students):
            payload[f"scores-{index}-student_id"] = str(student.pk)
            payload[f"scores-{index}-ca_score"] = "10"
            payload[f"scores-{index}-exam_score"] = "40"
        with CaptureQueriesContext(connection) as captured:
            response = self.client.post(
                reverse("staff:teacher_score_entry", args=[self.assignment.pk]), payload
            )
        self.assertEqual(response.status_code, 302)
        self.assertLess(len(captured), 50, f"Score save used {len(captured)} queries for 21 students")
        self.assertEqual(ResultEntry.objects.filter(term=self.term, subject=self.subject).count(), 21)

    def test_result_entry_audit_is_database_append_only(self):
        from django.db import DatabaseError, transaction
        from apps.results.models import ResultEntry, ResultEntryAudit
        self.client.login(username="score-teacher", password="Strong-pass-123")
        self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._score_payload(ca="10", exam="20"),
        )
        audit = ResultEntryAudit.objects.get()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ResultEntryAudit.objects.filter(pk=audit.pk).update(new_ca_score=11)



class SS3CombinedSubjectEntryTests(TestCase):
    """SS3 subject offerings are discovered from positive score entry."""

    @classmethod
    def setUpTestData(cls):
        from apps.results.models import Student, StudentEnrollment, Term
        cls.session = AcademicSession.objects.create(
            label="2028/2029", start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 7, 31), is_current=True,
        )
        cls.term = Term.objects.create(session=cls.session, name="first", is_current=True)
        cls.classroom = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        department = Department.objects.create(name="SS3 Combined Catalogue Tests")
        cls.economics = Subject.objects.create(
            name="Economics", department=department, level="senior", track="arts"
        )
        cls.biology = Subject.objects.create(
            name="Biology", department=department, level="senior", track="science"
        )
        cls.teacher_user = User.objects.create_user(
            username="ss3-score-teacher", password="Strong-pass-123"
        )
        cls.teacher = StaffMember.objects.create(
            full_name="SS3 Score Teacher", role_title="Teacher", category="teaching",
            user=cls.teacher_user,
        )
        cls.teacher_user.groups.add(Group.objects.get_or_create(name="Teachers")[0])
        cls.assignment = TeachingAssignment.objects.create(
            teacher=cls.teacher, academic_session=cls.session,
            classroom=cls.classroom, subject=cls.economics,
        )
        cls.student = Student.objects.create(first_name="SS3", last_name="Learner")
        cls.enrollment = StudentEnrollment.objects.create(
            student=cls.student, academic_session=cls.session, classroom=cls.classroom,
            admission_number="MDSS3A001", sequence=1, enrollment_type="new", status="active",
        )

    def _payload(self, ca="18", exam="52"):
        return {
            "term_id": str(self.term.pk),
            "scores-TOTAL_FORMS": "1",
            "scores-INITIAL_FORMS": "0",
            "scores-MIN_NUM_FORMS": "0",
            "scores-MAX_NUM_FORMS": "500",
            "scores-0-student_id": str(self.student.pk),
            "scores-0-ca_score": ca,
            "scores-0-exam_score": exam,
        }

    def test_ss3_enrollment_does_not_preallocate_one_discipline(self):
        from apps.results.models import EnrollmentSubjectOffering
        from apps.results.services import allocate_enrollment_subjects, phase2_subject_names_for_classroom
        self.assertEqual(len(phase2_subject_names_for_classroom(self.classroom)), 20)
        self.assertEqual(allocate_enrollment_subjects(self.enrollment), [])
        self.assertFalse(EnrollmentSubjectOffering.objects.filter(enrollment=self.enrollment).exists())

    def test_humanities_subject_assignment_is_allowed_in_combined_ss3(self):
        self.assertEqual(self.assignment.subject, self.economics)
        self.assertTrue(self.assignment.is_active)

    def test_positive_score_automatically_identifies_subject_offered(self):
        from apps.results.models import EnrollmentSubjectOffering, ResultEntry, TermResult
        self.client.login(username="ss3-score-teacher", password="Strong-pass-123")
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]), self._payload()
        )
        self.assertEqual(response.status_code, 302)
        offering = EnrollmentSubjectOffering.objects.get(
            enrollment=self.enrollment, subject=self.economics
        )
        self.assertEqual(offering.status, "offered")
        entry = ResultEntry.objects.get(
            student=self.student, term=self.term, subject=self.economics
        )
        self.assertEqual(entry.total_score, 70)
        summary = TermResult.objects.get(student=self.student, term=self.term)
        self.assertEqual(float(summary.average), 70.0)
        self.assertFalse(summary.is_incomplete)

    def test_zero_zero_does_not_create_an_ss3_subject_offering(self):
        from apps.results.models import EnrollmentSubjectOffering, ResultEntry
        self.client.login(username="ss3-score-teacher", password="Strong-pass-123")
        response = self.client.post(
            reverse("staff:teacher_score_entry", args=[self.assignment.pk]),
            self._payload(ca="0", exam="0"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(EnrollmentSubjectOffering.objects.filter(
            enrollment=self.enrollment, subject=self.economics
        ).exists())
        self.assertFalse(ResultEntry.objects.filter(
            student=self.student, term=self.term, subject=self.economics
        ).exists())
