"""
Development-only management command: seed a complete, ready-to-test dataset.

    python manage.py seed_test_data
    python manage.py seed_test_data --relax-security   # also flip off GPS/network/device checks locally

Creates (idempotently) the smallest set of records needed to walk the full
professor -> student attendance flow end to end:

    Section         F251
    Teacher         Professor Test   (teacher@test.techspire.edu.np)
    Student         Student Test     (student@test.techspire.edu.np)
    Subject         Data Structures  (CS201)   -- no professor tied to the subject
    Teaching group  Data Structures — F251     (linked to section F251)
    Routine         Professor Test / Data Structures / F251 / TODAY / all-day window

The routine's weekday is set to *today* and its window is 00:00–23:59 so that
``get_active_routine`` always treats it as live while you are testing. Because
the teacher assignment lives on the Routine (not the Subject), this mirrors the
real data model: a subject can be taught by different teachers in different
sections/times.

This command is safe to run repeatedly — every record is created with
``get_or_create`` and simply reused on subsequent runs. It is intended for
LOCAL DEVELOPMENT ONLY and deliberately lives OUTSIDE of migrations so this
test data never leaks into a production database.

Passwords for any accounts created here use Django's password hashing
(``set_password``); nothing is stored in plaintext.
"""
from datetime import time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from academics.models import (
    Routine,
    Section,
    StudentSectionMembership,
    Subject,
    TeachingGroup,
    TeachingGroupSection,
)
from users.models import AllowedEmailDomain, SystemSetting

User = get_user_model()

DEV_PASSWORD = "12345678"

# Dev-only email domain, matching create_dev_users (kept distinct from the
# production techspire.edu.np domain used for real Google OAuth).
DEV_DOMAIN = "test.techspire.edu.np"

SECTION_NAME = "F251"
SUBJECT_CODE = "CS201"
SUBJECT_NAME = "Data Structures"
GROUP_NAME = "Data Structures — F251"

# (username, email, first, last, role) — the same accounts create_dev_users makes,
# so seeding builds directly on the documented dev credentials.
PROFESSOR = ("teacher", f"teacher@{DEV_DOMAIN}", "Professor", "Test", User.Role.PROFESSOR)
STUDENT = ("student", f"student@{DEV_DOMAIN}", "Student", "Test", User.Role.ALUNO)


class Command(BaseCommand):
    help = (
        "Seed a complete local test dataset (section, teacher, student, subject, "
        "teaching group and an all-day routine for today). Idempotent."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--relax-security",
            action="store_true",
            help=(
                "Also turn OFF GPS, network and device checks and widen the QR "
                "expiry to 60s for frictionless local testing. LOCAL DEV ONLY — "
                "these are the same toggles an admin controls from the Settings "
                "page; the security architecture itself is left intact."
            ),
        )

    def _ensure_user(self, username, email, first, last, role):
        user, created = User.objects.get_or_create(
            username=username, defaults={"email": email}
        )
        user.email = email
        user.first_name = first
        user.last_name = last
        user.role = role
        user.is_active = True
        # Only (re)set the dev password when the account has no usable password
        # yet, so we never clobber a password an operator set deliberately.
        if created or not user.has_usable_password():
            user.set_password(DEV_PASSWORD)
        user.save()
        self.stdout.write(
            ("  + " if created else "  = ")
            + f"{role} {user.get_full_name()} <{email}>"
        )
        return user

    @transaction.atomic
    def handle(self, *args, **options):
        # 0. Make sure the allowed email domain exists (keeps admin edit forms happy).
        AllowedEmailDomain.objects.get_or_create(
            domain=DEV_DOMAIN, defaults={"is_active": True}
        )

        # 1. People — reuse the create_dev_users accounts if they exist.
        self.stdout.write(self.style.MIGRATE_HEADING("People"))
        teacher = self._ensure_user(*PROFESSOR)
        student = self._ensure_user(*STUDENT)

        # 2. Section F251.
        self.stdout.write(self.style.MIGRATE_HEADING("Academic structure"))
        section, created = Section.objects.get_or_create(name=SECTION_NAME)
        self.stdout.write(("  + " if created else "  = ") + f"Section {section.name}")

        # 3. Subject — academic info only, no professor tied to it.
        subject, created = Subject.objects.get_or_create(
            code=SUBJECT_CODE, defaults={"name": SUBJECT_NAME}
        )
        if not created and subject.name != SUBJECT_NAME:
            subject.name = SUBJECT_NAME
            subject.save(update_fields=["name"])
        self.stdout.write(
            ("  + " if created else "  = ") + f"Subject {subject.code} — {subject.name}"
        )

        # 4. Teaching group, linked to section F251.
        group, created = TeachingGroup.objects.get_or_create(name=GROUP_NAME)
        self.stdout.write(("  + " if created else "  = ") + f"Teaching group {group.name}")
        link, link_created = TeachingGroupSection.objects.get_or_create(
            teaching_group=group, section=section
        )
        self.stdout.write(
            ("    + linked " if link_created else "    = linked ")
            + f"{group.name} → {section.name}"
        )

        # 5. Student membership in F251 (active).
        membership, created = StudentSectionMembership.objects.get_or_create(
            student=student, section=section, defaults={"is_active": True}
        )
        if not membership.is_active:
            membership.is_active = True
            membership.save()  # save() deactivates any other active membership
        self.stdout.write(
            ("  + " if created else "  = ")
            + f"{student.get_full_name()} enrolled in {section.name}"
        )

        # 6. Routine — teacher assignment lives here, not on the subject.
        #    Weekday = today so get_active_routine() treats it as live now, and
        #    an all-day window keeps it active whenever you test.
        weekday_today = timezone.localdate().isoweekday()  # Mon=1 … Sun=7
        routine, created = Routine.objects.get_or_create(
            teacher=teacher,
            subject=subject,
            teaching_group=group,
            weekday=weekday_today,
            defaults={
                "start_time": time(0, 0, 0),
                "end_time": time(23, 59, 59),
                "is_active": True,
            },
        )
        changed = False
        if routine.start_time != time(0, 0, 0):
            routine.start_time = time(0, 0, 0)
            changed = True
        if routine.end_time != time(23, 59, 59):
            routine.end_time = time(23, 59, 59)
            changed = True
        if not routine.is_active:
            routine.is_active = True
            changed = True
        if changed and not created:
            routine.save()
        self.stdout.write(
            ("  + " if created else "  = ")
            + f"Routine {teacher.get_full_name()} / {subject.code} / {section.name} / "
            + f"{routine.get_weekday_display()} (all day)"
        )

        # 7. Optionally relax the runtime security checks for local testing.
        if options.get("relax_security"):
            setting = SystemSetting.load()
            setting.require_gps_verification = False
            setting.require_network_verification = False
            setting.require_device_binding = False
            setting.qr_expiry_seconds = 60
            setting.save()
            self.stdout.write("")
            self.stdout.write(self.style.WARNING(
                "Relaxed runtime checks: GPS OFF, network OFF, device binding OFF, "
                "QR expiry = 60s. LOCAL DEV ONLY — re-enable these from the Settings "
                "page (or Django admin) before any real deployment."
            ))

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            "Seed complete. Sign in as teacher@test.techspire.edu.np, open your routine and "
            "click Start Attendance; sign in as student@test.techspire.edu.np to scan."
        ))
        self.stdout.write(self.style.WARNING(
            "Development/local test data only — not for production."
        ))
