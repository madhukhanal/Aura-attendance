"""Student portal tests — brief §21.

These exercise the student-facing portal end to end against the REAL academic
and attendance models (no mocks, no fake attendance): access control, request.user
scoping, the subject-enrollment authorization gate, calendar state derivation,
leave submission (and its strict non-interference with attendance), the read-only
official identity, timezone-correct "today"/greeting, and role-based routing.

The academic world every test needs is built with :func:`build_world`. Because
``AttendanceSession.start_time`` is ``auto_now_add`` (stamped "now"), sessions
created in a test land on the current Nepal-local day — which is exactly what the
"today" and current-month calendar assertions rely on. When a controlled instant
is needed we create first, then ``.update()`` (which bypasses auto_now_add), the
same pattern used by tests_timezone.py.
"""

import tempfile
from datetime import datetime, time, timedelta
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academics import student_service
from academics.models import (
    AttendanceRecord,
    AttendanceSession,
    LeaveRequest,
    Routine,
    Section,
    StudentSectionMembership,
    Subject,
    TeachingGroup,
    TeachingGroupSection,
)
from academics.report_service import get_student_attendance_summary
from users.models import StudentProfile

User = get_user_model()

_TMP_MEDIA = tempfile.mkdtemp(prefix="aura-test-media-")


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------
def build_world(student_username="stud1", section_name="F255",
                subject_code="CS101", student_id="TC-2026-001"):
    """Build the minimal real academic chain a student needs.

    student -> active StudentSectionMembership -> Section
    Section <- TeachingGroupSection -> TeachingGroup <- Routine -> Subject

    Returns a SimpleNamespace of the created objects. The routine is active and
    scheduled for *today's* weekday so get_today_classes() surfaces it.

    ``subject_code``/``student_id`` are parameterised because ``Subject.code`` is
    unique: any test that builds a *second* world (e.g. to prove cross-student
    isolation) must pass a distinct code so the two worlds don't collide.
    """
    teacher = User.objects.create(username=f"prof-{student_username}", role=User.Role.PROFESSOR)
    student = User.objects.create(
        username=student_username, role=User.Role.ALUNO,
        first_name="Real", last_name="Student",
    )
    StudentProfile.objects.create(user=student, student_id=student_id)

    section = Section.objects.create(name=section_name, semester="Semester 4")
    StudentSectionMembership.objects.create(student=student, section=section, is_active=True)

    subject = Subject.objects.create(code=subject_code, name="Intro to CS")
    tg = TeachingGroup.objects.create(name=f"{subject_code} Lecture")
    TeachingGroupSection.objects.create(teaching_group=tg, section=section)
    routine = Routine.objects.create(
        teacher=teacher, subject=subject, teaching_group=tg,
        weekday=timezone.localdate().isoweekday(),
        start_time=time(0, 0), end_time=time(23, 59), is_active=True,
    )
    return SimpleNamespace(
        teacher=teacher, student=student, section=section,
        subject=subject, tg=tg, routine=routine,
    )


def make_session(world, status=None, active=False, student=None):
    """Create a real AttendanceSession (and optionally a record for it).

    ``status=None`` + ``active=False``  -> a completed class with no record
                                           (the student was absent).
    ``status="PRESENT"/"LATE"/"ABSENT"`` -> a completed class with that record.
    ``active=True``                      -> a class still in progress (pending).
    """
    session = AttendanceSession.objects.create(
        routine=world.routine, teacher=world.teacher,
        teacher_lat=27.7172, teacher_lon=85.3240, is_active=active,
    )
    if status is not None:
        AttendanceRecord.objects.create(
            session=session, student=student or world.student, status=status,
        )
    return session


def _today_cell(calendar):
    for week in calendar["weeks"]:
        for cell in week:
            if cell["is_today"]:
                return cell
    return None


# ---------------------------------------------------------------------------
# Access control (§17 auth, §20 server-side role routing)
# ---------------------------------------------------------------------------
class StudentAccessControlTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.professor = self.w.teacher
        self.admin = User.objects.create(username="admin1", role=User.Role.ADMIN)
        self.student_urls = [
            reverse("student_home"),
            reverse("student_attendance"),
            reverse("student_leave"),
            reverse("student_profile"),
            reverse("student_subject_detail", args=[self.w.subject.id]),
        ]

    def test_anonymous_is_redirected_to_login(self):
        for url in self.student_urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, url)
            self.assertIn("/login", resp.url, url)

    def test_professor_is_forbidden(self):
        self.client.force_login(self.professor)
        for url in self.student_urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_admin_is_forbidden(self):
        self.client.force_login(self.admin)
        for url in self.student_urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_student_gets_access(self):
        self.client.force_login(self.w.student)
        for url in self.student_urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)


# ---------------------------------------------------------------------------
# Dashboard (§4)
# ---------------------------------------------------------------------------
class StudentDashboardTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.client.force_login(self.w.student)

    def test_dashboard_renders_with_expected_context(self):
        make_session(self.w, status="PRESENT")   # present
        make_session(self.w, status=None)         # absent
        resp = self.client.get(reverse("student_home"))
        self.assertEqual(resp.status_code, 200)
        ctx = resp.context
        self.assertIn(str(ctx["greeting"]), {"Good morning", "Good afternoon", "Good evening"})
        self.assertEqual(ctx["section"], self.w.section)
        self.assertEqual(ctx["semester"], "Semester 4")
        self.assertTrue(ctx["has_data"])
        # 1 present of 2 eligible -> 50%
        self.assertEqual(ctx["summary"]["percentage"], 50.0)
        self.assertEqual(ctx["counts"]["present"], 1)
        self.assertEqual(ctx["counts"]["absent"], 1)

    def test_dashboard_no_data_state(self):
        resp = self.client.get(reverse("student_home"))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.context["has_data"])
        self.assertEqual(resp.context["counts"]["present"], 0)

    def test_today_classes_lists_scheduled_routine(self):
        rows = student_service.get_today_classes(self.w.student)
        self.assertEqual([r["routine"] for r in rows], [self.w.routine])


# ---------------------------------------------------------------------------
# Subject list (§5) + status mapping (§7)
# ---------------------------------------------------------------------------
class StudentSubjectListTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.client.force_login(self.w.student)

    def test_attendance_page_lists_current_subjects_with_real_percentage(self):
        make_session(self.w, status="PRESENT")
        make_session(self.w, status=None)   # absent
        resp = self.client.get(reverse("student_attendance"))
        self.assertEqual(resp.status_code, 200)
        subjects = resp.context["subjects"]
        self.assertEqual(len(subjects), 1)
        card = subjects[0]
        self.assertEqual(card["subject"], self.w.subject)
        self.assertEqual(card["total_present"], 1)
        self.assertEqual(card["total_absent"], 1)
        self.assertEqual(card["percentage"], 50.0)
        self.assertTrue(card["has_data"])

    def test_subject_shown_even_with_no_sessions(self):
        resp = self.client.get(reverse("student_attendance"))
        subjects = resp.context["subjects"]
        self.assertEqual(len(subjects), 1)
        self.assertFalse(subjects[0]["has_data"])

    def test_status_counts_reconcile_with_report_service(self):
        make_session(self.w, status="PRESENT")
        make_session(self.w, status="LATE")
        make_session(self.w, status=None)   # absent
        counts = student_service.get_status_counts(self.w.student)
        self.assertEqual(counts["present"], 1)
        self.assertEqual(counts["late"], 1)
        self.assertEqual(counts["absent"], 1)
        self.assertEqual(counts["eligible"], 3)
        summary = get_student_attendance_summary(self.w.student)
        self.assertEqual(summary["total_eligible"], 3)
        self.assertEqual(summary["total_present"], 1)
        self.assertEqual(summary["total_absent"], counts["absent"] + counts["late"])


# ---------------------------------------------------------------------------
# Subject calendar (§6) + enrollment gate + cross-student isolation (§17)
# ---------------------------------------------------------------------------
class StudentSubjectCalendarTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.client.force_login(self.w.student)

    def test_enrollment_gate_blocks_unenrolled_subject(self):
        other = Subject.objects.create(code="ZZ999", name="Not Mine")
        # Service gate returns None ...
        self.assertIsNone(student_service.get_subject_for_student(self.w.student, other.id))
        # ... and the view turns that into a 404 (never trusts the URL id).
        resp = self.client.get(reverse("student_subject_detail", args=[other.id]))
        self.assertEqual(resp.status_code, 404)

    def test_enrolled_subject_detail_renders(self):
        resp = self.client.get(reverse("student_subject_detail", args=[self.w.subject.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["subject"], self.w.subject)

    def test_calendar_present_state(self):
        make_session(self.w, status="PRESENT")
        cal = student_service.get_subject_calendar(self.w.student, self.w.subject)
        cell = _today_cell(cal)
        self.assertIsNotNone(cell)
        self.assertEqual(cell["status"], student_service.PRESENT)
        self.assertEqual(cal["summary"]["present"], 1)
        self.assertEqual(cal["summary"]["percentage"], 100.0)

    def test_calendar_absent_state(self):
        make_session(self.w, status=None, active=False)   # completed, unattended
        cal = student_service.get_subject_calendar(self.w.student, self.w.subject)
        cell = _today_cell(cal)
        self.assertEqual(cell["status"], student_service.ABSENT)
        self.assertEqual(cal["summary"]["absent"], 1)
        self.assertEqual(cal["summary"]["percentage"], 0.0)

    def test_calendar_pending_state_for_live_session(self):
        make_session(self.w, status=None, active=True)    # class still running
        cal = student_service.get_subject_calendar(self.w.student, self.w.subject)
        cell = _today_cell(cal)
        self.assertEqual(cell["status"], student_service.PENDING)
        self.assertEqual(cal["summary"]["pending"], 1)
        self.assertEqual(cal["summary"]["classes"], 0)
        self.assertIsNone(cal["summary"]["percentage"])

    def test_calendar_late_state(self):
        make_session(self.w, status="LATE")
        cal = student_service.get_subject_calendar(self.w.student, self.w.subject)
        self.assertEqual(_today_cell(cal)["status"], student_service.LATE)
        self.assertEqual(cal["summary"]["late"], 1)

    def test_today_cell_is_flagged(self):
        cal = student_service.get_subject_calendar(self.w.student, self.w.subject)
        self.assertEqual(_today_cell(cal)["date"], timezone.localdate())

    def test_records_are_scoped_per_student(self):
        # Same session; student A present, student B (same section) has no record.
        other = User.objects.create(username="stud2", role=User.Role.ALUNO)
        StudentSectionMembership.objects.create(student=other, section=self.w.section, is_active=True)
        make_session(self.w, status="PRESENT", student=self.w.student)

        cal_a = student_service.get_subject_calendar(self.w.student, self.w.subject)
        cal_b = student_service.get_subject_calendar(other, self.w.subject)
        self.assertEqual(cal_a["summary"]["present"], 1)
        self.assertEqual(cal_a["summary"]["absent"], 0)
        # B sees the same real class, but as absent — never A's PRESENT record.
        self.assertEqual(cal_b["summary"]["present"], 0)
        self.assertEqual(cal_b["summary"]["absent"], 1)


# ---------------------------------------------------------------------------
# Leave requests (§9 submission, §10 must not touch attendance)
# ---------------------------------------------------------------------------
@override_settings(MEDIA_ROOT=_TMP_MEDIA)
class StudentLeaveRequestTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.client.force_login(self.w.student)
        self.today = timezone.localdate()

    def _valid_payload(self, **overrides):
        data = {
            "reason_type": "SICK",
            "subject": "",   # empty == All Subjects
            "start_date": self.today.isoformat(),
            "end_date": (self.today + timedelta(days=2)).isoformat(),
            "num_days": 3,
            "description": "Fever",
        }
        data.update(overrides)
        return data

    def test_valid_submission_creates_request_owned_by_request_user(self):
        resp = self.client.post(reverse("student_leave"), self._valid_payload())
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(LeaveRequest.objects.count(), 1)
        lr = LeaveRequest.objects.get()
        self.assertEqual(lr.student, self.w.student)   # server sets owner
        self.assertIsNone(lr.subject)                  # "All Subjects"
        self.assertEqual(lr.status, LeaveRequest.Status.PENDING)

    def test_submission_does_not_touch_attendance(self):
        make_session(self.w, status="PRESENT")
        make_session(self.w, status=None)
        before_sessions = AttendanceSession.objects.count()
        before_records = AttendanceRecord.objects.count()
        self.client.post(reverse("student_leave"), self._valid_payload())
        self.assertEqual(AttendanceSession.objects.count(), before_sessions)
        self.assertEqual(AttendanceRecord.objects.count(), before_records)

    def test_specific_subject_scopes_to_own_subject(self):
        resp = self.client.post(
            reverse("student_leave"), self._valid_payload(subject=str(self.w.subject.id))
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(LeaveRequest.objects.get().subject, self.w.subject)

    def test_cannot_submit_for_unenrolled_subject(self):
        other = Subject.objects.create(code="ZZ999", name="Not Mine")
        resp = self.client.post(
            reverse("student_leave"), self._valid_payload(subject=str(other.id))
        )
        # Out-of-scope subject is not a valid choice -> form invalid, nothing saved.
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(LeaveRequest.objects.count(), 0)

    def test_end_before_start_is_rejected(self):
        resp = self.client.post(reverse("student_leave"), self._valid_payload(
            start_date=self.today.isoformat(),
            end_date=(self.today - timedelta(days=1)).isoformat(),
        ))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(LeaveRequest.objects.count(), 0)

    def test_optional_attachment_is_stored(self):
        upload = SimpleUploadedFile("note.txt", b"doctor note", content_type="text/plain")
        resp = self.client.post(
            reverse("student_leave"), self._valid_payload(attachment=upload)
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(LeaveRequest.objects.get().attachment)

    def test_history_is_scoped_to_the_logged_in_student(self):
        # Another student submits a request. Distinct subject_code/student_id so
        # this second world doesn't collide with the default one from setUp.
        other = build_world(
            student_username="stud2", section_name="F256",
            subject_code="CS201", student_id="TC-2026-002",
        )
        LeaveRequest.objects.create(
            student=other.student, reason_type="SICK", num_days=1,
            start_date=self.today, end_date=self.today,
        )
        # Our student submits their own.
        self.client.post(reverse("student_leave"), self._valid_payload())
        resp = self.client.get(reverse("student_leave"))
        rows = list(resp.context["requests"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].student, self.w.student)


# ---------------------------------------------------------------------------
# Profile (§2 read-only official identity)
# ---------------------------------------------------------------------------
class StudentProfileReadOnlyTests(TestCase):
    def setUp(self):
        self.w = build_world()
        self.client.force_login(self.w.student)

    def test_profile_shows_official_identity(self):
        resp = self.client.get(reverse("student_profile"))
        self.assertEqual(resp.status_code, 200)
        ctx = resp.context
        self.assertEqual(ctx["full_name"], "Real Student")
        self.assertEqual(ctx["student_id"], "TC-2026-001")
        self.assertEqual(ctx["section"], self.w.section)
        self.assertEqual(ctx["semester"], "Semester 4")

    def test_student_cannot_change_official_name(self):
        # The brief's example: a student must NOT be able to rename themselves.
        self.client.post(reverse("student_profile"),
                         {"first_name": "Madara", "last_name": "Itachi"})
        self.w.student.refresh_from_db()
        self.assertEqual(self.w.student.first_name, "Real")
        self.assertEqual(self.w.student.last_name, "Student")


# ---------------------------------------------------------------------------
# Service-layer units (greeting / enrollment helpers) — §16 / §17
# ---------------------------------------------------------------------------
class StudentServiceUnitTests(TestCase):
    def setUp(self):
        self.w = build_world()

    def test_time_based_greeting_buckets(self):
        self.assertEqual(str(student_service.time_based_greeting(datetime(2026, 6, 1, 8, 0))), "Good morning")
        self.assertEqual(str(student_service.time_based_greeting(datetime(2026, 6, 1, 13, 0))), "Good afternoon")
        self.assertEqual(str(student_service.time_based_greeting(datetime(2026, 6, 1, 19, 0))), "Good evening")

    def test_is_enrolled_in_subject(self):
        self.assertTrue(student_service.is_enrolled_in_subject(self.w.student, self.w.subject))
        other = Subject.objects.create(code="ZZ999", name="Not Mine")
        self.assertFalse(student_service.is_enrolled_in_subject(self.w.student, other))

    def test_current_subjects_queryset_is_scoped(self):
        Subject.objects.create(code="ZZ999", name="Not Mine")   # not on any routine
        qs = student_service.get_current_subjects_queryset(self.w.student)
        self.assertEqual(list(qs), [self.w.subject])

    def test_no_membership_yields_no_subjects(self):
        loner = User.objects.create(username="loner", role=User.Role.ALUNO)
        self.assertEqual(list(student_service.get_current_subjects_queryset(loner)), [])
        self.assertEqual(student_service.get_today_classes(loner), [])


# ---------------------------------------------------------------------------
# Root routing / role redirects (§19, §20)
# ---------------------------------------------------------------------------
class RootRoutingTests(TestCase):
    def setUp(self):
        self.student = User.objects.create(username="rt-stud", role=User.Role.ALUNO)
        self.professor = User.objects.create(username="rt-prof", role=User.Role.PROFESSOR)
        self.admin = User.objects.create(username="rt-admin", role=User.Role.ADMIN)

    def test_anonymous_landing_goes_to_login(self):
        resp = self.client.get(reverse("landing"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.url)

    def test_anonymous_dashboard_requires_login(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.url)

    def test_dashboard_routes_student_to_student_home(self):
        self.client.force_login(self.student)
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, reverse("student_home"))

    def test_dashboard_routes_professor_to_professor_overview(self):
        self.client.force_login(self.professor)
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.url, reverse("professor_overview"))

    def test_dashboard_routes_admin_to_control_center(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.url, reverse("admin_control_center"))

    def test_academics_root_routes_student_to_student_home(self):
        self.client.force_login(self.student)
        resp = self.client.get(reverse("academics_dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, reverse("student_home"))
