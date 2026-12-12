"""Tests for result access and staff-only result-management tools."""
import datetime
import threading
from unittest import skipUnless

from django.db import close_old_connections, connection
from django.test.utils import CaptureQueriesContext
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.academics.models import Department, Subject
from apps.results.models import (
    AcademicSession,
    ClassRoom,
    Student,
    Term,
)


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class ITStaffDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, User
        from apps.results.models import ResultEntry, TermResult

        cls.it_group = Group.objects.get(name="IT Staff")
        cls.it_user = User.objects.create_user(
            username="it-operator", password="long-test-password"
        )
        cls.it_user.groups.add(cls.it_group)
        cls.unauthorized_user = User.objects.create_user(
            username="ordinary-user", password="long-test-password"
        )
        cls.inactive_it_user = User.objects.create_user(
            username="inactive-operator", password="long-test-password", is_active=False
        )
        cls.inactive_it_user.groups.add(cls.it_group)
        cls.unrelated_django_staff = User.objects.create_user(
            username="unrelated-staff", password="long-test-password", is_staff=True
        )
        cls.superuser = User.objects.create_superuser(
            username="school-admin", email="admin@example.test", password="long-test-password"
        )

        session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31), is_current=True,
        )
        cls.term = Term.objects.create(session=session, name="first", is_current=True)
        cls.classroom = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.other_classroom = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")
        cls.student = Student.objects.create(
            admission_number="TEST/JSS1/0001", first_name="Ada", last_name="Nwosu",
            current_class=cls.classroom,
        )
        cls.other_student = Student.objects.create(
            admission_number="TEST/JSS1/0002", first_name="Tunde", last_name="Adebayo",
            current_class=cls.other_classroom,
        )
        cls.draft_student = Student.objects.create(
            admission_number="TEST/JSS1/0003", first_name="Draft", last_name="Result",
            current_class=cls.classroom,
        )
        cls.blocked_student = Student.objects.create(
            admission_number="TEST/JSS1/0004", first_name="Blocked", last_name="Result",
            current_class=cls.classroom,
        )
        from apps.results.models import StudentEnrollment
        for student, classroom, number in [
            (cls.student, cls.classroom, "MDSJ1A001"),
            (cls.other_student, cls.other_classroom, "MDSJ1B001"),
            (cls.draft_student, cls.classroom, "MDSJ1A002"),
            (cls.blocked_student, cls.classroom, "MDSJ1A003"),
        ]:
            StudentEnrollment.objects.create(
                student=student,
                academic_session=session,
                classroom=classroom,
                admission_number=number,
                sequence=int(number[-3:]),
            )
        department = Department.objects.create(name="Dashboard Test Department")
        subject = Subject.objects.create(
            name="English", department=department, level="junior"
        )
        ResultEntry.objects.create(
            student=cls.student, term=cls.term, subject=subject, ca_score=24, exam_score=61
        )
        TermResult.objects.create(
            student=cls.student, term=cls.term, overall_total=85, average=85,
            position_in_class="1st out of 1", is_published=True,
        )
        TermResult.objects.create(
            student=cls.other_student, term=cls.term, overall_total=70, average=70,
            is_published=True,
        )
        TermResult.objects.create(
            student=cls.draft_student, term=cls.term, overall_total=60, average=60,
            is_published=False,
        )
        TermResult.objects.create(
            student=cls.blocked_student, term=cls.term, overall_total=55, average=55,
            is_published=True, is_blocked=True,
        )

    def test_staff_login_page_renders_and_login_enters_dashboard(self):
        response = self.client.get(reverse("results:staff_login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Staff Login")

        response = self.client.post(reverse("results:staff_login"), {
            "username": "it-operator",
            "password": "long-test-password",
        })
        self.assertRedirects(response, reverse("results:staff_dashboard"))
        dashboard = self.client.get(reverse("results:staff_dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Welcome, it-operator")

    def test_login_without_it_permission_redirects_to_access_denied(self):
        response = self.client.post(reverse("results:staff_login"), {
            "username": "ordinary-user",
            "password": "long-test-password",
        })
        self.assertRedirects(
            response, reverse("results:access_denied"), fetch_redirect_response=False
        )

    def test_logout_requires_csrf_protected_post(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.it_user)
        dashboard = client.get(reverse("results:staff_dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        csrf_token = client.cookies["csrftoken"].value

        rejected = client.post(reverse("results:staff_logout"))
        self.assertEqual(rejected.status_code, 403)

        logged_out = client.post(
            reverse("results:staff_logout"),
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(logged_out.status_code, 302)
        self.assertEqual(logged_out["Location"], reverse("pages:home"))

    def test_anonymous_dashboard_request_redirects_to_staff_login(self):
        response = self.client.get(reverse("results:staff_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("results:staff_login"), response["Location"])

    def test_authenticated_user_without_it_permission_gets_access_denied(self):
        self.client.force_login(self.unauthorized_user)
        response = self.client.get(reverse("results:staff_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("results:access_denied"))
        denied = self.client.get(reverse("results:access_denied"))
        self.assertEqual(denied.status_code, 403)

    def test_inactive_it_account_cannot_use_an_existing_session(self):
        self.client.force_login(self.inactive_it_user)
        response = self.client.get(reverse("results:staff_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("results:staff_login"), response["Location"])

    def test_former_spreadsheet_upload_urls_are_unavailable(self):
        self.client.force_login(self.it_user)
        self.assertEqual(self.client.get("/staff/upload-workbook/").status_code, 404)
        self.assertEqual(self.client.get("/staff/upload-scores/").status_code, 404)
        self.assertFalse(self.it_user.is_staff)

    def test_it_user_can_search_and_filter_students_and_results(self):
        self.client.force_login(self.it_user)
        response = self.client.get(reverse("results:staff_dashboard"), {
            "search": "TEST/JSS1",
            "classroom": self.classroom.pk,
            "session": self.term.session_id,
            "term": self.term.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nwosu Ada")
        self.assertContains(response, "Published")
        self.assertNotContains(response, "Adebayo Tunde")
        self.assertContains(response, "MDSJ1A001")
        self.assertContains(response, reverse(
            "results:staff_result_print", args=[self.student.pk, self.term.pk]
        ))

    def test_dashboard_uses_selected_session_enrollment_not_student_current_class(self):
        from apps.results.models import AcademicSession, ClassRoom, StudentEnrollment

        next_session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
        )
        next_class = ClassRoom.objects.create(name="JSS2B", level="jss2", arm="B")
        StudentEnrollment.objects.create(
            student=self.student,
            academic_session=next_session,
            classroom=next_class,
            admission_number="MDSJ2B001",
            sequence=1,
            enrollment_type="promoted",
        )

        self.client.force_login(self.it_user)
        response = self.client.get(reverse("results:staff_dashboard"), {
            "classroom": next_class.pk,
            "session": next_session.pk,
            "term": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "MDSJ2B001")
        self.assertContains(response, "JSS2B")
        self.assertContains(response, "Nwosu Ada")

    def test_student_admin_filter_and_csv_use_selected_session_enrollment(self):
        self.client.force_login(self.superuser)
        changelist = reverse("admin:results_student_changelist")
        query = f"enrollment_session={self.term.session_id}&enrollment_class={self.classroom.pk}"
        response = self.client.get(f"{changelist}?{query}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "MDSJ1A001")

        exported = self.client.post(
            f"{changelist}?{query}",
            {
                "action": "export_as_csv",
                "_selected_action": [str(self.student.pk)],
                "index": "0",
                "select_across": "0",
            },
        )
        self.assertEqual(exported.status_code, 200)
        csv_body = exported.content.decode()
        self.assertIn("MDSJ1A001", csv_body)
        self.assertNotIn("TEST/JSS1/0001", csv_body)

        from apps.results.models import AcademicSession, StudentEnrollment
        next_session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
        )
        StudentEnrollment.objects.create(
            student=self.student,
            academic_session=next_session,
            classroom=self.other_classroom,
            admission_number="MDSJ1B009",
            sequence=9,
        )
        result_filter = self.client.get(
            f"{reverse('admin:results_termresult_changelist')}"
            f"?term__id__exact={self.term.pk}&result_class={self.other_classroom.pk}"
        )
        self.assertEqual(result_filter.status_code, 200)
        self.assertContains(result_filter, "Adebayo Tunde")
        self.assertNotContains(result_filter, "Nwosu Ada")

    def test_student_csv_neutralizes_formula_prefixes(self):
        self.student.school_student_id = "=SCHOOL"
        self.student.first_name = "  +First"
        self.student.last_name = "-Last"
        self.student.guardian_name = "@Guardian"
        self.student.save(update_fields=[
            "school_student_id",
            "first_name",
            "last_name",
            "guardian_name",
        ])
        self.client.force_login(self.superuser)
        changelist = reverse("admin:results_student_changelist")
        query = f"enrollment_session={self.term.session_id}&enrollment_class={self.classroom.pk}"
        exported = self.client.post(
            f"{changelist}?{query}",
            {
                "action": "export_as_csv",
                "_selected_action": [str(self.student.pk)],
                "index": "0",
                "select_across": "0",
            },
        )
        csv_body = exported.content.decode()
        self.assertIn("'=SCHOOL", csv_body)
        self.assertIn("'  +First", csv_body)
        self.assertIn("'-Last", csv_body)
        self.assertIn("'@Guardian", csv_body)

    def test_resultentry_admin_changelist_does_not_reference_removed_upload(self):
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("admin:results_resultentry_changelist"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Bulk score upload")
        self.assertNotContains(response, "upload_scores")

    def test_it_user_can_view_and_print_official_result_sheet(self):
        self.client.force_login(self.it_user)
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.pk, self.term.pk]
        ))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mater Domini")
        self.assertContains(response, "English")
        self.assertContains(response, "24.0")
        self.assertContains(response, "61.0")

    def test_blocked_result_is_not_available_for_individual_print(self):
        from apps.results.models import TermResult

        TermResult.objects.filter(student=self.student, term=self.term).update(is_blocked=True)
        self.client.force_login(self.it_user)
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.pk, self.term.pk]
        ))
        self.assertEqual(response.status_code, 404)

        dashboard = self.client.get(reverse("results:staff_dashboard"), {
            "classroom": self.classroom.pk,
            "session": self.term.session_id,
            "term": self.term.pk,
        })
        self.assertContains(dashboard, "Blocked")
        self.assertNotContains(dashboard, "View / Print")

        class_print = self.client.get(reverse("results:staff_class_results_print"), {
            "classroom": self.classroom.pk,
            "session": self.term.session_id,
            "term": self.term.pk,
        })
        self.assertEqual(class_print.status_code, 200)
        self.assertNotContains(class_print, "Nwosu Ada")

    def test_draft_result_is_not_available_for_individual_print_or_dashboard_action(self):
        from apps.results.models import TermResult

        self.client.force_login(self.it_user)
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.draft_student.pk, self.term.pk]
        ))
        self.assertEqual(response.status_code, 404)

        dashboard = self.client.get(reverse("results:staff_dashboard"), {
            "classroom": self.classroom.pk,
            "session": self.term.session_id,
            "term": self.term.pk,
        })
        self.assertContains(dashboard, "Draft")
        self.assertNotContains(dashboard, reverse(
            "results:staff_result_print", args=[self.draft_student.pk, self.term.pk]
        ))

    def test_unauthorized_user_cannot_access_individual_or_class_print(self):
        self.client.force_login(self.unauthorized_user)
        individual = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.pk, self.term.pk]
        ))
        class_results = self.client.get(reverse("results:staff_class_results_print"))

        self.assertEqual(individual.status_code, 302)
        self.assertEqual(individual["Location"], reverse("results:access_denied"))
        self.assertEqual(class_results.status_code, 302)
        self.assertEqual(class_results["Location"], reverse("results:access_denied"))

    def test_class_print_includes_only_students_with_term_results(self):
        self.client.force_login(self.it_user)
        response = self.client.get(reverse("results:staff_class_results_print"), {
            "classroom": self.classroom.pk,
            "session": self.term.session_id,
            "term": self.term.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nwosu Ada")
        self.assertNotContains(response, "Adebayo Tunde")
        self.assertNotContains(response, "Draft Result")
        self.assertNotContains(response, "Blocked Result")
        self.assertContains(response, "Print All (1 students)")

    def test_it_user_cannot_access_django_admin_but_superuser_can(self):
        self.assertFalse(self.it_user.is_staff)
        self.client.force_login(self.it_user)
        dashboard = self.client.get(reverse("results:staff_dashboard"))
        self.assertContains(dashboard, "Admin Panel")
        self.assertContains(dashboard, f'href="{reverse("admin:index")}"')
        denied = self.client.get("/admin/")
        self.assertNotEqual(denied.status_code, 200)

        self.client.force_login(self.superuser)
        admin_response = self.client.get("/admin/")
        self.assertEqual(admin_response.status_code, 200)

    def test_old_scratch_card_endpoint_is_not_available(self):
        response = self.client.get("/check-result/")
        self.assertEqual(response.status_code, 404)

    def test_public_staff_login_link_uses_the_dedicated_portal(self):
        response = self.client.get(reverse("pages:home"))
        self.assertContains(response, f'href="{reverse("results:staff_login")}"')
        self.assertNotContains(response, 'href="/admin/login/"')


class StaffOnlyResultAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, User
        from apps.results.models import TermResult

        cls.teacher = User.objects.create_user(
            username="teacher", password="long-test-password"
        )
        cls.teacher.groups.add(Group.objects.get(name="IT Staff"))
        cls.student_user = User.objects.create_user(
            username="nonstaff", password="long-test-password", is_staff=False
        )
        session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        cls.term = Term.objects.create(session=session, name="first")
        classroom = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.student = Student.objects.create(
            admission_number="TEST/0001", first_name="Test", last_name="Student",
            current_class=classroom,
        )
        TermResult.objects.create(
            student=cls.student, term=cls.term, is_published=True
        )

    def test_old_public_result_endpoint_is_not_available(self):
        response = self.client.get("/check-result/")
        self.assertEqual(response.status_code, 404)

    def test_anonymous_user_cannot_print_a_student_result(self):
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.id, self.term.id]
        ))
        self.assertEqual(response.status_code, 302)

    def test_authenticated_nonstaff_user_cannot_print_a_student_result(self):
        self.client.force_login(self.student_user)
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.id, self.term.id]
        ))
        self.assertNotEqual(response.status_code, 200)

    def test_staff_user_can_print_a_student_result(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse(
            "results:staff_result_print", args=[self.student.id, self.term.id]
        ))
        self.assertEqual(response.status_code, 200)


class EnrollmentPolicyTests(TestCase):
    def setUp(self):
        from apps.results.models import AcademicSession, ClassRoom

        self.first_session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        self.second_session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31), is_current=True,
        )
        self.jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        self.jss1b = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")
        self.jss2a = ClassRoom.objects.create(name="JSS2A", level="jss2", arm="A")

    def test_second_and_third_term_admissions_keep_same_session_number(self):
        from apps.results import services
        from apps.results.models import Student, Term

        second_term_student = Student.objects.create(first_name="Second", last_name="Term")
        third_term_student = Student.objects.create(first_name="Third", last_name="Term")
        second_enrollment, _ = services.create_student_enrollment(
            second_term_student,
            self.second_session,
            self.jss1a,
        )
        third_enrollment, _ = services.create_student_enrollment(
            third_term_student,
            self.second_session,
            self.jss1a,
        )
        Term.objects.create(session=self.second_session, name="second")
        Term.objects.create(session=self.second_session, name="third")

        self.assertEqual(second_enrollment.admission_number, "MDSJ1A001")
        self.assertEqual(third_enrollment.admission_number, "MDSJ1A002")
        self.assertEqual(
            services.create_student_enrollment(
                second_term_student,
                self.second_session,
                self.jss1a,
            )[0].admission_number,
            "MDSJ1A001",
        )

    def test_unreconciled_current_class_snapshot_is_not_a_session_roster(self):
        from apps.results import views
        from apps.results.models import Student

        Student.objects.create(
            first_name="Unverified",
            last_name="Snapshot",
            current_class=self.jss1a,
            admission_number="LEGACY-001",
            is_active=True,
        )
        roster = views._session_class_roster(self.second_session, self.jss1a)
        self.assertEqual(roster, [])

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency requires a PostgreSQL test database")
    def test_postgresql_concurrent_admission_allocation_is_unique(self):
        from django.db import transaction
        from apps.results import services
        from apps.results.models import Student

        barrier = threading.Barrier(2)
        outcomes = []

        def allocate(first_name):
            close_old_connections()
            try:
                with transaction.atomic():
                    student = Student.objects.create(first_name=first_name, last_name="Concurrent")
                    barrier.wait(timeout=5)
                    enrollment, _ = services.create_student_enrollment(
                        student,
                        self.first_session,
                        self.jss1a,
                    )
                    outcomes.append(enrollment.admission_number)
            finally:
                close_old_connections()

        first = threading.Thread(target=allocate, args=("Concurrent A",))
        second = threading.Thread(target=allocate, args=("Concurrent B",))
        first.start()
        second.start()
        first.join()
        second.join()

        self.assertEqual(sorted(outcomes), ["MDSJ1A001", "MDSJ1A002"])

    def test_sequence_starts_at_one_per_session_and_class_and_advances_for_late_admits(self):
        from apps.results import services
        from apps.results.models import Student

        first_student = Student.objects.create(first_name="First", last_name="Student")
        late_student = Student.objects.create(first_name="Late", last_name="Student")
        parallel_class_student = Student.objects.create(first_name="Class", last_name="Student")

        first, created = services.create_student_enrollment(
            first_student, self.first_session, self.jss1a
        )
        late, late_created = services.create_student_enrollment(
            late_student, self.first_session, self.jss1a
        )
        other_class, _ = services.create_student_enrollment(
            parallel_class_student, self.first_session, self.jss1b
        )
        next_session, _ = services.create_student_enrollment(
            Student.objects.create(first_name="New Session", last_name="Student"),
            self.second_session,
            self.jss1a,
        )

        self.assertTrue(created)
        self.assertTrue(late_created)
        self.assertEqual(first.admission_number, "MDSJ1A001")
        self.assertEqual(late.admission_number, "MDSJ1A002")
        self.assertEqual(other_class.admission_number, "MDSJ1B001")
        self.assertEqual(next_session.admission_number, "MDSJ1A001")

    def test_existing_enrollment_is_not_renumbered_within_a_session(self):
        from apps.results import services
        from apps.results.models import Student

        student = Student.objects.create(first_name="Same", last_name="Student")
        enrollment, created = services.create_student_enrollment(
            student, self.first_session, self.jss1a
        )
        repeated, repeated_created = services.create_student_enrollment(
            student,
            self.first_session,
            self.jss1a,
            admission_number=enrollment.admission_number,
        )

        self.assertTrue(created)
        self.assertFalse(repeated_created)
        self.assertEqual(repeated.pk, enrollment.pk)
        self.assertEqual(repeated.admission_number, "MDSJ1A001")

    def test_promoted_student_keeps_database_identity_and_prior_number(self):
        from apps.results import services
        from apps.results.models import Student

        student = Student.objects.create(
            first_name="Promoted", last_name="Student", school_student_id="SCHOOL-42"
        )
        prior, _ = services.create_student_enrollment(
            student, self.first_session, self.jss1a, enrollment_type="new"
        )
        promoted, created = services.create_student_enrollment(
            student, self.second_session, self.jss2a, enrollment_type="promoted"
        )

        student.refresh_from_db()
        prior.refresh_from_db()
        self.assertTrue(created)
        self.assertEqual(student.pk, promoted.student_id)
        self.assertEqual(student.school_student_id, "SCHOOL-42")
        self.assertEqual(prior.admission_number, "MDSJ1A001")
        self.assertEqual(promoted.admission_number, "MDSJ2A001")
        self.assertEqual(student.admission_number, "")

    def test_imported_sequence_must_match_next_available_number(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import Student

        imported_student = Student.objects.create(first_name="Imported", last_name="Student")
        with self.assertRaises(ValidationError):
            services.create_student_enrollment(
                imported_student,
                self.first_session,
                self.jss1a,
                admission_number="MDSJ1A009",
                enrollment_type="imported",
            )

        imported, created = services.create_student_enrollment(
            imported_student,
            self.first_session,
            self.jss1a,
            admission_number="MDSJ1A001",
            enrollment_type="imported",
        )
        self.assertTrue(created)
        self.assertEqual(imported.admission_number, "MDSJ1A001")

    def test_zero_sequence_is_rejected(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import Student

        student = Student.objects.create(first_name="Invalid", last_name="Sequence")
        with self.assertRaises(ValidationError):
            services.create_student_enrollment(
                student,
                self.first_session,
                self.jss1a,
                admission_number="MDSJ1A000",
            )

    def test_allocator_rejects_a_four_digit_sequence(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import AdmissionNumberSequence, Student

        AdmissionNumberSequence.objects.create(
            academic_session=self.first_session,
            classroom=self.jss1a,
            next_number=1000,
        )
        student = Student.objects.create(first_name="Overflow", last_name="Sequence")
        with self.assertRaises(ValidationError):
            services.create_student_enrollment(student, self.first_session, self.jss1a)

    def test_import_cannot_reuse_an_already_reserved_sequence(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import Student, StudentEnrollment

        reserved_student = Student.objects.create(first_name="Reserved", last_name="Sequence")
        StudentEnrollment.objects.create(
            student=reserved_student,
            academic_session=self.first_session,
            classroom=self.jss1a,
            admission_number="LEGACY-005",
            sequence=5,
        )
        another_student = Student.objects.create(first_name="Second", last_name="Student")

        with self.assertRaises(ValidationError):
            services.create_student_enrollment(
                another_student,
                self.first_session,
                self.jss1a,
                admission_number="MDSJ1A005",
            )

    def test_historical_rankings_follow_session_enrollment_not_current_class(self):
        from apps.results import services
        from apps.academics.models import Department, Subject
        from apps.results.models import ResultEntry, Student, StudentEnrollment, Term, TermResult

        term = Term.objects.create(session=self.first_session, name="first")
        department = Department.objects.create(name="Enrollment Ranking")
        subject = Subject.objects.create(name="English", department=department, level="junior")
        class_a_low = Student.objects.create(
            admission_number="LEGACY-A1", first_name="Low", last_name="ClassA",
            current_class=self.jss1b,
        )
        class_a_high = Student.objects.create(
            admission_number="LEGACY-A2", first_name="High", last_name="ClassA",
            current_class=self.jss1b,
        )
        class_b_only = Student.objects.create(
            admission_number="LEGACY-B1", first_name="Only", last_name="ClassB",
            current_class=self.jss1b,
        )
        for student, classroom, number in [
            (class_a_low, self.jss1a, "MDSJ1A001"),
            (class_a_high, self.jss1a, "MDSJ1A002"),
            (class_b_only, self.jss1b, "MDSJ1B001"),
        ]:
            StudentEnrollment.objects.create(
                student=student,
                academic_session=self.first_session,
                classroom=classroom,
                admission_number=number,
            )

        ResultEntry.objects.create(student=class_a_low, term=term, subject=subject, ca_score=10, exam_score=40)
        ResultEntry.objects.create(student=class_a_high, term=term, subject=subject, ca_score=30, exam_score=60)
        ResultEntry.objects.create(student=class_b_only, term=term, subject=subject, ca_score=5, exam_score=20)
        for student in [class_a_low, class_a_high, class_b_only]:
            services.recalculate_term_result_totals(student, term)

        services.recalculate_positions_for_term(term)

        self.assertEqual(
            TermResult.objects.get(student=class_a_low, term=term).position_in_class,
            "2nd out of 2",
        )
        self.assertEqual(
            TermResult.objects.get(student=class_a_high, term=term).position_in_class,
            "1st out of 2",
        )
        self.assertEqual(
            TermResult.objects.get(student=class_b_only, term=term).position_in_class,
            "1st out of 1",
        )


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class StaffRegistrationViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, Permission, User
        from apps.results.models import AcademicSession, ClassRoom, Student

        group = Group.objects.get(name="IT Staff")
        cls.it_user = User.objects.create_user(username="registrar", password="long-test-password")
        cls.it_user.groups.add(group)
        cls.ordinary_user = User.objects.create_user(username="visitor", password="long-test-password")
        registrar_group = Group.objects.create(name="Student Registrars")
        registrar_group.permissions.add(Permission.objects.get(codename="register_students"))
        cls.administrator = User.objects.create_user(
            username="registrar-admin", password="long-test-password"
        )
        cls.administrator.groups.add(registrar_group)
        cls.first_session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        cls.second_session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31), is_current=True,
        )
        cls.jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.jss2a = ClassRoom.objects.create(name="JSS2A", level="jss2", arm="A")
        cls.existing_student = Student.objects.create(
            school_student_id="MDS-STABLE-001",
            admission_number="MDSJ1A001",
            first_name="Returning",
            last_name="Student",
            current_class=cls.jss1a,
        )

    def test_it_staff_can_register_new_student_and_allocate_number(self):
        from apps.results.models import Student, StudentEnrollment

        self.client.force_login(self.it_user)
        response = self.client.post(reverse("results:register_student"), {
            "academic_session": self.second_session.pk,
            "classroom": self.jss1a.pk,
            "student": "",
            "enrollment_type": "new",
            "school_student_id": "MDS-STABLE-NEW",
            "first_name": "New",
            "middle_name": "",
            "last_name": "Student",
            "gender": "F",
            "date_of_birth": "",
            "guardian_name": "Guardian",
            "guardian_phone": "1234567890",
        })

        self.assertEqual(response.status_code, 302)
        student = Student.objects.get(school_student_id="MDS-STABLE-NEW")
        enrollment = StudentEnrollment.objects.get(student=student, academic_session=self.second_session)
        self.assertEqual(enrollment.admission_number, "MDSJ1A001")
        self.assertEqual(student.current_class, self.jss1a)
        self.assertEqual(student.admission_number, "MDSJ1A001")

    def test_it_staff_can_enroll_existing_student_without_changing_old_identity_or_number(self):
        from apps.results import services
        from apps.results.models import StudentEnrollment

        old_enrollment, _ = services.create_student_enrollment(
            self.existing_student, self.first_session, self.jss1a, admission_number="MDSJ1A001"
        )
        self.client.force_login(self.it_user)
        response = self.client.post(reverse("results:register_student"), {
            "academic_session": self.second_session.pk,
            "classroom": self.jss2a.pk,
            "student": self.existing_student.pk,
            "enrollment_type": "promoted",
            "school_student_id": "",
            "first_name": "",
            "middle_name": "",
            "last_name": "",
            "gender": "",
            "date_of_birth": "",
            "guardian_name": "",
            "guardian_phone": "",
        })

        self.assertEqual(response.status_code, 302)
        self.existing_student.refresh_from_db()
        old_enrollment.refresh_from_db()
        new_enrollment = StudentEnrollment.objects.get(
            student=self.existing_student, academic_session=self.second_session
        )
        self.assertEqual(new_enrollment.admission_number, "MDSJ2A001")
        self.assertEqual(old_enrollment.admission_number, "MDSJ1A001")
        self.assertEqual(self.existing_student.pk, new_enrollment.student_id)
        self.assertEqual(self.existing_student.current_class, self.jss1a)
        self.assertEqual(self.existing_student.admission_number, "MDSJ1A001")

    def test_duplicate_stable_student_id_is_rejected(self):
        from apps.results.models import Student

        self.client.force_login(self.it_user)
        response = self.client.post(reverse("results:register_student"), {
            "academic_session": self.second_session.pk,
            "classroom": self.jss1a.pk,
            "student": "",
            "enrollment_type": "new",
            "school_student_id": "MDS-STABLE-001",
            "first_name": "Duplicate",
            "middle_name": "",
            "last_name": "Identity",
            "gender": "",
            "date_of_birth": "",
            "guardian_name": "",
            "guardian_phone": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already in use")
        self.assertEqual(Student.objects.count(), 1)

    def test_unauthorized_account_cannot_register_student(self):
        self.client.force_login(self.ordinary_user)
        response = self.client.get(reverse("results:register_student"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("results:access_denied"))

    def test_registration_permission_does_not_grant_django_admin_access(self):
        self.client.force_login(self.administrator)
        registration = self.client.get(reverse("results:register_student"))
        admin = self.client.get("/admin/")

        self.assertEqual(registration.status_code, 200)
        self.assertFalse(self.administrator.is_staff)
        self.assertNotEqual(admin.status_code, 200)

    def test_student_enrollment_admin_requires_custom_register_permission(self):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory
        from apps.results.models import StudentEnrollment

        model_admin = site._registry[StudentEnrollment]
        request = RequestFactory().get("/admin/results/studentenrollment/")
        request.user = self.ordinary_user
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))

        request.user = self.administrator
        self.assertTrue(model_admin.has_add_permission(request))
        self.assertTrue(model_admin.has_change_permission(request))

    def test_registration_resolves_issue_and_records_audit(self):
        from apps.results.models import EnrollmentReconciliationIssue

        issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Legacy placement requires reconciliation.",
        )
        self.client.force_login(self.administrator)
        response = self.client.post(reverse("results:register_student"), {
            "academic_session": self.second_session.pk,
            "classroom": self.jss1a.pk,
            "student": self.existing_student.pk,
            "enrollment_type": "promoted",
            "school_student_id": "",
            "first_name": "",
            "middle_name": "",
            "last_name": "",
            "gender": "",
            "date_of_birth": "",
            "guardian_name": "",
            "guardian_phone": "",
        })
        self.assertEqual(response.status_code, 302)
        issue.refresh_from_db()
        self.assertTrue(issue.is_resolved)
        self.assertIsNotNone(issue.verified_enrollment_id)
        self.assertEqual(issue.resolved_by, self.administrator)
        self.assertIsNotNone(issue.resolved_at)

    def test_reconciliation_rejects_wrong_class(self):
        from apps.results import services
        from apps.results.models import EnrollmentReconciliationIssue

        issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Legacy placement requires reconciliation.",
        )
        wrong, _ = services.create_student_enrollment(
            self.existing_student,
            self.second_session,
            self.jss2a,
        )
        services.reconcile_enrollment_issue(wrong, resolved_by=self.administrator)
        issue.refresh_from_db()
        self.assertFalse(issue.is_resolved)
        self.assertIsNone(issue.verified_enrollment)

    def test_reconciliation_rejects_wrong_session(self):
        from apps.results import services
        from apps.results.models import EnrollmentReconciliationIssue

        issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Legacy placement requires reconciliation.",
        )
        wrong, _ = services.create_student_enrollment(
            self.existing_student,
            self.first_session,
            self.jss1a,
        )
        services.reconcile_enrollment_issue(wrong, resolved_by=self.administrator)
        issue.refresh_from_db()
        self.assertFalse(issue.is_resolved)

    def test_reconciliation_rejects_null_session_and_wrong_admission(self):
        from apps.results import services
        from apps.results.models import EnrollmentReconciliationIssue, StudentEnrollment

        null_issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=None,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Academic session is unknown.",
        )
        enrollment, _ = services.create_student_enrollment(
            self.existing_student,
            self.second_session,
            self.jss1a,
            admission_number="MDSJ1A001",
        )
        services.reconcile_enrollment_issue(enrollment, resolved_by=self.administrator)
        null_issue.refresh_from_db()
        self.assertFalse(null_issue.is_resolved)

        wrong_issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A009",
            reason="Admission-number evidence is uncertain.",
        )
        services.reconcile_enrollment_issue(enrollment, resolved_by=self.administrator)
        wrong_issue.refresh_from_db()
        self.assertFalse(wrong_issue.is_resolved)

    def test_queryset_update_cannot_resolve_issue_without_verified_enrollment(self):
        from django.db import IntegrityError, transaction
        from apps.results import services
        from apps.results.models import (
            EnrollmentReconciliationIssue,
            Student,
        )

        issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Legacy placement requires reconciliation.",
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EnrollmentReconciliationIssue.objects.filter(pk=issue.pk).update(
                    is_resolved=True
                )
        issue.refresh_from_db()
        self.assertFalse(issue.is_resolved)

    def test_direct_sql_cannot_resolve_issue_for_wrong_class(self):
        from django.db import connection, IntegrityError, transaction
        from apps.results import services
        from apps.results.models import EnrollmentReconciliationIssue

        issue = EnrollmentReconciliationIssue.objects.create(
            student=self.existing_student,
            academic_session=self.second_session,
            legacy_classroom=self.jss1a,
            legacy_admission_number="MDSJ1A001",
            reason="Legacy placement requires reconciliation.",
        )
        wrong_enrollment, _ = services.create_student_enrollment(
            self.existing_student,
            self.second_session,
            self.jss2a,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE results_enrollmentreconciliationissue "
                        "SET is_resolved = 1, verified_enrollment_id = %s, "
                        "resolved_at = CURRENT_TIMESTAMP, resolved_by_id = %s "
                        "WHERE id = %s",
                        [wrong_enrollment.pk, self.administrator.pk, issue.pk],
                    )
        issue.refresh_from_db()
        self.assertFalse(issue.is_resolved)

        wrong_student = Student.objects.create(
            first_name="Wrong",
            last_name="Enrollment",
            school_student_id="WRONG-ENROLLMENT",
        )
        wrong_enrollment, _ = services.create_student_enrollment(
            wrong_student,
            self.second_session,
            self.jss1a,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EnrollmentReconciliationIssue.objects.filter(pk=issue.pk).update(
                    is_resolved=True,
                    verified_enrollment_id=wrong_enrollment.pk,
                )
        issue.refresh_from_db()
        self.assertFalse(issue.is_resolved)

    def test_new_student_with_same_name_and_distinct_stable_id_is_registerable(self):
        from apps.results.models import Student

        Student.objects.create(
            school_student_id="SAME-NAME-001",
            first_name="Ada",
            last_name="Same",
        )
        self.client.force_login(self.it_user)
        response = self.client.post(reverse("results:register_student"), {
            "academic_session": self.second_session.pk,
            "classroom": self.jss1a.pk,
            "student": "",
            "enrollment_type": "new",
            "school_student_id": "SAME-NAME-002",
            "first_name": "Ada",
            "middle_name": "",
            "last_name": "Same",
            "gender": "",
            "date_of_birth": "",
            "guardian_name": "",
            "guardian_phone": "",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Student.objects.filter(first_name="Ada", last_name="Same").count(), 2)

    def test_repeated_registration_reuses_existing_session_enrollment(self):
        from apps.results.models import StudentEnrollment

        self.client.force_login(self.it_user)
        data = {
            "academic_session": self.second_session.pk,
            "classroom": self.jss1a.pk,
            "student": self.existing_student.pk,
            "enrollment_type": "returning",
            "school_student_id": "",
            "first_name": "",
            "middle_name": "",
            "last_name": "",
            "gender": "",
            "date_of_birth": "",
            "guardian_name": "",
            "guardian_phone": "",
        }
        first_response = self.client.post(reverse("results:register_student"), data)
        first_enrollment = StudentEnrollment.objects.get(
            student=self.existing_student, academic_session=self.second_session
        )
        second_response = self.client.post(reverse("results:register_student"), data)

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)
        self.assertEqual(
            StudentEnrollment.objects.filter(
                student=self.existing_student, academic_session=self.second_session
            ).count(),
            1,
        )
        self.assertRedirects(
            second_response,
            f"{reverse('results:register_student')}?created={first_enrollment.pk}",
            fetch_redirect_response=False,
        )

    def test_registration_permission_can_use_staff_login_without_dashboard_access(self):
        response = self.client.post(reverse("results:staff_login"), {
            "username": "registrar-admin",
            "password": "long-test-password",
        })
        self.assertRedirects(
            response, reverse("results:register_student"), fetch_redirect_response=False
        )
        self.assertEqual(self.client.get(reverse("results:register_student")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("results:staff_dashboard"))["Location"],
            reverse("results:access_denied"),
        )


class Phase2SubjectAllocationTests(TestCase):
    def setUp(self):
        from apps.results.models import AcademicSession, ClassRoom

        self.session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
        )
        self.jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        self.jss1b = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")
        self.jss1c = ClassRoom.objects.create(name="JSS1C", level="jss1", arm="C")
        self.jss2a = ClassRoom.objects.create(name="JSS2A", level="jss2", arm="A")
        self.jss2b = ClassRoom.objects.create(name="JSS2B", level="jss2", arm="B")
        self.jss2c = ClassRoom.objects.create(name="JSS2C", level="jss2", arm="C")
        self.jss3a = ClassRoom.objects.create(name="JSS3A", level="jss3", arm="A")
        self.jss3b = ClassRoom.objects.create(name="JSS3B", level="jss3", arm="B")
        self.jss3c = ClassRoom.objects.create(name="JSS3C", level="jss3", arm="C")
        self.ss1a = ClassRoom.objects.create(name="SS1A", level="ss1", arm="A")
        self.ss1b = ClassRoom.objects.create(name="SS1B", level="ss1", arm="B")
        self.ss1c = ClassRoom.objects.create(name="SS1C", level="ss1", arm="C")
        self.ss2a = ClassRoom.objects.create(name="SS2A", level="ss2", arm="A")
        self.ss2b = ClassRoom.objects.create(name="SS2B", level="ss2", arm="B")
        self.ss2c = ClassRoom.objects.create(name="SS2C", level="ss2", arm="C")
        self.ss3a = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        self.ss3b = ClassRoom.objects.create(name="SS3B", level="ss3", arm="B")
        self.ss3c = ClassRoom.objects.create(name="SS3C", level="ss3", arm="C")

    def _allocate(self, classroom):
        from apps.results import services
        from apps.results.models import EnrollmentSubjectOffering, Student, StudentEnrollment

        student = Student.objects.create(
            school_student_id=f"SUBJECT-{classroom.name}-{Student.objects.count() + 1}",
            first_name="Subject",
            last_name=classroom.name,
        )
        enrollment, _ = services.create_student_enrollment(
            student,
            self.session,
            classroom,
        )
        offerings = services.allocate_enrollment_subjects(enrollment)
        return enrollment, offerings

    def test_jss_all_arms_receive_same_16_subjects(self):
        from apps.academics.models import Subject
        junior_classrooms = (
            self.jss1a, self.jss1b, self.jss1c,
            self.jss2a, self.jss2b, self.jss2c,
            self.jss3a, self.jss3b, self.jss3c,
        )
        for classroom in junior_classrooms:
            _, offerings = self._allocate(classroom)
            self.assertEqual(len(offerings), 16)
            self.assertEqual(
                {offering.subject.name for offering in offerings},
                set(
                    Subject.objects.filter(level="junior").values_list("name", flat=True)
                ),
            )

    def test_science_and_humanities_receive_distinct_subject_sets(self):
        for classroom in (self.ss1a, self.ss2a):
            _, science = self._allocate(classroom)
            self.assertEqual(len(science), 13)
            self.assertNotIn("Literature", {offering.subject.name for offering in science})
        for classroom in (self.ss1b, self.ss2b):
            _, humanities = self._allocate(classroom)
            self.assertEqual(len(humanities), 14)
            self.assertIn("Literature", {offering.subject.name for offering in humanities})
        for classroom in (self.ss3a, self.ss3b, self.ss3c):
            enrollment, offerings = self._allocate(classroom)
            self.assertEqual(offerings, [])
            self.assertFalse(enrollment.subject_offerings.exists())

    def test_phase2_catalogue_names_and_exact_elective_tracks(self):
        from apps.academics.models import Subject

        expected_science = {
            "English Studies": "core",
            "Mathematics": "core",
            "Biology": "science",
            "Chemistry": "science",
            "Physics": "science",
            "Agricultural Science": "science",
            "Digital Technology": "shared",
            "Citizenship & Heritage Studies": "core",
            "C.R.S": "core",
            "Geography": "science",
            "Health Science": "science",
            "Livestock Farming": "shared",
            "Catholic Social Teaching": "core",
        }
        for name, track in expected_science.items():
            subject = Subject.objects.filter(name=name, level="senior").first()
            self.assertIsNotNone(subject)
            self.assertEqual(subject.track, track)

        expected_humanities_tracks = {
            "English Studies": "core",
            "Mathematics": "core",
            "Economics": "arts",
            "Government": "arts",
            "C.R.S": "core",
            "Literature": "arts",
            "Commerce": "arts",
            "Financial Accounting": "arts",
            "History": "arts",
            "Livestock Farming": "shared",
            "Digital Technology": "shared",
            "Citizenship & Heritage Studies": "core",
            "Catholic Social Teaching": "core",
            "Marketing": "arts",
        }
        for name, track in expected_humanities_tracks.items():
            subject = Subject.objects.filter(name=name, level="senior").first()
            self.assertIsNotNone(subject)
            self.assertEqual(subject.track, track)

        humanities_names = {
            "English Studies", "Mathematics", "Economics", "Government",
            "C.R.S", "Literature", "Commerce", "Financial Accounting",
            "History", "Livestock Farming", "Digital Technology",
            "Citizenship & Heritage Studies", "Catholic Social Teaching",
            "Marketing",
        }
        self.assertEqual(
            set(Subject.objects.filter(level="senior").values_list("name", flat=True)),
            set(expected_science) | humanities_names,
        )

    def test_junior_arm_outside_abc_is_rejected(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import ClassRoom, Student, EnrollmentSubjectOffering
        from apps.academics.models import Subject

        classroom = ClassRoom.objects.create(name="JSS1D", level="jss1", arm="D")
        student = Student.objects.create(
            school_student_id="JSS1D-STUDENT",
            first_name="Invalid",
            last_name="Arm",
        )
        enrollment, _ = services.create_student_enrollment(student, self.session, classroom)
        with self.assertRaises(ValidationError):
            services.allocate_enrollment_subjects(enrollment)
        junior_subject = Subject.objects.filter(level="junior").first()
        with self.assertRaises(ValidationError):
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment,
                subject=junior_subject,
                status="offered",
            )

    def test_senior_arm_c_is_not_allocated(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import Student, StudentEnrollment

        for classroom in (self.ss1c, self.ss2c):
            student = Student.objects.create(
                school_student_id=f"{classroom.name}-STUDENT",
                first_name="Business",
                last_name=classroom.name,
            )
            enrollment, _ = services.create_student_enrollment(
                student,
                self.session,
                classroom,
            )
            with self.assertRaises(ValidationError):
                services.allocate_enrollment_subjects(enrollment)
            self.assertFalse(enrollment.subject_offerings.exists())


    def test_ss3_catalogue_combines_all_twenty_senior_subjects(self):
        from apps.results.services import phase2_subject_names_for_classroom
        expected = set(phase2_subject_names_for_classroom(self.ss1a)) | set(
            phase2_subject_names_for_classroom(self.ss1b)
        )
        self.assertEqual(len(expected), 20)
        for classroom in (self.ss3a, self.ss3b, self.ss3c):
            self.assertEqual(set(phase2_subject_names_for_classroom(classroom)), expected)

    def test_duplicate_offering_and_not_offered_status_are_preserved(self):
        from django.core.exceptions import ValidationError
        from apps.results.models import EnrollmentSubjectOffering

        enrollment, offerings = self._allocate(self.jss1a)
        offering = offerings[0]
        offering.status = "not_offered"
        offering.save(update_fields=["status", "updated_at"])
        reallocated = services_allocate(enrollment)
        self.assertEqual(len(reallocated), 16)
        refresh = EnrollmentSubjectOffering.objects.get(pk=offering.pk)
        self.assertEqual(refresh.status, "not_offered")

        with self.assertRaises(ValidationError):
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment,
                subject=offering.subject,
                status="offered",
            )

    def test_historical_allocation_is_not_rewritten_by_catalogue_name_change(self):
        _, offerings = self._allocate(self.jss1a)
        offering = offerings[0]
        original_id = offering.subject_id
        offering.subject.name = "Catalogue Name Changed"
        offering.subject.save(update_fields=["name"])

        reallocated = services_allocate(_get_enrollment(offering))
        refresh = reallocated
        self.assertTrue(
            any(item.subject_id == original_id for item in refresh)
        )

    def test_offered_zero_normal_and_not_offered_result_entries(self):
        from django.core.exceptions import ValidationError
        from apps.academics.models import Department, Subject
        from apps.results.models import ResultEntry, Term

        enrollment, offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        department = Department.objects.get_or_create(name="Result Test")[0]
        first = offerings[0]
        second = offerings[1]
        first.subject.ca_score = 0
        zero_entry = ResultEntry(
            student=enrollment.student,
            term=term,
            subject=first.subject,
            ca_score=0,
            exam_score=0,
        )
        zero_entry.save()
        self.assertEqual(zero_entry.total_score, 0)

        first.status = "not_offered"
        first.save(update_fields=["status"])
        with self.assertRaises(ValidationError):
            ResultEntry.objects.create(
                student=enrollment.student,
                term=term,
                subject=first.subject,
                ca_score=1,
                exam_score=1,
            )

        normal_entry = ResultEntry(
            student=enrollment.student,
            term=term,
            subject=second.subject,
            ca_score=10,
            exam_score=20,
        )
        normal_entry.full_clean()

    def test_published_result_rejects_new_not_offered_or_offering_absent_entry(self):
        from django.core.exceptions import ValidationError
        from apps.academics.models import Department, Subject
        from apps.results.models import ResultEntry, Term, TermResult

        enrollment, offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        TermResult.objects.create(
            student=enrollment.student,
            term=term,
            is_published=True,
        )
        with self.assertRaises(ValidationError):
            ResultEntry.objects.create(
                student=enrollment.student,
                term=term,
                subject=offerings[0].subject,
                ca_score=0,
                exam_score=0,
            )

        department = Department.objects.get_or_create(name="Absent Offering")[0]
        absent_subject = Subject.objects.get_or_create(
            name="Published Absent Subject",
            level="junior",
            department=department,
            defaults={"track": ""},
        )[0]
        with self.assertRaises(ValidationError):
            ResultEntry.objects.create(
                student=enrollment.student,
                term=term,
                subject=absent_subject,
                ca_score=0,
                exam_score=0,
            )

    def test_missing_offered_subject_sets_incomplete_not_average(self):
        from apps.results import services
        from apps.results.models import StudentEnrollment, Term, TermResult

        enrollment, offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        first = offerings[0]
        second = offerings[1]
        first.status = "offered"
        first.save(update_fields=["status"])
        second.status = "offered"
        second.save(update_fields=["status"])
        from apps.results.models import ResultEntry
        ResultEntry.objects.create(
            student=enrollment.student,
            term=term,
            subject=first.subject,
            ca_score=10,
            exam_score=20,
        )
        services.recalculate_term_result_totals(enrollment.student, term)
        term_result = TermResult.objects.get(student=enrollment.student, term=term)
        self.assertTrue(term_result.is_incomplete)
        self.assertIsNone(term_result.overall_total)
        self.assertIsNone(term_result.average)

    def test_incomplete_term_result_can_be_published(self):
        from django.db import connection, transaction
        from apps.results.models import Term, TermResult

        enrollment, _ = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        term_result = TermResult.objects.create(
            student=enrollment.student,
            term=term,
            is_incomplete=True,
            is_published=False,
        )

        # The model must permit publication; authorisation is enforced by the
        # staff approval views, not by treating incomplete scores as forbidden.
        term_result.is_published = True
        term_result.save(update_fields=["is_published"])
        term_result.refresh_from_db()
        self.assertTrue(term_result.is_published)
        self.assertTrue(term_result.is_incomplete)

        # The database guard was intentionally removed by migration 0028.
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE results_termresult SET is_published=1 WHERE id=%s",
                    [term_result.pk],
                )

    def test_incomplete_results_and_their_subject_entries_are_not_ranked(self):
        from apps.results import services
        from apps.results.models import ResultEntry, Term, TermResult

        complete_enrollment, complete_offerings = self._allocate(self.jss1a)
        incomplete_enrollment, incomplete_offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")

        for offering in complete_offerings:
            ResultEntry.objects.create(
                student=complete_enrollment.student,
                term=term,
                subject=offering.subject,
                ca_score=20,
                exam_score=50,
            )
        for offering in incomplete_offerings[:-1]:
            ResultEntry.objects.create(
                student=incomplete_enrollment.student,
                term=term,
                subject=offering.subject,
                ca_score=30,
                exam_score=60,
            )

        services.recalculate_term_result_totals(complete_enrollment.student, term)
        services.recalculate_term_result_totals(incomplete_enrollment.student, term)
        services.recalculate_positions_for_term(term)

        complete_result = TermResult.objects.get(student=complete_enrollment.student, term=term)
        incomplete_result = TermResult.objects.get(student=incomplete_enrollment.student, term=term)
        self.assertFalse(complete_result.is_incomplete)
        self.assertEqual(complete_result.position_in_class, "1st out of 1")
        self.assertTrue(incomplete_result.is_incomplete)
        self.assertEqual(incomplete_result.position_in_class, "")
        self.assertTrue(
            all(
                not entry.position_in_subject
                for entry in ResultEntry.objects.filter(
                    student=incomplete_enrollment.student,
                    term=term,
                )
            )
        )
        self.assertTrue(
            all(
                entry.position_in_subject == "1st"
                for entry in ResultEntry.objects.filter(
                    student=complete_enrollment.student,
                    term=term,
                )
            )
        )

    def test_legacy_enrollment_without_offerings_remains_scoreable(self):
        from apps.results.models import ResultEntry, Student, StudentEnrollment, Term

        term = Term.objects.create(session=self.session, name="first")
        student = Student.objects.create(
            school_student_id="LEGACY-OFFERINGS",
            first_name="Legacy",
            last_name="Student",
        )
        enrollment, _ = __import__(
            "apps.results.services", fromlist=["create_student_enrollment"]
        ).create_student_enrollment(student, self.session, self.jss1a)
        from apps.academics.models import Subject, Department
        department = Department.objects.get_or_create(name="Legacy")[0]
        subject = Subject.objects.get_or_create(
            name="Legacy Historical Subject",
            level="junior",
            department=department,
            defaults={"track": ""},
        )[0]
        entry = ResultEntry(
            student=student,
            term=term,
            subject=subject,
            ca_score=5,
            exam_score=5,
        )
        entry.full_clean()


    def test_subject_offering_rejects_cross_level_and_arm(self):
        from django.core.exceptions import ValidationError
        from apps.academics.models import Department, Subject
        from apps.results.models import EnrollmentSubjectOffering

        enrollment, _ = self._allocate(self.ss1a)
        department = Department.objects.get_or_create(name="Wrong Offering")[0]
        junior_subject = Subject.objects.get_or_create(
            name="Cross Level Junior",
            level="junior",
            department=department,
            defaults={"track": ""},
        )[0]
        with self.assertRaises(ValidationError):
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment,
                subject=junior_subject,
                status="offered",
            )

        humanities_subject = Subject.objects.get_or_create(
            name="Literature",
            level="senior",
            department=Department.objects.get_or_create(name="Senior")[0],
            defaults={"track": "arts"},
        )[0]
        with self.assertRaises(ValidationError):
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment,
                subject=humanities_subject,
                status="offered",
            )

    def test_published_enrollment_freezes_subject_offerings(self):
        from django.core.exceptions import ValidationError
        from django.db import IntegrityError, connection, transaction
        from apps.results.models import EnrollmentSubjectOffering, Term, TermResult

        enrollment, offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        TermResult.objects.create(
            student=enrollment.student,
            term=term,
            is_published=True,
        )
        offering = offerings[0]
        offering.status = "not_offered"
        with self.assertRaises(ValidationError):
            offering.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EnrollmentSubjectOffering.objects.filter(pk=offering.pk).update(
                    status="not_offered"
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM results_enrollmentsubjectoffering WHERE id=%s",
                        [offering.pk],
                    )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_enrollmentsubjectoffering "
                        "(enrollment_id, subject_id, status, updated_at) "
                        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
                        [enrollment.pk, offering.subject_id, "offered"],
                    )

    def test_published_result_entry_cannot_be_reassigned_from_original_context(self):
        from django.core.exceptions import ValidationError
        from django.db import IntegrityError, connection, transaction
        from apps.results.models import ResultEntry, Term, TermResult

        original_enrollment, original_offerings = self._allocate(self.jss1a)
        destination_enrollment, destination_offerings = self._allocate(self.jss1a)
        published_term = Term.objects.create(session=self.session, name="first")
        unpublished_term = Term.objects.create(session=self.session, name="second")
        entry = ResultEntry.objects.create(
            student=original_enrollment.student,
            term=published_term,
            subject=original_offerings[0].subject,
            ca_score=10,
            exam_score=20,
        )
        TermResult.objects.create(
            student=original_enrollment.student,
            term=published_term,
            is_published=True,
        )

        entry.student = destination_enrollment.student
        with self.assertRaises(ValidationError):
            entry.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ResultEntry.objects.filter(pk=entry.pk).update(
                    student_id=destination_enrollment.student_id
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ResultEntry.objects.filter(pk=entry.pk).update(term=unpublished_term)

        with self.assertRaises(ValidationError):
            entry.refresh_from_db()
            entry.subject = destination_offerings[1].subject
            entry.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ResultEntry.objects.filter(pk=entry.pk).update(
                    subject_id=destination_offerings[1].subject_id
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE results_resultentry SET student_id=%s WHERE id=%s",
                        [destination_enrollment.student_id, entry.pk],
                    )

        persisted = ResultEntry.objects.get(pk=entry.pk)
        self.assertEqual(persisted.student_id, original_enrollment.student_id)
        self.assertEqual(persisted.term_id, published_term.pk)

    def test_published_term_result_student_and_term_associations_are_immutable(self):
        from django.core.exceptions import ValidationError
        from django.db import IntegrityError, transaction
        from apps.results.models import Student, Term, TermResult

        enrollment, _ = self._allocate(self.jss1a)
        other_enrollment, _ = self._allocate(self.jss1a)
        published_term = Term.objects.create(session=self.session, name="first")
        other_term = Term.objects.create(session=self.session, name="second")
        summary = TermResult.objects.create(
            student=enrollment.student, term=published_term, is_published=True,
        )

        summary.student = other_enrollment.student
        with self.assertRaises(ValidationError):
            summary.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TermResult.objects.filter(pk=summary.pk).update(term=other_term)

        persisted = TermResult.objects.get(pk=summary.pk)
        self.assertEqual(persisted.student_id, enrollment.student_id)
        self.assertEqual(persisted.term_id, published_term.pk)

    def test_published_result_scores_can_be_corrected_without_reopening(self):
        from apps.results.models import ResultEntry, Term, TermResult
        from django.db import connection

        enrollment, offerings = self._allocate(self.jss1a)
        term = Term.objects.create(session=self.session, name="first")
        entry = ResultEntry.objects.create(
            student=enrollment.student, term=term, subject=offerings[0].subject,
            ca_score=10, exam_score=20,
        )
        TermResult.objects.create(
            student=enrollment.student, term=term, is_published=True,
        )

        entry.ca_score = 18
        entry.exam_score = 55
        entry.save()
        entry.refresh_from_db()
        self.assertEqual(entry.ca_score, 18)
        self.assertEqual(entry.exam_score, 55)

        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE results_resultentry SET ca_score=%s WHERE id=%s",
                [19, entry.pk],
            )
        entry.refresh_from_db()
        self.assertEqual(entry.ca_score, 19)
        self.assertTrue(TermResult.objects.get(student=enrollment.student, term=term).is_published)

    def test_direct_sql_rejects_cross_arm_offering_and_published_score_entry(self):
        from django.db import connection, IntegrityError, transaction
        from apps.academics.models import Department, Subject
        from apps.results.models import ResultEntry, Term, TermResult

        enrollment, science_offerings = self._allocate(self.ss1a)
        department = Department.objects.get_or_create(name="Direct SQL Offering")[0]
        humanities_subject = Subject.objects.get_or_create(
            name="Literature",
            level="senior",
            department=department,
            defaults={"track": "arts"},
        )[0]
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_enrollmentsubjectoffering "
                        "(enrollment_id, subject_id, status, updated_at) "
                        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
                        [enrollment.pk, humanities_subject.pk, "offered"],
                    )

        biology_offering = next(
            item for item in science_offerings if item.subject.name == "Biology"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE results_enrollmentsubjectoffering SET subject_id=%s WHERE id=%s",
                        [humanities_subject.pk, biology_offering.pk],
                    )

        not_offered = next(
            item for item in science_offerings if item.subject.name == "Chemistry"
        )
        term = Term.objects.create(session=self.session, name="first")
        second_term = Term.objects.create(session=self.session, name="second")
        existing_chemistry_entry = ResultEntry.objects.create(
            student=enrollment.student,
            term=term,
            subject=not_offered.subject,
            ca_score=10,
            exam_score=20,
        )
        not_offered.status = "not_offered"
        not_offered.save(update_fields=["status", "updated_at"])
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE results_resultentry SET exam_score=%s WHERE id=%s",
                        [21, existing_chemistry_entry.pk],
                    )

        wrong_track_shared = Subject.objects.create(
            name="Digital Technology",
            level="senior",
            department=department,
            track="science",
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_enrollmentsubjectoffering "
                        "(enrollment_id, subject_id, status, updated_at) "
                        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
                        [enrollment.pk, wrong_track_shared.pk, "offered"],
                    )

        jss1d = ClassRoom.objects.create(name="JSS1D", level="jss1", arm="D")
        invalid_arm_student = Student.objects.create(
            school_student_id="DIRECT-JSS1D",
            first_name="Direct",
            last_name="Invalid Arm",
        )
        from apps.results.services import create_student_enrollment
        invalid_arm_enrollment, _ = create_student_enrollment(
            invalid_arm_student, self.session, jss1d
        )
        junior_subject = Subject.objects.filter(level="junior").first()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_enrollmentsubjectoffering "
                        "(enrollment_id, subject_id, status, updated_at) "
                        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
                        [invalid_arm_enrollment.pk, junior_subject.pk, "offered"],
                    )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_resultentry "
                        "(student_id, term_id, subject_id, ca_score, exam_score) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        [enrollment.student_id, second_term.pk, not_offered.subject_id, 0, 0],
                    )
        ResultEntry.objects.create(
            student=enrollment.student,
            term=term,
            subject=science_offerings[0].subject,
            ca_score=10,
            exam_score=20,
        )
        TermResult.objects.create(
            student=enrollment.student,
            term=term,
            is_published=True,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_resultentry "
                        "(student_id, term_id, subject_id, ca_score, exam_score) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        [
                            enrollment.student_id,
                            term.pk,
                            science_offerings[0].subject_id,
                            0,
                            0,
                        ],
                    )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM results_resultentry "
                        "WHERE student_id = %s AND term_id = %s",
                        [enrollment.student_id, term.pk],
                    )


def services_allocate(enrollment):
    from apps.results import services
    return services.allocate_enrollment_subjects(enrollment)


def _get_enrollment(offering):
    return offering.enrollment


class Phase2CSVRegistrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, Permission, User
        from apps.results.models import AcademicSession, ClassRoom

        cls.registrar_group = Group.objects.create(name="Phase2 Registrars")
        cls.registrar_group.permissions.add(Permission.objects.get(codename="register_students"))
        cls.registrar = User.objects.create_user(
            username="phase2-registrar",
            password="long-test-password",
        )
        cls.registrar.groups.add(cls.registrar_group)
        cls.session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
        )
        cls.jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.ss1c = ClassRoom.objects.create(name="SS1C", level="ss1", arm="C")

    def _upload(self, csv_text, classroom=None):
        from django.core.files.uploadedfile import SimpleUploadedFile
        upload = SimpleUploadedFile(
            "students.csv",
            csv_text.encode("utf-8"),
            content_type="text/csv",
        )
        return self.client.post(reverse("results:bulk_register"), {
            "academic_session": self.session.pk,
            "classroom": (classroom or self.jss1a).pk,
            "csv_file": upload,
        })

    def test_valid_preview_and_confirm_registers_students_in_transaction(self):
        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name,middle_name,"
            "gender,date_of_birth,guardian_name,guardian_phone\n"
            "CSV-001,Okafor,Ada,,F,,Guardian,0800000000\n"
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Preview")
        token = response.context["confirmation_token"]
        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "1 student(s) created")

        from apps.results.models import Student, StudentEnrollment
        student = Student.objects.get(school_student_id="CSV-001")
        enrollment = StudentEnrollment.objects.get(
            student=student,
            academic_session=self.session,
        )
        self.assertEqual(enrollment.admission_number, "MDSJ1A001")
        self.assertEqual(enrollment.subject_offerings.count(), 16)

    def test_invalid_headers_do_not_register(self):
        self.client.force_login(self.registrar)
        response = self._upload("name,id\nAda,CSV-001\n")
        self.assertContains(response, "Missing required columns")

        from apps.results.models import Student, StudentEnrollment
        self.assertFalse(Student.objects.filter(school_student_id="CSV-001").exists())
        self.assertFalse(StudentEnrollment.objects.filter(academic_session=self.session).exists())

    def test_duplicate_row_is_rejected_before_preview(self):
        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-DUP,One,Ada\n"
            "CSV-DUP,One,Ada\n"
        )
        self.assertContains(response, "duplicate School Student ID")

        from apps.results.models import Student
        self.assertFalse(Student.objects.filter(school_student_id="CSV-DUP").exists())

    def test_senior_arm_c_is_rejected(self):
        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-C,Student,Business\n",
            classroom=self.ss1c,
        )
        self.assertContains(response, "arm C")

    def test_unauthorized_user_cannot_preview_or_confirm(self):
        from django.contrib.auth.models import User

        ordinary = User.objects.create_user(
            username="phase2-ordinary",
            password="long-test-password",
            is_staff=True,
        )
        self.client.force_login(ordinary)
        response = self.client.get(reverse("results:bulk_register"))
        self.assertEqual(response.status_code, 302)
        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": "missing"},
        )
        self.assertEqual(confirm.status_code, 302)

    def test_confirm_rejects_altered_preview_payload(self):
        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-ALTER,Original,Student\n"
        )
        token = response.context["confirmation_token"]
        session_key = f"student_csv_preview_{token}"
        payload = self.client.session[session_key]
        payload["rows"][0]["surname"] = "Changed"
        session = self.client.session
        session[session_key] = payload
        session.save()

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "invalid or has been altered")
        from apps.results.models import Student
        self.assertFalse(Student.objects.filter(school_student_id="CSV-ALTER").exists())

    def test_confirm_rejects_expired_preview(self):
        import datetime
        from django.utils import timezone

        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-EXPIRED,Original,Student\n"
        )
        token = response.context["confirmation_token"]
        session_key = f"student_csv_preview_{token}"
        payload = self.client.session[session_key]
        payload["expires_at"] = (
            timezone.now() - datetime.timedelta(minutes=1)
        ).isoformat()
        session = self.client.session
        session[session_key] = payload
        session.save()

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "preview has expired")

    def test_confirm_rejects_existing_student_details_changed_after_preview(self):
        from apps.results.models import Student, StudentEnrollment

        self.client.force_login(self.registrar)
        student = Student.objects.create(
            school_student_id="CSV-EXISTING",
            first_name="Ada",
            middle_name="Ngozi",
            last_name="Okafor",
            gender="F",
            date_of_birth=datetime.date(2010, 4, 5),
            guardian_name="Original Guardian",
            guardian_phone="0800000000",
        )
        response = self._upload(
            "school_student_id,surname,first_name,middle_name,gender,date_of_birth,guardian_name,guardian_phone\n"
            "CSV-EXISTING,Okafor,Ada,Ngozi,F,2010-04-05,Original Guardian,0800000000\n"
        )
        token = response.context["confirmation_token"]
        student.guardian_phone = "0800000001"
        student.save(update_fields=["guardian_phone"])

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "existing student details changed after preview")
        self.assertFalse(
            StudentEnrollment.objects.filter(
                student=student,
                academic_session=self.session,
            ).exists()
        )

    def test_confirm_rejects_enrollment_or_admission_sequence_changed_after_preview(self):
        from apps.results import services
        from apps.results.models import Student, StudentEnrollment

        self.client.force_login(self.registrar)
        student = Student.objects.create(
            school_student_id="CSV-SEQUENCE",
            first_name="Sequence",
            last_name="Student",
        )
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-SEQUENCE,Student,Sequence\n"
        )
        token = response.context["confirmation_token"]
        services.create_student_enrollment(student, self.session, self.jss1a)

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "admission-number sequence changed after preview")
        self.assertEqual(
            StudentEnrollment.objects.filter(
                student=student,
                academic_session=self.session,
            ).count(),
            1,
        )

    def test_confirm_rejects_class_context_changed_after_preview(self):
        from apps.results.models import Student

        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-CLASS-CHANGE,Class,Change\n"
        )
        token = response.context["confirmation_token"]
        self.jss1a.arm = "B"
        self.jss1a.save(update_fields=["arm"])

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "selected academic session or class changed after preview")
        self.assertFalse(Student.objects.filter(school_student_id="CSV-CLASS-CHANGE").exists())

    def test_confirm_requires_explicit_token_and_is_one_transaction(self):
        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-NEW,New,Student\n"
            "CSV-BAD,,Missing\n"
        )
        self.assertContains(response, "Surname and First Name")

        from apps.results.models import Student
        self.assertFalse(Student.objects.filter(school_student_id="CSV-NEW").exists())

    def test_multi_student_batch_preview_and_confirm_uses_bounded_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.results.models import (
            AdmissionNumberSequence,
            EnrollmentSubjectOffering,
            Student,
            StudentEnrollment,
        )

        self.client.force_login(self.registrar)
        header = (
            "school_student_id,surname,first_name,middle_name,"
            "gender,date_of_birth,guardian_name,guardian_phone\n"
        )
        small_rows = "".join(
            f"QSMALL-{i:03d},Surname{i},First{i},,M,,Guardian,0800000000\n"
            for i in range(1, 11)
        )
        large_rows = "".join(
            f"QLARGE-{i:03d},Surname{i},First{i},,F,,Guardian,0800000000\n"
            for i in range(1, 51)
        )

        with CaptureQueriesContext(connection) as small_preview_queries:
            small_preview = self._upload(header + small_rows)
        self.assertEqual(small_preview.status_code, 200)
        small_token = small_preview.context["confirmation_token"]
        with CaptureQueriesContext(connection) as small_confirm_queries:
            small_confirm = self.client.post(
                reverse("results:bulk_register_confirm"),
                {"confirmation_token": small_token},
            )
        self.assertContains(small_confirm, "10 student(s) created")

        with CaptureQueriesContext(connection) as large_preview_queries:
            large_preview = self._upload(header + large_rows)
        self.assertEqual(large_preview.status_code, 200)
        large_token = large_preview.context["confirmation_token"]
        with CaptureQueriesContext(connection) as large_confirm_queries:
            large_confirm = self.client.post(
                reverse("results:bulk_register_confirm"),
                {"confirmation_token": large_token},
            )
        self.assertContains(large_confirm, "50 student(s) created")

        self.assertLessEqual(len(large_preview_queries), 25)
        self.assertLessEqual(len(large_confirm_queries), 35)
        self.assertLessEqual(len(large_preview_queries), len(small_preview_queries))
        self.assertLessEqual(
            abs(len(large_confirm_queries) - len(small_confirm_queries)),
            5,
        )
        self.assertEqual(Student.objects.count(), 60)
        self.assertEqual(
            StudentEnrollment.objects.filter(
                academic_session=self.session, classroom=self.jss1a
            ).count(),
            60,
        )
        self.assertEqual(EnrollmentSubjectOffering.objects.count(), 60 * 16)
        sequence = AdmissionNumberSequence.objects.get(
            academic_session=self.session, classroom=self.jss1a
        )
        self.assertEqual(sequence.next_number, 61)
        last_enrollment = StudentEnrollment.objects.get(
            student__school_student_id="QLARGE-050",
            academic_session=self.session,
        )
        self.assertEqual(last_enrollment.admission_number, "MDSJ1A060")

    def test_reprocessing_existing_students_preserves_identity_enrollments_and_offerings(self):
        from apps.results import services
        from apps.results.models import (
            AcademicSession,
            AdmissionNumberSequence,
            EnrollmentSubjectOffering,
            Student,
            StudentEnrollment,
        )

        self.client.force_login(self.registrar)
        prior_session = AcademicSession.objects.create(
            label="2025/2026",
            start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31),
        )
        reused_student = Student.objects.create(
            school_student_id="CSV-REUSE-01",
            first_name="Chidi",
            middle_name="Kelechi",
            last_name="Eze",
            gender="M",
            date_of_birth=datetime.date(2012, 3, 14),
            guardian_name="Mr Eze",
            guardian_phone="08011112222",
            current_class=self.jss1a,
            admission_number="MDSJ1A001",
        )
        reused_enrollment, _ = services.create_student_enrollment(
            reused_student, self.session, self.jss1a
        )
        offerings = services.allocate_enrollment_subjects(reused_enrollment)
        custom_offering = offerings[0]
        custom_offering.status = "not_offered"
        custom_offering.save(update_fields=["status", "updated_at"])

        promoted_student = Student.objects.create(
            school_student_id="CSV-PROMOTE-01",
            first_name="Ngozi",
            middle_name="Amaka",
            last_name="Obi",
            gender="F",
            guardian_name="Mrs Obi",
            guardian_phone="08033334444",
            current_class=self.jss1a,
            admission_number="LEGACY-PROMOTE-1",
        )
        services.create_student_enrollment(promoted_student, prior_session, self.jss1a)

        response = self._upload(
            "school_student_id,surname,first_name,middle_name,gender,date_of_birth,guardian_name,guardian_phone\n"
            "CSV-REUSE-01,Eze,Chidi,,,,,\n"
            "CSV-PROMOTE-01,Obi,Ngozi,,,,,\n"
        )
        self.assertEqual(response.status_code, 200)
        token = response.context["confirmation_token"]

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "0 student(s) created; 1 enrollment(s) created")

        # Token is single-use: replaying it must redirect without creating duplicates.
        replay = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertEqual(replay.status_code, 302)

        reused_student.refresh_from_db()
        promoted_student.refresh_from_db()
        self.assertEqual(reused_student.middle_name, "Kelechi")
        self.assertEqual(reused_student.guardian_name, "Mr Eze")
        self.assertEqual(reused_student.guardian_phone, "08011112222")
        self.assertEqual(promoted_student.middle_name, "Amaka")
        self.assertEqual(promoted_student.guardian_phone, "08033334444")
        # Prior-session student keeps historical snapshot admission_number on Student.
        self.assertEqual(promoted_student.admission_number, "LEGACY-PROMOTE-1")

        self.assertEqual(
            Student.objects.filter(school_student_id="CSV-REUSE-01").count(), 1
        )
        self.assertEqual(
            StudentEnrollment.objects.filter(
                student=reused_student, academic_session=self.session
            ).count(),
            1,
        )
        self.assertEqual(
            EnrollmentSubjectOffering.objects.filter(enrollment=reused_enrollment).count(),
            16,
        )
        custom_offering.refresh_from_db()
        self.assertEqual(custom_offering.status, "not_offered")

        promoted_enrollment = StudentEnrollment.objects.get(
            student=promoted_student, academic_session=self.session
        )
        self.assertEqual(promoted_enrollment.admission_number, "MDSJ1A002")
        self.assertEqual(promoted_enrollment.subject_offerings.count(), 16)
        self.assertEqual(
            AdmissionNumberSequence.objects.get(
                academic_session=self.session, classroom=self.jss1a
            ).next_number,
            3,
        )

    def test_confirm_rolls_back_entire_batch_when_late_row_conflicts(self):
        from apps.results.models import (
            AdmissionNumberSequence,
            EnrollmentSubjectOffering,
            Student,
            StudentEnrollment,
        )

        self.client.force_login(self.registrar)
        response = self._upload(
            "school_student_id,surname,first_name\n"
            "CSV-ATOMIC-1,One,Ada\n"
            "CSV-ATOMIC-2,Two,Bola\n"
            "CSV-ATOMIC-3,Three,Chike\n"
        )
        token = response.context["confirmation_token"]
        Student.objects.create(
            school_student_id="CSV-ATOMIC-3",
            first_name="Chike",
            last_name="Three",
        )

        confirm = self.client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": token},
        )
        self.assertContains(confirm, "was registered after preview")
        self.assertFalse(Student.objects.filter(school_student_id="CSV-ATOMIC-1").exists())
        self.assertFalse(Student.objects.filter(school_student_id="CSV-ATOMIC-2").exists())
        self.assertEqual(
            StudentEnrollment.objects.filter(academic_session=self.session).count(), 0
        )
        self.assertEqual(EnrollmentSubjectOffering.objects.count(), 0)
        self.assertFalse(
            AdmissionNumberSequence.objects.filter(
                academic_session=self.session, classroom=self.jss1a
            ).exists()
        )

    def test_jss_and_ss_arms_receive_exact_subjects_and_admission_numbers_via_csv(self):
        from apps.results import services
        from apps.results.models import ClassRoom, StudentEnrollment

        self.client.force_login(self.registrar)
        jss1b = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")
        jss1c = ClassRoom.objects.create(name="JSS1C", level="jss1", arm="C")
        ss1a = ClassRoom.objects.create(name="SS1A", level="ss1", arm="A")
        ss1b = ClassRoom.objects.create(name="SS1B", level="ss1", arm="B")

        cases = [
            (jss1b, "MDSJ1B001", set(services.JUNIOR_PHASE2_SUBJECTS)),
            (jss1c, "MDSJ1C001", set(services.JUNIOR_PHASE2_SUBJECTS)),
            (ss1a, "MDSS1A001", set(services.SCIENCE_PHASE2_SUBJECTS)),
            (ss1b, "MDSS1B001", set(services.HUMANITIES_PHASE2_SUBJECTS)),
        ]
        for classroom, expected_number, expected_subjects in cases:
            student_id = f"CSV-{classroom.name}-01"
            preview = self._upload(
                "school_student_id,surname,first_name\n"
                f"{student_id},Student,{classroom.name}\n",
                classroom=classroom,
            )
            self.assertEqual(preview.status_code, 200)
            token = preview.context["confirmation_token"]
            confirm = self.client.post(
                reverse("results:bulk_register_confirm"),
                {"confirmation_token": token},
            )
            self.assertContains(confirm, "1 student(s) created")
            enrollment = StudentEnrollment.objects.get(
                student__school_student_id=student_id,
                academic_session=self.session,
            )
            self.assertEqual(enrollment.admission_number, expected_number)
            self.assertEqual(
                {o.subject.name for o in enrollment.subject_offerings.select_related("subject")},
                expected_subjects,
            )

    def test_bulk_allocation_respects_published_result_freeze_and_leaves_scores_untouched(self):
        from django.core.exceptions import ValidationError
        from apps.results import services
        from apps.results.models import ResultEntry, Student, Term, TermResult

        term = Term.objects.create(session=self.session, name="first")
        student = Student.objects.create(
            school_student_id="CSV-PUBLISHED-LEGACY",
            first_name="Published",
            last_name="Legacy",
        )
        enrollment, _ = services.create_student_enrollment(
            student, self.session, self.jss1a
        )
        TermResult.objects.create(
            student=student,
            term=term,
            overall_total=90,
            average=90,
            is_published=True,
        )
        with self.assertRaises(ValidationError):
            services.allocate_enrollments_subjects_bulk([enrollment], self.jss1a)
        self.assertFalse(enrollment.subject_offerings.exists())
        self.assertFalse(ResultEntry.objects.filter(student=student).exists())


class Phase2CSVRegistrationPostgresTests(TransactionTestCase):
    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL concurrency and trigger checks require a PostgreSQL test database",
    )
    def test_postgresql_concurrent_csv_confirmations_serialize_without_duplicate_numbers(self):
        from django.contrib.auth.models import Group, Permission, User
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.results.models import AcademicSession, ClassRoom, Student, StudentEnrollment

        registrar_group, _ = Group.objects.get_or_create(name="Phase2 PG Registrars")
        registrar_group.permissions.add(Permission.objects.get(codename="register_students"))
        user_a = User.objects.create_user(username="pg-reg-a", password="long-test-password")
        user_b = User.objects.create_user(username="pg-reg-b", password="long-test-password")
        user_a.groups.add(registrar_group)
        user_b.groups.add(registrar_group)

        session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
        )
        jss1a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")

        def make_preview_token(username, prefix):
            client = Client()
            client.force_login(User.objects.get(username=username))
            rows = ["school_student_id,surname,first_name"] + [
                f"{prefix}-{i:02d},Surname{i},First{i}" for i in range(1, 6)
            ]
            upload = SimpleUploadedFile(
                f"{prefix}.csv",
                ("\n".join(rows) + "\n").encode("utf-8"),
                content_type="text/csv",
            )
            resp = client.post(
                reverse("results:bulk_register"),
                {
                    "academic_session": session.pk,
                    "classroom": jss1a.pk,
                    "csv_file": upload,
                },
            )
            self.assertEqual(resp.status_code, 200)
            return client, resp.context["confirmation_token"]

        client_a, token_a = make_preview_token("pg-reg-a", "PGA")
        client_b, token_b = make_preview_token("pg-reg-b", "PGB")

        barrier = threading.Barrier(2)
        results = []

        def confirm_batch(client, token):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                resp = client.post(
                    reverse("results:bulk_register_confirm"),
                    {"confirmation_token": token},
                )
                results.append(resp.content.decode("utf-8"))
            finally:
                close_old_connections()

        t1 = threading.Thread(target=confirm_batch, args=(client_a, token_a))
        t2 = threading.Thread(target=confirm_batch, args=(client_b, token_b))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        successes = [html for html in results if "5 student(s) created" in html]
        stale_rejections = [
            html for html in results if "admission-number sequence changed after preview" in html
        ]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(stale_rejections), 1)
        self.assertEqual(Student.objects.count(), 5)
        numbers = sorted(
            StudentEnrollment.objects.filter(
                academic_session=session, classroom=jss1a
            ).values_list("admission_number", flat=True)
        )
        self.assertEqual(
            numbers,
            ["MDSJ1A001", "MDSJ1A002", "MDSJ1A003", "MDSJ1A004", "MDSJ1A005"],
        )

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL trigger checks require a PostgreSQL test database",
    )
    def test_postgresql_bulk_csv_confirm_enforces_offering_triggers(self):
        from django.contrib.auth.models import Group, Permission, User
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.db import IntegrityError, transaction
        from apps.results.models import AcademicSession, ClassRoom, StudentEnrollment

        registrar_group, _ = Group.objects.get_or_create(name="Phase2 PG Trigger Reg")
        registrar_group.permissions.add(Permission.objects.get(codename="register_students"))
        user = User.objects.create_user(username="pg-trig-reg", password="long-test-password")
        user.groups.add(registrar_group)

        session = AcademicSession.objects.create(
            label="2026/2027",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31),
            is_current=True,
        )
        ss1a = ClassRoom.objects.create(name="SS1A", level="ss1", arm="A")
        client = Client()
        client.force_login(user)
        upload = SimpleUploadedFile(
            "ss1a.csv",
            b"school_student_id,surname,first_name\nPG-SS1A-1,Science,Student\n",
            content_type="text/csv",
        )
        preview = client.post(
            reverse("results:bulk_register"),
            {"academic_session": session.pk, "classroom": ss1a.pk, "csv_file": upload},
        )
        confirm = client.post(
            reverse("results:bulk_register_confirm"),
            {"confirmation_token": preview.context["confirmation_token"]},
        )
        self.assertContains(confirm, "1 student(s) created")
        enrollment = StudentEnrollment.objects.get(student__school_student_id="PG-SS1A-1")
        self.assertEqual(enrollment.subject_offerings.count(), 13)

        humanities_only = Subject.objects.get(name="Literature", level="senior")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO results_enrollmentsubjectoffering "
                        "(enrollment_id, subject_id, status, updated_at) "
                        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
                        [enrollment.pk, humanities_only.pk, "offered"],
                    )


class RecalculatePositionsServiceTests(TestCase):
    """Directly tests the shared ranking service in isolation from any view."""

    def test_legacy_current_class_alone_does_not_affect_ranking(self):
        from apps.results import services
        from apps.results.models import ResultEntry, Student, Term, TermResult

        session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31), is_current=True,
        )
        term = Term.objects.create(session=session, name="first")
        classroom = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        department = Department.objects.create(name="Legacy Ranking")
        subject = Subject.objects.create(name="English", department=department, level="junior")
        student = Student.objects.create(
            first_name="Legacy",
            last_name="Snapshot",
            admission_number="LEGACY-001",
            current_class=classroom,
        )
        ResultEntry.objects.create(
            student=student,
            term=term,
            subject=subject,
            ca_score=30,
            exam_score=70,
        )
        services.recalculate_term_result_totals(student, term)
        services.recalculate_positions_for_term(term)

        term_result = TermResult.objects.get(student=student, term=term)
        self.assertFalse(term_result.position_in_class)
        self.assertFalse(ResultEntry.objects.get(student=student, term=term).position_in_subject)

    def test_published_ss3_results_with_blank_positions_are_repaired(self):
        from apps.results import services
        from apps.results.models import (
            EnrollmentSubjectOffering, ResultEntry, StudentEnrollment, TermResult,
        )

        session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31), is_current=True,
        )
        term = Term.objects.create(session=session, name="first", is_current=True)
        classroom = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        department = Department.objects.create(name="SS3 Published Ranking")
        subject = Subject.objects.create(
            name="English Studies", department=department, level="senior", track="core"
        )
        students = [
            Student.objects.create(first_name="SS3", last_name="Top", admission_number="SS3-RANK-001"),
            Student.objects.create(first_name="SS3", last_name="Next", admission_number="SS3-RANK-002"),
        ]
        for index, student in enumerate(students, start=1):
            enrollment = StudentEnrollment.objects.create(
                student=student, academic_session=session, classroom=classroom,
                admission_number=f"SS3RANK{index:03d}", sequence=index,
            )
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment, subject=subject, status="offered",
            )
        # Bulk creation models already-recorded, valid SS3 scores without
        # re-running the score-entry form's offering validation.
        ResultEntry.objects.bulk_create([
            ResultEntry(student=students[0], term=term, subject=subject, ca_score=30, exam_score=60),
            ResultEntry(student=students[1], term=term, subject=subject, ca_score=20, exam_score=50),
        ])
        TermResult.objects.create(
            student=students[0], term=term, overall_total=90, average=90,
            is_published=True, position_in_class="",
        )
        TermResult.objects.create(
            student=students[1], term=term, overall_total=70, average=70,
            is_published=True, position_in_class="",
        )

        services.recalculate_positions_for_term(term)

        self.assertEqual(
            TermResult.objects.get(student=students[0], term=term).position_in_class,
            "1st out of 2",
        )
        self.assertEqual(
            TermResult.objects.get(student=students[1], term=term).position_in_class,
            "2nd out of 2",
        )
        self.assertEqual(
            ResultEntry.objects.get(student=students[0], term=term).position_in_subject,
            "1st",
        )
        second_entry = ResultEntry.objects.get(student=students[1], term=term)
        self.assertEqual(second_entry.position_in_subject, "2nd")
        self.assertEqual(second_entry.subject_class_average, 80)

    def test_combined_ss3_ranks_saved_average_even_when_incomplete_flag_is_set(self):
        from apps.results import services
        from apps.results.models import ResultEntry, StudentEnrollment, TermResult

        session = AcademicSession.objects.create(
            label="2028/2029", start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 7, 31), is_current=True,
        )
        term = Term.objects.create(session=session, name="first")
        ss3a = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        ss3b = ClassRoom.objects.create(name="SS3B", level="ss3", arm="B")
        students = []
        for index, (classroom, average, incomplete) in enumerate(
            ((ss3a, 88, True), (ss3b, 88, False), (ss3b, 72, False)), start=1
        ):
            student = Student.objects.create(
                first_name="Policy", last_name=f"Student{index}",
                admission_number=f"SS3-POLICY-{index}", is_active=(index != 1),
            )
            StudentEnrollment.objects.create(
                student=student, academic_session=session, classroom=classroom,
                admission_number=f"SS3POL{index:03d}", sequence=index,
            )
            TermResult.objects.create(
                student=student, term=term, overall_total=average * 6,
                average=average, is_incomplete=incomplete, is_published=True,
            )
            students.append(student)

        services.recalculate_positions_for_term(term)
        self.assertEqual(
            TermResult.objects.get(student=students[0], term=term).position_in_class,
            "1st out of 3",
        )
        self.assertEqual(
            TermResult.objects.get(student=students[1], term=term).position_in_class,
            "1st out of 3",
        )
        self.assertEqual(
            TermResult.objects.get(student=students[2], term=term).position_in_class,
            "3rd out of 3",
        )

    def test_session_can_switch_ss3_to_separate_arm_policy(self):
        from apps.results import services
        from apps.results.models import StudentEnrollment, TermResult

        session = AcademicSession.objects.create(
            label="2029/2030", start_date=datetime.date(2029, 9, 1),
            end_date=datetime.date(2030, 7, 31), ss3_ranking_mode="separate",
        )
        term = Term.objects.create(session=session, name="first")
        ss3a = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        ss3b = ClassRoom.objects.create(name="SS3B", level="ss3", arm="B")
        students = []
        for index, (classroom, average) in enumerate(((ss3a, 90), (ss3b, 80)), start=1):
            student = Student.objects.create(
                first_name="Separate", last_name=f"Student{index}",
                admission_number=f"SS3-SEPARATE-{index}",
            )
            StudentEnrollment.objects.create(
                student=student, academic_session=session, classroom=classroom,
                admission_number=f"SS3SEP{index:03d}", sequence=1,
            )
            TermResult.objects.create(
                student=student, term=term, overall_total=average * 6,
                average=average,
            )
            students.append(student)
        services.recalculate_positions_for_term(term)
        self.assertEqual(
            TermResult.objects.get(student=students[0], term=term).position_in_class,
            "1st out of 1",
        )
        self.assertEqual(
            TermResult.objects.get(student=students[1], term=term).position_in_class,
            "1st out of 1",
        )

    def test_ss3_overall_positions_combine_all_ss3_classroom_records(self):
        from apps.results import services
        from apps.results.models import (
            EnrollmentSubjectOffering, ResultEntry, StudentEnrollment, TermResult,
        )

        session = AcademicSession.objects.create(
            label="2027/2028", start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 7, 31), is_current=True,
        )
        term = Term.objects.create(session=session, name="first")
        ss3a = ClassRoom.objects.create(name="SS3A", level="ss3", arm="A")
        ss3b = ClassRoom.objects.create(name="SS3B", level="ss3", arm="B")
        department = Department.objects.create(name="SS3 Combined Rank")
        subject = Subject.objects.create(
            name="English Studies", department=department, level="senior", track="core"
        )
        learners = []
        for index, (classroom, average) in enumerate(((ss3a, 90), (ss3b, 80)), start=1):
            student = Student.objects.create(
                first_name="Combined", last_name=f"Learner{index}",
                admission_number=f"SS3-COMBINED-{index}",
            )
            enrollment = StudentEnrollment.objects.create(
                student=student, academic_session=session, classroom=classroom,
                admission_number=f"SS3COMB{index:03d}", sequence=1,
            )
            EnrollmentSubjectOffering.objects.create(
                enrollment=enrollment, subject=subject, status="offered"
            )
            ResultEntry.objects.create(
                student=student, term=term, subject=subject,
                ca_score=min(30, average / 2), exam_score=average - min(30, average / 2),
            )
            TermResult.objects.create(
                student=student, term=term, overall_total=average, average=average,
            )
            learners.append(student)

        services.recalculate_positions_for_term(term)
        self.assertEqual(
            TermResult.objects.get(student=learners[0], term=term).position_in_class,
            "1st out of 2",
        )
        self.assertEqual(
            TermResult.objects.get(student=learners[1], term=term).position_in_class,
            "2nd out of 2",
        )

    def test_positions_never_cross_class_boundaries(self):
        from apps.results import services
        from apps.results.models import ResultEntry, TermResult

        session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31), is_current=True,
        )
        term = Term.objects.create(session=session, name="first", is_current=True)
        department = Department.objects.create(name="Core")
        subject = Subject.objects.create(name="English", department=department, level="junior")

        class_a = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        class_b = ClassRoom.objects.create(name="JSS1B", level="jss1", arm="B")

        # Weakest student in Class A scores higher than the strongest in Class B.
        weak_in_a = Student.objects.create(admission_number="A/1", first_name="Weak", last_name="InA", current_class=class_a)
        strong_in_a = Student.objects.create(admission_number="A/2", first_name="Strong", last_name="InA", current_class=class_a)
        strong_in_b = Student.objects.create(admission_number="B/1", first_name="Strong", last_name="InB", current_class=class_b)
        from apps.results.models import StudentEnrollment
        for student, classroom, number in [
            (weak_in_a, class_a, "MDSJ1A001"),
            (strong_in_a, class_a, "MDSJ1A002"),
            (strong_in_b, class_b, "MDSJ1B001"),
        ]:
            StudentEnrollment.objects.create(
                student=student,
                academic_session=session,
                classroom=classroom,
                admission_number=number,
            )

        ResultEntry.objects.create(student=weak_in_a, term=term, subject=subject, ca_score=20, exam_score=40)
        ResultEntry.objects.create(student=strong_in_a, term=term, subject=subject, ca_score=30, exam_score=70)
        ResultEntry.objects.create(student=strong_in_b, term=term, subject=subject, ca_score=10, exam_score=20)

        for student in [weak_in_a, strong_in_a, strong_in_b]:
            services.recalculate_term_result_totals(student, term)
        services.recalculate_positions_for_term(term)

        weak_entry = ResultEntry.objects.get(student=weak_in_a, term=term, subject=subject)
        strong_entry = ResultEntry.objects.get(student=strong_in_a, term=term, subject=subject)

        # Within Class A, weak_in_a must be LAST (2nd out of 2 in that class),
        # never boosted by comparison against the lower-scoring Class B student.
        self.assertEqual(weak_entry.position_in_subject, "2nd")
        self.assertEqual(strong_entry.position_in_subject, "1st")

        # Class B's single student must be ranked only within Class B (1st
        # out of 1), not penalized for scoring lower than Class A students.
        b_term_result = TermResult.objects.get(student=strong_in_b, term=term)
        self.assertEqual(b_term_result.position_in_class, "1st out of 1")


class StaffPrintViewTests(TestCase):
    """
    Covers the print-without-scratch-card staff views added for form
    teachers/admin — must require staff login, and must actually show
    the requested student/class's real data.
    """

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group, User
        from apps.results.models import ResultEntry, TermResult

        cls.staff_user = User.objects.create_user(
            username="printstaff", password="testpass123"
        )
        cls.staff_user.groups.add(Group.objects.get(name="IT Staff"))
        session = AcademicSession.objects.create(
            label="2025/2026", start_date=datetime.date(2025, 9, 1),
            end_date=datetime.date(2026, 7, 31), is_current=True,
        )
        cls.session = session
        cls.term = Term.objects.create(session=session, name="first", is_current=True)
        cls.second_term = Term.objects.create(session=session, name="second")
        cls.third_term = Term.objects.create(session=session, name="third")
        cls.classroom = ClassRoom.objects.create(name="JSS1A", level="jss1", arm="A")
        cls.student = Student.objects.create(
            admission_number="PRINT/0001", first_name="Print", last_name="Test",
            current_class=cls.classroom,
        )
        cls.draft_student = Student.objects.create(
            admission_number="OLD-DRAFT",
            first_name="Draft",
            last_name="Student",
            current_class=cls.classroom,
        )
        cls.blocked_student = Student.objects.create(
            admission_number="OLD-BLOCKED",
            first_name="Blocked",
            last_name="Student",
            current_class=cls.classroom,
        )
        cls.incomplete_student = Student.objects.create(
            admission_number="OLD-INCOMPLETE",
            first_name="Incomplete",
            last_name="Student",
            current_class=cls.classroom,
        )
        from apps.results.models import SessionResult, StudentEnrollment
        for student, admission_number in [
            (cls.student, "MDSJ1A001"),
            (cls.draft_student, "MDSJ1A002"),
            (cls.blocked_student, "MDSJ1A003"),
            (cls.incomplete_student, "MDSJ1A004"),
        ]:
            StudentEnrollment.objects.create(
                student=student,
                academic_session=session,
                classroom=cls.classroom,
                admission_number=admission_number,
                sequence=int(admission_number[-3:]),
            )
        department = Department.objects.create(name="Print Test Dept")
        subject = Subject.objects.create(name="Print Subject", department=department, level="junior")
        cls.subject = subject
        for term in (cls.term, cls.second_term, cls.third_term):
            ResultEntry.objects.create(
                student=cls.student, term=term, subject=subject, ca_score=20, exam_score=50
            )
            TermResult.objects.create(
                student=cls.student,
                term=term,
                overall_total=70,
                average=70,
                is_published=True,
            )
        TermResult.objects.create(
            student=cls.draft_student, term=cls.term, is_published=False
        )
        TermResult.objects.create(
            student=cls.blocked_student, term=cls.term, is_published=True, is_blocked=True
        )
        ResultEntry.objects.create(
            student=cls.incomplete_student,
            term=cls.term,
            subject=subject,
            ca_score=20,
            exam_score=50,
        )
        TermResult.objects.create(
            student=cls.incomplete_student,
            term=cls.term,
            overall_total=70,
            average=None,
            is_published=False,
            is_incomplete=True,
        )
        SessionResult.objects.create(
            student=cls.student, session=session, cumulative_total=210, is_published=True
        )
        SessionResult.objects.create(
            student=cls.draft_student, session=session, cumulative_total=100, is_published=False
        )

    def test_individual_print_requires_staff_login(self):
        url = reverse("results:staff_result_print", args=[self.student.id, self.term.id])
        response = self.client.get(url, follow=True)
        self.assertIn("login", response.request["PATH_INFO"].lower())

    def test_individual_print_shows_correct_student_when_logged_in(self):
        self.client.force_login(self.staff_user)
        url = reverse("results:staff_result_print", args=[self.student.id, self.term.id])
        response = self.client.get(url)
        self.assertContains(response, "Test Print")  # full_name is "Last First"
        self.assertContains(response, "Print Subject")

    def test_individual_print_does_not_require_scratch_card(self):
        """The whole point of this view: no PIN/serial needed at all."""
        self.client.force_login(self.staff_user)
        url = reverse("results:staff_result_print", args=[self.student.id, self.term.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_first_second_and_third_term_use_the_same_session_admission_number(self):
        self.client.force_login(self.staff_user)
        for term in (self.term, self.second_term, self.third_term):
            response = self.client.get(reverse(
                "results:staff_result_print", args=[self.student.id, term.id]
            ))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "MDSJ1A001")
            self.assertNotContains(response, "PRINT/0001")

    def test_individual_print_rejects_unpublished_and_blocked_results(self):
        self.client.force_login(self.staff_user)
        for student in (self.draft_student, self.blocked_student):
            response = self.client.get(reverse(
                "results:staff_result_print", args=[student.id, self.term.id]
            ))
            self.assertEqual(response.status_code, 404)

    def test_incomplete_published_results_are_excluded_from_all_term_prints(self):
        self.client.force_login(self.staff_user)
        individual = self.client.get(reverse(
            "results:staff_result_print",
            args=[self.incomplete_student.id, self.term.id],
        ))
        self.assertEqual(individual.status_code, 404)

        query = (
            f"session={self.term.session_id}&term={self.term.id}"
            f"&classroom={self.classroom.id}"
        )
        class_print = self.client.get(
            f"{reverse('results:staff_class_results_print')}?{query}"
        )
        term_master = self.client.get(
            f"{reverse('results:master_sheet')}?result_type=term&{query}"
        )
        for response in (class_print, term_master):
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "Incomplete Student")

    def test_class_bulk_print_requires_staff_login(self):
        response = self.client.get(reverse("results:staff_class_results_print"), follow=True)
        self.assertIn("login", response.request["PATH_INFO"].lower())

    def test_class_bulk_print_lists_every_student_in_class(self):
        self.client.force_login(self.staff_user)
        url = (
            f"{reverse('results:staff_class_results_print')}?session={self.term.session_id}"
            f"&term={self.term.id}&classroom={self.classroom.id}"
        )
        response = self.client.get(url)
        self.assertContains(response, "Test Print")

    def test_class_bulk_print_loads_grade_bands_once_for_all_subject_rows(self):
        self.client.force_login(self.staff_user)
        url = (
            f"{reverse('results:staff_class_results_print')}?session={self.term.session_id}"
            f"&term={self.term.id}&classroom={self.classroom.id}"
        )
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        grade_band_queries = [
            query for query in queries
            if "gradeband" in query["sql"].lower()
        ]
        self.assertEqual(len(grade_band_queries), 1)

    def test_class_print_excludes_unpublished_and_blocked_results(self):
        self.client.force_login(self.staff_user)
        url = (
            f"{reverse('results:staff_class_results_print')}?session={self.term.session_id}"
            f"&term={self.term.id}&classroom={self.classroom.id}"
        )
        response = self.client.get(url)

        self.assertContains(response, "Test Print")
        self.assertNotContains(response, "Draft Student")
        self.assertNotContains(response, "Blocked Student")

    def test_master_sheet_and_promotion_print_only_published_session_results(self):
        self.client.force_login(self.staff_user)
        query = f"session={self.session.pk}&classroom={self.classroom.pk}"
        master_sheet = self.client.get(
            f"{reverse('results:master_sheet')}?result_type=session_cumulative&{query}"
        )
        promotion_results = self.client.get(
            f"{reverse('results:promotion_results')}?{query}"
        )

        for response in (master_sheet, promotion_results):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Test Print")
            self.assertNotContains(response, "Draft Student")
        self.assertContains(master_sheet, "MDSJ1A001")
        self.assertContains(promotion_results, "MDSJ1A001")


class EnrollmentBackfillMigrationTests(TransactionTestCase):
    def test_legacy_students_are_reported_without_creating_active_enrollments(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        migrate_from = [("results", "0004_it_staff_dashboard_permission")]
        migrate_to = [("results", "0008_strict_reconciliation_resolution")]

        executor = MigrationExecutor(connection)
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps

        try:
            AcademicSessionV4 = old_apps.get_model("results", "AcademicSession")
            ClassRoomV4 = old_apps.get_model("results", "ClassRoom")
            StudentV4 = old_apps.get_model("results", "Student")
            TermV4 = old_apps.get_model("results", "Term")
            SessionResultV4 = old_apps.get_model("results", "SessionResult")
            TermResultV4 = old_apps.get_model("results", "TermResult")

            session = AcademicSessionV4.objects.create(
                label="2025/2026",
                start_date=datetime.date(2025, 9, 1),
                end_date=datetime.date(2026, 7, 31),
                is_current=True,
            )
            classroom = ClassRoomV4.objects.create(
                name="JSS1A", level="jss1", arm="A"
            )
            active_student = StudentV4.objects.create(
                admission_number="MDSJ1A001",
                first_name="Active",
                last_name="Snapshot",
                current_class=classroom,
                is_active=True,
            )
            inactive_student = StudentV4.objects.create(
                admission_number="MDSJ1A002",
                first_name="Inactive",
                last_name="Snapshot",
                current_class=classroom,
                is_active=False,
            )
            uncertain_student = StudentV4.objects.create(
                admission_number="",
                first_name="Uncertain",
                last_name="Snapshot",
                is_active=True,
            )
            term = TermV4.objects.create(session=session, name="first")
            TermResultV4.objects.create(
                student=active_student,
                term=term,
                overall_total=80,
                average=80,
            )
            SessionResultV4.objects.create(
                student=active_student,
                session=session,
                cumulative_total=80,
                is_published=True,
            )

            executor = MigrationExecutor(connection)
            executor.migrate(migrate_to)
            new_apps = executor.loader.project_state(migrate_to).apps
            EnrollmentV5 = new_apps.get_model("results", "StudentEnrollment")
            IssueV5 = new_apps.get_model("results", "EnrollmentReconciliationIssue")
            StudentV5 = new_apps.get_model("results", "Student")
            SessionResultV5 = new_apps.get_model("results", "SessionResult")
            TermResultV5 = new_apps.get_model("results", "TermResult")

            self.assertEqual(EnrollmentV5.objects.count(), 0)
            self.assertEqual(StudentV5.objects.count(), 3)
            self.assertEqual(TermResultV5.objects.count(), 1)
            self.assertEqual(SessionResultV5.objects.count(), 1)
            issues = {
                issue.student.first_name: issue
                for issue in IssueV5.objects.select_related("student")
            }
            self.assertIn("unverified session snapshots", issues["Active"].reason)
            self.assertIn("inactive", issues["Inactive"].reason)
            self.assertIn("class placement is missing", issues["Uncertain"].reason)
            self.assertFalse(any(issue.is_resolved for issue in issues.values()))
            self.assertTrue(
                all(issue.verified_enrollment is None for issue in issues.values())
            )
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
