"""
§14 — Manual attendance + section reporting tests.

Covers the two capabilities added for brief §14 without touching the existing
QR check-in engine (tests_attendance.py) or reporting maths (tests_reports.py):

  1. ManualAttendanceServiceTests — the mark_manual_attendance() /
     can_manage_session_attendance() rules at the service layer:
       * admin may mark ANY session; the owning teacher only their own
       * an unrelated teacher / a student / anonymous may not
       * a manual mark creates a MANUAL record stamped with marked_by (+reason)
         and writes an AuditLog entry
       * duplicate protection holds across methods (manual-after-QR, and a
         second manual mark are both rejected) — brief §11
       * ineligible students are rejected — brief §13
       * a QR self-check-in still defaults to method=QR (migration default)
       * marking works whether the session is live or already closed

  2. ManualAttendanceViewTests — server-side authorization + rendering:
       * the picker and roster pages render for admin (no template error)
       * a teacher sees/edits only their own sessions (others → 403)
       * students are forbidden (403); anonymous users are bounced to login
       * an admin POST actually records the student via the view

  3. SectionReportTests — the section-wise / all-vs-single-student report:
       * admin-only (teacher & student → 403, anonymous → login)
       * the section roster lists every active student
       * drilling into one student renders that student's per-subject breakdown
       * a student id that is not in the chosen section is ignored (no leak)

No backend crypto, model field or migration changes are introduced here.
"""
from datetime import time

from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, TeachingGroupSection,
    Routine, Subject, AttendanceSession, AttendanceRecord, AuditLog,
)
from users.models import SystemSetting
from academics.services import (
    generate_qr_payload, process_checkin,
    can_manage_session_attendance, mark_manual_attendance,
)

User = get_user_model()


class _ManualSetupMixin:
    """Academic fixture with an eligible and an ineligible student.

    section_a is inside the teaching group (its students are eligible);
    section_b is NOT in the group, so student_x is ineligible for the class.
    """

    def _build(self):
        self.admin = User.objects.create(username="admin1", role=User.Role.ADMIN)
        self.teacher = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.other_teacher = User.objects.create(username="prof2", role=User.Role.PROFESSOR)
        self.student_a = User.objects.create(username="studA", role=User.Role.ALUNO)
        self.student_b = User.objects.create(username="studB", role=User.Role.ALUNO)
        self.student_x = User.objects.create(username="studX", role=User.Role.ALUNO)

        SystemSetting.load()

        self.section_a = Section.objects.create(name="F255")
        self.section_b = Section.objects.create(name="F251")
        StudentSectionMembership.objects.create(student=self.student_a, section=self.section_a)
        StudentSectionMembership.objects.create(student=self.student_b, section=self.section_a)
        StudentSectionMembership.objects.create(student=self.student_x, section=self.section_b)

        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        self.tg = TeachingGroup.objects.create(name="CS101 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section_a)

        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg,
            weekday=now.isoweekday(),
            start_time=time(0, 0),
            end_time=time(23, 59),
        )

    def _make_session(self, active=True):
        # A config snapshot with verification turned OFF so a QR self-check-in in
        # these tests is a single call; process_checkin reads flags from the
        # session snapshot, not live SystemSetting. Manual marking ignores it.
        return AttendanceSession.objects.create(
            routine=self.routine,
            teacher=self.teacher,
            teacher_lat=0.0,
            teacher_lon=0.0,
            is_active=active,
            config_snapshot={
                "require_device_binding": False,
                "require_gps_verification": False,
                "require_network_verification": False,
                "gps_radius_meters": 100,
            },
        )


class ManualAttendanceServiceTests(_ManualSetupMixin, TestCase):
    def setUp(self):
        self._build()
        self.session = self._make_session()

    # --- permission matrix ---------------------------------------------------
    def test_admin_can_manage_any_session(self):
        self.assertTrue(can_manage_session_attendance(self.admin, self.session))

    def test_owning_teacher_can_manage_but_other_teacher_cannot(self):
        self.assertTrue(can_manage_session_attendance(self.teacher, self.session))
        self.assertFalse(can_manage_session_attendance(self.other_teacher, self.session))

    def test_student_cannot_manage(self):
        self.assertFalse(can_manage_session_attendance(self.student_a, self.session))

    # --- marking behaviour ---------------------------------------------------
    def test_manual_mark_creates_manual_record_with_audit(self):
        record = mark_manual_attendance(self.admin, self.session, self.student_a, reason="Phone died")
        self.assertEqual(record.status, "PRESENT")
        self.assertEqual(record.method, AttendanceRecord.Method.MANUAL)
        self.assertEqual(record.marked_by, self.admin)
        self.assertEqual(record.reason, "Phone died")
        self.assertTrue(
            AuditLog.objects.filter(
                action="ATTENDANCE_MANUAL_MARK", target_id=record.id, user=self.admin
            ).exists()
        )

    def test_owning_teacher_can_mark(self):
        record = mark_manual_attendance(self.teacher, self.session, self.student_a)
        self.assertEqual(record.method, AttendanceRecord.Method.MANUAL)
        self.assertEqual(record.marked_by, self.teacher)

    def test_duplicate_manual_mark_blocked(self):
        mark_manual_attendance(self.admin, self.session, self.student_a)
        with self.assertRaises(ValidationError) as e:
            mark_manual_attendance(self.admin, self.session, self.student_a)
        self.assertIn("already recorded", str(e.exception))

    def test_manual_after_qr_is_blocked(self):
        # A student who already self-scanned cannot be double-counted manually.
        payload = generate_qr_payload(self.session)
        process_checkin(self.student_a, payload, None, None, None)
        with self.assertRaises(ValidationError) as e:
            mark_manual_attendance(self.admin, self.session, self.student_a)
        self.assertIn("already recorded", str(e.exception))

    def test_ineligible_student_rejected(self):
        with self.assertRaises(ValidationError) as e:
            mark_manual_attendance(self.admin, self.session, self.student_x)
        self.assertIn("not eligible", str(e.exception))

    def test_manual_mark_allowed_on_closed_session(self):
        closed = self._make_session(active=False)
        record = mark_manual_attendance(self.admin, closed, self.student_a)
        self.assertEqual(record.method, AttendanceRecord.Method.MANUAL)

    def test_qr_checkin_defaults_to_qr_method(self):
        # The migration default must classify a normal self-scan as QR.
        payload = generate_qr_payload(self.session)
        record = process_checkin(self.student_a, payload, None, None, None)
        self.assertEqual(record.method, AttendanceRecord.Method.QR)
        self.assertIsNone(record.marked_by)


class ManualAttendanceViewTests(_ManualSetupMixin, TestCase):
    def setUp(self):
        self._build()
        self.session = self._make_session()
        self.client = Client()

    def test_pages_render_for_admin(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("manual_attendance_sessions")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("manual_attendance", args=[self.session.id])).status_code, 200
        )

    def test_teacher_manages_only_own_session(self):
        self.client.force_login(self.teacher)
        self.assertEqual(
            self.client.get(reverse("manual_attendance", args=[self.session.id])).status_code, 200
        )

        # A session belonging to another teacher must be forbidden for GET & POST.
        other_session = AttendanceSession.objects.create(
            routine=self.routine, teacher=self.other_teacher,
            teacher_lat=0.0, teacher_lon=0.0, is_active=True,
        )
        self.assertEqual(
            self.client.get(reverse("manual_attendance", args=[other_session.id])).status_code, 403
        )
        resp = self.client.post(
            reverse("manual_attendance", args=[other_session.id]),
            {"student_id": self.student_a.id},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(AttendanceRecord.objects.filter(session=other_session).exists())

    def test_student_forbidden(self):
        self.client.force_login(self.student_a)
        self.assertEqual(self.client.get(reverse("manual_attendance_sessions")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("manual_attendance", args=[self.session.id])).status_code, 403
        )

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("manual_attendance_sessions"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)

    def test_admin_post_records_student(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse("manual_attendance", args=[self.session.id]),
            {"student_id": self.student_a.id, "reason": "Late scan"},
        )
        self.assertEqual(resp.status_code, 200)
        record = AttendanceRecord.objects.get(session=self.session, student=self.student_a)
        self.assertEqual(record.method, AttendanceRecord.Method.MANUAL)
        self.assertEqual(record.marked_by, self.admin)
        self.assertEqual(record.reason, "Late scan")


class SectionReportTests(_ManualSetupMixin, TestCase):
    def setUp(self):
        self._build()
        self.client = Client()
        # One completed session so there is something to report.
        self.session = self._make_session(active=False)
        AttendanceRecord.objects.create(
            session=self.session, student=self.student_a, status="PRESENT"
        )

    def test_admin_only(self):
        # Teacher & student are forbidden.
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("admin_section_report")).status_code, 403)
        self.client.force_login(self.student_a)
        self.assertEqual(self.client.get(reverse("admin_section_report")).status_code, 403)

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("admin_section_report"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)

    def test_section_roster_lists_students(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("admin_section_report"), {"section": self.section_a.id})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "studA")
        self.assertContains(resp, "studB")

    def test_single_student_breakdown(self):
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse("admin_section_report"),
            {"section": self.section_a.id, "student": self.student_a.id},
        )
        self.assertEqual(resp.status_code, 200)
        # The per-subject breakdown for this student must show the subject code.
        self.assertContains(resp, "CS101")

    def test_student_outside_section_is_ignored(self):
        # student_x is in section_b; asking for them under section_a must NOT
        # render a single-student report — it falls back to the section roster.
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse("admin_section_report"),
            {"section": self.section_a.id, "student": self.student_x.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context["selected_student"])
