"""Student portal service layer (brief §12, §18).

Presentation-agnostic helpers that turn the *existing* academic + attendance
models into the data the student portal needs. Design rules:

* Reuse, don't duplicate. Percentages come from ``report_service`` so the
  student portal, the reports screens and the admin roster can never disagree.
* Read real data only. Nothing here invents attendance — a day is only marked
  ABSENT when a genuinely completed (``is_active=False``) session exists for a
  section the student is active in and there is no attendance record for them.
* Timezone-correct. All "today"/day-bucketing goes through
  ``timezone.localdate`` / ``timezone.localtime`` so it resolves in the college
  zone (Asia/Kathmandu), matching how sessions are created.
* Authorization is by ``student`` object, never a client-supplied id. Callers
  pass ``request.user``; a subject is only visible if it belongs to the
  student's current enrollment (see ``is_enrolled_in_subject``).
"""
import calendar as _calendar
from collections import defaultdict

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from academics.models import (
    AttendanceRecord,
    AttendanceSession,
    Routine,
    StudentSectionMembership,
    Subject,
)
from academics.report_service import get_student_attendance_summary

# Status buckets used across the portal.
PRESENT = "present"
LATE = "late"
ABSENT = "absent"
PENDING = "pending"      # eligible session still running today; not yet absent
NO_CLASS = "no_class"    # in-month day with no session for this subject
OUTSIDE = "outside"      # calendar spill day belonging to an adjacent month

# Attendance thresholds (mirrors report_service semantics).
GOOD_THRESHOLD = 75
WARNING_FLOOR = 50


# --------------------------------------------------------------------------
# Enrollment helpers
# --------------------------------------------------------------------------
def _active_section_ids(student):
    """IDs of the sections the student is CURRENTLY (actively) a member of."""
    return list(
        StudentSectionMembership.objects
        .filter(student=student, is_active=True)
        .values_list("section_id", flat=True)
    )


def get_active_membership(student):
    """The student's current section membership (or ``None``)."""
    return (
        StudentSectionMembership.objects
        .filter(student=student, is_active=True)
        .select_related("section")
        .first()
    )


def _current_subject_ids(student):
    """Subject IDs for the student's current enrollment.

    Derived from ACTIVE routines attached (via teaching groups) to the sections
    the student is actively in — the same chain the check-in eligibility and
    report_service use. Returns a list (possibly empty).
    """
    section_ids = _active_section_ids(student)
    if not section_ids:
        return []
    return list(
        Routine.objects
        .filter(is_active=True, teaching_group__sections__id__in=section_ids)
        .values_list("subject_id", flat=True)
        .distinct()
    )


def is_enrolled_in_subject(student, subject):
    """Server-side authorization: may this student view this subject?

    True only when the subject is part of the student's current enrollment.
    Used to gate the subject-detail/calendar view so a hand-edited URL cannot
    surface an unrelated subject.
    """
    if subject is None:
        return False
    return subject.id in set(_current_subject_ids(student))


def get_subject_for_student(student, subject_id):
    """Return the ``Subject`` for ``subject_id`` only if the student is enrolled
    in it, else ``None``. Never trusts the id beyond this ownership check."""
    try:
        subject = Subject.objects.get(pk=subject_id)
    except (Subject.DoesNotExist, ValueError, TypeError):
        return None
    return subject if is_enrolled_in_subject(student, subject) else None


def get_current_subjects_queryset(student):
    """Subjects (queryset) for the student's current enrollment, ``code`` order.

    Exposed for forms that must scope their subject choices to the student's own
    subjects (e.g. the leave-request form)."""
    return Subject.objects.filter(id__in=_current_subject_ids(student)).order_by("code")


# --------------------------------------------------------------------------
# Greeting
# --------------------------------------------------------------------------
def time_based_greeting(now=None):
    """Local-time greeting for the dashboard header (brief §4)."""
    now = now or timezone.localtime()
    hour = now.hour
    if hour < 12:
        return _("Good morning")
    if hour < 17:
        return _("Good afternoon")
    return _("Good evening")


# --------------------------------------------------------------------------
# Status counts (present / late / absent)
# --------------------------------------------------------------------------
def get_status_counts(student):
    """Overall present / late / absent tallies across all eligible sessions.

    Eligible == completed (``is_active=False``) sessions for the student's
    active sections. ``present`` counts PRESENT records, ``late`` counts LATE
    records; anything that isn't an explicit ABSENT record counts as attended,
    and ``absent`` is the eligible remainder — so it always reconciles with the
    percentage from report_service.
    """
    section_ids = _active_section_ids(student)
    eligible = (
        AttendanceSession.objects
        .filter(routine__teaching_group__sections__id__in=section_ids, is_active=False)
        .distinct()
    )
    total = eligible.count()
    records = AttendanceRecord.objects.filter(student=student, session__in=eligible)
    present = records.filter(status="PRESENT").count()
    late = records.filter(status="LATE").count()
    attended = records.exclude(status="ABSENT").count()
    absent = max(total - attended, 0)
    return {
        "present": present,
        "late": late,
        "absent": absent,
        "eligible": total,
        "attended": attended,
    }


def _classify(percentage, has_data):
    if not has_data:
        return "none"
    if percentage >= GOOD_THRESHOLD:
        return "good"
    if percentage >= WARNING_FLOOR:
        return "warning"
    return "risk"


# --------------------------------------------------------------------------
# Current subjects (cards)
# --------------------------------------------------------------------------
def get_current_subjects(student):
    """One card per current subject with its real attendance summary.

    Unlike ``report_service.get_student_subject_breakdown`` (which only lists
    subjects that already have completed sessions), this lists EVERY current
    subject — even ones with no classes yet — so the attendance screen shows the
    student's full timetable. ``has_data`` lets the UI avoid showing a
    misleading "100%" for a subject with zero sessions.
    """
    subjects = get_current_subjects_queryset(student)
    cards = []
    for subject in subjects:
        summary = get_student_attendance_summary(student, subject=subject)
        has_data = summary["total_eligible"] > 0
        cards.append({
            "subject": subject,
            "total_eligible": summary["total_eligible"],
            "total_present": summary["total_present"],
            "total_absent": summary["total_absent"],
            "percentage": summary["percentage"],
            "has_data": has_data,
            "status": _classify(summary["percentage"], has_data),
        })
    return cards


# --------------------------------------------------------------------------
# Today's classes
# --------------------------------------------------------------------------
def get_today_classes(student):
    """Today's scheduled classes for the student's active sections.

    Status is presentation-only (upcoming/live/finished) and never gates
    check-in — the server still decides validity in the check-in pipeline.
    """
    section_ids = _active_section_ids(student)
    if not section_ids:
        return []
    now = timezone.localtime()
    routines = (
        Routine.objects
        .filter(is_active=True, weekday=now.isoweekday(),
                teaching_group__sections__id__in=section_ids)
        .select_related("subject", "teaching_group")
        .distinct()
        .order_by("start_time")
    )
    rows = []
    now_t = now.time()
    for routine in routines:
        if now_t < routine.start_time:
            status = "upcoming"
        elif routine.start_time <= now_t <= routine.end_time:
            status = "live"
        else:
            status = "finished"
    return rows


def get_student_full_routine(student):
    """Full weekly routine/timetable for the student's active section(s) only.

    Includes lecture, lab/practical, and tutorial classes with exact times,
    grouped by day of the week (1=Monday to 7=Sunday).
    Strictly isolated: students can NEVER view routines of sections they are not in.
    """
    section_ids = _active_section_ids(student)
    if not section_ids:
        return []

    routines = (
        Routine.objects
        .filter(is_active=True, teaching_group__sections__id__in=section_ids)
        .select_related("subject", "teaching_group", "teacher")
        .prefetch_related("teaching_group__sections")
        .distinct()
        .order_by("weekday", "start_time")
    )

    days_map = {
        1: _("Monday"),
        2: _("Tuesday"),
        3: _("Wednesday"),
        4: _("Thursday"),
        5: _("Friday"),
        6: _("Saturday"),
        7: _("Sunday"),
    }
    grouped = []
    for day_num in range(1, 8):
        day_routines = [r for r in routines if r.weekday == day_num]
        if day_routines:
            grouped.append({
                "day_num": day_num,
                "day_name": days_map[day_num],
                "routines": day_routines
            })
    return grouped



# --------------------------------------------------------------------------
# Dashboard context
# --------------------------------------------------------------------------
def get_dashboard_context(student):
    """Everything the student dashboard needs (brief §4)."""
    membership = get_active_membership(student)
    section = membership.section if membership else None
    summary = get_student_attendance_summary(student)
    has_data = summary["total_eligible"] > 0
    return {
        "greeting": time_based_greeting(),
        "section": section,
        "semester": section.semester if section else "",
        "summary": summary,
        "overall_status": _classify(summary["percentage"], has_data),
        "has_data": has_data,
        "counts": get_status_counts(student),
        "subjects": get_current_subjects(student),
        "today_classes": get_today_classes(student),
    }


# --------------------------------------------------------------------------
# Subject attendance calendar
# --------------------------------------------------------------------------
def _clamp_month(year, month):
    """Coerce arbitrary (year, month) input into a valid calendar month."""
    try:
        year = int(year)
        month = int(month)
    except (TypeError, ValueError):
        today = timezone.localdate()
        return today.year, today.month
    # Normalise month into 1..12, carrying into the year.
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    # Keep the year in a sane range so the picker can't run away.
    year = max(2000, min(year, 2100))
    return year, month


def get_subject_calendar(student, subject, year=None, month=None):
    """Build a month calendar of the student's attendance for one subject.

    The grid is generated ONLY from real ``AttendanceSession`` /
    ``AttendanceRecord`` rows for sections the student is active in. Day states:
    ``present`` / ``late`` / ``absent`` / ``pending`` (session still running) /
    ``no_class`` (in-month day with no session) / ``outside`` (spill day).
    """
    today = timezone.localdate()
    if year is None or month is None:
        year, month = today.year, today.month
    year, month = _clamp_month(year, month)

    section_ids = _active_section_ids(student)

    sessions = list(
        AttendanceSession.objects
        .filter(
            routine__subject=subject,
            routine__teaching_group__sections__id__in=section_ids,
            start_time__date__year=year,
            start_time__date__month=month,
        )
        .distinct()
    )
    session_ids = [s.id for s in sessions]
    records = {
        r.session_id: r
        for r in AttendanceRecord.objects.filter(student=student, session_id__in=session_ids)
    }

    # Bucket sessions by their LOCAL date.
    by_date = defaultdict(list)
    for session in sessions:
        by_date[timezone.localdate(session.start_time)].append(session)

    day_status = {}
    m_present = m_late = m_absent = m_classes = m_pending = 0
    for day, day_sessions in by_date.items():
        statuses = []
        for session in day_sessions:
            record = records.get(session.id)
            if record:
                st = (record.status or "").upper()
                if st == "LATE":
                    statuses.append(LATE)
                elif st == "ABSENT":
                    statuses.append(ABSENT)
                else:
                    statuses.append(PRESENT)   # PRESENT (or any other attended mark)
            elif session.is_active:
                statuses.append(PENDING)       # class in progress — not absent yet
            else:
                statuses.append(ABSENT)        # completed & unattended

        for st in statuses:
            if st == PRESENT:
                m_present += 1; m_classes += 1
            elif st == LATE:
                m_late += 1; m_classes += 1
            elif st == ABSENT:
                m_absent += 1; m_classes += 1
            else:
                m_pending += 1

        # Day cell shows the most informative single state (typical day has one).
        if PRESENT in statuses:
            day_status[day] = PRESENT
        elif LATE in statuses:
            day_status[day] = LATE
        elif ABSENT in statuses:
            day_status[day] = ABSENT
        else:
            day_status[day] = PENDING

    # Monday-first month grid (spill days from adjacent months included).
    weeks = []
    for week in _calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row = []
        for day in week:
            in_month = (day.month == month and day.year == year)
            if not in_month:
                status = OUTSIDE
            else:
                status = day_status.get(day, NO_CLASS)
            row.append({
                "day": day.day,
                "date": day,
                "in_month": in_month,
                "status": status,
                "is_today": (day == today),
            })
        weeks.append(row)

    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    month_pct = round(m_present / m_classes * 100, 1) if m_classes else None

    return {
        "subject": subject,
        "overall": get_student_attendance_summary(student, subject=subject),
        "year": year,
        "month": month,
        "month_name": _calendar.month_name[month],
        "weekday_labels": [_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun")],
        "weeks": weeks,
        "summary": {
            "present": m_present,
            "late": m_late,
            "absent": m_absent,
            "pending": m_pending,
            "classes": m_classes,
            "percentage": month_pct,
        },
        "prev": {"year": prev_year, "month": prev_month},
        "next": {"year": next_year, "month": next_month},
        "is_current_month": (year == today.year and month == today.month),
        "today": today,
    }
