from django.test import TestCase, RequestFactory
from django.core.exceptions import ValidationError
from allauth.account.adapter import get_adapter
from django.contrib.auth import get_user_model
from .models import AllowedEmailDomain, Device, StudentProfile, AllowedNetwork, SystemSetting
from .services import (
    register_device, verify_device, revoke_device, 
    reset_student_device, is_request_from_allowed_network
)

User = get_user_model()

class UserRoleTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username="admin", role=User.Role.ADMIN)
        self.prof = User.objects.create(username="prof", role=User.Role.PROFESSOR)
        self.aluno = User.objects.create(username="aluno", role=User.Role.ALUNO)

    def test_role_checks(self):
        self.assertTrue(self.admin.is_admin())
        self.assertFalse(self.prof.is_admin())
        self.assertTrue(self.prof.is_professor())
        self.assertTrue(self.aluno.is_aluno())


class AllowedEmailDomainTests(TestCase):
    def setUp(self):
        AllowedEmailDomain.objects.create(domain="techspire.edu.np", is_active=True)
        AllowedEmailDomain.objects.create(domain="blocked.edu.np", is_active=False)
        self.adapter = get_adapter()

    def test_allowed_domain(self):
        email = self.adapter.clean_email("student@techspire.edu.np")
        self.assertEqual(email, "student@techspire.edu.np")

    def test_blocked_domain(self):
        with self.assertRaises(ValidationError):
            self.adapter.clean_email("student@blocked.edu.np")

    def test_unknown_domain(self):
        with self.assertRaises(ValidationError):
            self.adapter.clean_email("student@gmail.com")

    def test_case_normalization(self):
        email = self.adapter.clean_email("STUDENT@TechSpire.edu.np")
        self.assertEqual(email, "student@techspire.edu.np")

    def test_malformed_email(self):
        with self.assertRaises(ValidationError):
            self.adapter.clean_email("notanemail")


class DeviceServiceTests(TestCase):
    def setUp(self):
        self.aluno = User.objects.create(username="aluno1", role=User.Role.ALUNO)
        
    def test_registration_and_verification(self):
        raw_token = register_device(self.aluno)
        self.assertIsNotNone(raw_token)
        self.assertTrue(verify_device(self.aluno, raw_token, "192.168.1.1"))
        self.assertFalse(verify_device(self.aluno, "wrongtoken", "192.168.1.1"))

    def test_one_active_device_policy(self):
        register_device(self.aluno)
        with self.assertRaises(ValidationError):
            register_device(self.aluno)

    def test_device_revocation(self):
        raw_token = register_device(self.aluno)
        device = Device.objects.get(user=self.aluno, is_revoked=False)
        revoke_device(device)
        self.assertTrue(device.is_revoked)
        self.assertFalse(verify_device(self.aluno, raw_token))

    def test_reset_and_replace_device(self):
        register_device(self.aluno)
        reset_student_device(self.aluno)
        # Should be able to register again
        new_token = register_device(self.aluno)
        self.assertTrue(verify_device(self.aluno, new_token))


class NetworkSecurityTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        AllowedNetwork.objects.create(name="Campus A", cidr="10.10.0.0/16", is_active=True)
        AllowedNetwork.objects.create(name="Inactive Net", cidr="192.168.1.0/24", is_active=False)

    def test_allowed_ipv4(self):
        request = self.factory.get('/', REMOTE_ADDR="10.10.5.5")
        self.assertTrue(is_request_from_allowed_network(request))

    def test_denied_ipv4(self):
        request = self.factory.get('/', REMOTE_ADDR="10.11.5.5")
        self.assertFalse(is_request_from_allowed_network(request))

    def test_inactive_network(self):
        request = self.factory.get('/', REMOTE_ADDR="192.168.1.10")
        self.assertFalse(is_request_from_allowed_network(request))

    def test_invalid_ip_handling(self):
        request = self.factory.get('/', REMOTE_ADDR="not-an-ip")
        self.assertFalse(is_request_from_allowed_network(request))


class SystemSettingTests(TestCase):
    def test_singleton_creation(self):
        setting1 = SystemSetting.load()
        setting2 = SystemSetting.load()
        self.assertEqual(setting1, setting2)
        
        setting1.gps_radius_meters = 200
        setting1.save()
        
        setting3 = SystemSetting.load()
        self.assertEqual(setting3.gps_radius_meters, 200)
        self.assertEqual(SystemSetting.objects.count(), 1)
