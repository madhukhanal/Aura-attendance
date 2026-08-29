from datetime import time
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from users.models import AllowedEmailDomain
from academics.models import Section, Subject, TeachingGroup, Routine, AttendanceSession, AttendanceRecord

User = get_user_model()

class NewFeaturesTests(TestCase):
    def setUp(self):
        AllowedEmailDomain.objects.create(domain="techspire.edu.np", is_active=True)
        self.admin = User.objects.create_superuser(username="admin", email="admin@techspire.edu.np", role=User.Role.ADMIN)
        self.subadmin = User.objects.create_user(username="subadmin", email="subadmin@techspire.edu.np", role=User.Role.SUBADMIN)
        self.teacher = User.objects.create_user(username="teacher1", email="teacher1@techspire.edu.np", role=User.Role.PROFESSOR)
        self.student = User.objects.create_user(username="student1", email="student1@techspire.edu.np", role=User.Role.ALUNO)

        self.section_a = Section.objects.create(name="SecA", semester="Sem 1")
        self.section_b = Section.objects.create(name="SecB", semester="Sem 1")

        from academics.models import StudentSectionMembership
        StudentSectionMembership.objects.create(student=self.student, section=self.section_a, is_active=True)


        self.subject = Subject.objects.create(code="CS101", name="Computer Science")
        self.subject.professors.add(self.teacher)

        self.tg_a = TeachingGroup.objects.create(name="SecA Lecture")
        self.tg_a.sections.add(self.section_a)

        self.tg_b = TeachingGroup.objects.create(name="SecB Lecture")
        self.tg_b.sections.add(self.section_b)

        self.routine_a = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg_a,
            weekday=1,
            start_time=time(9, 0),
            end_time=time(10, 30)
        )
        self.routine_b = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg_b,
            weekday=2,
            start_time=time(11, 0),
            end_time=time(12, 30)
        )

    def test_add_user_with_uid(self):
        """Test adding user with UID and role."""
        self.client.force_login(self.admin)
        response = self.client.post(reverse("add_user"), {
            "uid": "UID999",
            "first_name": "John",
            "last_name": "Doe",
            "email": "johndoe@techspire.edu.np",
            "role": User.Role.ALUNO,
            "section": self.section_a.id,
            "password": "Password123!",
            "password_confirm": "Password123!",
        })
        self.assertEqual(response.status_code, 302)
        created = User.objects.get(email="johndoe@techspire.edu.np")
        self.assertEqual(created.uid, "UID999")
        self.assertEqual(created.student_profile.student_id, "UID999")

    def test_remove_teacher_subject_permission(self):
        """Test Sub-admin and Admin removing teacher subject permission."""
        self.client.force_login(self.subadmin)
        url = reverse("remove_teacher_subject_permission", args=[self.teacher.id, self.subject.id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(self.teacher, self.subject.professors.all())

        self.routine_a.refresh_from_db()
        self.assertFalse(self.routine_a.is_active)

    def test_subadmin_manual_attendance_all_subjects(self):
        """Test Sub-admin accessing and executing manual attendance for any subject."""
        self.client.force_login(self.subadmin)
        res = self.client.get(reverse("manual_attendance_sessions"))
        self.assertEqual(res.status_code, 200)

        # Open/start manual session for routine_a
        start_res = self.client.post(reverse("start_manual_session"), {"routine_id": self.routine_a.id})
        self.assertEqual(start_res.status_code, 302)

        session = AttendanceSession.objects.filter(routine=self.routine_a).first()
        self.assertIsNotNone(session)

        # Mark student present
        mark_res = self.client.post(reverse("manual_attendance", args=[session.id]), {
            "action": "add",
            "student_id": self.student.id,
            "reason": "Sub-admin manual entry"
        })
        self.assertEqual(mark_res.status_code, 200)
        self.assertTrue(AttendanceRecord.objects.filter(session=session, student=self.student).exists())

    def test_student_routine_section_isolation(self):
        """Test student routine view strictly shows routines for their section only."""
        # Assign student to Section A
        from academics.models import StudentSectionMembership
        StudentSectionMembership.objects.create(student=self.student, section=self.section_a, is_active=True)

        self.client.force_login(self.student)
        res = self.client.get(reverse("student_routine"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "SecA Lecture")
        self.assertNotContains(res, "SecB Lecture")

    def test_bulk_delete_users(self):
        """Test multi-select delete for users."""
        u1 = User.objects.create_user(username="del1", email="del1@techspire.edu.np", role=User.Role.ALUNO)
        u2 = User.objects.create_user(username="del2", email="del2@techspire.edu.np", role=User.Role.ALUNO)

        self.client.force_login(self.admin)
        res = self.client.post(reverse("bulk_delete_users"), {
            "selected_users": [u1.id, u2.id]
        })
        self.assertEqual(res.status_code, 302)
        self.assertFalse(User.objects.filter(id__in=[u1.id, u2.id]).exists())
