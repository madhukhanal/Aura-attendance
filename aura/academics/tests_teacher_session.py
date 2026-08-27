"""
Teacher / professor attendance-flow tests (brief §2–§12, §15, §18–§20, §25–§27).

This suite exercises the *teacher* half of the attendance system end-to-end and
locks the production guarantees that the QR/geofence engine tests (see
tests_attendance.py / tests_phase9.py) do NOT cover. It is written against the
real service + view contracts, not mocks.

Scenario coverage (the §27 checklist):

  Lifecycle (§3/§4)
    1. Starting a class creates exactly one ACTIVE session.
    2. A second Start while one is active is refused (no duplicate row).
    3. An ENDED session is terminal — Start never reopens it.
    4. duration is None while live, set once ended.

  Auto-expiry — server-authoritative, browser-independent (§4)
    5. maybe_expire_session closes an overdue session and stamps end_time
       at the routine's scheduled end (Asia/Kathmandu).
    6. maybe_expire_session is idempotent on an already-ended session.
    7. expire_overdue_sessions sweeps overdue sessions and can scope to one
       teacher.
    8. Auto-expiry writes a SESSION_AUTO_EXPIRED audit entry.
    9. The status API flips an overdue session to ENDED and points to the report.
   10. The QR API returns 409 + report_url for an overdue session (dead QR).
   11. Opening the live screen after the scheduled end redirects to the report.

  Teacher status override — the teacher decides LATE (§11/§15/§25)
   12. Owner can mark a PRESENT student LATE (record flips, audited).
   13. Owner can mark a LATE student PRESENT again.
   14. Owner can mark an ABSENT (never-scanned) student PRESENT — a MANUAL record
       is created.
   15. Owner can mark an ABSENT student directly LATE.
   16. Status override works on an ENDED session too (post-hoc correction, §20).
   17. Invalid status (e.g. ABSENT) is rejected server-side.

  Authorization — the server decides, never the client (§26)
   18. Another professor cannot set status on this teacher's session (403).
   19. A student cannot set status (403).
   20. An admin CAN set status (§25 retained).
   21. session_report: owner ok; other professor 403; student 403; admin ok.

  One flow — Dashboard + Attendance are the same journey (§2)
   22. The Attendance entry redirects to the live screen when a session is active.
   23. It redirects to the report when today's class already ended (terminal).
   24. It shows the one-tap Start screen when a class is scheduled and unrun.
   25. POST start routes to the report (not an error) if the class already ended.
   26. Ending a session finalizes it and lands on the report (§6), idempotently.

  Combined lectures = ONE session over ALL sections (§8)
   27. A single session evaluates every eligible student across all sections.

  Timezone (§12) & My Reports (§18/§19)
   28. scheduled_end carries the Asia/Kathmandu (+05:45) offset.
   29. The status API formats check-in times in local time.
   30. My Reports lists the teacher's own sessions only, newest first.
"""
from datetime import time, timedelta

from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, TeachingGroupSection,
    Routine, Subject, AttendanceSession, AttendanceRecord, AuditLog,
)
from academics.services import (
    start_attendance_session, maybe_expire_session, expire_overdue_sessions,
    set_record_status, get_session_attendance, get_eligible_students,
)
from users.models import SystemSetting

User = get_user_model()

# A GPS point (Kathmandu) for the teacher anchor; exact value is irrelevant to
# these tests, which never exercise the distance check.
LAT, LON = 27.7172, 85.3240


class _TeacherFlowFixture:
    """A teacher with a combined (two-section) lecture scheduled *now*, two
    enrolled students (one per section), plus a second professor and an admin
    for authorization checks."""

    def _build(self):
        self.teacher = User.objects.create(username="prof_owner", role=User.Role.PROFESSOR)
        self.other_teacher = User.objects.create(username="prof_other", role=User.Role.PROFESSOR)
        self.admin = User.objects.create(username="admin1", role=User.Role.ADMIN)

        self.student_a = User.objects.create(
            username="stud_a", first_name="Asha", role=User.Role.ALUNO
        )
        self.student_b = User.objects.create(
            username="stud_b", first_name="Bimal", role=User.Role.ALUNO
        )

        settings = SystemSetting.load()
        settings.qr_expiry_seconds = 60
        settings.require_device_binding = True
        settings.require_gps_verification = True
        settings.require_network_verification = False
        settings.save()

        # Combined lecture: ONE teaching group spanning two sections (§8).
        self.section_a = Section.objects.create(name="F255")
        self.section_b = Section.objects.create(name="F251")
        StudentSectionMembership.objects.create(student=self.student_a, section=self.section_a)
        StudentSectionMembership.objects.create(student=self.student_b, section=self.section_b)

        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        self.tg = TeachingGroup.objects.create(name="CS101 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section_a)
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section_b)

        # All-day routine on *today's* weekday so get_active_routine() resolves
        # it for the whole test run (matches the other suites' fixtures).
        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg,
            weekday=now.isoweekday(),
            start_time=time(0, 0),
            end_time=time(23, 59),
        )

    # ---- helpers ---------------------------------------------------------
    def _start_live(self):
        return start_attendance_session(self.teacher, LAT, LON)

    def _end(self, session):
        session.is_active = False
        session.end_time = timezone.now()
        session.save(update_fields=["is_active", "end_time"])
        return session

    def _make_overdue(self, teacher=None, routine=None):
        """Create an ACTIVE session whose scheduled end is unambiguously in the
        past by back-dating start_time to yesterday. scheduled_end is derived
        from localdate(start_time) + routine.end_time, so this is deterministic
        regardless of the wall clock (no dependence on 'now' being late in the
        day)."""
        session = AttendanceSession.objects.create(
            routine=routine or self.routine,
            teacher=teacher or self.teacher,
            teacher_lat=LAT,
            teacher_lon=LON,
        )
        AttendanceSession.objects.filter(pk=session.pk).update(
            start_time=timezone.now() - timedelta(days=1)
        )
        session.refresh_from_db()
        return session

    def _record(self, session, student, status="PRESENT",
                method=AttendanceRecord.Method.QR):
        return AttendanceRecord.objects.create(
            session=session, student=student, status=status, method=method
        )


# =====================================================================
# Lifecycle (§3/§4)
# =====================================================================
class SessionLifecycleServiceTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self._build()

    def test_start_creates_single_active_session_with_snapshot(self):
        session = self._start_live()
        self.assertTrue(session.is_active)
        self.assertEqual(session.status, AttendanceSession.Status.ACTIVE)
        # Config is snapshotted at start so later SystemSetting edits can't
        # retroactively change how this session behaves.
        self.assertEqual(session.config_snapshot["gps_radius_meters"], 100)
        self.assertEqual(
            AttendanceSession.objects.filter(routine=self.routine).count(), 1
        )

    def test_second_start_while_active_is_refused(self):
        self._start_live()
        with self.assertRaises(ValidationError) as ctx:
            self._start_live()
        self.assertIn("already active", str(ctx.exception))
        self.assertEqual(
            AttendanceSession.objects.filter(routine=self.routine).count(), 1
        )

    def test_ended_session_is_terminal(self):
        session = self._end(self._start_live())
        with self.assertRaises(ValidationError) as ctx:
            self._start_live()
        self.assertIn("already ended", str(ctx.exception))
        session.refresh_from_db()
        self.assertFalse(session.is_active)
        self.assertEqual(
            AttendanceSession.objects.filter(routine=self.routine).count(), 1
        )

    def test_duration_none_until_ended(self):
        session = self._start_live()
        self.assertIsNone(session.duration)
        self._end(session)
        session.refresh_from_db()
        self.assertIsNotNone(session.duration)
        self.assertGreaterEqual(session.duration.total_seconds(), 0)


# =====================================================================
# Auto-expiry — server-authoritative and browser-independent (§4)
# =====================================================================
class AutoExpiryServiceTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self._build()

    def test_maybe_expire_closes_overdue_and_stamps_scheduled_end(self):
        session = self._make_overdue()
        self.assertTrue(session.is_overdue)
        maybe_expire_session(session)
        session.refresh_from_db()
        self.assertFalse(session.is_active)
        self.assertEqual(session.status, AttendanceSession.Status.ENDED)
        # end_time is pinned to the routine's scheduled end, not "now".
        self.assertEqual(session.end_time, session.scheduled_end)

    def test_maybe_expire_is_idempotent_on_ended_session(self):
        session = self._end(self._start_live())
        pinned_end = session.end_time
        audit_before = AuditLog.objects.filter(action="SESSION_AUTO_EXPIRED").count()
        maybe_expire_session(session)
        session.refresh_from_db()
        self.assertFalse(session.is_active)
        self.assertEqual(session.end_time, pinned_end)  # untouched
        self.assertEqual(
            AuditLog.objects.filter(action="SESSION_AUTO_EXPIRED").count(),
            audit_before,
        )

    def test_auto_expire_writes_audit(self):
        session = self._make_overdue()
        maybe_expire_session(session)
        self.assertTrue(
            AuditLog.objects.filter(
                action="SESSION_AUTO_EXPIRED",
                target_model="AttendanceSession",
                target_id=session.id,
            ).exists()
        )

    def test_expire_overdue_sweeps_and_scopes_to_teacher(self):
        mine = self._make_overdue(teacher=self.teacher)

        # A second overdue session owned by a different teacher (own routine).
        other_tg = TeachingGroup.objects.create(name="CS101 Lecture B")
        TeachingGroupSection.objects.create(teaching_group=other_tg, section=self.section_a)
        other_routine = Routine.objects.create(
            teacher=self.other_teacher, subject=self.subject, teaching_group=other_tg,
            weekday=timezone.localtime().isoweekday(),
            start_time=time(0, 0), end_time=time(23, 59),
        )
        theirs = self._make_overdue(teacher=self.other_teacher, routine=other_routine)

        # Scoped to this teacher: only mine closes.
        closed = expire_overdue_sessions(teacher=self.teacher)
        self.assertEqual(closed, 1)
        mine.refresh_from_db(); theirs.refresh_from_db()
        self.assertFalse(mine.is_active)
        self.assertTrue(theirs.is_active)

        # Unscoped sweep closes the rest.
        closed_all = expire_overdue_sessions()
        self.assertEqual(closed_all, 1)
        theirs.refresh_from_db()
        self.assertFalse(theirs.is_active)

    def test_scheduled_end_is_in_nepal_offset(self):
        # §12: class times are resolved in Asia/Kathmandu (UTC+05:45), never UTC.
        session = self._start_live()
        self.assertEqual(session.scheduled_end.utcoffset(), timedelta(hours=5, minutes=45))


class AutoExpiryApiTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()

    def test_status_api_flips_overdue_session_to_ended(self):
        session = self._make_overdue()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("api_session_status", args=[session.id]))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["is_active"])
        self.assertTrue(data["report_url"].endswith(
            reverse("session_report", args=[session.id])
        ))
        session.refresh_from_db()
        self.assertFalse(session.is_active)  # persisted, not just reported

    def test_qr_api_returns_409_for_overdue_session(self):
        session = self._make_overdue()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("api_session_qr", args=[session.id]))
        self.assertEqual(resp.status_code, 409)
        data = resp.json()
        self.assertTrue(data["expired"])
        self.assertIn(reverse("session_report", args=[session.id]), data["report_url"])

    def test_live_screen_redirects_to_report_when_overdue(self):
        session = self._make_overdue()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("active_session", args=[session.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("session_report", args=[session.id]))


# =====================================================================
# Teacher status override — the teacher decides LATE (§11/§15/§25)
# =====================================================================
class StatusOverrideServiceTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self._build()

    def test_owner_marks_present_student_late(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        rec = set_record_status(self.teacher, session, self.student_a, "LATE")
        self.assertEqual(rec.status, "LATE")
        self.assertTrue(AuditLog.objects.filter(
            action="ATTENDANCE_STATUS_CHANGED", target_id=rec.id
        ).exists())

    def test_owner_marks_late_student_present(self):
        session = self._start_live()
        self._record(session, self.student_a, "LATE")
        rec = set_record_status(self.teacher, session, self.student_a, "PRESENT")
        self.assertEqual(rec.status, "PRESENT")

    def test_owner_marks_absent_student_present_creates_manual_record(self):
        session = self._start_live()
        self.assertFalse(
            AttendanceRecord.objects.filter(session=session, student=self.student_b).exists()
        )
        rec = set_record_status(self.teacher, session, self.student_b, "PRESENT")
        self.assertEqual(rec.status, "PRESENT")
        self.assertEqual(rec.method, AttendanceRecord.Method.MANUAL)
        self.assertEqual(rec.marked_by, self.teacher)

    def test_owner_marks_absent_student_late(self):
        session = self._start_live()
        rec = set_record_status(self.teacher, session, self.student_b, "LATE")
        self.assertEqual(rec.status, "LATE")
        self.assertEqual(rec.method, AttendanceRecord.Method.MANUAL)

    def test_status_override_works_on_ended_session(self):
        # §20: post-hoc correction on a completed session's report.
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self._end(session)
        rec = set_record_status(self.teacher, session, self.student_a, "LATE")
        self.assertEqual(rec.status, "LATE")

    def test_invalid_status_rejected(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        with self.assertRaises(ValidationError):
            set_record_status(self.teacher, session, self.student_a, "ABSENT")

    def test_other_professor_cannot_set_status(self):
        session = self._start_live()
        with self.assertRaises(ValidationError):
            set_record_status(self.other_teacher, session, self.student_a, "LATE")

    def test_admin_can_set_status(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        rec = set_record_status(self.admin, session, self.student_a, "LATE")
        self.assertEqual(rec.status, "LATE")


class StatusOverrideViewTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()

    def _post_status(self, session, student, status, ajax=True):
        kwargs = {}
        if ajax:
            kwargs["HTTP_X_REQUESTED_WITH"] = "XMLHttpRequest"
        return self.client.post(
            reverse("set_attendance_status", args=[session.id]),
            {"student_id": student.id, "status": status},
            **kwargs,
        )

    def test_owner_ajax_flip_returns_json(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.teacher)
        resp = self._post_status(session, self.student_a, "LATE")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["status"], "LATE")
        self.assertEqual(data["student_id"], self.student_a.id)

    def test_owner_plain_post_redirects_to_report(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.teacher)
        resp = self._post_status(session, self.student_a, "LATE", ajax=False)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("session_report", args=[session.id]))
        self.assertEqual(
            AttendanceRecord.objects.get(session=session, student=self.student_a).status,
            "LATE",
        )

    def test_invalid_status_returns_400_and_changes_nothing(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.teacher)
        resp = self._post_status(session, self.student_a, "ABSENT")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(
            AttendanceRecord.objects.get(session=session, student=self.student_a).status,
            "PRESENT",
        )

    def test_other_professor_forbidden_server_side(self):
        # §26: the server — not a client-supplied id — decides who may act.
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.other_teacher)
        resp = self._post_status(session, self.student_a, "LATE")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(
            AttendanceRecord.objects.get(session=session, student=self.student_a).status,
            "PRESENT",
        )

    def test_student_forbidden(self):
        session = self._start_live()
        self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.student_a)
        resp = self._post_status(session, self.student_a, "LATE")
        self.assertEqual(resp.status_code, 403)

    def test_get_is_rejected(self):
        session = self._start_live()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("set_attendance_status", args=[session.id]))
        self.assertEqual(resp.status_code, 403)


# =====================================================================
# session_report authorization (§20/§26)
# =====================================================================
class SessionReportAccessTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()
        self.session = self._end(self._start_live())

    def test_owner_can_open(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("session_report", args=[self.session.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "academics/attendance/session_report.html")

    def test_admin_can_open(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("session_report", args=[self.session.id]))
        self.assertEqual(resp.status_code, 200)

    def test_other_professor_forbidden(self):
        self.client.force_login(self.other_teacher)
        resp = self.client.get(reverse("session_report", args=[self.session.id]))
        self.assertEqual(resp.status_code, 403)

    def test_student_forbidden(self):
        self.client.force_login(self.student_a)
        resp = self.client.get(reverse("session_report", args=[self.session.id]))
        self.assertEqual(resp.status_code, 403)

    def test_report_context_counts(self):
        # present student_a, late student_b -> present 1, late 1, absent 0.
        self._record(self.session, self.student_a, "PRESENT")
        self._record(self.session, self.student_b, "LATE")
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("session_report", args=[self.session.id]))
        summary = resp.context["summary"]
        self.assertEqual(summary["present"], 1)
        self.assertEqual(summary["late"], 1)
        self.assertEqual(summary["absent"], 0)
        self.assertEqual(summary["total"], 2)
        self.assertTrue(resp.context["can_manage"])


# =====================================================================
# One flow — Dashboard + Attendance are the same journey (§2/§3)
# =====================================================================
class OneFlowRoutingTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()

    def test_entry_redirects_to_live_when_active(self):
        session = self._start_live()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("teacher_dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("active_session", args=[session.id]))

    def test_entry_redirects_to_report_when_ended_today(self):
        session = self._end(self._start_live())
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("teacher_dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("session_report", args=[session.id]))

    def test_entry_shows_start_when_class_now_and_unrun(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("teacher_dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "academics/attendance/teacher_dashboard.html")
        self.assertEqual(resp.context["routine"], self.routine)

    def test_start_post_creates_and_redirects_to_live(self):
        self.client.force_login(self.teacher)
        resp = self.client.post(reverse("start_session"), {"lat": str(LAT), "lon": str(LON)})
        self.assertEqual(resp.status_code, 302)
        session = AttendanceSession.objects.get(routine=self.routine)
        self.assertTrue(session.is_active)
        self.assertEqual(resp["Location"], reverse("active_session", args=[session.id]))

    def test_start_post_routes_to_report_if_already_ended(self):
        # Terminal: a completed class today must never restart from the Start POST.
        session = self._end(self._start_live())
        self.client.force_login(self.teacher)
        resp = self.client.post(reverse("start_session"), {"lat": str(LAT), "lon": str(LON)})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("session_report", args=[session.id]))
        self.assertEqual(
            AttendanceSession.objects.filter(routine=self.routine).count(), 1
        )

    def test_start_requires_post(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("start_session"))
        self.assertEqual(resp.status_code, 403)

    def test_start_requires_professor(self):
        self.client.force_login(self.student_a)
        resp = self.client.post(reverse("start_session"), {"lat": str(LAT), "lon": str(LON)})
        self.assertEqual(resp.status_code, 403)


class EndSessionViewTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()

    def test_end_finalizes_and_redirects_to_report(self):
        session = self._start_live()
        self.client.force_login(self.teacher)
        resp = self.client.post(reverse("end_session", args=[session.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("session_report", args=[session.id]))
        session.refresh_from_db()
        self.assertFalse(session.is_active)
        self.assertIsNotNone(session.end_time)
        self.assertTrue(AuditLog.objects.filter(
            action="SESSION_ENDED", target_id=session.id
        ).exists())

    def test_end_is_idempotent(self):
        session = self._start_live()
        self.client.force_login(self.teacher)
        self.client.post(reverse("end_session", args=[session.id]))
        # A second End must not error, must not un-end, and must not double-audit.
        resp = self.client.post(reverse("end_session", args=[session.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            AuditLog.objects.filter(action="SESSION_ENDED", target_id=session.id).count(),
            1,
        )

    def test_end_requires_post(self):
        session = self._start_live()
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("end_session", args=[session.id]))
        self.assertEqual(resp.status_code, 403)

    def test_other_professor_cannot_end(self):
        session = self._start_live()
        self.client.force_login(self.other_teacher)
        resp = self.client.post(reverse("end_session", args=[session.id]))
        self.assertEqual(resp.status_code, 404)  # scoped by teacher=request.user
        session.refresh_from_db()
        self.assertTrue(session.is_active)


# =====================================================================
# Combined lecture = ONE session over ALL sections (§8)
# =====================================================================
class CombinedLectureTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self._build()

    def test_single_session_evaluates_all_sections(self):
        session = self._start_live()
        eligible = get_eligible_students(session.routine)
        self.assertIn(self.student_a, eligible)  # section F255
        self.assertIn(self.student_b, eligible)  # section F251
        self.assertEqual(len(eligible), 2)

        self._record(session, self.student_a, "PRESENT")
        self._record(session, self.student_b, "PRESENT")
        summary = get_session_attendance(session)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["present"], 2)
        self.assertEqual(summary["rate"], 100.0)
        # Still exactly one session row for the combined class.
        self.assertEqual(
            AttendanceSession.objects.filter(routine=self.routine).count(), 1
        )


# =====================================================================
# Timezone (§12) & My Reports (§18/§19)
# =====================================================================
class TimezoneAndReportsTests(_TeacherFlowFixture, TestCase):
    def setUp(self):
        self.client = Client()
        self._build()

    def test_status_api_formats_local_time(self):
        session = self._start_live()
        rec = self._record(session, self.student_a, "PRESENT")
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("api_session_status", args=[session.id]))
        data = resp.json()
        row = next(s for s in data["students"] if s["id"] == self.student_a.id)
        self.assertEqual(row["time"], timezone.localtime(rec.timestamp).strftime("%H:%M"))
        self.assertEqual(row["status"], "PRESENT")

    def test_my_reports_lists_own_sessions_only(self):
        mine = self._start_live()

        # A session belonging to a different teacher must not appear.
        other_tg = TeachingGroup.objects.create(name="CS101 Lecture C")
        TeachingGroupSection.objects.create(teaching_group=other_tg, section=self.section_a)
        other_routine = Routine.objects.create(
            teacher=self.other_teacher, subject=self.subject, teaching_group=other_tg,
            weekday=timezone.localtime().isoweekday(),
            start_time=time(0, 0), end_time=time(23, 59),
        )
        AttendanceSession.objects.create(
            routine=other_routine, teacher=self.other_teacher, teacher_lat=LAT, teacher_lon=LON
        )

        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("teacher_report_dashboard"))
        self.assertEqual(resp.status_code, 200)
        rows = resp.context["session_rows"]
        session_ids = {r["session"].id for r in rows}
        self.assertIn(mine.id, session_ids)
        self.assertEqual(len(rows), 1)

    def test_my_reports_requires_professor(self):
        self.client.force_login(self.student_a)
        resp = self.client.get(reverse("teacher_report_dashboard"))
        self.assertEqual(resp.status_code, 403)
