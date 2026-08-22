from django.contrib import admin

from .models import (
    ClassGroup, Enrollment, Schedule, Subject,
    Section, StudentSectionMembership, TeachingGroup, 
    TeachingGroupSection, Routine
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
    list_display = ("name", "created_at")
    search_fields = ("name",)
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
