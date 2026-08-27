"""
Tests for the development-only management commands:

  * users/management/commands/create_dev_users.py  — the three role accounts
    (admin / teacher / student on test.techspire.edu.np), plus the
    backward-compatible ``create_test_users`` alias.
  * academics/management/commands/seed_test_data.py — the full end-to-end
    professor→student dataset, built on the same dev accounts.

Both commands are documented as IDEMPOTENT, so each is run twice and the tests
assert the second run reuses rows rather than duplicating them. Passwords are
checked to be HASHED (never plaintext), and the seeded Subject is proven to
carry no professor — the teacher assignment lives on the Routine (items 7 & 8).

These commands exist purely to make local/manual testing possible; they touch
no migrations and create no production data.
"""
import io
from datetime import time

from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from academics.models import (
    Routine, Section, StudentSectionMembership, Subject,
    TeachingGroup, TeachingGroupSection,
)
from academics.services import get_active_routine, get_eligible_students
from users.models import AllowedEmailDomain, SystemSetting

User = get_user_model()

DEV_PASSWORD = "12345678"
DEV_DOMAIN = "test.techspire.edu.np"


def _run(command, *args):
    """Call a management command, swallowing its stdout/stderr."""
    out, err = io.StringIO(), io.StringIO()
    call_command(command, *args, stdout=out, stderr=err)
    return out.getvalue()


# ===========================================================================
# create_dev_users (brief item 5 / integration §3)
# ===========================================================================
class CreateDevUsersCommandTests(TestCase):
    """Provisions exactly one account per role with a hashed password, and is
    safe to run repeatedly."""

    # username -> (email, role, is_staff, is_superuser)
    EXPECTED = {
        "admin": (f"admin@{DEV_DOMAIN}", User.Role.ADMIN, True, True),
        "teacher": (f"teacher@{DEV_DOMAIN}", User.Role.PROFESSOR, False, False),
        "student": (f"student@{DEV_DOMAIN}", User.Role.ALUNO, False, False),
    }

    def test_creates_three_role_accounts_with_hashed_passwords(self):
        _run("create_dev_users")

        self.assertEqual(User.objects.count(), 3)
        for username, (email, role, is_staff, is_superuser) in self.EXPECTED.items():
            with self.subTest(user=username):
                user = User.objects.get(username=username)
                self.assertEqual(user.email, email)
                self.assertEqual(user.role, role)
                self.assertEqual(user.is_staff, is_staff)
                self.assertEqual(user.is_superuser, is_superuser)
                self.assertTrue(user.is_active)
                # Password authenticates but is stored hashed, not in plaintext.
                self.assertTrue(user.check_password(DEV_PASSWORD))
                self.assertNotEqual(user.password, DEV_PASSWORD)
                self.assertTrue(user.has_usable_password())

    def test_activates_required_domains(self):
        _run("create_dev_users")
        obj = AllowedEmailDomain.objects.get(domain=DEV_DOMAIN)
        self.assertTrue(obj.is_active)

    def test_is_idempotent(self):
        _run("create_dev_users")
        _run("create_dev_users")

        # No duplicate users or domains after a second run.
        self.assertEqual(User.objects.count(), 3)
        self.assertEqual(
            AllowedEmailDomain.objects.filter(domain=DEV_DOMAIN).count(), 1
        )
        # Credentials remain valid.
        self.assertTrue(
            User.objects.get(username="admin").check_password(DEV_PASSWORD)
        )

    def test_create_test_users_alias_provisions_the_same_accounts(self):
        # The legacy command name is kept as a thin alias so old docs/scripts
        # still provision the exact same dev accounts (one source of truth).
        _run("create_test_users")
        self.assertEqual(User.objects.count(), 3)
        for username, (email, role, _s, _u) in self.EXPECTED.items():
            with self.subTest(user=username):
                user = User.objects.get(username=username)
                self.assertEqual(user.email, email)
                self.assertEqual(user.role, role)
                self.assertTrue(user.check_password(DEV_PASSWORD))


# ===========================================================================
# seed_test_data (brief items 7, 8, 13 & 20)
# ===========================================================================
class SeedTestDataCommandTests(TestCase):
    """Builds the full professor→student flow dataset, idempotently."""

    def test_creates_full_dataset(self):
        _run("seed_test_data")

        # People — same usernames/emails as create_dev_users, hashed dev password.
        teacher = User.objects.get(username="teacher")
        student = User.objects.get(username="student")
        self.assertEqual(teacher.role, User.Role.PROFESSOR)
        self.assertEqual(student.role, User.Role.ALUNO)
        self.assertEqual(teacher.email, f"teacher@{DEV_DOMAIN}")
        self.assertEqual(student.email, f"student@{DEV_DOMAIN}")
        self.assertEqual(teacher.get_full_name(), "Professor Test")
        self.assertEqual(student.get_full_name(), "Student Test")
        self.assertTrue(teacher.check_password(DEV_PASSWORD))

        # Academic structure.
        section = Section.objects.get(name="F251")
        subject = Subject.objects.get(code="CS201")
        self.assertEqual(subject.name, "Data Structures")
        # §7: the subject is NOT tied to any single professor.
        self.assertIsNone(subject.professor_id)

        group = TeachingGroup.objects.get(name="Data Structures — F251")
        self.assertTrue(
            TeachingGroupSection.objects.filter(
                teaching_group=group, section=section
            ).exists()
        )

        # Student is actively enrolled in the section.
        membership = StudentSectionMembership.objects.get(
            student=student, section=section
        )
        self.assertTrue(membership.is_active)

        # Routine — today, all-day, active, taught by the professor.
        routine = Routine.objects.get(
            teacher=teacher, subject=subject, teaching_group=group
        )
        self.assertEqual(routine.weekday, timezone.localdate().isoweekday())
        self.assertEqual(routine.start_time, time(0, 0, 0))
        self.assertEqual(routine.end_time, time(23, 59, 59))
        self.assertTrue(routine.is_active)

    def test_dataset_is_live_now_end_to_end(self):
        # The seed is designed so the professor can start a session immediately:
        # get_active_routine must return it, and the seeded student must be
        # eligible — proving the E2E flow is actually walkable right after seeding.
        _run("seed_test_data")
        teacher = User.objects.get(username="teacher")
        student = User.objects.get(username="student")

        active = get_active_routine(teacher)
        self.assertIsNotNone(active, "Seeded routine should be live right now.")
        self.assertIn(student, get_eligible_students(active))

    def test_is_idempotent(self):
        _run("seed_test_data")
        _run("seed_test_data")

        self.assertEqual(User.objects.filter(username="teacher").count(), 1)
        self.assertEqual(User.objects.filter(username="student").count(), 1)
        self.assertEqual(Section.objects.filter(name="F251").count(), 1)
        self.assertEqual(Subject.objects.filter(code="CS201").count(), 1)
        self.assertEqual(
            TeachingGroup.objects.filter(name="Data Structures — F251").count(), 1
        )
        self.assertEqual(
            Routine.objects.filter(teacher__username="teacher").count(), 1
        )
        self.assertEqual(
            StudentSectionMembership.objects.filter(
                student__username="student"
            ).count(),
            1,
        )

    def test_relax_security_flag_disables_runtime_checks(self):
        # The opt-in flag flips the SystemSetting toggles for frictionless local
        # testing (brief item 13) — the same switches an admin controls from the
        # Settings page. The security architecture itself is untouched.
        _run("seed_test_data", "--relax-security")
        setting = SystemSetting.load()
        self.assertFalse(setting.require_gps_verification)
        self.assertFalse(setting.require_network_verification)
        self.assertFalse(setting.require_device_binding)
        self.assertEqual(setting.qr_expiry_seconds, 60)

    def test_default_run_leaves_security_settings_untouched(self):
        # Without the flag the command must NOT weaken an operator's settings.
        setting = SystemSetting.load()
        setting.require_gps_verification = True
        setting.require_network_verification = True
        setting.require_device_binding = True
        setting.save()

        _run("seed_test_data")

        setting = SystemSetting.load()
        self.assertTrue(setting.require_gps_verification)
        self.assertTrue(setting.require_network_verification)
        self.assertTrue(setting.require_device_binding)
