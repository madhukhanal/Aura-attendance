from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.contrib.auth import get_user_model
from django.contrib import messages
from django.utils.translation import gettext_lazy as _
from academics.forms import AdminStudentForm, AdminTeacherForm
from academics.models import AuditLog

User = get_user_model()

def _is_admin(user):
    return getattr(user, 'role', None) == User.Role.ADMIN

def _log_audit(user, action, target_model, target_id=None, details=None):
    AuditLog.objects.create(
        user=user,
        action=action,
        target_model=target_model,
        target_id=target_id,
        details=details
    )

@login_required
def manage_users_list(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))
    
    users = User.objects.prefetch_related(
        'student_profile', 
        'section_memberships__section',
        'routines__subject'
    ).exclude(is_superuser=True).order_by('first_name', 'last_name')
    
    return render(request, "academics/users/list.html", {"users": users, "roles": User.Role.choices})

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
def add_student(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    if request.method == "POST":
        form = AdminStudentForm(request.POST)
        if form.is_valid():
            student = form.save()
            _log_audit(
                request.user, 
                "USER_CREATED", 
                "User", 
                student.id, 
                {"role": "ALUNO", "email": student.email}
            )
            if form.cleaned_data.get('section'):
                _log_audit(
                    request.user,
                    "SECTION_ASSIGNED",
                    "User",
                    student.id,
                    {"section_id": form.cleaned_data.get('section').id}
                )
            messages.success(request, _("Student created successfully."))
            return redirect("manage_users_list")
    else:
        form = AdminStudentForm()

    return render(request, "academics/users/form.html", {"form": form, "title": _("Add Student")})


@login_required
def edit_student(request, user_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    student = get_object_or_404(User, id=user_id, role=User.Role.ALUNO)

    if request.method == "POST":
        form = AdminStudentForm(request.POST, instance=student)
        if form.is_valid():
            student = form.save()
            _log_audit(
                request.user, 
                "USER_MODIFIED", 
                "User", 
                student.id, 
                {"role": "ALUNO", "email": student.email}
            )
            messages.success(request, _("Student updated successfully."))
            return redirect("manage_users_list")
    else:
        # Pre-fill section if any
        initial = {}
        active_membership = student.section_memberships.filter(is_active=True).first()
        if active_membership:
            initial['section'] = active_membership.section
        form = AdminStudentForm(instance=student, initial=initial)

    return render(request, "academics/users/form.html", {"form": form, "title": _("Edit Student")})


@login_required
def add_teacher(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    if request.method == "POST":
        form = AdminTeacherForm(request.POST)
        if form.is_valid():
            teacher = form.save()
            _log_audit(
                request.user, 
                "USER_CREATED", 
                "User", 
                teacher.id, 
                {"role": "PROFESSOR", "email": teacher.email}
            )
            messages.success(request, _("Teacher created successfully."))
            return redirect("manage_users_list")
    else:
        form = AdminTeacherForm()

    return render(request, "academics/users/form.html", {"form": form, "title": _("Add Teacher")})


@login_required
def edit_teacher(request, user_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    teacher = get_object_or_404(User, id=user_id, role=User.Role.PROFESSOR)

    if request.method == "POST":
        form = AdminTeacherForm(request.POST, instance=teacher)
        if form.is_valid():
            teacher = form.save()
            _log_audit(
                request.user, 
                "USER_MODIFIED", 
                "User", 
                teacher.id, 
                {"role": "PROFESSOR", "email": teacher.email}
            )
            messages.success(request, _("Teacher updated successfully."))
            return redirect("manage_users_list")
    else:
        form = AdminTeacherForm(instance=teacher)

    return render(request, "academics/users/form.html", {"form": form, "title": _("Edit Teacher")})
