from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils import timezone

from .models import (
    User, AllowedEmailDomain, Device, StudentProfile, TeacherProfile,
    AllowedNetwork, SystemSetting
)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("Profile", {"fields": ("role",)}),
    )
    list_display = ("username", "email", "first_name", "last_name", "role", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_active")


@admin.register(AllowedEmailDomain)
class AllowedEmailDomainAdmin(admin.ModelAdmin):
    list_display = ("domain", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("domain",)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("user", "registered_at", "last_used_ip", "is_revoked")
    list_filter = ("is_revoked",)
    search_fields = ("user__username", "user__email")
    readonly_fields = ("device_token_hash", "registered_at", "revoked_at")
    actions = ['revoke_devices']

    @admin.action(description="Revoke selected devices")
    def revoke_devices(self, request, queryset):
        now = timezone.now()
        updated = queryset.filter(is_revoked=False).update(is_revoked=True, revoked_at=now)
        self.message_user(request, f"Successfully revoked {updated} device(s).")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "student_id")
    search_fields = ("user__username", "user__email", "student_id")


@admin.register(TeacherProfile)
class TeacherProfileAdmin(admin.ModelAdmin):
    list_display = ("user",)
    search_fields = ("user__username", "user__email")


@admin.register(AllowedNetwork)
class AllowedNetworkAdmin(admin.ModelAdmin):
    list_display = ("name", "cidr", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "cidr")


@admin.register(SystemSetting)
class SystemSettingAdmin(admin.ModelAdmin):
    list_display = ("__str__", "require_device_binding", "require_network_verification", "require_gps_verification")
    
    def has_add_permission(self, request):
        # Prevent adding more than one row since it's a singleton
        if self.model.objects.exists():
            return False
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False
