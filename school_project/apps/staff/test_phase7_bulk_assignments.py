import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import Department, Subject
from apps.results.models import AcademicSession, ClassRoom
from .models import ClassTeacherAssignment, StaffMember, TeachingAssignment


User = get_user_model()


class BulkTeachingAssignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.session = AcademicSession.objects.create(
            label="2026/2027", start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 7, 31), is_current=True,
        )
        cls.jss1a = ClassRoom.objects.create(name="JSS1A-P7", level="jss1", arm="A")
        cls.jss1b = ClassRoom.objects.create(name="JSS1B-P7", level="jss1", arm="B")
        cls.department = Department.objects.create(name="Phase 7 Bulk Assignment Tests")
        cls.math = Subject.objects.create(
            name="Mathematics", department=cls.department, level="junior"
        )
        cls.teacher_user = User.objects.create_user(
            username="phase7-teacher", password="Strong-pass-123"
        )
        cls.teacher = StaffMember.objects.create(
            full_name="Phase Seven Teacher", role_title="Form Teacher",
            category="teaching", user=cls.teacher_user,
        )
        cls.admin = User.objects.create_superuser(
            username="phase7-admin", email="phase7-admin@example.test",
            password="Strong-pass-123",
        )

    def test_admin_assigns_one_subject_across_multiple_class_arms(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("staff:bulk_teaching_assignments"), {
            "mode": "subject",
            "teacher": self.teacher.pk,
            "academic_session": self.session.pk,
            "classrooms": [self.jss1a.pk, self.jss1b.pk],
            "subject": self.math.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            TeachingAssignment.objects.filter(
                teacher=self.teacher, academic_session=self.session,
                subject=self.math, is_active=True,
            ).count(), 2,
        )

    def test_form_teacher_can_assign_self_only_within_own_class(self):
        from django.contrib.auth.models import Group
        self.teacher_user.groups.add(Group.objects.get_or_create(name="Teachers")[0])
        ClassTeacherAssignment.objects.create(
            teacher=self.teacher, academic_session=self.session, classroom=self.jss1a
        )
        self.client.force_login(self.teacher_user)
        response = self.client.post(reverse("staff:bulk_teaching_assignments"), {
            "mode": "subject",
            "teacher": self.teacher.pk,
            "academic_session": self.session.pk,
            "classrooms": [self.jss1a.pk],
            "subject": self.math.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(TeachingAssignment.objects.filter(
            teacher=self.teacher, classroom=self.jss1a, subject=self.math,
            academic_session=self.session, is_active=True,
        ).exists())

    def test_existing_assignment_to_another_teacher_prevents_partial_bulk_write(self):
        other_user = User.objects.create_user(username="phase7-other", password="Strong-pass-123")
        other = StaffMember.objects.create(
            full_name="Other Teacher", role_title="Teacher", category="teaching",
            user=other_user,
        )
        TeachingAssignment.objects.create(
            teacher=other, academic_session=self.session,
            classroom=self.jss1b, subject=self.math,
        )
        self.client.force_login(self.admin)
        response = self.client.post(reverse("staff:bulk_teaching_assignments"), {
            "mode": "subject",
            "teacher": self.teacher.pk,
            "academic_session": self.session.pk,
            "classrooms": [self.jss1a.pk, self.jss1b.pk],
            "subject": self.math.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(TeachingAssignment.objects.filter(
            teacher=self.teacher, classroom=self.jss1a,
            subject=self.math, academic_session=self.session, is_active=True,
        ).exists())
