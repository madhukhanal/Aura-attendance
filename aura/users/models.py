from django.contrib.auth.models import AbstractUser
from django.db import models
from django.conf import settings

class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        SUBADMIN = "SUBADMIN", "Sub-admin"
        PROFESSOR = "PROFESSOR", "Professor"
        ALUNO = "ALUNO", "Student"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.ALUNO,
    )
    uid = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        help_text="Unique User ID / Primary Key",
    )


    def is_admin(self) -> bool:
        return self.role in (self.Role.ADMIN, self.Role.SUBADMIN) or self.is_superuser

    def is_professor(self) -> bool:
        return self.role == self.Role.PROFESSOR

    def is_aluno(self) -> bool:
        return self.role == self.Role.ALUNO


class AllowedEmailDomain(models.Model):
    domain = models.CharField(max_length=255, unique=True, help_text="Ex: techspire.edu.np")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.domain


class Device(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='devices')
    device_token_hash = models.CharField(max_length=255, unique=True)
    registered_at = models.DateTimeField(auto_now_add=True)
    last_used_ip = models.GenericIPAddressField(null=True, blank=True)
    is_revoked = models.BooleanField(default=False)
    revoked_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Device for {self.user.username} (Revoked: {self.is_revoked})"


class StudentProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='student_profile')
    # Official college student ID / roll number. This is authoritative academic
    # identity: it is set by the admin (or a data import) and shown READ-ONLY to
    # the student — never editable from the student portal. Blank means "not
    # assigned yet", in which case the portal falls back to the username.
    student_id = models.CharField(max_length=30, blank=True, default="")

    def __str__(self):
        return f"Student Profile: {self.user.username}"


class TeacherProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='teacher_profile')
    # Additional teacher metadata will go here in Phase 2

    def __str__(self):
        return f"Teacher Profile: {self.user.username}"


class AllowedNetwork(models.Model):
    name = models.CharField(max_length=100, help_text="Ex: College Wi-Fi")
    cidr = models.CharField(max_length=45, help_text="Ex: 10.10.0.0/16")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.cidr})"


class SystemSetting(models.Model):
    gps_radius_meters = models.PositiveIntegerField(default=100)
    qr_expiry_seconds = models.PositiveIntegerField(default=15)
    require_device_binding = models.BooleanField(default=True)
    require_network_verification = models.BooleanField(default=False)
    require_gps_verification = models.BooleanField(default=True)
    
    class Meta:
        verbose_name = "System Setting"
        verbose_name_plural = "System Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass

    @classmethod
    def load(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return "Global System Settings"
