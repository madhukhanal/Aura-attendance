"""
Tests for the normal-phone-camera QR-URL attendance flow (brief §7-§10, §24).

Covers:
  * the URL-safe token encode/decode round-trip (base64url wrapper over the
    existing TimestampSigner payload — signing architecture untouched),
  * build_scan_url / generate_scan_qr producing an absolute URL whose token
    unwraps to a payload that still validates,
  * the attendance_scan landing view: anonymous -> login?next, non-students
    blocked, a valid student sees the check-in page, expired/invalid tokens
    show a friendly message (never a 500),
  * proof that opening the URL does NOT bypass the pipeline: the payload the
    page carries drives api_student_checkin exactly like the old scanner, and a
    second POST is still rejected as a duplicate.
"""
import re
import time as ptime
from datetime import time

from django.test import TestCase, Client, RequestFactory
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, TeachingGroupSection,
    Routine, Subject, AttendanceSession, AttendanceRecord,
)
from users.models import SystemSetting
from users.services import register_device
from academics.services import (
    start_attendance_session, generate_qr_payload, validate_qr_payload,
    encode_scan_token, decode_scan_token, build_scan_url, generate_scan_qr,
)

User = get_user_model()


class ScanTokenTests(TestCase):
    """Unit tests for the URL-safe transport encoding of the signed payload."""

    def test_encode_decode_roundtrip(self):
        payload = "5:1756000000.123456:abcSIGNbase64ts:signaturehere"
        token = encode_scan_token(payload)
        # URL-safe: only base64url alphabet, no padding, no colons/periods.
        self.assertRegex(token, r"^[A-Za-z0-9_-]+$")
        self.assertEqual(decode_scan_token(token), payload)

    def test_decode_rejects_malformed_token(self):
        # '!' is outside the base64url alphabet -> ValidationError, not a crash.
        with self.assertRaises(ValidationError):
            decode_scan_token("not!a!valid!token")


class ScanUrlServiceTests(TestCase):
    """build_scan_url / generate_scan_qr integrate signing + routing + QR."""

    def setUp(self):
        self.factory = RequestFactory()
        self.teacher = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.settings = SystemSetting.load()
        self.settings.qr_expiry_seconds = 60
        self.settings.save()

        self.section = Section.objects.create(name="F255")
        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        self.tg = TeachingGroup.objects.create(name="CS101 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section)
        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher, subject=self.subject, teaching_group=self.tg,
            weekday=now.isoweekday(), start_time=time(0, 0), end_time=time(23, 59),
        )
        self.session = start_attendance_session(self.teacher, -23.55, -46.63)

    def _token_from_url(self, url):
        return url.rstrip("/").split("/attendance/scan/")[1]

    def test_build_scan_url_token_unwraps_and_validates(self):
        request = self.factory.get("/")
        payload, url = build_scan_url(self.session, request)

        self.assertIn("/attendance/scan/", url)
        self.assertTrue(url.startswith("http"))  # absolute, carries the host

        token = self._token_from_url(url)
        self.assertEqual(decode_scan_token(token), payload)
        self.assertEqual(validate_qr_payload(payload), self.session)

    def test_generate_scan_qr_returns_png_and_matching_url(self):
        request = self.factory.get("/")
        payload, url, data_uri = generate_scan_qr(self.session, request)

        self.assertTrue(data_uri.startswith("data:image/png;base64,"))
        self.assertIn("/attendance/scan/", url)
        self.assertEqual(decode_scan_token(self._token_from_url(url)), payload)
        self.assertEqual(validate_qr_payload(payload), self.session)


class ScanViewTests(TestCase):
    """The attendance_scan landing view across auth / state combinations."""

    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()
        self.teacher = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.student = User.objects.create(username="stud1", role=User.Role.ALUNO)

        self.settings = SystemSetting.load()
        self.settings.qr_expiry_seconds = 60
        self.settings.require_device_binding = True
        self.settings.require_gps_verification = True
        self.settings.require_network_verification = False
        self.settings.save()

        self.section = Section.objects.create(name="F255")
        StudentSectionMembership.objects.create(student=self.student, section=self.section)
        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        self.tg = TeachingGroup.objects.create(name="CS101 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section)
        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher, subject=self.subject, teaching_group=self.tg,
            weekday=now.isoweekday(), start_time=time(0, 0), end_time=time(23, 59),
        )
        self.session = start_attendance_session(self.teacher, -23.55, -46.63)

    def _scan_url(self):
        payload = generate_qr_payload(self.session)
        return reverse("attendance_scan", args=[encode_scan_token(payload)])

    def test_anonymous_is_redirected_to_login_with_next(self):
        url = self._scan_url()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        self.assertIn("next=", response["Location"])

    def test_non_student_is_blocked(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self._scan_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "students only")

    def test_student_valid_token_sees_checkin_page(self):
        self.client.force_login(self.student)
        response = self.client.get(self._scan_url())
        self.assertEqual(response.status_code, 200)
        # Shows the class + the tap-to-check-in control + the embedded payload.
        self.assertContains(response, "Intro to CS")
        self.assertContains(response, "Check in now")
        self.assertContains(response, 'id="scanPayload"')
        self.assertNotContains(response, "students only")

    def test_expired_token_shows_expired_message(self):
        self.settings.qr_expiry_seconds = 1
        self.settings.save()
        url = self._scan_url()
        self.client.force_login(self.student)
        ptime.sleep(2)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "expired")

    def test_garbage_token_shows_invalid_not_500(self):
        # A well-formed base64url string that is not a real signature must be
        # reported as an invalid QR, never a server error.
        self.client.force_login(self.student)
        url = reverse("attendance_scan", args=["AAAA"])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid")

    def test_url_flow_still_runs_full_pipeline_and_blocks_duplicates(self):
        # Opening the URL must NOT bypass validation: the payload the landing
        # page carries drives the SAME api_student_checkin pipeline, and a repeat
        # is rejected as a duplicate (§10/§11).
        token = register_device(self.student)
        payload = decode_scan_token(self._scan_url().rstrip("/").split("/attendance/scan/")[1])

        self.client.force_login(self.student)
        body = {
            "qr_payload": payload, "device_token": token,
            "lat": -23.55, "lon": -46.63,
        }
        r1 = self.client.post(
            reverse("api_student_checkin"), data=body, content_type="application/json"
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.json().get("success"))
        self.assertEqual(AttendanceRecord.objects.filter(session=self.session, student=self.student).count(), 1)

        r2 = self.client.post(
            reverse("api_student_checkin"), data=body, content_type="application/json"
        )
        self.assertEqual(r2.status_code, 400)
        self.assertIn("already recorded for this session", r2.json().get("error", ""))
        self.assertEqual(AttendanceRecord.objects.filter(session=self.session, student=self.student).count(), 1)
