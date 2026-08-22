from django.test import TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from datetime import time
from django.utils import timezone
import time as ptime

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, 
    Routine, Subject, AttendanceSession, AttendanceRecord, TeachingGroupSection
)
from users.models import SystemSetting, Device, AllowedNetwork
from users.services import register_device
from academics.services import (
    get_active_routine, get_eligible_students, start_attendance_session,
    generate_qr_payload, validate_qr_payload, calculate_distance, process_checkin
)

User = get_user_model()

class AttendanceEngineTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.teacher = User.objects.create(username="teacher", role=User.Role.PROFESSOR)
        self.student_a = User.objects.create(username="alunoA", role=User.Role.ALUNO)
        self.student_b = User.objects.create(username="alunoB", role=User.Role.ALUNO)
        self.student_unauthorized = User.objects.create(username="alunoX", role=User.Role.ALUNO)

        # Setup System Settings
        self.settings = SystemSetting.load()
        self.settings.qr_expiry_seconds = 60
        self.settings.require_device_binding = True
        self.settings.require_gps_verification = True
        self.settings.require_network_verification = False
        self.settings.save()

        # Setup Network
        AllowedNetwork.objects.create(name="TestNet", cidr="10.0.0.0/8", is_active=True)

        # Setup Academic Foundation
        self.section_a = Section.objects.create(name="F255")
        self.section_b = Section.objects.create(name="F251")
        
        StudentSectionMembership.objects.create(student=self.student_a, section=self.section_a)
        StudentSectionMembership.objects.create(student=self.student_b, section=self.section_b)
        
        self.subject = Subject.objects.create(code="CS101", name="Intro")
        self.tg = TeachingGroup.objects.create(name="CS101 Combo")
        
        # This teaching group has BOTH sections (Combined Lecture)
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section_a)
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section_b)

        # Create Routine for the Teacher
        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg,
            weekday=now.isoweekday(),
            start_time=time(0, 0),
            end_time=time(23, 59)
        )

        # Register Device for student A
        self.student_a_token = register_device(self.student_a)

    def test_routine_eligibility(self):
        # Teacher should have active routine now
        active = get_active_routine(self.teacher)
        self.assertEqual(active, self.routine)

        # Student A and B should be eligible, unauthorized should not
        eligible = get_eligible_students(self.routine)
        self.assertIn(self.student_a, eligible)
        self.assertIn(self.student_b, eligible)
        self.assertNotIn(self.student_unauthorized, eligible)

    def test_session_creation(self):
        session = start_attendance_session(self.teacher, -23.5505, -46.6333)
        self.assertTrue(session.is_active)
        self.assertEqual(session.config_snapshot['gps_radius_meters'], 100)

        # Prevent duplicate session for same routine today
        with self.assertRaises(ValidationError):
            start_attendance_session(self.teacher, -23.5505, -46.6333)

    def test_qr_signature_and_expiration(self):
        self.settings.qr_expiry_seconds = 2
        self.settings.save()
        session = start_attendance_session(self.teacher, 0, 0)
        payload = generate_qr_payload(session)
        
        # Valid immediately
        valid_session = validate_qr_payload(payload)
        self.assertEqual(valid_session, session)

        # Wait for expiration (2 seconds)
        ptime.sleep(3)
        with self.assertRaises(ValidationError) as e:
            validate_qr_payload(payload)
        self.assertIn("expirado", str(e.exception))

    def test_gps_distance(self):
        # Teacher at Paulista Ave, Student at nearby block
        dist = calculate_distance(-23.5615, -46.6558, -23.5620, -46.6560)
        self.assertTrue(50 < dist < 100)  # Approx 60 meters

        # Teacher in SP, Student in RJ
        dist_far = calculate_distance(-23.55, -46.63, -22.90, -43.20)
        self.assertTrue(dist_far > 300000)

    def test_complete_successful_checkin(self):
        session = start_attendance_session(self.teacher, -23.55, -46.63)
        payload = generate_qr_payload(session)

        record = process_checkin(
            student=self.student_a,
            qr_payload=payload,
            raw_device_token=self.student_a_token,
            student_lat=-23.55,
            student_lon=-46.63, # Same location
            ip_address="10.1.1.1"
        )
        self.assertEqual(record.status, "PRESENT")
        self.assertEqual(record.distance_meters, 0)
        self.assertIsNotNone(record.device_used)

    def test_duplicate_checkin_rejection(self):
        session = start_attendance_session(self.teacher, -23.55, -46.63)
        payload = generate_qr_payload(session)

        # First checkin
        process_checkin(self.student_a, payload, self.student_a_token, -23.55, -46.63)

        # Duplicate checkin
        with self.assertRaises(ValidationError) as e:
            process_checkin(self.student_a, payload, self.student_a_token, -23.55, -46.63)
        self.assertIn("já registrada", str(e.exception))

    def test_unauthorized_student_rejection(self):
        session = start_attendance_session(self.teacher, 0, 0)
        payload = generate_qr_payload(session)
        token = register_device(self.student_unauthorized)

        with self.assertRaises(ValidationError) as e:
            process_checkin(self.student_unauthorized, payload, token, 0, 0)
        self.assertIn("não está matriculado", str(e.exception))

    def test_gps_distance_rejection(self):
        session = start_attendance_session(self.teacher, -23.55, -46.63)
        payload = generate_qr_payload(session)

        # Student is far away (SP vs RJ)
        with self.assertRaises(ValidationError) as e:
            process_checkin(self.student_a, payload, self.student_a_token, -22.90, -43.20)
        self.assertIn("muito longe", str(e.exception))

    def test_device_rejection(self):
        session = start_attendance_session(self.teacher, 0, 0)
        payload = generate_qr_payload(session)

        with self.assertRaises(ValidationError) as e:
            process_checkin(self.student_a, payload, "wrong_token", 0, 0)
        self.assertIn("Dispositivo inválido", str(e.exception))
