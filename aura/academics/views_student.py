"""Student portal views (brief §4–§9, §11, §17–§20).

Every view here is student-only and authorizes strictly by ``request.user``.
No view accepts a student/user id from the client to decide whose data to show:
attendance, subjects, calendars, the leave list and the profile are always
scoped to the logged-in student. Views stay thin — they call
``student_service`` for data and hand it to templates (brief §18).
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _

from users.models import Device, StudentProfile

from . import student_service
from .forms import LeaveRequestForm
from .models import LeaveRequest


def student_required(view):
    """Allow only authenticated students (ALUNO). Enforced server-side (§20).

    Non-students get a 403 rather than a redirect, so an admin or teacher who
    hand-types a student URL cannot silently land on (or act through) a student
    screen. This mirrors the ALUNO-only guard already used by the student
    report dashboard.
    """
    @wraps(view)
    @login_required
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not (getattr(user, "is_aluno", None) and user.is_aluno()):
            return HttpResponseForbidden(_("This area is available to students only."))
        return view(request, *args, **kwargs)

    return _wrapped


@student_required
def student_home(request):
    """Student dashboard (brief §4): greeting, term/section, overall ring,
    present/late/absent cards, subject chips and today's classes."""
    context = student_service.get_dashboard_context(request.user)
    return render(request, "academics/students/dashboard.html", context)


@student_required
def student_attendance(request):
    """Subject-wise attendance overview (brief §5): one card/chip per current
    subject with its real percentage, plus the overall figure for the header."""
    from .report_service import get_student_attendance_summary

    return render(
        request,
        "academics/students/attendance.html",
        {
            "subjects": student_service.get_current_subjects(request.user),
            "overall": get_student_attendance_summary(request.user),
        },
    )


@student_required
def student_subject_detail(request, subject_id):
    """Subject detail + attendance calendar (brief §6).

    The subject is resolved through ``get_subject_for_student`` which returns it
    ONLY if the logged-in student is currently enrolled in it; anything else is
    a 404. Month is taken from the query string (defaulting to the current
    month) and validated server-side.
    """
    subject = student_service.get_subject_for_student(request.user, subject_id)
    if subject is None:
        raise Http404(_("Subject not found for your enrollment."))

    calendar = student_service.get_subject_calendar(
        request.user,
        subject,
        year=request.GET.get("year"),
        month=request.GET.get("month"),
    )
    return render(
        request,
        "academics/students/subject_detail.html",
        {"subject": subject, "cal": calendar},
    )


@student_required
def student_leave(request):
    """Leave request submission + the student's own history (brief §9, §10).

    Submitting a request only stores a ``LeaveRequest`` owned by
    ``request.user``; it never touches attendance in any way. The subject choices
    are scoped to the student's own current subjects, and the owner is always set
    server-side from ``request.user`` (never trusted from the form).
    """
    subjects = student_service.get_current_subjects_queryset(request.user)

    if request.method == "POST":
        form = LeaveRequestForm(request.POST, request.FILES, subjects=subjects)
        if form.is_valid():
            leave = form.save(commit=False)
            leave.student = request.user  # owner is the logged-in student, full stop
            leave.save()
            messages.success(
                request,
                _("Your leave request has been submitted to the college administration."),
            )
            return redirect("student_leave")
    else:
        form = LeaveRequestForm(subjects=subjects)

    my_requests = (
        LeaveRequest.objects.filter(student=request.user)
        .select_related("subject")
    )
    return render(
        request,
        "academics/students/leave.html",
        {"form": form, "requests": my_requests},
    )


@student_required
def student_profile(request):
    """Read-only official identity + security info (brief §2).

    Official academic identity — full name, college email, student ID, semester
    and section — is presented READ-ONLY. There is deliberately no form to change
    these here: a student can never rename themselves or alter their academic
    record from the portal; corrections are made by the administration. The
    ``StudentProfile`` row is created on first view if missing (no signals, no
    fake data).
    """
    profile, _created = StudentProfile.objects.get_or_create(user=request.user)
    membership = student_service.get_active_membership(request.user)
    section = membership.section if membership else None

    from .report_service import get_student_attendance_summary

    context = {
        "full_name": request.user.get_full_name() or request.user.username,
        "email": request.user.email,
        "student_id": profile.student_id or request.user.username,
        "section": section,
        "semester": section.semester if section else "",
        "subjects": student_service.get_current_subjects_queryset(request.user),
        "device": (
            Device.objects.filter(user=request.user, is_revoked=False)
            .order_by("-registered_at")
            .first()
        ),
        "summary": get_student_attendance_summary(request.user),
    }
    return render(request, "academics/students/profile.html", context)


@student_required
def student_routine(request):
    """Section-restricted weekly class routine view with time for students."""
    membership = student_service.get_active_membership(request.user)
    section = membership.section if membership else None
    routine_days = student_service.get_student_full_routine(request.user)

    return render(request, "academics/students/routine.html", {
        "section": section,
        "routine_days": routine_days,
    })

