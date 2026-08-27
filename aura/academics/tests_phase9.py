"""
Phase 9 — application-level integration tests.

These complement the two existing suites without overlapping them:

  * tests_ui_qr.py     — root/dashboards render (no NoReverseMatch) + QR decode
  * tests_attendance.py — the check-in ENGINE (process_checkin) rules

This module proves the *website itself* behaves correctly end-to-end:

  1. LoginPageTests        — the branded /login/ page renders with Google OAuth,
                             a local username/password form and a working
                             "Forgot password?" link (brief item 2).
  2. RoleRoutingTests      — "/" and "/dashboard/" route every role to the right
                             home, including the ADMIN path not covered by
                             tests_ui_qr.py; landing links into the auth flow;
                             logout returns to /login/ (brief items 1, 16).
  3. AuthorizationTests    — every admin console + report view enforces its role
                             SERVER-SIDE: the wrong role gets HTTP 403 and
                             anonymous users are bounced to login. This is the
                             "never rely only on hiding buttons" guarantee
                             (brief item 17).
  4. AdminCrudTests        — the custom admin CRUD actually creates a row and
                             writes an AuditLog entry (brief item 3).
  5. StructuredCheckinApiTests — the student check-in API returns a STRUCTURED
                             result (subject / group / teacher / time / status),
                             never the raw signed payload or internal state
                             (brief item 9).

No backend crypto, model or migration changes are introduced here.
"""
import json
from datetime import time

from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.utils import timezone

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, TeachingGroupSection,
    Routine, Subject, AttendanceRecord, AuditLog,
)
from users.models import SystemSetting, AllowedNetwork
from users.services import register_device
from academics.services import start_attendance_session, generate_qr_payload

User = get_user_model()


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
class _RoleUsersMixin:
    """Create exactly one user per role. force_login() bypasses passwords."""

    def _make_users(self):
        self.admin = User.objects.create(username="admin1", role=User.Role.ADMIN)
        self.professor = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.student = User.objects.create(username="stud1", role=User.Role.ALUNO)


# ===========================================================================
# 1. Login page (brief item 2)
# ===========================================================================
class LoginPageTests(TestCase):
    """The branded login page must offer Google OAuth, a local form and a
    forgot-password link — and must render without error even in a clean DB."""

    def setUp(self):
        self.client = Client()
        # The template uses {% provider_login_url 'google' %}. Provision a Google
        # SocialApp bound to the current Site so the page renders exactly as it
        # does in production (where OAuth is configured).
        from allauth.socialaccount.models import SocialApp
        app = SocialApp.objects.create(
            provider="google", name="Google",
            client_id="test-client-id", secret="test-secret",
        )
        app.sites.add(Site.objects.get(pk=1))

    def test_login_page_renders_with_local_form_and_google(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "registration/login.html")
        # Local credential fields.
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        # Google OAuth entry point is preserved (brief: do not remove OAuth).
        self.assertContains(response, "Continue with Google")

    def test_login_page_has_forgot_password_link(self):
        response = self.client.get(reverse("login"))
        # The link must point at allauth's real password-reset route.
        self.assertContains(response, reverse("account_reset_password"))


# ===========================================================================
# 2. Role-based routing (brief items 1 & 16)
# ===========================================================================
class RoleRoutingTests(_RoleUsersMixin, TestCase):
    """`/` and `/dashboard/` send each role to its own home."""

    def setUp(self):
        self.client = Client()
        self._make_users()

    def test_landing_redirects_anonymous_to_login(self):
        # Anonymous visitors at "/" are sent straight to the branded login page.
        # We never render a public marketing page and never drop an anonymous
        # user onto an internal screen. (§2 root routing.)
        response = self.client.get(reverse("landing"))
        self.assertRedirects(
            response, reverse("login"), fetch_redirect_response=False
        )

    def test_landing_redirects_authenticated_user_to_dashboard(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse("landing"))
        self.assertRedirects(
            response, reverse("dashboard"), fetch_redirect_response=False
        )

    def test_admin_routed_to_control_center(self):
        # ADMIN lands on the Admin Control Center — NOT the analytics reports
        # dashboard, which is only one feature reachable from the nav. (§14.)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(
            response, reverse("admin_control_center"),
            fetch_redirect_response=False,
        )

    def test_professor_routed_to_professor_overview(self):
        self.client.force_login(self.professor)
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(
            response, reverse("professor_overview"), fetch_redirect_response=False
        )

    def test_student_routed_to_student_home(self):
        # Students land on the Student Portal dashboard (brief §1/§19), not the
        # legacy aluno_overview screen. The old destination is superseded by the
        # new student home; aluno_overview remains reachable but is no longer the
        # post-login landing page.
        self.client.force_login(self.student)
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(
            response, reverse("student_home"), fetch_redirect_response=False
        )

    def test_logout_returns_to_login(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse("logout"))
        self.assertRedirects(
            response, reverse("login"), fetch_redirect_response=False
        )


# ===========================================================================
# 3. Server-side authorization (brief item 17)
# ===========================================================================
class AuthorizationTests(_RoleUsersMixin, TestCase):
    """Role enforcement lives in the view, not the template. Wrong role => 403;
    anonymous => redirect to login."""

    # Every argless admin-only endpoint (console CRUD lists + admin reports).
    ADMIN_ONLY_URLS = [
        "admin_control_center",
        "admin_section_list", "admin_subject_list", "admin_teachinggroup_list",
        "admin_routine_list", "admin_network_list", "admin_domain_list",
        "admin_device_list", "admin_audit_list", "admin_system_settings",
        "admin_reports_dashboard", "export_risk_report",
    ]
    # These render an HTML page (used for the admin-allowed 200 sweep).
    ADMIN_RENDER_URLS = [
        "admin_control_center",
        "admin_section_list", "admin_subject_list", "admin_teachinggroup_list",
        "admin_routine_list", "admin_network_list", "admin_domain_list",
        "admin_device_list", "admin_audit_list", "admin_system_settings",
        "admin_reports_dashboard",
    ]

    def setUp(self):
        self.client = Client()
        self._make_users()

    def test_student_is_forbidden_from_admin_console(self):
        self.client.force_login(self.student)
        for name in self.ADMIN_ONLY_URLS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_professor_is_forbidden_from_admin_console(self):
        self.client.force_login(self.professor)
        for name in self.ADMIN_ONLY_URLS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_anonymous_is_redirected_to_login(self):
        for name in self.ADMIN_ONLY_URLS:
            with self.subTest(url=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("login"), response.url)

    def test_student_cannot_open_teacher_report(self):
        self.client.force_login(self.student)
        self.assertEqual(
            self.client.get(reverse("teacher_report_dashboard")).status_code, 403
        )

    def test_professor_cannot_open_student_report(self):
        self.client.force_login(self.professor)
        self.assertEqual(
            self.client.get(reverse("student_dashboard")).status_code, 403
        )

    def test_admin_can_reach_the_whole_console(self):
        # Positive control: the same URLs that 403 for others must render for
        # an administrator. Proves the gate lets the right role through.
        self.client.force_login(self.admin)
        for name in self.ADMIN_RENDER_URLS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)


# ===========================================================================
# 4. Admin CRUD really writes (brief item 3)
# ===========================================================================
class AdminCrudTests(_RoleUsersMixin, TestCase):
    """The custom console is a working CRUD, not a static screen: creating a
    Section persists it AND records an audit entry."""

    def setUp(self):
        self.client = Client()
        self._make_users()
        self.client.force_login(self.admin)

    def test_create_section_persists_and_is_audited(self):
        create_url = reverse("admin_section_create")
        self.assertEqual(self.client.get(create_url).status_code, 200)

        response = self.client.post(create_url, {"name": "F300"})
        self.assertRedirects(
            response, reverse("admin_section_list"), fetch_redirect_response=False
        )
        self.assertTrue(Section.objects.filter(name="F300").exists())
        self.assertTrue(
            AuditLog.objects.filter(action="SECTION_CREATED").exists(),
            "Creating a section must write an AuditLog entry.",
        )

    def test_created_section_appears_in_list(self):
        Section.objects.create(name="F999")
        response = self.client.get(reverse("admin_section_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "F999")

    def test_create_subject_without_professor_persists(self):
        # §7/§8: a Subject is academic info only (code + name). The admin is
        # NEVER forced to pick a single professor — teacher assignment lives on
        # the Routine. Posting only code+name must create the Subject with a
        # NULL professor and audit the creation.
        create_url = reverse("admin_subject_create")
        response = self.client.post(create_url, {"code": "CS201", "name": "Data Structures"})
        self.assertRedirects(
            response, reverse("admin_subject_list"), fetch_redirect_response=False
        )
        subject = Subject.objects.get(code="CS201")
        self.assertEqual(subject.name, "Data Structures")
        # Legacy professor field is preserved on the model but left unset here.
        self.assertIsNone(subject.professor_id)
        self.assertTrue(
            AuditLog.objects.filter(action="SUBJECT_CREATED").exists(),
            "Creating a subject must write an AuditLog entry.",
        )

    def test_subject_create_form_has_no_professor_field(self):
        # The create form must not even offer a professor field, so an admin
        # cannot be blocked on choosing one (§8).
        response = self.client.get(reverse("admin_subject_create"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="code"')
        self.assertContains(response, 'name="name"')
        self.assertNotContains(response, 'name="professor"')


# ===========================================================================
# 5. Structured check-in response (brief item 9)
# ===========================================================================
class StructuredCheckinApiTests(TestCase):
    """The scan endpoint must hand the student a friendly, structured result —
    subject / group / teacher / time / status — and never leak the raw signed
    payload or internal fields back to the browser."""

    def setUp(self):
        self.client = Client()
        self.teacher = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.student = User.objects.create(username="stud1", role=User.Role.ALUNO)

        settings_obj = SystemSetting.load()
        settings_obj.qr_expiry_seconds = 60
        settings_obj.require_device_binding = True
        settings_obj.require_gps_verification = True
        settings_obj.require_network_verification = False
        settings_obj.save()

        # Network exists but verification is off, mirroring tests_attendance.py.
        AllowedNetwork.objects.create(name="TestNet", cidr="10.0.0.0/8", is_active=True)

        self.section = Section.objects.create(name="F255")
        StudentSectionMembership.objects.create(student=self.student, section=self.section)

        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        self.group = TeachingGroup.objects.create(name="CS101 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.group, section=self.section)

        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.group,
            weekday=now.isoweekday(),
            start_time=time(0, 0),
            end_time=time(23, 59),
        )

        self.token = register_device(self.student)
        self.session = start_attendance_session(self.teacher, -23.55, -46.63)
        self.payload = generate_qr_payload(self.session)

    def _post_checkin(self, **overrides):
        body = {
            "qr_payload": self.payload,
            "device_token": self.token,
            "lat": -23.55,   # same coordinates as the teacher => distance 0
            "lon": -46.63,
        }
        body.update(overrides)
        self.client.force_login(self.student)
        return self.client.post(
            reverse("api_student_checkin"),
            data=json.dumps(body),
            content_type="application/json",
        )

    def test_checkin_returns_structured_record(self):
        response = self._post_checkin()
        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertTrue(data.get("success"))
        self.assertIn("record", data)
        rec = data["record"]

        # Human-readable, presentation-ready fields (NOT raw internals).
        self.assertEqual(rec["subject"], "Intro to CS")
        self.assertEqual(rec["subject_code"], "CS101")
        self.assertEqual(rec["group"], "CS101 Lecture")
        self.assertEqual(rec["teacher"], "prof1")
        self.assertEqual(rec["status"], "PRESENT")
        self.assertEqual(rec["status_label"], "Present")
        # Time/date are formatted strings the template can drop straight in.
        self.assertTrue(rec["time"])
        self.assertTrue(rec["date"])

    def test_checkin_does_not_leak_signed_payload(self):
        response = self._post_checkin()
        # The server-signed QR token must never be echoed back to the student.
        self.assertNotIn(self.payload, response.content.decode())

    def test_checkin_persists_attendance_record(self):
        self._post_checkin()
        self.assertTrue(
            AttendanceRecord.objects.filter(
                student=self.student, status="PRESENT"
            ).exists()
        )

    def test_checkin_rejects_non_student(self):
        # A professor hitting the student endpoint is refused server-side.
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("api_student_checkin"),
            data=json.dumps({"qr_payload": self.payload, "device_token": self.token,
                             "lat": -23.55, "lon": -46.63}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 405)
