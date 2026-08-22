from django.conf import settings
from django.db import models


class Subject(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=200)
    professor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="subjects",
        limit_choices_to={"role": "PROFESSOR"},
        null=True,
        blank=True,
    )

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class ClassGroup(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="classes")
    name = models.CharField(max_length=80, help_text="Ex.: Turma A / 2026.1")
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
        SEG = 1, "Segunda"
        TER = 2, "Terça"
        QUA = 3, "Quarta"
        QUI = 4, "Quinta"
        SEX = 5, "Sexta"
        SAB = 6, "Sábado"
        DOM = 7, "Domingo"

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
        return f"{self.student.username} em {self.class_group}"


# ==========================================
# PHASE 2 MODELS
# ==========================================

class Section(models.Model):
    name = models.CharField(max_length=50, unique=True, help_text="Ex.: F255")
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

    class Meta:
        unique_together = (('session', 'student'),)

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
