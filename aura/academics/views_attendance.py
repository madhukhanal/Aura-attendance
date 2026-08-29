import json
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from academics.models import Routine, AttendanceSession, AttendanceRecord, AuditLog
from academics.services import (
    get_active_routine, start_attendance_session,
    generate_qr_payload, generate_qr_image, generate_scan_qr,
    process_checkin, get_eligible_students,
    decode_scan_token, validate_qr_payload,
    can_manage_session_attendance, mark_manual_attendance,
    remove_manual_attendance,
    maybe_expire_session, expire_overdue_sessions,
    set_record_status, get_session_attendance,
)


def _student_roll(student):
    """Best-effort student ID/roll for display; empty string if none on file."""
    try:
        return getattr(student.student_profile, "student_id", "") or ""
    except Exception:
        return ""


def _is_professor(user):
    return getattr(user, "is_professor", lambda: False)()


def _is_aluno(user):
    return getattr(user, "is_aluno", lambda: False)()


def _is_admin(user):
    return getattr(user, "is_admin", lambda: False)()


@login_required
def teacher_dashboard(request):
    """The "Attendance" destination. Instead of showing a separate Start page
    that then needs a *second* Start click (§2), this routes the teacher straight
    to the right place for the current moment:

      * an ACTIVE session for them  -> the live session screen;
      * today's class already ENDED -> its completed report (terminal, §3/§4);
      * a class scheduled right now  -> the one-tap start screen;
      * nothing scheduled            -> a gentle "no class now" screen.

    The primary start flow lives on the dashboard card itself, which POSTs
    straight to ``start_session`` with geolocation — so this page is only a
    convenience entry point, never a mandatory extra hop.
    """
    if not _is_professor(request.user):
        return HttpResponseForbidden(_("Access restricted to teachers."))

    # Truthfulness first: close out anything this teacher left running past its
    # scheduled end before deciding where to send them (§4).
    expire_overdue_sessions(teacher=request.user)

    active = AttendanceSession.objects.filter(
        teacher=request.user, is_active=True
    ).order_by('-start_time').first()
    if active:
        return redirect('active_session', session_id=active.id)

    routine = get_active_routine(request.user)
    if routine:
        ended_today = AttendanceSession.objects.filter(
            routine=routine, start_time__date=timezone.localdate()
        ).order_by('-start_time').first()
        if ended_today:
            # Terminal: the class already ran today -> its report, not a second
            # Start (§3/§4).
            return redirect('session_report', session_id=ended_today.id)

    return render(request, "academics/attendance/teacher_dashboard.html", {
        "routine": routine,
    })


@login_required
def start_session(request):
    """Start (or route to) a SPECIFIC class for this teacher.

    §3/§26: the class is identified by the routine id the dashboard card submits,
    and the SERVER authorizes that choice — the routine must belong to this
    teacher and be scheduled today. (Accepting an id the server then verifies is
    NOT a §26 violation: it mirrors how set_attendance_status trusts a client
    student_id only after confirming session ownership. What §26 forbids is
    trusting a client field to *grant* access, which never happens here.)

    When no routine id is supplied we fall back to resolving the class from the
    server clock via get_active_routine. That keeps the "smart entry" dashboard
    and older links working — but resolving purely by wall clock is exactly what
    caused the reported bug (starting CS302 could surface CS301's report, because
    two of a teacher's routines can match the same instant and .first() wins), so
    it is now only a fallback, never how the dashboard Start button picks a class.

    The one-session-per-routine / ENDED-is-terminal lifecycle is enforced before
    creating anything (§3/§4): a live class routes to its live screen, an ended
    class to its final report, and only an unrun class is actually started.
    """
    if not _is_professor(request.user) or request.method != "POST":
        return HttpResponseForbidden()

    today = timezone.localdate()

    routine_id = request.POST.get('routine_id')
    if routine_id:
        # Explicit class chosen on the dashboard. Authorize server-side: it must
        # be THIS teacher's routine, active, and scheduled today. Anything else is
        # refused — a class is never started off a client id we did not verify.
        routine = (
            Routine.objects
            .filter(id=routine_id, teacher=request.user, is_active=True)
            .select_related('subject', 'teaching_group')
            .first()
        )
        if routine is None:
            return render(request, "academics/attendance/teacher_dashboard.html", {
                "error": _("You can only start your own scheduled classes."),
                "routine": None,
            })
        if routine.weekday != today.isoweekday():
            return render(request, "academics/attendance/teacher_dashboard.html", {
                "error": _("That class is not scheduled for today."),
                "routine": None,
            })
    else:
        # Fallback: no class named -> resolve from the server clock (back-compat).
        routine = get_active_routine(request.user)
        if not routine:
            return render(request, "academics/attendance/teacher_dashboard.html", {
                "error": _("There is no class scheduled for you right now."),
                "routine": None,
            })

    # If a session already exists for THIS class today, route rather than
    # duplicate: live -> its live screen; ended -> its report (terminal, §3/§4).
    existing = AttendanceSession.objects.filter(
        routine=routine, start_time__date=today
    ).order_by('-start_time').first()
    if existing:
        maybe_expire_session(existing)
        if existing.is_active:
            return redirect('active_session', session_id=existing.id)
        return redirect('session_report', session_id=existing.id)

    lat = request.POST.get('lat')
    lon = request.POST.get('lon')
    try:
        lat = float(lat)
        lon = float(lon)
    except (ValueError, TypeError):
        return render(request, "academics/attendance/teacher_dashboard.html", {
            "error": _("Invalid or missing GPS location."),
            "routine": routine,
        })

    try:
        session = start_attendance_session(request.user, lat, lon, routine=routine)
    except ValidationError as e:
        # Defensive: a session appeared between the check above and now. Re-resolve
        # and route to the right place instead of a dead-end error.
        existing = AttendanceSession.objects.filter(
            routine=routine, start_time__date=today
        ).order_by('-start_time').first()
        if existing:
            maybe_expire_session(existing)
            if existing.is_active:
                return redirect('active_session', session_id=existing.id)
            return redirect('session_report', session_id=existing.id)
        return render(request, "academics/attendance/teacher_dashboard.html", {
            "error": e.message,
            "routine": routine,
        })

    # start_attendance_session already writes the SESSION_STARTED audit entry.
    return redirect('active_session', session_id=session.id)


@login_required
def active_session(request, session_id):
    if not _is_professor(request.user):
        return HttpResponseForbidden()

    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            'routine', 'routine__subject', 'routine__teaching_group', 'teacher'
        ),
        id=session_id, teacher=request.user,
    )

    # Enforce the scheduled-end cap on every open of the live screen (§4): if the
    # class time has passed, the session is already over -> show the report.
    maybe_expire_session(session)
    if not session.is_active:
        return redirect('session_report', session_id=session.id)

    summary = get_session_attendance(session)
    sections = list(session.routine.teaching_group.sections.all())

    return render(request, "academics/attendance/active_session.html", {
        "session": session,
        "routine": session.routine,
        "sections": sections,
        "summary": summary,
        "qr_refresh_interval": session.config_snapshot.get('qr_expiry_seconds', 15) * 1000,
        "session_start_iso": timezone.localtime(session.start_time).isoformat(),
        "session_end_iso": session.scheduled_end.isoformat(),
        "status_url": reverse('api_session_status', args=[session.id]),
        "qr_url": reverse('api_session_qr', args=[session.id]),
        "end_url": reverse('end_session', args=[session.id]),
        "set_status_url": reverse('set_attendance_status', args=[session.id]),
        "report_url": reverse('session_report', args=[session.id]),
    })


@login_required
def end_session(request, session_id):
    if not _is_professor(request.user) or request.method != "POST":
        return HttpResponseForbidden()

    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)
    if session.is_active:
        # §4/§6: a manual end finalizes the session now and stamps end_time.
        session.is_active = False
        session.end_time = timezone.now()
        session.save(update_fields=['is_active', 'end_time'])
        AuditLog.objects.create(
            action="SESSION_ENDED",
            user=request.user,
            target_model="AttendanceSession",
            target_id=session.id,
            details={"records_count": session.records.count()},
        )

    # §6: ending a session lands on its report.
    return redirect('session_report', session_id=session.id)


@login_required
def session_report(request, session_id):
    """Read-only-ish report for one completed (or in-progress) session (§6/§20).

    Shows lesson info + a present/late/absent summary + a clean roster. The
    owning professor or an admin may adjust a student's status here (§11/§15/§25);
    any other professor is denied server-side (§26). This is NOT the QR screen —
    it is a plain report page.
    """
    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            'routine', 'routine__subject', 'routine__teaching_group', 'teacher'
        ),
        id=session_id,
    )

    if not can_manage_session_attendance(request.user, session):
        return HttpResponseForbidden(
            _("You do not have permission to view this class's attendance report.")
        )

    # Keep the report honest even if it is opened before a poll expired the
    # session (§4).
    maybe_expire_session(session)

    summary = get_session_attendance(session)
    sections = list(session.routine.teaching_group.sections.all())

    start_local = timezone.localtime(session.start_time) if session.start_time else None
    end_local = timezone.localtime(session.end_time) if session.end_time else None
    duration = session.duration

    # Friendly "1h 05m" / "45m" label so the template stays logic-free.
    duration_label = ""
    if duration is not None:
        total_minutes = int(duration.total_seconds() // 60)
        hours, minutes = divmod(total_minutes, 60)
        duration_label = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"

    return render(request, "academics/attendance/session_report.html", {
        "session": session,
        "routine": session.routine,
        "sections": sections,
        "summary": summary,
        "start_local": start_local,
        "end_local": end_local,
        "duration": duration,
        "duration_label": duration_label,
        "can_manage": can_manage_session_attendance(request.user, session),
        "set_status_url": reverse('set_attendance_status', args=[session.id]),
    })


@login_required
def set_attendance_status(request, session_id):
    """Teacher/admin sets a student's status to PRESENT or LATE, or removes a
    manual record (§6/§11/§15/§25).

    POST-only. Authorization is enforced server-side via
    can_manage_session_attendance — an ordinary professor can only touch their
    own class, never another teacher's (§26). Works for both a live session and
    a completed one (post-hoc correction). ``action=remove`` deletes a MANUAL
    record via remove_manual_attendance, which refuses a genuine QR self-scan;
    otherwise the status is set to PRESENT or LATE. Responds with JSON for the
    live screen's inline toggle (fetch) and with a redirect back to the report
    for a plain form POST.
    """
    if request.method != "POST":
        return HttpResponseForbidden()

    session = get_object_or_404(AttendanceSession, id=session_id)
    if not can_manage_session_attendance(request.user, session):
        return HttpResponseForbidden(
            _("You do not have permission to manage attendance for this class.")
        )

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    student_id = request.POST.get("student_id")
    new_status = request.POST.get("status")

    User = get_user_model()
    student = User.objects.filter(id=student_id).first()
    if not student:
        if is_ajax:
            return JsonResponse({"error": str(_("Student not found."))}, status=400)
        return redirect('session_report', session_id=session.id)

    if request.POST.get("action") == "remove":
        # §6: undo a manually-added record from the report itself, returning the
        # student to Absent. remove_manual_attendance enforces the same rule as
        # everywhere else — a genuine QR self-scan is refused server-side, so a
        # scanned record can never be deleted through this endpoint.
        try:
            remove_manual_attendance(request.user, session, student)
        except ValidationError as e:
            if is_ajax:
                return JsonResponse({"error": e.message}, status=400)
            return redirect('session_report', session_id=session.id)
        if is_ajax:
            return JsonResponse({"success": True, "removed": True, "student_id": student.id})
        return redirect('session_report', session_id=session.id)

    try:
        record = set_record_status(request.user, session, student, new_status)
    except ValidationError as e:
        if is_ajax:
            return JsonResponse({"error": e.message}, status=400)
        return redirect('session_report', session_id=session.id)

    if is_ajax:
        return JsonResponse({
            "success": True,
            "student_id": student.id,
            "status": (record.status if record else new_status),
        })
    return redirect('session_report', session_id=session.id)


@login_required
def api_session_qr(request, session_id):
    if not _is_professor(request.user):
        return JsonResponse({"error": "Unauthorized"}, status=403)

    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)

    # §4/§9: if the class time has passed, the QR is dead — tell the client to
    # move to the report instead of minting a new (invalid) code.
    maybe_expire_session(session)
    if not session.is_active:
        return JsonResponse({
            "expired": True,
            "report_url": reverse('session_report', args=[session.id]),
        }, status=409)

    try:
        # §8/§9: the QR encodes the absolute scan URL (built from THIS request's
        # host so the student's phone can reach it), not the raw payload. A fresh
        # payload is signed each call, so the QR expires per qr_expiry_seconds.
        payload, url, image = generate_scan_qr(session, request)
        return JsonResponse({"image": image, "payload": payload, "url": url})
    except ValidationError as e:
        return JsonResponse({"error": e.message}, status=400)


@login_required
def api_session_status(request, session_id):
    if not _is_professor(request.user):
        return JsonResponse({"error": "Unauthorized"}, status=403)

    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)

    # §4: enforce auto-expiry on every poll, so a browser left open flips to
    # ENDED and the client is told to move to the report.
    maybe_expire_session(session)

    summary = get_session_attendance(session)

    # The live roster lists the students who have checked in (present or late),
    # each with a server-formatted LOCAL time (§12) and their current status so
    # the teacher can flip present<->late inline (§11/§15). Absent students are
    # represented by the count only.
    students = []
    for row in summary["rows"]:
        rec = row["record"]
        if rec is None:
            continue
        student = row["student"]
        students.append({
            "id": student.id,
            "name": student.get_full_name() or student.username,
            "roll": _student_roll(student),
            "status": row["status"],
            "time": timezone.localtime(rec.timestamp).strftime("%H:%M"),
            "method": rec.method,
        })

    return JsonResponse({
        "is_active": session.is_active,
        "report_url": reverse('session_report', args=[session.id]),
        "present_count": summary["present"],
        "late_count": summary["late"],
        "absent_count": summary["absent"],
        "attended_count": summary["attended"],
        "total": summary["total"],
        "students": students,
    })


@login_required
def student_scanner(request):
    if not _is_aluno(request.user):
        return HttpResponseForbidden(_("Access restricted to students."))
    return render(request, "academics/attendance/student_scanner.html")


@login_required
def attendance_scan(request, token):
    """Landing page a NORMAL phone camera opens from the attendance QR (§7/§10).

    The QR encodes an absolute URL to here. Because this view is
    @login_required, an unauthenticated phone is bounced to
    /login/?next=<this URL> and returns here after signing in — Google OAuth or
    the dev password path, whichever the deployment uses.

    We only DECODE the token back to the signed payload and (softly) resolve it
    to a session so the page can show the student which class they are checking
    into and surface an expired/invalid QR early. No security check is bypassed:
    the authoritative pipeline (signature, expiry, session active, eligibility,
    device, network, GPS, duplicate) runs at POST time via api_student_checkin,
    exactly as before. The payload is the same short-lived token already present
    in the URL the student navigated to — embedding it in the page adds no new
    exposure and contains no secret.
    """
    # Non-students may open the link (e.g. a professor testing) but can't check
    # in — show a friendly block rather than a 403 dead end.
    if not _is_aluno(request.user):
        return render(request, "academics/attendance/scan_checkin.html", {
            "blocked": _("Attendance scanning is for students only."),
        })

    try:
        payload = decode_scan_token(token)
    except ValidationError as e:
        return render(request, "academics/attendance/scan_checkin.html", {
            "prevalidation_error": e.message,
        })

    context = {"payload": payload}
    try:
        session = validate_qr_payload(payload)
        context["session"] = session
        context["routine"] = session.routine
    except ValidationError as e:
        # Expired / invalid / closed — tell the student now; the check-in button
        # is not shown, but the message matches what a POST would have returned.
        context["prevalidation_error"] = e.message
    return render(request, "academics/attendance/scan_checkin.html", context)


@login_required
def api_register_device(request):
    """Self-service device binding used by the student scanner.

    Device binding is a one-active-device-per-student policy. The raw token is
    only ever known to the browser that created it (stored in localStorage);
    the server keeps just a hash. This endpoint lets a student bind the current
    browser so check-in works when ``require_device_binding`` is enabled:

    * If the browser already holds a valid token, we confirm it (no change).
    * Otherwise we revoke any previous device and bind THIS browser, returning
      a fresh raw token exactly once. Every bind/revoke is written to AuditLog.

    The production security architecture is preserved — there is still exactly
    one active device per student at any time, and the signing/verification
    logic is unchanged.
    """
    if not _is_aluno(request.user) or request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    from users.services import verify_device, register_device, reset_student_device

    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, TypeError):
        data = {}
    existing = data.get("device_token")

    if existing and verify_device(request.user, existing, request.META.get("REMOTE_ADDR")):
        return JsonResponse({"device_token": existing, "rebound": False})

    try:
        reset_student_device(request.user)
        raw_token = register_device(request.user)
    except ValidationError as e:
        return JsonResponse({"error": str(e.message)}, status=400)

    return JsonResponse({"device_token": raw_token, "rebound": True})


@csrf_exempt
@login_required
def api_student_checkin(request):
    if not _is_aluno(request.user) or request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
        
    try:
        data = json.loads(request.body)
        qr_payload = data.get('qr_payload')
        raw_device_token = data.get('device_token')
        lat = data.get('lat')
        lon = data.get('lon')
        
        if lat is not None:
            lat = float(lat)
        if lon is not None:
            lon = float(lon)
            
        record = process_checkin(
            student=request.user,
            qr_payload=qr_payload,
            raw_device_token=raw_device_token,
            student_lat=lat,
            student_lon=lon,
            ip_address=request.META.get('REMOTE_ADDR'),
            request=request
        )
        routine = record.session.routine
        return JsonResponse({
            "success": True,
            "message": str(_("Attendance recorded successfully.")),
            "record": {
                "subject": routine.subject.name,
                "subject_code": routine.subject.code,
                "group": routine.teaching_group.name,
                "teacher": record.session.teacher.get_full_name() or record.session.teacher.username,
                "date": timezone.localtime(record.timestamp).strftime("%b %d, %Y"),
                "time": timezone.localtime(record.timestamp).strftime("%H:%M"),
                "status": record.status,
                "status_label": str(_("Present")) if record.status == "PRESENT" else record.status.title(),
            },
        })
        
    except ValidationError as e:
        return JsonResponse({"error": str(e.message)}, status=400)
    except (ValueError, TypeError):
        return JsonResponse({"error": str(_("Invalid data."))}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(_("Internal server error."))}, status=500)


# ==========================================
# §14 — MANUAL ATTENDANCE (admin / owning teacher)
# ==========================================

def _student_sort_key(student):
    return (student.get_full_name() or student.username or "").lower()


@login_required
def manual_attendance_sessions(request):
    """Session picker for manual attendance (§14).

    Scope follows can_manage_session_attendance: an ADMIN/superuser/SUBADMIN sees every
    session (any teacher), while a PROFESSOR sees only the sessions of the
    classes they teach. Students are denied outright.
    """
    user = request.user
    if not (_is_admin(user) or _is_professor(user)):
        return HttpResponseForbidden(_("Access restricted to staff."))

    sessions = (
        AttendanceSession.objects
        .select_related("routine", "routine__subject", "routine__teaching_group", "teacher")
        .order_by("-is_active", "-start_time")
    )
    if not _is_admin(user):
        # A teacher only manages their own classes' sessions.
        sessions = sessions.filter(teacher=user)

    sessions = list(sessions[:100])
    all_routines = Routine.objects.filter(is_active=True).select_related("subject", "teaching_group", "teacher").order_by("subject__code") if _is_admin(user) else []

    return render(request, "academics/attendance/manual_sessions.html", {
        "sessions": sessions,
        "all_routines": all_routines,
        "is_admin": _is_admin(user),
    })


@login_required
def start_manual_session(request):
    """Admin or Sub-admin can start/open manual attendance for ANY subject/routine."""
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators and sub-admins."))

    if request.method == "POST":
        routine_id = request.POST.get("routine_id")
        routine = get_object_or_404(Routine, id=routine_id)
        today = timezone.localdate()

        existing = AttendanceSession.objects.filter(
            routine=routine, start_time__date=today
        ).order_by('-start_time').first()
        if existing:
            return redirect("manual_attendance", session_id=existing.id)

        session = AttendanceSession.objects.create(
            routine=routine,
            teacher=routine.teacher,
            teacher_lat=0.0,
            teacher_lon=0.0,
            is_active=True
        )
        AuditLog.objects.create(
            user=request.user,
            action="MANUAL_SESSION_STARTED",
            target_model="AttendanceSession",
            target_id=session.id,
            details={"routine_id": routine.id, "subject": routine.subject.code}
        )
        return redirect("manual_attendance", session_id=session.id)

    return redirect("manual_attendance_sessions")



@login_required
def manual_attendance(request, session_id):
    """Roster view to manually mark a student present (§14).

    GET renders the eligible roster split into present (with how each record was
    created — QR self-scan vs a manual entry, and by whom) and absent (each with
    a Mark Present button). POST marks one student via the authorized service,
    which re-checks permission-independent invariants (dedup + eligibility) and
    writes an AuditLog entry. Authorization is enforced here for BOTH verbs so a
    teacher can never touch another teacher's session.
    """
    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            "routine", "routine__subject", "routine__teaching_group", "teacher"
        ),
        id=session_id,
    )

    if not can_manage_session_attendance(request.user, session):
        return HttpResponseForbidden(
            _("You do not have permission to manage attendance for this class.")
        )

    ok_msg = None
    err_msg = None

    if request.method == "POST":
        action = request.POST.get("action", "add")
        student_id = request.POST.get("student_id")
        reason = request.POST.get("reason", "")
        from django.contrib.auth import get_user_model
        User = get_user_model()
        student = User.objects.filter(id=student_id).first()
        if not student:
            err_msg = _("Student not found.")
        elif action == "remove":
            # §6: undo a manually-added record, returning the student to Absent.
            # The service refuses to delete a genuine QR self-scan.
            try:
                remove_manual_attendance(request.user, session, student)
                ok_msg = _("Manual attendance removed for %(name)s.") % {
                    "name": student.get_full_name() or student.username
                }
            except ValidationError as e:
                err_msg = e.message
        elif action == "status":
            # Teacher-driven Present<->Late (§11/§15). Reuses the SAME service the
            # live screen and report use — it flips an existing record (QR or
            # manual) or, for a still-absent eligible student, creates a MANUAL
            # record with the chosen status. A QR record is never removed here;
            # only its present/late status changes, so a real scan is preserved.
            try:
                set_record_status(request.user, session, student, request.POST.get("status"))
                ok_msg = _("Attendance updated for %(name)s.") % {
                    "name": student.get_full_name() or student.username
                }
            except ValidationError as e:
                err_msg = e.message
        else:
            try:
                mark_manual_attendance(
                    request.user, session, student,
                    reason=reason, status=request.POST.get("status", "PRESENT"),
                )
                ok_msg = _("Attendance recorded for %(name)s.") % {
                    "name": student.get_full_name() or student.username
                }
            except ValidationError as e:
                err_msg = e.message

    # Build the roster (present + absent), sorted by student name.
    eligible = sorted(get_eligible_students(session.routine), key=_student_sort_key)
    records = session.records.select_related("student", "marked_by")
    present_map = {r.student_id: r for r in records}

    present_rows = []
    absent_rows = []
    for student in eligible:
        record = present_map.get(student.id)
        if record:
            present_rows.append({"student": student, "record": record})
        else:
            absent_rows.append({"student": student})

    return render(request, "academics/attendance/manual_attendance.html", {
        "session": session,
        "present_rows": present_rows,
        "absent_rows": absent_rows,
        "present_count": len(present_rows),
        "eligible_count": len(eligible),
        "ok_msg": ok_msg,
        "err_msg": err_msg,
        "is_admin": _is_admin(request.user),
    })
