"""
Phase 9 — Custom AURA admin management (CRUD).

Every view here enforces administrator access server-side (never relying on
hidden buttons) and writes an AuditLog entry for each create / update / delete.
These views operate on the EXISTING models only — no schema changes.
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from academics.models import (
    AuditLog, AttendanceSession, Routine, Section, Subject, TeachingGroup,
)
from academics.forms import (
    AdminSubjectForm, AllowedEmailDomainForm, AllowedNetworkForm,
    RoutineForm, SectionForm, SystemSettingForm, TeachingGroupForm,
)
from users.models import AllowedEmailDomain, AllowedNetwork, Device, SystemSetting

User = get_user_model()


# --------------------------------------------------------------------------
# Access control + helpers
# --------------------------------------------------------------------------
def admin_required(view):
    @wraps(view)
    @login_required
    def _wrapped(request, *args, **kwargs):
        is_admin = getattr(request.user, "is_admin", None)
        if not (callable(is_admin) and is_admin()):
            return HttpResponseForbidden(_("Access restricted to administrators."))
        return view(request, *args, **kwargs)
    return _wrapped


def _audit(request, action, target_model, target_id=None, details=None):
    AuditLog.objects.create(
        action=action,
        user=request.user,
        target_model=target_model,
        target_id=target_id,
        details=details or {},
    )


def _render_list(request, *, title, subtitle, headers, rows,
                 create_url=None, create_label=None, show_actions=True,
                 empty_title=None, empty_text=None, bulk_delete_url=None):
    return render(request, "academics/manage/list.html", {
        "title": title,
        "subtitle": subtitle,
        "headers": headers,
        "rows": rows,
        "create_url": create_url,
        "create_label": create_label,
        "show_actions": show_actions,
        "empty_title": empty_title or _("Nothing here yet"),
        "empty_text": empty_text or _("Create the first record to get started."),
        "bulk_delete_url": bulk_delete_url,
    })



def _render_form(request, *, form, title, subtitle, back_url, submit_label=None):
    return render(request, "academics/manage/form.html", {
        "form": form,
        "title": title,
        "subtitle": subtitle,
        "back_url": back_url,
        "submit_label": submit_label or _("Save"),
    })


def _generic_delete(request, obj, list_url_name, model_label):
    """Confirm + delete, gracefully handling protected relations."""
    back_url = reverse(list_url_name)
    if request.method == "POST":
        obj_id, label = obj.pk, str(obj)
        try:
            obj.delete()
        except ProtectedError:
            messages.error(request, _(
                "%(item)s can't be deleted because attendance records depend on it. "
                "Deactivate it instead."
            ) % {"item": model_label})
            return redirect(list_url_name)
        _audit(request, f"{model_label.upper()}_DELETED", model_label, obj_id, {"label": label})
        messages.success(request, _("%(item)s deleted.") % {"item": model_label})
        return redirect(list_url_name)
    return render(request, "academics/manage/confirm_delete.html", {
        "object_label": str(obj),
        "model_label": model_label,
        "back_url": back_url,
    })


@admin_required
def bulk_delete_manage(request, model_name):
    """Batch / multi-select delete option for administrative entities."""
    MODEL_MAP = {
        "section": (Section, "admin_section_list", "Section"),
        "subject": (Subject, "admin_subject_list", "Subject"),
        "group": (TeachingGroup, "admin_teachinggroup_list", "TeachingGroup"),
        "routine": (Routine, "admin_routine_list", "Routine"),
        "network": (AllowedNetwork, "admin_network_list", "AllowedNetwork"),
        "domain": (AllowedEmailDomain, "admin_domain_list", "AllowedEmailDomain"),
    }
    if model_name not in MODEL_MAP:
        messages.error(request, _("Invalid model for bulk delete."))
        return redirect("admin_control_center")

    model_class, list_url_name, model_label = MODEL_MAP[model_name]

    if request.method == "POST":
        selected_ids = request.POST.getlist("selected_items")
        if not selected_ids:
            messages.warning(request, _("No items selected for deletion."))
            return redirect(list_url_name)

        deleted_count = 0
        protected_count = 0

        qs = model_class.objects.filter(id__in=selected_ids)
        for obj in qs:
            obj_id, label = obj.pk, str(obj)
            try:
                obj.delete()
                deleted_count += 1
                _audit(request, f"{model_label.upper()}_BULK_DELETED", model_label, obj_id, {"label": label})
            except ProtectedError:
                protected_count += 1

        if deleted_count:
            messages.success(request, _("Successfully deleted %(count)d %(item)s(s).") % {
                "count": deleted_count, "item": model_label
            })
        if protected_count:
            messages.error(request, _("%(count)d item(s) could not be deleted because attendance records depend on them.") % {
                "count": protected_count
            })

    return redirect(list_url_name)



# --------------------------------------------------------------------------
# Admin Control Center (management home — distinct from the reporting dashboard)
# --------------------------------------------------------------------------
@admin_required
def admin_control_center(request):
    """The administrator's landing page after login.

    A management hub that links to every administrative area and shows a few
    at-a-glance counts. This is deliberately separate from the analytics
    "Reports" dashboard, which remains reachable from the navigation.
    """
    today = timezone.localdate()
    stats = {
        "admins": User.objects.filter(role=User.Role.ADMIN).count(),
        "professors": User.objects.filter(role=User.Role.PROFESSOR).count(),
        "students": User.objects.filter(role=User.Role.ALUNO).count(),
        "sections": Section.objects.count(),
        "subjects": Subject.objects.count(),
        "groups": TeachingGroup.objects.count(),
        "routines": Routine.objects.filter(is_active=True).count(),
        "active_sessions": AttendanceSession.objects.filter(start_time__date=today, is_active=True).count(),
        "devices": Device.objects.filter(is_revoked=False).count(),
    }

    setting = SystemSetting.load()
    security = {
        "device": setting.require_device_binding,
        "network": setting.require_network_verification,
        "gps": setting.require_gps_verification,
        "gps_radius": setting.gps_radius_meters,
        "qr_expiry": setting.qr_expiry_seconds,
    }

    # Cards drive the management grid in the template. Each entry is
    # (title, description, url_name, icon-key).
    sections = [
        {
            "heading": _("People"),
            "cards": [
                {"title": _("Users"), "desc": _("Create and manage admins, professors and students."),
                 "url": reverse("manage_users_list"), "icon": "users"},
                {"title": _("Devices"), "desc": _("Review and revoke bound student devices."),
                 "url": reverse("admin_device_list"), "icon": "device"},
            ],
        },
        {
            "heading": _("Academic structure"),
            "cards": [
                {"title": _("Sections"), "desc": _("Student cohorts (e.g. F251)."),
                 "url": reverse("admin_section_list"), "icon": "section"},
                {"title": _("Subjects"), "desc": _("Courses — no fixed professor; teachers are set per routine."),
                 "url": reverse("admin_subject_list"), "icon": "subject"},
                {"title": _("Teaching groups"), "desc": _("Combine sections a routine can target."),
                 "url": reverse("admin_teachinggroup_list"), "icon": "group"},
                {"title": _("Routines / Timetable"), "desc": _("Assign a teacher + subject + group to a time slot."),
                 "url": reverse("admin_routine_list"), "icon": "routine"},
            ],
        },
        {
            "heading": _("Operations"),
            "cards": [
                {"title": _("Reports"), "desc": _("Attendance analytics and at-risk students."),
                 "url": reverse("admin_reports_dashboard"), "icon": "report"},
                {"title": _("Imports"), "desc": _("Bulk-load users and enrollment from CSV."),
                 "url": reverse("upload_import"), "icon": "import"},
                {"title": _("Audit log"), "desc": _("Security-relevant actions, most recent first."),
                 "url": reverse("admin_audit_list"), "icon": "audit"},
            ],
        },
        {
            "heading": _("Security & configuration"),
            "cards": [
                {"title": _("System settings"), "desc": _("QR expiry, GPS radius and verification toggles."),
                 "url": reverse("admin_system_settings"), "icon": "settings"},
                {"title": _("Allowed networks"), "desc": _("Campus IP ranges for network verification."),
                 "url": reverse("admin_network_list"), "icon": "network"},
                {"title": _("Email domains"), "desc": _("Domains permitted to sign in (incl. Google)."),
                 "url": reverse("admin_domain_list"), "icon": "domain"},
                {"title": _("Django Admin"), "desc": _("Low-level database administration."),
                 "url": "/admin/", "icon": "django"},
            ],
        },
    ]

    return render(request, "academics/manage/control_center.html", {
        "stats": stats,
        "security": security,
        "sections": sections,
    })


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------
@admin_required
def section_list(request):
    rows = []
    for s in Section.objects.all().order_by("name"):
        rows.append({
            "id": s.pk,
            "cells": [s.name, s.memberships.filter(is_active=True).count()],
            "edit_url": reverse("admin_section_edit", args=[s.pk]),
            "delete_url": reverse("admin_section_delete", args=[s.pk]),
        })
    return _render_list(
        request, title=_("Sections"),
        subtitle=_("Student cohorts used to group attendance eligibility."),
        headers=[_("Section"), _("Active students")], rows=rows,
        create_url=reverse("admin_section_create"), create_label=_("New section"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["section"]),
        empty_title=_("No sections yet"),
        empty_text=_("Sections group students so a routine knows who should attend."),
    )


@admin_required
def section_create(request):
    form = SectionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        _audit(request, "SECTION_CREATED", "Section", obj.pk, {"name": obj.name})
        messages.success(request, _("Section “%(n)s” created.") % {"n": obj.name})
        return redirect("admin_section_list")
    return _render_form(request, form=form, title=_("New section"),
                        subtitle=_("Add a student cohort."),
                        back_url=reverse("admin_section_list"))


@admin_required
def section_edit(request, pk):
    obj = get_object_or_404(Section, pk=pk)
    form = SectionForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "SECTION_UPDATED", "Section", obj.pk, {"name": obj.name})
        messages.success(request, _("Section updated."))
        return redirect("admin_section_list")
    return _render_form(request, form=form, title=_("Edit section"),
                        subtitle=obj.name, back_url=reverse("admin_section_list"))


@admin_required
def section_delete(request, pk):
    return _generic_delete(request, get_object_or_404(Section, pk=pk),
                           "admin_section_list", "Section")


# --------------------------------------------------------------------------
# Subjects
# --------------------------------------------------------------------------
@admin_required
def subject_list(request):
    rows = []
    qs = Subject.objects.prefetch_related("routines__teacher").order_by("code")
    for s in qs:
        teacher_names = sorted({
            (r.teacher.get_full_name() or r.teacher.username)
            for r in s.routines.all() if r.teacher_id
        })
        taught_by = ", ".join(teacher_names) if teacher_names else _("— Not scheduled yet —")
        rows.append({
            "id": s.pk,
            "cells": [s.code, s.name, taught_by, s.routines.count()],
            "edit_url": reverse("admin_subject_edit", args=[s.pk]),
            "delete_url": reverse("admin_subject_delete", args=[s.pk]),
        })
    return _render_list(
        request, title=_("Subjects"),
        subtitle=_("Academic courses. Teachers are assigned per routine, so one subject can be taught by several professors."),
        headers=[_("Code"), _("Name"), _("Taught by"), _("Routines")], rows=rows,
        create_url=reverse("admin_subject_create"), create_label=_("New subject"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["subject"]),
        empty_title=_("No subjects yet"),
        empty_text=_("Create a subject with just a code and name — assign teachers later when you build routines."),
    )


@admin_required
def subject_create(request):
    form = AdminSubjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        _audit(request, "SUBJECT_CREATED", "Subject", obj.pk, {"code": obj.code})
        messages.success(request, _("Subject “%(c)s” created.") % {"c": obj.code})
        return redirect("admin_subject_list")
    return _render_form(request, form=form, title=_("New subject"),
                        subtitle=_("Register a course."),
                        back_url=reverse("admin_subject_list"))


@admin_required
def subject_edit(request, pk):
    obj = get_object_or_404(Subject, pk=pk)
    form = AdminSubjectForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "SUBJECT_UPDATED", "Subject", obj.pk, {"code": obj.code})
        messages.success(request, _("Subject updated."))
        return redirect("admin_subject_list")
    return _render_form(request, form=form, title=_("Edit subject"),
                        subtitle=str(obj), back_url=reverse("admin_subject_list"))


@admin_required
def subject_delete(request, pk):
    return _generic_delete(request, get_object_or_404(Subject, pk=pk),
                           "admin_subject_list", "Subject")


# --------------------------------------------------------------------------
# Teaching groups
# --------------------------------------------------------------------------
@admin_required
def teachinggroup_list(request):
    rows = []
    for g in TeachingGroup.objects.prefetch_related("sections", "routines").order_by("name"):
        section_names = ", ".join(g.sections.values_list("name", flat=True)) or "—"
        rows.append({
            "id": g.pk,
            "cells": [g.name, section_names, g.routines.count()],
            "edit_url": reverse("admin_teachinggroup_edit", args=[g.pk]),
            "delete_url": reverse("admin_teachinggroup_delete", args=[g.pk]),
        })
    return _render_list(
        request, title=_("Teaching groups"),
        subtitle=_("Combine one or more sections into a group a routine can target."),
        headers=[_("Name"), _("Sections"), _("Routines")], rows=rows,
        create_url=reverse("admin_teachinggroup_create"), create_label=_("New teaching group"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["group"]),
        empty_title=_("No teaching groups yet"),
    )


@admin_required
def teachinggroup_create(request):
    form = TeachingGroupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        form.save_sections(obj)
        _audit(request, "TEACHINGGROUP_CREATED", "TeachingGroup", obj.pk, {"name": obj.name})
        messages.success(request, _("Teaching group “%(n)s” created.") % {"n": obj.name})
        return redirect("admin_teachinggroup_list")
    return _render_form(request, form=form, title=_("New teaching group"),
                        subtitle=_("Group sections for shared attendance."),
                        back_url=reverse("admin_teachinggroup_list"))


@admin_required
def teachinggroup_edit(request, pk):
    obj = get_object_or_404(TeachingGroup, pk=pk)
    form = TeachingGroupForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        form.save_sections(obj)
        _audit(request, "TEACHINGGROUP_UPDATED", "TeachingGroup", obj.pk, {"name": obj.name})
        messages.success(request, _("Teaching group updated."))
        return redirect("admin_teachinggroup_list")
    return _render_form(request, form=form, title=_("Edit teaching group"),
                        subtitle=obj.name, back_url=reverse("admin_teachinggroup_list"))


@admin_required
def teachinggroup_delete(request, pk):
    return _generic_delete(request, get_object_or_404(TeachingGroup, pk=pk),
                           "admin_teachinggroup_list", "TeachingGroup")


# --------------------------------------------------------------------------
# Routines (timetable)
# --------------------------------------------------------------------------
@admin_required
def routine_list(request):
    rows = []
    qs = Routine.objects.select_related("teacher", "subject", "teaching_group").order_by(
        "weekday", "start_time")
    for r in qs:
        teacher = r.teacher.get_full_name() or r.teacher.username
        time_str = f"{r.start_time:%H:%M}–{r.end_time:%H:%M}"
        active = _("Active") if r.is_active else _("Inactive")
        rows.append({
            "id": r.pk,
            "cells": [f"{r.subject.code}", r.teaching_group.name, teacher,
                      r.get_weekday_display(), time_str, active],
            "edit_url": reverse("admin_routine_edit", args=[r.pk]),
            "delete_url": reverse("admin_routine_delete", args=[r.pk]),
        })
    return _render_list(
        request, title=_("Routines / Timetable"),
        subtitle=_("Recurring class slots. A live attendance session is started from a routine."),
        headers=[_("Subject"), _("Group"), _("Teacher"), _("Day"), _("Time"), _("Status")], rows=rows,
        create_url=reverse("admin_routine_create"), create_label=_("New routine"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["routine"]),
        empty_title=_("No routines yet"),
        empty_text=_("A routine links a teacher, subject and teaching group to a weekly time slot."),
    )


@admin_required
def routine_create(request):
    form = RoutineForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        _audit(request, "ROUTINE_CREATED", "Routine", obj.pk, {"subject": obj.subject.code})
        messages.success(request, _("Routine created."))
        return redirect("admin_routine_list")
    return _render_form(request, form=form, title=_("New routine"),
                        subtitle=_("Schedule a recurring class."),
                        back_url=reverse("admin_routine_list"))


@admin_required
def routine_edit(request, pk):
    obj = get_object_or_404(Routine, pk=pk)
    form = RoutineForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "ROUTINE_UPDATED", "Routine", obj.pk, {"subject": obj.subject.code})
        messages.success(request, _("Routine updated."))
        return redirect("admin_routine_list")
    return _render_form(request, form=form, title=_("Edit routine"),
                        subtitle=str(obj), back_url=reverse("admin_routine_list"))


@admin_required
def routine_delete(request, pk):
    return _generic_delete(request, get_object_or_404(Routine, pk=pk),
                           "admin_routine_list", "Routine")


# --------------------------------------------------------------------------
# Allowed networks
# --------------------------------------------------------------------------
@admin_required
def network_list(request):
    rows = []
    for n in AllowedNetwork.objects.all().order_by("name"):
        status = _("Active") if n.is_active else _("Disabled")
        rows.append({
            "id": n.pk,
            "cells": [n.name, n.cidr, status],
            "edit_url": reverse("admin_network_edit", args=[n.pk]),
            "delete_url": reverse("admin_network_delete", args=[n.pk]),
        })
    return _render_list(
        request, title=_("Allowed networks"),
        subtitle=_("IP ranges (CIDR) students may check in from when network verification is on."),
        headers=[_("Name"), _("CIDR"), _("Status")], rows=rows,
        create_url=reverse("admin_network_create"), create_label=_("New network"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["network"]),
        empty_title=_("No networks configured"),
    )


@admin_required
def network_create(request):
    form = AllowedNetworkForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        _audit(request, "NETWORK_CREATED", "AllowedNetwork", obj.pk, {"cidr": obj.cidr})
        messages.success(request, _("Network added."))
        return redirect("admin_network_list")
    return _render_form(request, form=form, title=_("New allowed network"),
                        subtitle=_("Permit a campus IP range."),
                        back_url=reverse("admin_network_list"))


@admin_required
def network_edit(request, pk):
    obj = get_object_or_404(AllowedNetwork, pk=pk)
    form = AllowedNetworkForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "NETWORK_UPDATED", "AllowedNetwork", obj.pk, {"cidr": obj.cidr})
        messages.success(request, _("Network updated."))
        return redirect("admin_network_list")
    return _render_form(request, form=form, title=_("Edit network"),
                        subtitle=str(obj), back_url=reverse("admin_network_list"))


@admin_required
def network_delete(request, pk):
    return _generic_delete(request, get_object_or_404(AllowedNetwork, pk=pk),
                           "admin_network_list", "AllowedNetwork")


# --------------------------------------------------------------------------
# Allowed email domains
# --------------------------------------------------------------------------
@admin_required
def domain_list(request):
    rows = []
    for d in AllowedEmailDomain.objects.all().order_by("domain"):
        status = _("Active") if d.is_active else _("Disabled")
        rows.append({
            "id": d.pk,
            "cells": [d.domain, status],
            "edit_url": reverse("admin_domain_edit", args=[d.pk]),
            "delete_url": reverse("admin_domain_delete", args=[d.pk]),
        })
    return _render_list(
        request, title=_("Allowed email domains"),
        subtitle=_("Only these domains may register or sign in with Google."),
        headers=[_("Domain"), _("Status")], rows=rows,
        create_url=reverse("admin_domain_create"), create_label=_("New domain"),
        bulk_delete_url=reverse("admin_bulk_delete", args=["domain"]),
        empty_title=_("No domains configured"),
        empty_text=_("Without an allowed domain, new sign-ups will be rejected."),
    )


@admin_required
def domain_create(request):
    form = AllowedEmailDomainForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        _audit(request, "DOMAIN_CREATED", "AllowedEmailDomain", obj.pk, {"domain": obj.domain})
        messages.success(request, _("Domain added."))
        return redirect("admin_domain_list")
    return _render_form(request, form=form, title=_("New allowed domain"),
                        subtitle=_("Permit an email domain."),
                        back_url=reverse("admin_domain_list"))


@admin_required
def domain_edit(request, pk):
    obj = get_object_or_404(AllowedEmailDomain, pk=pk)
    form = AllowedEmailDomainForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "DOMAIN_UPDATED", "AllowedEmailDomain", obj.pk, {"domain": obj.domain})
        messages.success(request, _("Domain updated."))
        return redirect("admin_domain_list")
    return _render_form(request, form=form, title=_("Edit domain"),
                        subtitle=str(obj), back_url=reverse("admin_domain_list"))


@admin_required
def domain_delete(request, pk):
    return _generic_delete(request, get_object_or_404(AllowedEmailDomain, pk=pk),
                           "admin_domain_list", "AllowedEmailDomain")


# --------------------------------------------------------------------------
# Devices (list + revoke)
# --------------------------------------------------------------------------
@admin_required
def device_list(request):
    rows = []
    for d in Device.objects.select_related("user").order_by("-registered_at"):
        who = d.user.get_full_name() or d.user.username
        status = _("Revoked") if d.is_revoked else _("Active")
        row = {
            "cells": [who, d.registered_at.strftime("%Y-%m-%d %H:%M"),
                      d.last_used_ip or "—", status],
        }
        if not d.is_revoked:
            row["delete_url"] = reverse("admin_device_revoke", args=[d.pk])
            row["delete_label"] = _("Revoke")
        rows.append(row)
    return _render_list(
        request, title=_("Registered devices"),
        subtitle=_("Each student is bound to one device. Revoke to force re-registration."),
        headers=[_("User"), _("Registered"), _("Last IP"), _("Status")], rows=rows,
        empty_title=_("No devices registered"),
        empty_text=_("Devices are bound the first time a student checks in."),
    )


@admin_required
def device_revoke(request, pk):
    device = get_object_or_404(Device, pk=pk)
    if request.method == "POST":
        device.is_revoked = True
        device.revoked_at = timezone.now()
        device.save(update_fields=["is_revoked", "revoked_at"])
        _audit(request, "DEVICE_REVOKED", "Device", device.pk, {"user": device.user.username})
        messages.success(request, _("Device revoked. The student can bind a new device on next check-in."))
        return redirect("admin_device_list")
    return render(request, "academics/manage/confirm_delete.html", {
        "object_label": str(device),
        "model_label": "Device",
        "back_url": reverse("admin_device_list"),
        "action_label": _("Revoke device"),
        "warning": _("The student will need to register a new device to check in again."),
    })


# --------------------------------------------------------------------------
# Audit log (read-only)
# --------------------------------------------------------------------------
@admin_required
def audit_list(request):
    rows = []
    for log in AuditLog.objects.select_related("user").order_by("-timestamp")[:250]:
        who = (log.user.get_full_name() or log.user.username) if log.user else _("System")
        target = f"{log.target_model}#{log.target_id}" if log.target_id else log.target_model
        details = ", ".join(f"{k}={v}" for k, v in (log.details or {}).items())
        rows.append({
            "cells": [timezone.localtime(log.timestamp).strftime("%Y-%m-%d %H:%M"),
                      log.action, who, target, details or "—"],
        })
    return _render_list(
        request, title=_("Audit log"),
        subtitle=_("Security-relevant actions, most recent first (last 250)."),
        headers=[_("Time"), _("Action"), _("User"), _("Target"), _("Details")], rows=rows,
        show_actions=False,
        empty_title=_("No audit entries yet"),
        empty_text=_("Administrative actions will appear here as they happen."),
    )


# --------------------------------------------------------------------------
# System settings (singleton)
# --------------------------------------------------------------------------
@admin_required
def system_settings(request):
    setting = SystemSetting.load()
    form = SystemSettingForm(request.POST or None, instance=setting)
    if request.method == "POST" and form.is_valid():
        form.save()
        _audit(request, "SETTINGS_UPDATED", "SystemSetting", 1, form.cleaned_data)
        messages.success(request, _("System settings saved."))
        return redirect("admin_system_settings")
    return render(request, "academics/manage/settings.html", {
        "form": form,
        "title": _("System settings"),
        "subtitle": _("Global verification rules applied to every attendance check-in."),
        "back_url": reverse("admin_reports_dashboard"),
    })
