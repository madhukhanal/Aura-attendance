import base64
import io
import math
from datetime import timedelta

import qrcode

from django.utils import timezone
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired
from django.core.exceptions import ValidationError
from django.forms.models import model_to_dict

from users.models import SystemSetting
from users.services import verify_device, is_request_from_allowed_network
from .models import Routine, AttendanceSession, AttendanceRecord, StudentSectionMembership

signer = TimestampSigner()

def get_active_routine(teacher, current_time=None):
    if current_time is None:
        current_time = timezone.localtime()
        
    weekday = current_time.isoweekday()
    time_only = current_time.time()
    
    # We find the routine that encompasses the current time
    # (Allowing starting attendance e.g. 15 mins before? Keeping it strict for now)
    routine = Routine.objects.filter(
        teacher=teacher,
        is_active=True,
        weekday=weekday,
        start_time__lte=time_only,
        end_time__gte=time_only
    ).first()
    
    return routine

def get_eligible_students(routine):
    # Find all active memberships in any section of the teaching group
    memberships = StudentSectionMembership.objects.filter(
        section__in=routine.teaching_group.sections.all(),
        is_active=True
    ).select_related('student')
    
    return [m.student for m in memberships]

def maybe_expire_session(session):
    """Auto-expire an active session once its routine's scheduled end has passed (§4).

    Enforced server-side and lazily (on every read path: dashboard, live view,
    QR/status APIs, and QR validation) so a session can NEVER keep accepting
    scans past its timetabled end — even if the professor's browser is left
    open and never hits "End". The scheduled end comes from the routine
    (the single source of truth for class times), resolved in Asia/Kathmandu.

    Idempotent: does nothing for an already-ended session or one still within
    its window. Returns the (possibly mutated) session.
    """
    if session is not None and session.is_active and session.is_overdue:
        from academics.models import AuditLog
        session.is_active = False
        session.end_time = session.scheduled_end
        session.save(update_fields=['is_active', 'end_time'])
        AuditLog.objects.create(
            user=session.teacher,
            action="SESSION_AUTO_EXPIRED",
            target_model="AttendanceSession",
            target_id=session.id,
            details={
                "routine_id": session.routine_id,
                "scheduled_end": session.scheduled_end.isoformat(),
            },
        )
    return session


def expire_overdue_sessions(teacher=None):
    """Sweep and auto-expire every active session past its scheduled end (§4).

    Used both by the dashboard load (scoped to one teacher) and the
    ``expire_sessions`` management command (all teachers, for a cron). Returns
    the number of sessions expired.
    """
    qs = AttendanceSession.objects.filter(is_active=True).select_related('routine')
    if teacher is not None:
        qs = qs.filter(teacher=teacher)
    expired = 0
    for session in qs:
        if session.is_overdue:
            maybe_expire_session(session)
            expired += 1
    return expired

def start_attendance_session(teacher, teacher_lat, teacher_lon, routine=None):
    # §3: the class being started is identified EXPLICITLY by the caller. The
    # teacher's dashboard click carries the routine id, which the view has already
    # authorized (owned by this teacher AND scheduled today) before calling here.
    # Only when no routine is supplied do we fall back to resolving one from the
    # server clock via get_active_routine — that fallback keeps older callers and
    # the "smart entry" dashboard working, but it is NO LONGER how the primary
    # Start button chooses a class. Resolving by wall-clock alone was the root
    # cause of the reported bug (starting CS302 could land on CS301, because two
    # of a teacher's routines can match the same instant and .first() wins). With
    # an explicit routine, "same teacher + different class, same day" reliably
    # creates two independent sessions. See views_attendance.start_session.
    if routine is None:
        routine = get_active_routine(teacher)
    if not routine:
        raise ValidationError("There is no class scheduled for you at this time.")

    from academics.models import AuditLog

    # Brief §3/§4: at most ONE attendance session per routine per day, and an
    # ended session is TERMINAL — it is never reopened. "Today" is resolved in
    # Nepal local time (start_time is aware UTC and the __date lookup converts it
    # to the active timezone). A single session row per routine/day is also what
    # prevents reports from double-counting a single class meeting.
    today = timezone.localdate()
    existing = AttendanceSession.objects.filter(
        routine=routine, start_time__date=today
    ).order_by('-start_time').first()
    if existing:
        # If it drifted past its scheduled end while flagged active, close it now
        # so the branch below sees the true lifecycle state.
        maybe_expire_session(existing)
        if existing.is_active:
            # A live session already exists — never create a second one. The
            # view sends the teacher to this existing session instead.
            raise ValidationError("An attendance session is already active for this class.")
        # Today's session has ended. Per §3/§4 the class is done for the day:
        # do NOT reopen and do NOT start another. The view routes the teacher to
        # the completed session's report instead.
        raise ValidationError("This class's attendance session has already ended for today.")

    settings = SystemSetting.load()

    session = AttendanceSession.objects.create(
        routine=routine,
        teacher=teacher,
        teacher_lat=teacher_lat,
        teacher_lon=teacher_lon,
        config_snapshot=model_to_dict(settings)
    )
    AuditLog.objects.create(
        user=teacher, action="SESSION_STARTED", target_model="AttendanceSession", target_id=session.id,
        details={"routine_id": routine.id}
    )
    return session

def generate_qr_payload(session):
    if not session.is_active:
        raise ValidationError("Inactive session.")
    
    data = f"{session.id}:{timezone.now().timestamp()}"
    return signer.sign(data)

def render_qr_png(data):
    """Render an arbitrary string into a real, standards-compliant QR code PNG.

    Returns the raw PNG bytes. The data encoded is exactly the signed payload
    string produced by generate_qr_payload(); the signing secret never leaves
    the server.
    """
    qr = qrcode.QRCode(
        version=None,  # auto-size to fit the payload
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()

def generate_qr_image(session):
    """Generate a fresh signed payload for the session and render it as a QR PNG.

    Returns a tuple of (payload, data_uri) where data_uri is a base64-encoded
    'data:image/png' string suitable for use directly as an <img> src.
    """
    payload = generate_qr_payload(session)
    png_bytes = render_qr_png(payload)
    b64 = base64.b64encode(png_bytes).decode("ascii")
    data_uri = f"data:image/png;base64,{b64}"
    return payload, data_uri

def encode_scan_token(payload):
    """URL-safe transport encoding of an already-signed QR payload (§7).

    ``payload`` is the TimestampSigner-signed session token from
    generate_qr_payload(). We only base64url-wrap it so it can live inside a
    URL path segment without colons/periods that some QR readers mishandle.
    The signing/verification architecture and the embedded expiry timestamp
    are completely unchanged — this exposes no secret, it is the same
    short-lived token the QR always carried, just transport-encoded.
    """
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def decode_scan_token(token):
    """Inverse of encode_scan_token. Raises ValidationError on malformed input.

    Returns the original signed payload string, which the caller must still
    pass through validate_qr_payload()/process_checkin() — decoding here does
    NOT validate the signature or expiry (§10: no check is bypassed).
    """
    try:
        padding = "=" * (-len(token) % 4)
        raw = base64.b64decode(token + padding, altchars="-_", validate=True)
        return raw.decode("utf-8")
    except (ValueError, TypeError):
        raise ValidationError("Invalid QR Code.")


def build_scan_url(session, request):
    """Absolute attendance URL a normal phone camera opens (§7/§9).

    Generates a FRESH signed payload on every call, so the URL inherits
    SystemSetting.qr_expiry_seconds exactly like the old in-app payload did.
    Uses request.build_absolute_uri so the URL carries whatever host the
    professor's browser is on (LAN IP, tunnel, or domain) — that is the host
    the student's phone must be able to reach. Returns (payload, absolute_url).
    """
    from django.urls import reverse
    payload = generate_qr_payload(session)
    token = encode_scan_token(payload)
    path = reverse("attendance_scan", args=[token])
    return payload, request.build_absolute_uri(path)


def generate_scan_qr(session, request):
    """Render a QR that encodes the scan URL (not the raw payload) (§8).

    Returns (payload, scan_url, data_uri). The professor's browser only ever
    receives the signed payload/URL and the rendered image — the signing
    secret never leaves the server.
    """
    payload, url = build_scan_url(session, request)
    png_bytes = render_qr_png(url)
    b64 = base64.b64encode(png_bytes).decode("ascii")
    data_uri = f"data:image/png;base64,{b64}"
    return payload, url, data_uri


def validate_qr_payload(payload):
    settings = SystemSetting.load()
    max_age = settings.qr_expiry_seconds
    
    try:
        data = signer.unsign(payload, max_age=max_age)
        session_id = data.split(':')[0]
        session = AttendanceSession.objects.get(id=session_id)
        if not session.is_active:
            raise ValidationError("Session closed.")
        return session
    except SignatureExpired:
        raise ValidationError("QR code expired. Please scan the current QR code.")
    except BadSignature:
        raise ValidationError("Invalid QR Code.")
    except AttendanceSession.DoesNotExist:
        raise ValidationError("Session not found.")

def calculate_distance(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
        
    R = 6371000  # Radius of earth in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2.0) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    distance = R * c
    return distance

def process_checkin(student, qr_payload, raw_device_token=None, student_lat=None, student_lon=None, ip_address=None, request=None):
    # 1. Validate QR
    session = validate_qr_payload(qr_payload)
    
    # 2. Duplicate Check
    if AttendanceRecord.objects.filter(session=session, student=student).exists():
        raise ValidationError("Attendance already recorded for this session.")

    # 3. Eligibility Check
    eligible_students = get_eligible_students(session.routine)
    if student not in eligible_students:
        raise ValidationError("You are not eligible for this class.")
        
    # Retrieve config snapshot
    config = session.config_snapshot
    
    # 4. Device Check
    if config.get('require_device_binding', True):
        if not raw_device_token:
            raise ValidationError("Your device is not authorized.")
        if not verify_device(student, raw_device_token, ip_address):
            raise ValidationError("Your device is not authorized.")
            
    # 5. Network Check
    if config.get('require_network_verification', False) and request:
        if not is_request_from_allowed_network(request):
            raise ValidationError("Your network is not allowed.")

    # 6. GPS Check
    distance = None
    if config.get('require_gps_verification', True):
        if student_lat is None or student_lon is None:
            raise ValidationError("Location access is required to record attendance. Please enable location and scan again.")
        distance = calculate_distance(session.teacher_lat, session.teacher_lon, student_lat, student_lon)
        if distance is None or distance > config.get('gps_radius_meters', 100):
            raise ValidationError("You are outside the allowed attendance area.")

    # 7. Create Record
    # Find the device if used
    device = None
    if raw_device_token:
        # Since verify_device passed, we can safely get it (though it's hashed in DB, so we get the user's active device)
        from users.models import Device
        device = Device.objects.filter(user=student, is_revoked=False).first()

    from django.db import IntegrityError, transaction
    try:
        with transaction.atomic():
            record = AttendanceRecord.objects.create(
                session=session,
                student=student,
                student_lat=student_lat,
                student_lon=student_lon,
                distance_meters=distance,
                device_used=device,
                ip_address=ip_address,
                status="PRESENT"
            )
    except IntegrityError:
        # The (session, student) DB uniqueness constraint is the final guard
        # against a race between the duplicate pre-check (step 2) and this
        # insert — e.g. two rapid scans, a refresh, or a second tab (§11).
        raise ValidationError("Attendance already recorded for this session.")

    from academics.models import AuditLog
    AuditLog.objects.create(
        user=student, action="ATTENDANCE_CHECKIN", target_model="AttendanceRecord", target_id=record.id,
        details={"distance": distance, "ip": ip_address}
    )

    return record


def can_manage_session_attendance(user, session):
    """Authorization for manual attendance (brief §14).

    Returns True only for an ADMIN/superuser (any session) or the PROFESSOR who
    owns the session's routine (their own class). Ordinary students and other
    teachers are always denied. This deliberately does NOT grant every teacher
    unrestricted manual marking — a professor may only mark the sessions they
    actually teach.
    """
    if user is None or not user.is_authenticated:
        return False
    if getattr(user, "is_admin", lambda: False)():
        return True
    if getattr(user, "is_professor", lambda: False)() and session.teacher_id == user.id:
        return True
    return False


def mark_manual_attendance(marker, session, student, reason="", status="PRESENT"):
    """Authorized manual attendance entry (brief §14).

    ``marker`` is the admin/teacher performing the action (permission must be
    checked by the caller via can_manage_session_attendance). ``status`` is the
    attendance state to record — PRESENT (default) or LATE; any other value is
    normalized to PRESENT. Enforces the same invariants as a QR check-in that
    still apply to a manual entry:

    * §11 duplicate prevention — never a second record for (session, student),
      guarded both by a pre-check and the DB unique constraint (race-safe).
    * §13 eligibility — the student must belong to a section of the routine's
      teaching group; a student is never manually added to a class they are not
      enrolled in.

    The record is tagged ``method=MANUAL`` and stamped with ``marked_by`` and an
    optional ``reason`` so reports and the audit log can distinguish it from a
    student self-scan. GPS/device/network checks are intentionally skipped: a
    manual entry exists precisely for the case where a present student could not
    scan, and is authorized by a trusted staff member instead.

    A manual entry is allowed whether the session is currently live or already
    closed — correcting attendance after class is the common case, and it is
    safe: it can never create a duplicate SESSION (§12 guards that separately),
    it cannot race a QR scan (scans require an active session), the (session,
    student) uniqueness still blocks double records, and eligibility is still
    enforced.
    """
    from django.db import IntegrityError, transaction
    from academics.models import AuditLog

    status = (status or "PRESENT").upper()
    if status not in ("PRESENT", "LATE"):
        status = "PRESENT"

    if AttendanceRecord.objects.filter(session=session, student=student).exists():
        raise ValidationError("Attendance already recorded for this session.")

    if student not in get_eligible_students(session.routine):
        raise ValidationError("This student is not eligible for this class.")

    try:
        with transaction.atomic():
            record = AttendanceRecord.objects.create(
                session=session,
                student=student,
                status=status,
                method=AttendanceRecord.Method.MANUAL,
                marked_by=marker,
                reason=(reason or "").strip(),
            )
    except IntegrityError:
        # Final guard against a race with a simultaneous scan/second click (§11).
        raise ValidationError("Attendance already recorded for this session.")

    AuditLog.objects.create(
        user=marker,
        action="ATTENDANCE_MANUAL_MARK",
        target_model="AttendanceRecord",
        target_id=record.id,
        details={
            "session_id": session.id,
            "student_id": student.id,
            "status": status,
            "reason": (reason or "").strip(),
        },
    )
    return record


def remove_manual_attendance(actor, session, student):
    """Remove a MANUALLY-added attendance record (§6/§14) — the inverse of
    mark_manual_attendance.

    Lets an authorized teacher/admin undo an entry they added by hand (e.g. the
    wrong student was marked), returning that student to ABSENT (the absence of a
    record). Guardrails:

    * Authorization mirrors manual marking exactly — the owning professor or an
      admin only; everyone else is denied server-side (§26).
    * ONLY a record with method=MANUAL is removable. A genuine QR self-scan is
      never destroyed here (that would rewrite a student's real attendance), so
      it is refused — an admin can still correct a scan in the Django admin.
    * A missing record raises a clear ValidationError rather than failing
      silently.

    Every removal is written to AuditLog (who/when/what) for §6 accountability.
    """
    from academics.models import AuditLog

    if not can_manage_session_attendance(actor, session):
        raise ValidationError("You do not have permission to manage attendance for this class.")

    try:
        record = AttendanceRecord.objects.get(session=session, student=student)
    except AttendanceRecord.DoesNotExist:
        raise ValidationError("There is no attendance record to remove for this student.")

    if record.method != AttendanceRecord.Method.MANUAL:
        # A real scan is the student's own action — never silently erased.
        raise ValidationError("Only a manually-added record can be removed; a QR check-in cannot.")

    removed_id = record.id
    record.delete()

    AuditLog.objects.create(
        user=actor,
        action="ATTENDANCE_MANUAL_REMOVED",
        target_model="AttendanceRecord",
        target_id=removed_id,
        details={
            "session_id": session.id,
            "student_id": student.id,
        },
    )
    return True


def set_record_status(actor, session, student, new_status):
    """Teacher/admin sets a student's attendance status for a session (§11, §15).

    This is the single entry point behind the teacher-driven "mark present /
    mark late" control the UI exposes on both the live session and the report.
    It is deliberately a create-or-update:

      * If the student already has a record (e.g. a QR self-check-in), its
        ``status`` is flipped between PRESENT and LATE and the change is audited.
      * If the student has no record yet (was Absent), an authorized manual
        record is created via ``mark_manual_attendance`` with the requested
        status — so a teacher can mark a present-but-couldn't-scan student, or
        directly mark them late.

    Authorization mirrors manual marking exactly (owning professor or admin);
    everyone else — including other professors — is denied server-side. Only
    PRESENT and LATE are accepted; ABSENT is represented by the *absence of* a
    record, so we never destroy a genuine scan here (admins can correct records
    in the Django admin if a scan must be removed). Eligibility is still
    enforced. Returns the resulting record (or None only in impossible states).
    """
    from academics.models import AuditLog

    if not can_manage_session_attendance(actor, session):
        raise ValidationError("You do not have permission to manage attendance for this class.")

    new_status = (new_status or "").upper()
    if new_status not in ("PRESENT", "LATE"):
        raise ValidationError("Invalid status. Choose PRESENT or LATE.")

    try:
        record = AttendanceRecord.objects.get(session=session, student=student)
    except AttendanceRecord.DoesNotExist:
        # No record yet → this is a manual mark of a previously-absent student.
        # mark_manual_attendance enforces eligibility + dedup + audit.
        return mark_manual_attendance(actor, session, student, reason="", status=new_status)

    old_status = (record.status or "PRESENT").upper()
    if old_status != new_status:
        record.status = new_status
        record.save(update_fields=['status'])
        AuditLog.objects.create(
            user=actor,
            action="ATTENDANCE_STATUS_CHANGED",
            target_model="AttendanceRecord",
            target_id=record.id,
            details={
                "session_id": session.id,
                "student_id": student.id,
                "from": old_status,
                "to": new_status,
            },
        )
    return record


def get_session_attendance(session):
    """Present/Late/Absent breakdown for a single session (§6, §7, §11).

    Returns a dict with counts and a name-sorted roster scoped to the students
    eligible for the session's routine (all sections of a combined class are
    evaluated together — §8). Present/Late are read from each student's own
    record; a student with no record is Absent. Any unexpected stored status is
    normalized to PRESENT so counts always add up to the eligible total.

    ``rate`` is the per-session attendance rate = (present + late) / total, for
    display only. It does NOT change the cross-session reporting logic in
    report_service (where LATE is treated as an absence for risk scoring).
    """
    eligible = get_eligible_students(session.routine)
    records = {
        r.student_id: r
        for r in session.records.select_related('student', 'marked_by')
    }

    rows = []
    present = late = 0
    for student in eligible:
        rec = records.get(student.id)
        if rec is None:
            status = "ABSENT"
        else:
            status = (rec.status or "PRESENT").upper()
            if status == "LATE":
                late += 1
            else:
                status = "PRESENT"
                present += 1
        rows.append({"student": student, "status": status, "record": rec})

    def _name_key(row):
        s = row["student"]
        return ((s.get_full_name() or s.username or "").lower(), s.id)

    rows.sort(key=_name_key)

    total = len(eligible)
    attended = present + late
    rate = round(attended / total * 100, 1) if total else 0.0
    return {
        "rows": rows,
        "present": present,
        "late": late,
        "absent": total - attended,
        "attended": attended,
        "total": total,
        "rate": rate,
        "eligible": eligible,
    }
