from django.contrib import admin

from .models import (
    ClassGroup, Enrollment, Schedule, Subject,
    Section, StudentSectionMembership, TeachingGroup,
    TeachingGroupSection, Routine, LeaveRequest
)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "professor")
    search_fields = ("code", "name", "professor__username", "professor__first_name", "professor__last_name")
    list_select_related = ("professor",)


@admin.register(ClassGroup)
class ClassGroupAdmin(admin.ModelAdmin):
    list_display = ("subject", "name", "professor")
    search_fields = ("subject__code", "subject__name", "name", "professor__username")
    list_select_related = ("subject", "professor")


@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ("class_group", "weekday", "start_time", "end_time")
    list_filter = ("weekday",)
    list_select_related = ("class_group",)


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("class_group", "student", "created_at")
    search_fields = ("class_group__subject__code", "class_group__name", "student__username")
    list_select_related = ("class_group", "student")


# ==========================================
# PHASE 2 ADMIN REGISTRATIONS
# ==========================================

class StudentSectionMembershipInline(admin.TabularInline):
    model = StudentSectionMembership
    extra = 1

@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("name", "semester", "created_at")
    search_fields = ("name", "semester")
    inlines = [StudentSectionMembershipInline]


@admin.register(StudentSectionMembership)
class StudentSectionMembershipAdmin(admin.ModelAdmin):
    list_display = ("student", "section", "is_active", "assigned_at", "unassigned_at")
    list_filter = ("is_active", "section")
    search_fields = ("student__username", "section__name")
    list_select_related = ("student", "section")


class TeachingGroupSectionInline(admin.TabularInline):
    model = TeachingGroupSection
    extra = 1

@admin.register(TeachingGroup)
class TeachingGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name",)
    inlines = [TeachingGroupSectionInline]


@admin.register(Routine)
class RoutineAdmin(admin.ModelAdmin):
    list_display = ("teacher", "subject", "teaching_group", "weekday", "start_time", "end_time", "is_active")
    list_filter = ("weekday", "is_active", "subject")
    search_fields = ("teacher__username", "subject__code", "teaching_group__name")
    list_select_related = ("teacher", "subject", "teaching_group")


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    """Authorized staff view of student-submitted leave requests (brief §9).

    Submitting a request never touches attendance. Staff may optionally set the
    ``status`` here; the ``reviewed_by`` / ``reviewed_at`` audit fields are
    stamped automatically when a decision is recorded.
    """
    list_display = (
        "student", "reason_type", "scope", "start_date", "end_date",
        "num_days", "status", "created_at",
    )
    list_filter = ("status", "reason_type", "created_at")
    search_fields = (
        "student__username", "student__email",
        "student__first_name", "student__last_name", "description",
    )
    list_select_related = ("student", "subject", "reviewed_by")
    autocomplete_fields = ("student", "subject", "reviewed_by")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"

    @admin.display(description="Scope")
    def scope(self, obj):
        return obj.subject.code if obj.subject else "All Subjects"

    def save_model(self, request, obj, form, change):
        # Stamp who recorded a decision and when, without altering attendance.
        from django.utils import timezone
        if change and "status" in form.changed_data and obj.status != LeaveRequest.Status.PENDING:
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)
