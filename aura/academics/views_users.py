from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.contrib.auth import get_user_model
from django.contrib import messages
from django.utils.translation import gettext_lazy as _
from academics.forms import AdminUserForm, AdminStudentForm, AdminTeacherForm
from academics.models import AuditLog, Subject, Routine

User = get_user_model()

def _is_admin(user):
    return getattr(user, 'is_admin', lambda: False)()

def _log_audit(user, action, target_model, target_id=None, details=None):
    AuditLog.objects.create(
        user=user,
        action=action,
        target_model=target_model,
        target_id=target_id,
        details=details or {}
    )

@login_required
def manage_users_list(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))
    
    users = User.objects.prefetch_related(
        'student_profile', 
        'section_memberships__section',
        'routines__subject',
        'teaching_subjects'
    ).exclude(is_superuser=True).order_by('first_name', 'last_name')
    
    subjects = Subject.objects.all().order_by('code')
    
    return render(request, "academics/users/list.html", {
        "users": users, 
        "roles": User.Role.choices,
        "subjects": subjects
    })

@login_required
def change_role(request, user_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))
    
    if request.method == "POST":
        new_role = request.POST.get('role')
        target_user = get_object_or_404(User, id=user_id)
        
        if target_user == request.user:
            messages.error(request, _("You cannot change your own role."))
            return redirect("manage_users_list")
            
        if new_role in dict(User.Role.choices):
            old_role = target_user.role
            target_user.role = new_role
            target_user.save()
            _log_audit(
                request.user, 
                "ROLE_CHANGED", 
                "User", 
                target_user.id, 
                {"old_role": old_role, "new_role": new_role}
            )
            messages.success(request, _(f"Changed role of {target_user.email} to {new_role}."))
        else:
            messages.error(request, _("Invalid role specified."))
            
    return redirect("manage_users_list")


@login_required
def add_user(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    if request.method == "POST":
        form = AdminUserForm(request.POST)
        if form.is_valid():
            created_user = form.save()
            _log_audit(
                request.user, 
                "USER_CREATED", 
                "User", 
                created_user.id, 
                {"role": created_user.role, "email": created_user.email, "uid": created_user.uid}
            )
            messages.success(request, _("User created successfully."))
            return redirect("manage_users_list")
    else:
        form = AdminUserForm()

    return render(request, "academics/users/form.html", {"form": form, "title": _("Add User")})


@login_required
def edit_user(request, user_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    target_user = get_object_or_404(User, id=user_id)

    if request.method == "POST":
        form = AdminUserForm(request.POST, instance=target_user)
        if form.is_valid():
            updated_user = form.save()
            _log_audit(
                request.user, 
                "USER_MODIFIED", 
                "User", 
                updated_user.id, 
                {"role": updated_user.role, "email": updated_user.email, "uid": updated_user.uid}
            )
            messages.success(request, _("User updated successfully."))
            return redirect("manage_users_list")
    else:
        form = AdminUserForm(instance=target_user)

    return render(request, "academics/users/form.html", {"form": form, "title": _("Edit User")})


@login_required
def remove_teacher_subject_permission(request, user_id, subject_id):
    """Sub-admin and Admin can remove subject permission for teachers."""
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    teacher = get_object_or_404(User, id=user_id, role=User.Role.PROFESSOR)
    subject = get_object_or_404(Subject, id=subject_id)

    if request.method == "POST":
        # Remove from Subject.professors M2M
        subject.professors.remove(teacher)
        # Deactivate active routines for this teacher & subject
        deactivated = Routine.objects.filter(teacher=teacher, subject=subject, is_active=True).update(is_active=False)

        _log_audit(
            request.user,
            "TEACHER_SUBJECT_PERMISSION_REMOVED",
            "Subject",
            subject.id,
            {"teacher_id": teacher.id, "subject_code": subject.code, "deactivated_routines": deactivated}
        )
        messages.success(
            request, 
            _("Removed subject permission for %(teacher)s on %(subject)s.") % {
                "teacher": teacher.get_full_name() or teacher.username,
                "subject": subject.code
            }
        )

    return redirect("manage_users_list")


@login_required
def bulk_delete_users(request):
    """Batch / multi-select delete option for users."""
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    if request.method == "POST":
        user_ids = request.POST.getlist("selected_users")
        if not user_ids:
            messages.warning(request, _("No users selected for deletion."))
            return redirect("manage_users_list")

        # Protect self-deletion and superusers
        users_to_delete = User.objects.filter(id__in=user_ids).exclude(id=request.user.id).exclude(is_superuser=True)
        count = users_to_delete.count()

        for u in users_to_delete:
            _log_audit(
                request.user,
                "USER_BULK_DELETED",
                "User",
                u.id,
                {"email": u.email, "role": u.role}
            )

        users_to_delete.delete()
        messages.success(request, _("Successfully deleted %(count)d selected user(s).") % {"count": count})

    return redirect("manage_users_list")


# Backward compatible helper routes
add_student = add_user
add_teacher = add_user
edit_student = edit_user
edit_teacher = edit_user
