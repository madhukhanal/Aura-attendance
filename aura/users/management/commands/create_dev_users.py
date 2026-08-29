"""Development-only management command: provision the three local dev accounts.

    python manage.py create_dev_users

Creates (or refreshes — the command is idempotent) exactly one account per role
so the whole application can be exercised locally with real Django
authentication, without needing Google OAuth configured:

    ADMIN      admin@test.local     / 12345678   (staff + superuser)
    PROFESSOR  teacher@test.local   / 12345678
    STUDENT    student@test.local   / 12345678

These are DEVELOPMENT / LOCAL TESTING credentials ONLY:

* The password ``12345678`` lives only in this dev command. It is NOT hardcoded
  into the authentication logic and is NOT a universal password — production
  users authenticate normally (their own password, or Google OAuth under the
  Techspire domain restriction).
* Passwords are stored with Django's password hashing (``set_password``) — never
  in plaintext.
* This command is safe to re-run: existing rows are reused and refreshed, never
  duplicated. It touches no migrations and must not be run against production.

The ``test.local`` email domain is activated so these accounts satisfy the
local account-domain restriction without overlapping the production
``techspire.edu.np`` domain used for Google OAuth.
"""
import sys

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from users.models import AllowedEmailDomain

User = get_user_model()

DEV_PASSWORD = "12345678"

# Dev-only email domain (kept separate from the production techspire.edu.np).
DEV_DOMAIN = "test.local"

# (email, first_name, last_name, role, is_staff, is_superuser)
# The username is derived from the email localpart (admin / teacher / student).
DEV_ACCOUNTS = [
    (f"admin@{DEV_DOMAIN}", "Dev", "Admin", User.Role.ADMIN, True, True),
    (f"teacher@{DEV_DOMAIN}", "Dev", "Teacher", User.Role.PROFESSOR, False, False),
    (f"student@{DEV_DOMAIN}", "Dev", "Student", User.Role.ALUNO, False, False),
]


class Command(BaseCommand):
    help = (
        "Create/refresh the local development accounts "
        "(admin/teacher/student on test.local). Idempotent. LOCAL DEV ONLY."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        running_tests = "test" in sys.argv[1:]
        if connection.vendor != "sqlite" or (not settings.DEBUG and not running_tests):
            raise CommandError(
                "Refusing to create development accounts: this command is only "
                "allowed with DEBUG=True on the local SQLite database."
            )

        # 1. Ensure the dev email domain exists and is active so the accounts
        #    satisfy the allowed-domain restriction.
        domain_obj, created = AllowedEmailDomain.objects.get_or_create(domain=DEV_DOMAIN)
        if not domain_obj.is_active:
            domain_obj.is_active = True
            domain_obj.save(update_fields=["is_active"])
        self.stdout.write(
            ("  + allowed domain " if created else "  = allowed domain ") + DEV_DOMAIN
        )

        # 2. Create or refresh each dev account, keyed on the stable username.
        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING("Development accounts"))
        for email, first, last, role, is_staff, is_superuser in DEV_ACCOUNTS:
            username = email.split("@")[0]
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": email},
            )
            user.email = email
            user.first_name = first
            user.last_name = last
            user.role = role
            user.is_staff = is_staff
            user.is_superuser = is_superuser
            user.is_active = True
            # Always (re)set the documented dev password so re-runs are deterministic.
            user.set_password(DEV_PASSWORD)
            user.save()

            verb = "created" if created else "updated"
            self.stdout.write(
                self.style.SUCCESS(
                    f"  {verb}: {role:<9} {username:<8} <{email}>"
                )
            )

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            "Dev users ready. Sign in at /login/ with the email (or username) + password above."
        ))
        self.stdout.write(self.style.WARNING(
            "DEVELOPMENT / LOCAL TESTING credentials only — never use them in production."
        ))
