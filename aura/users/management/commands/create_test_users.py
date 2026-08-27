"""Backward-compatible alias for :mod:`create_dev_users`.

The canonical dev-account command is now ``create_dev_users`` (admin / teacher /
student on ``test.techspire.edu.np``, password ``12345678``). This thin wrapper
is kept so existing docs, scripts and muscle memory that call
``create_test_users`` still provision the same accounts — there is exactly one
source of truth for the dev credentials.

    python manage.py create_test_users     # -> delegates to create_dev_users

DEVELOPMENT / LOCAL TESTING only.
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Deprecated alias for `create_dev_users` (creates the local dev accounts). Idempotent."

    def handle(self, *args, **options):
        self.stdout.write(
            "create_test_users is an alias — delegating to create_dev_users…"
        )
        call_command("create_dev_users", stdout=self.stdout, stderr=self.stderr)
