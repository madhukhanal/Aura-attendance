"""Timezone correctness tests — brief §2 / §21 (Asia/Kathmandu, UTC+05:45).

AURA is operated at Techspire College in Nepal. ``USE_TZ = True`` means every
timestamp is stored in UTC and only *interpreted* in ``TIME_ZONE``. The subtle
bug these tests guard against is resolving "today" against the server's UTC day
instead of the Nepal local day: because Nepal is UTC+05:45, a class held in the
evening Nepal time is stored on the *previous* UTC date, so a naive
``timezone.now().date()`` filter drops it from "today".

The fix (this batch) is twofold:
  1. settings ``TIME_ZONE = 'Asia/Kathmandu'`` (was America/Sao_Paulo), and
  2. dashboards/admin count "today's sessions" with ``start_time__date`` +
     ``timezone.localdate()`` — Django's ``__date`` lookup converts the aware
     UTC timestamp into the active timezone, so it lands on the Nepal day.

These tests assert the setting, the offset, the day-boundary lookup behaviour,
and that the professor dashboard actually surfaces a just-started session.
"""

from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import (
    AttendanceSession, Routine, Subject, TeachingGroup,
)

User = get_user_model()

NEPAL = ZoneInfo("Asia/Kathmandu")


class TimezoneConfigTests(TestCase):
    """The zone itself must be Nepal, and it must be a *display* zone over a
    UTC store (USE_TZ True) — not a naive-time configuration."""

    def test_time_zone_is_nepal(self):
        self.assertEqual(settings.TIME_ZONE, "Asia/Kathmandu")

    def test_use_tz_is_enabled(self):
        # Aware storage in UTC is the whole premise; if this ever flips to
        # False the __date lookups below would silently change meaning.
        self.assertTrue(settings.USE_TZ)

    def test_nepal_offset_is_5_45(self):
        # Nepal Standard Time has been UTC+05:45 since 1986 — the unusual
        # 45-minute offset is exactly what makes the day-boundary bug possible.
        offset = datetime(2026, 8, 24, 12, 0, tzinfo=NEPAL).utcoffset()
        self.assertEqual(offset, timedelta(hours=5, minutes=45))


class TodayResolvesInNepalTimeTests(TestCase):
    """The core regression test: a ``__date`` filter on an aware timestamp must
    resolve against the *Nepal* calendar day, not the UTC day."""

    def setUp(self):
        self.prof = User.objects.create(username="tzprof", role=User.Role.PROFESSOR)
        self.subject = Subject.objects.create(code="TZ101", name="Timekeeping")
        self.group = TeachingGroup.objects.create(name="TZ101 Lecture")
        self.routine = Routine.objects.create(
            teacher=self.prof, subject=self.subject, teaching_group=self.group,
            weekday=timezone.localdate().isoweekday(),
            start_time=time(18, 0), end_time=time(19, 0),
        )

    def _make_session(self):
        # start_time is auto_now_add, so create first then stamp a controlled
        # UTC instant via .update() (which bypasses auto_now_add).
        return AttendanceSession.objects.create(
            routine=self.routine, teacher=self.prof,
            teacher_lat=27.7172, teacher_lon=85.3240,
        )

    def test_evening_nepal_class_counts_as_the_nepal_day(self):
        session = self._make_session()

        # 2026-08-24 20:00 UTC  ==  2026-08-25 01:45 Nepal.
        # UTC calendar day = the 24th; Nepal calendar day = the 25th.
        utc_moment = datetime(2026, 8, 24, 20, 0, tzinfo=dt_timezone.utc)
        self.assertEqual(utc_moment.astimezone(NEPAL).date(), date(2026, 8, 25))
        AttendanceSession.objects.filter(pk=session.pk).update(start_time=utc_moment)

        with timezone.override(NEPAL):
            # Resolves to the Nepal day (the 25th) — this is what the dashboards rely on.
            self.assertTrue(
                AttendanceSession.objects.filter(
                    pk=session.pk, start_time__date=date(2026, 8, 25)
                ).exists(),
                "start_time__date must resolve to the Nepal calendar day (25th)",
            )
            # And must NOT be found under the UTC day (the 24th) — the old bug.
            self.assertFalse(
                AttendanceSession.objects.filter(
                    pk=session.pk, start_time__date=date(2026, 8, 24)
                ).exists(),
                "start_time__date must NOT resolve to the raw UTC day (24th)",
            )

    def test_professor_dashboard_lists_a_session_started_now(self):
        # A session started 'now' must appear under today's sessions, because
        # both sides resolve through Nepal-local date (localdate + start_time__date).
        session = self._make_session()
        self.client.force_login(self.prof)
        resp = self.client.get(reverse("professor_overview"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(session, list(resp.context["today_sessions"]))
