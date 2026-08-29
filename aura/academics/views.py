from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .forms import ClassGroupForm, EnrollmentForm, ScheduleForm, SubjectForm
from .models import ClassGroup, Enrollment, Subject, Routine, AttendanceSession, AttendanceRecord, StudentSectionMembership
from .report_service import get_student_attendance_summary


def _professor_required(request):
    if not getattr(request.user, "is_professor", None) or not request.user.is_professor():
        return False
    return True


def _class_row(routine, now_time):
    """Build a today's-timetable row with a live status against ``now_time``.

    Status is presentation only — it never gates check-in. The server still
    decides validity through the routine window in ``get_active_routine`` and
    the full check-in pipeline.
    """
    if now_time < routine.start_time:
        code, label = "upcoming", _("Upcoming")
    elif routine.start_time <= now_time <= routine.end_time:
        code, label = "live", _("Live")
    else:
        code, label = "finished", _("Finished")
    return {"routine": routine, "status": code, "status_label": label}


@login_required
def professor_overview(request):
    if not _professor_required(request):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    from academics.services import expire_overdue_sessions

    now = timezone.localtime()
    today = timezone.localdate()

    # §4: before rendering, close out any of THIS teacher's sessions that ran
    # past their scheduled end, so the dashboard shows an honest lifecycle state
    # (a class left "live" overnight must appear as Completed, not Live).
    expire_overdue_sessions(teacher=request.user)

    # Today's sessions for this teacher. "Today" resolves in Nepal local time
    # (start_time is aware UTC; the __date lookup converts it to the active
    # timezone), staying correct across the UTC/Nepal day boundary and matching
    # the duplicate-session guard in services.start_attendance_session.
    today_sessions = (
        AttendanceSession.objects
        .filter(teacher=request.user, start_time__date=today)
        .select_related('routine__subject', 'routine__teaching_group')
        .order_by('-start_time')
    )
    # Most-recent session per routine, so each class card reflects its real state.
    session_by_routine = {}
    for s in today_sessions:
        session_by_routine.setdefault(s.routine_id, s)

    # Today's scheduled classes for this teacher, merged with their session state
    # so "Today's classes" and "Today's sessions" are ONE list (§13/§14). Each
    # row carries the single correct action: Start (live window, no session yet),
    # Continue (session active), or View Report (session ended = terminal).
    todays_routines = (
        Routine.objects
        .filter(teacher=request.user, is_active=True, weekday=now.isoweekday())
        .select_related('subject', 'teaching_group')
        .order_by('start_time')
    )
    today_classes = []
    for r in todays_routines:
        row = _class_row(r, now.time())  # -> {"routine", "status", "status_label"}
        session = session_by_routine.get(r.id)
        if session and session.is_active:
            row["session"] = session
            row["session_state"] = "active"
            row["action"] = "continue"
            row["status"] = "live"
            row["status_label"] = _("Live")
        elif session and not session.is_active:
            row["session"] = session
            row["session_state"] = "ended"
            row["action"] = "report"
            row["status"] = "completed"
            row["status_label"] = _("Completed")
        else:
            row["session"] = None
            row["session_state"] = "none"
            # §3: every one of today's classes is startable by name. The card's
            # button submits THIS routine's id and the server authorizes it
            # (ownership + scheduled today), so a teacher can start CS302 after
            # CS301 has ended even when the wall clock is ambiguous or between
            # windows — the mis-selection that showed the wrong class's report is
            # gone. The pill (Upcoming/Live/Finished) is only a hint; duplicates
            # and finished classes are still guarded (one session per routine/day,
            # and an ended class routes to its report in the branch above).
            row["action"] = "start"
        row["sections"] = list(r.teaching_group.sections.all())
        row["class_type"] = r.class_type
        today_classes.append(row)

    # Full weekly timetable (reference).
    routines = (
        Routine.objects
        .filter(teacher=request.user, is_active=True)
        .select_related('subject', 'teaching_group')
        .order_by('weekday', 'start_time')
    )

    return render(
        request,
        "academics/professor_overview.html",
        {
            "today_sessions": today_sessions,
            "today_classes": today_classes,
            "routines": routines,
        },
    )


@login_required
def aluno_overview(request):
    # Phase 6 data
    summary = get_student_attendance_summary(request.user)

    active_memberships = StudentSectionMembership.objects.filter(
        student=request.user, is_active=True
    ).select_related('section')

    # Today's classes for the student's active sections, each with a live status.
    now = timezone.localtime()
    section_ids = [m.section_id for m in active_memberships]
    today_classes = []
    if section_ids:
        todays_routines = Routine.objects.filter(
            is_active=True,
            weekday=now.isoweekday(),
            teaching_group__sections__id__in=section_ids,
        ).select_related('subject', 'teaching_group').distinct().order_by('start_time')
        today_classes = [_class_row(r, now.time()) for r in todays_routines]

    attendance_history = AttendanceRecord.objects.filter(
        student=request.user
    ).select_related(
        'session__routine__subject',
        'session__routine__teaching_group',
        'session__teacher'
    ).order_by('-session__date', '-timestamp')[:50]

    return render(request, "academics/aluno_overview.html", {
        "summary": summary,
        "active_memberships": active_memberships,
        "today_classes": today_classes,
        "attendance_history": attendance_history,
    })


@login_required
def subject_create(request):
    if not _professor_required(request):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    if request.method == "POST":
        form = SubjectForm(request.POST)
        if form.is_valid():
            subject = form.save(commit=False)
            subject.professor = request.user
            subject.save()
            return redirect("professor_overview")
    else:
        form = SubjectForm()

    return render(request, "academics/form.html", {"form": form, "title": _("New Subject")})


@login_required
def classgroup_create(request):
    if not _professor_required(request):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    if request.method == "POST":
        form = ClassGroupForm(request.POST, user=request.user)
        if form.is_valid():
            cg = form.save(commit=False)
            cg.professor = request.user
            cg.save()
            return redirect("professor_overview")
    else:
        form = ClassGroupForm(user=request.user)

    return render(request, "academics/form.html", {"form": form, "title": _("New Class Group")})


@login_required
def schedule_create(request):
    if not _professor_required(request):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    if request.method == "POST":
        form = ScheduleForm(request.POST, user=request.user)
        if form.is_valid():
            form.save()
            return redirect("professor_overview")
    else:
        form = ScheduleForm(user=request.user)

    return render(request, "academics/form.html", {"form": form, "title": _("New Schedule")})


@login_required
def enrollment_create(request):
    if not _professor_required(request):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    if request.method == "POST":
        form = EnrollmentForm(request.POST, user=request.user)
        if form.is_valid():
            form.save()
            return redirect("professor_overview")
    else:
        form = EnrollmentForm(user=request.user)

    return render(request, "academics/form.html", {"form": form, "title": _("Enroll Student")})

from django.shortcuts import render

@login_required
def academics_dashboard_redirect(request):
    if getattr(request.user, "is_admin", lambda: False)():
        return redirect("admin_control_center")
    if getattr(request.user, "is_professor", lambda: False)():
        return redirect("professor_overview")
    return redirect("student_home")
