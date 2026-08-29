import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone


class Subject(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=200)
    # Legacy single-professor FK, kept for backward compatibility only. It is
    # intentionally left off the admin form so nobody is forced to tie a subject
    # to exactly one teacher. Prefer ``professors`` (below) for associations.
    professor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="subjects",
        limit_choices_to={"role": "PROFESSOR"},
        null=True,
        blank=True,
    )
    # Optional many-to-many association: a subject can be associated with any
    # number of professors (or none). This is informational only — the teacher
    # who actually takes attendance is always the one set on each Routine, so
    # this field never affects eligibility or the check-in pipeline.
    professors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="teaching_subjects",
        limit_choices_to={"role": "PROFESSOR"},
        blank=True,
    )

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class ClassGroup(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="classes")
    name = models.CharField(max_length=80, help_text="Ex.: Class A / 2026.1")
    professor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="classes",
        limit_choices_to={"role": "PROFESSOR"},
    )

    class Meta:
        unique_together = (("subject", "name"),)

    def __str__(self) -> str:
        return f"{self.subject.code} / {self.name}"


class Schedule(models.Model):
    class Weekday(models.IntegerChoices):
        SEG = 1, "Monday"
        TER = 2, "Tuesday"
        QUA = 3, "Wednesday"
        QUI = 4, "Thursday"
        SEX = 5, "Friday"
        SAB = 6, "Saturday"
        DOM = 7, "Sunday"

    class_group = models.ForeignKey(ClassGroup, on_delete=models.CASCADE, related_name="schedules")
    weekday = models.IntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ("weekday", "start_time")

    def __str__(self) -> str:
        return f"{self.class_group} — {self.get_weekday_display()} {self.start_time:%H:%M}-{self.end_time:%H:%M}"


class Enrollment(models.Model):
    class_group = models.ForeignKey(ClassGroup, on_delete=models.CASCADE, related_name="enrollments")
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="enrollments",
        limit_choices_to={"role": "ALUNO"},
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("class_group", "student"),)

    def __str__(self) -> str:
        return f"{self.student.username} in {self.class_group}"


# ==========================================
# PHASE 2 MODELS
# ==========================================

class Section(models.Model):
    name = models.CharField(max_length=50, unique=True, help_text="Ex.: F255")
    # Optional, display-only academic term label for this section (e.g.
    # "Semester 4", "2026 Spring"). Set by the admin, shown READ-ONLY to
    # students. This intentionally does NOT introduce a competing "semester"
    # model: the authoritative link from a student to their current subjects is
    # still the active StudentSectionMembership -> TeachingGroup -> Routine ->
    # Subject chain. A blank value simply means "not set" and is handled
    # gracefully in the UI.
    semester = models.CharField(
        max_length=50, blank=True, default="", help_text="Ex.: Semester 4"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class StudentSectionMembership(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name="section_memberships",
        limit_choices_to={"role": "ALUNO"}
    )
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="memberships")
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    unassigned_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.student.username} - {self.section.name} (Active: {self.is_active})"

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['student'], 
                condition=models.Q(is_active=True), 
                name='unique_active_student_section'
            )
        ]
        indexes = [
            models.Index(fields=['student', 'is_active']),
        ]

    def save(self, *args, **kwargs):
        # Automatically deactivate other active sections for this student when creating a new active one
        if self.is_active:
            StudentSectionMembership.objects.filter(student=self.student, is_active=True).exclude(pk=self.pk).update(is_active=False)
        super().save(*args, **kwargs)


class TeachingGroup(models.Model):
    name = models.CharField(max_length=200, help_text="Ex.: Database Lecture")
    sections = models.ManyToManyField(Section, through='TeachingGroupSection', related_name='teaching_groups')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class TeachingGroupSection(models.Model):
    teaching_group = models.ForeignKey(TeachingGroup, on_delete=models.CASCADE)
    section = models.ForeignKey(Section, on_delete=models.CASCADE)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (('teaching_group', 'section'),)


class Routine(models.Model):
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="routines",
        limit_choices_to={"role": "PROFESSOR"}
    )
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="routines")
    teaching_group = models.ForeignKey(TeachingGroup, on_delete=models.CASCADE, related_name="routines")
    weekday = models.IntegerField(choices=Schedule.Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.teaching_group.name} - {self.subject.code} ({self.get_weekday_display()})"

    @property
    def class_type(self):
        """Human label for the kind of class, derived from the teaching group name.

        Presentation only — never trusted for eligibility or the check-in
        pipeline. The routine/timetable remains the single source of truth for
        *when* a class runs; this just tells the UI whether to show it as a
        Practical, Tutorial or (default) Lecture.
        """
        name = (self.teaching_group.name or "").lower()
        if "practical" in name or "lab" in name:
            return "Practical"
        if "tutorial" in name:
            return "Tutorial"
        return "Lecture"


# ==========================================
# PHASE 4 MODELS (ATTENDANCE)
# ==========================================

class AttendanceSession(models.Model):
    routine = models.ForeignKey(Routine, on_delete=models.PROTECT, related_name="attendance_sessions")
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_sessions_taught",
        limit_choices_to={"role": "PROFESSOR"}
    )
    date = models.DateField(auto_now_add=True)
    start_time = models.DateTimeField(auto_now_add=True)
    end_time = models.DateTimeField(null=True, blank=True)
    teacher_lat = models.FloatField()
    teacher_lon = models.FloatField()
    is_active = models.BooleanField(default=True)
    config_snapshot = models.JSONField(default=dict, help_text="Snapshot of SystemSettings at start time")

    def __str__(self):
        return f"Session: {self.routine} on {self.date}"

    class Meta:
        indexes = [
            models.Index(fields=['teacher', 'start_time']),
            models.Index(fields=['is_active', 'routine']),
        ]

    # ---- Lifecycle (§4) --------------------------------------------------
    # A session is either ACTIVE (accepting scans) or ENDED (terminal). We keep
    # ``is_active`` as the stored source of truth and expose these read-only
    # helpers so views/templates/tests can talk in lifecycle terms without a
    # schema change. Nothing here writes to the database.
    class Status:
        ACTIVE = "ACTIVE"
        ENDED = "ENDED"

    @property
    def status(self):
        return self.Status.ACTIVE if self.is_active else self.Status.ENDED

    @property
    def scheduled_start(self):
        """Timezone-aware datetime of the routine's scheduled start on this
        session's local (Asia/Kathmandu) date."""
        local_date = timezone.localdate(self.start_time) if self.start_time else timezone.localdate()
        naive = datetime.datetime.combine(local_date, self.routine.start_time)
        return timezone.make_aware(naive, timezone.get_current_timezone())

    @property
    def scheduled_end(self):
        """Timezone-aware datetime of the routine's scheduled end on this
        session's local date. This is the hard cap after which the session must
        auto-expire server-side (§4), even if a browser stays open."""
        local_date = timezone.localdate(self.start_time) if self.start_time else timezone.localdate()
        naive = datetime.datetime.combine(local_date, self.routine.end_time)
        return timezone.make_aware(naive, timezone.get_current_timezone())

    @property
    def is_overdue(self):
        """True when an active session has passed its routine's scheduled end."""
        return bool(self.is_active and timezone.now() >= self.scheduled_end)

    @property
    def duration(self):
        """timedelta from start to a definitive end, or None while still open.

        Uses the explicit ``end_time`` when the session has ended; otherwise
        returns None (an active session has no final duration yet)."""
        if self.start_time and self.end_time:
            return self.end_time - self.start_time
        return None


class AttendanceRecord(models.Model):
    session = models.ForeignKey(AttendanceSession, on_delete=models.CASCADE, related_name="records")
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attendance_records",
        limit_choices_to={"role": "ALUNO"}
    )
    timestamp = models.DateTimeField(auto_now_add=True)
    student_lat = models.FloatField(null=True, blank=True)
    student_lon = models.FloatField(null=True, blank=True)
    distance_meters = models.FloatField(null=True, blank=True)
    device_used = models.ForeignKey(
        'users.Device',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    status = models.CharField(max_length=20, default="PRESENT")

    # Brief §14: distinguish student QR self-check-ins from authorized manual
    # entries made by an admin or the class's own teacher, and keep a full audit
    # trail (who marked it and why) on the record itself.
    class Method(models.TextChoices):
        QR = "QR", "QR Scan"
        MANUAL = "MANUAL", "Manual"

    method = models.CharField(
        max_length=10,
        choices=Method.choices,
        default=Method.QR,
        help_text="How this record was created: student QR scan or manual entry.",
    )
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_attendance_marks",
        help_text="For MANUAL records: the admin/teacher who recorded it.",
    )
    reason = models.TextField(
        blank=True,
        default="",
        help_text="Optional justification for a manual attendance entry.",
    )

    class Meta:
        unique_together = (('session', 'student'),)
        indexes = [
            models.Index(fields=['student', 'status']),
        ]

    def __str__(self):
        return f"{self.student.username} - {self.session} ({self.status})"


# ==========================================
# PHASE 5 MODELS (IMPORTS & AUDIT)
# ==========================================

class DataImportJob(models.Model):
    class ImportType(models.TextChoices):
        STUDENT = "STUDENT", "Student Import"
        TEACHER = "TEACHER", "Teacher Import"
        SECTION = "SECTION", "Section Import"
        ROUTINE = "ROUTINE", "Routine Import"

    class Status(models.TextChoices):
        PENDING_MAPPING = "PENDING_MAPPING", "Pending Mapping"
        DRY_RUN = "DRY_RUN", "Dry Run Processing"
        DRY_RUN_COMPLETE = "DRY_RUN_COMPLETE", "Dry Run Complete"
        COMMITTED = "COMMITTED", "Committed"
        FAILED = "FAILED", "Failed"

    import_type = models.CharField(max_length=20, choices=ImportType.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_MAPPING)
    file = models.FileField(upload_to='imports/')
    mapping_config = models.JSONField(null=True, blank=True, help_text="Maps CSV columns to database fields")
    error_log = models.JSONField(null=True, blank=True, help_text="Row-level validation errors")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    def __str__(self):
        return f"Import {self.import_type} ({self.status}) - {self.created_at.strftime('%Y-%m-%d')}"


class AuditLog(models.Model):
    action = models.CharField(max_length=255)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    target_model = models.CharField(max_length=100)
    target_id = models.IntegerField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    details = models.JSONField(null=True, blank=True)

    def __str__(self):
        return f"{self.action} by {self.user} at {self.timestamp}"


# ==========================================
# STUDENT PORTAL MODELS (Leave requests)
# ==========================================

class LeaveRequest(models.Model):
    """A leave request submitted by a student.

    This model is purely additive and is deliberately decoupled from the
    attendance engine: creating, editing or deleting a LeaveRequest NEVER
    creates, alters or removes any AttendanceSession or AttendanceRecord. The
    student's responsibility is simply to *submit* a request; authorized staff
    (admins) can then see it in the Django admin. ``status`` exists only so
    staff may optionally record a decision later and defaults to PENDING — the
    student-facing UI is built around submission, not an approval workflow.
    """

    class ReasonType(models.TextChoices):
        SICK = "SICK", "Sick Leave"
        MEDICAL = "MEDICAL", "Medical Appointment"
        FAMILY = "FAMILY", "Family / Personal Emergency"
        PERSONAL = "PERSONAL", "Personal Leave"
        ACADEMIC = "ACADEMIC", "Academic / Official"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="leave_requests",
        limit_choices_to={"role": "ALUNO"},
    )
    reason_type = models.CharField(
        max_length=20, choices=ReasonType.choices, default=ReasonType.SICK
    )
    num_days = models.PositiveIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    # A NULL subject means the request applies to "All Subjects"; a specific
    # subject scopes it to that class only.
    subject = models.ForeignKey(
        Subject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="leave_requests",
        help_text="Leave blank for all subjects.",
    )
    description = models.TextField(blank=True, default="")
    attachment = models.FileField(upload_to="leave_attachments/", null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_leave_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        scope = self.subject.code if self.subject else "All Subjects"
        return f"{self.student.username} — {self.get_reason_type_display()} ({scope}) [{self.status}]"
