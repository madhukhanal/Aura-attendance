"""
Auto-expire attendance sessions that have run past their scheduled end (§4).

    python manage.py expire_sessions

An attendance session must never keep accepting scans past the end time of its
routine — even if the professor's browser is left open and "End" is never
clicked. The app already enforces this lazily on every read path (dashboard,
live screen, QR/status APIs, QR validation) via
``services.maybe_expire_session``. This command performs the same sweep for the
whole database in one shot, so it can be wired to a scheduler (cron / Task
Scheduler) as a belt-and-braces backstop for sessions that nobody happens to
open after their end time.

It is safe to run as often as you like: it only closes sessions whose scheduled
end has genuinely passed, stamps their ``end_time`` at the scheduled end, and
writes a ``SESSION_AUTO_EXPIRED`` audit entry. Sessions still within their
window are left untouched.
"""
from django.core.management.base import BaseCommand

from academics.services import expire_overdue_sessions


class Command(BaseCommand):
    help = "End attendance sessions whose routine's scheduled end time has passed (§4 auto-expiry)."

    def handle(self, *args, **options):
        expired = expire_overdue_sessions()
        if expired:
            self.stdout.write(self.style.SUCCESS(f"Expired {expired} overdue session(s)."))
        else:
            self.stdout.write("No overdue sessions to expire.")
