from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import ProfileForm, SignUpForm

def landing(request):
    """Application entry point (``GET /``).

    Unauthenticated visitors are sent to the AURA login page. Authenticated
    users are forwarded to ``dashboard`` which resolves the correct role
    landing page. We never render a public marketing/landing page here and we
    never drop an anonymous visitor onto an internal reporting screen.
    """
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("login")


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect("dashboard")
    else:
        form = SignUpForm()

    return render(request, "users/signup.html", {"form": form})


@login_required
def dashboard(request):
    """Role-aware post-login router.

    ADMIN → Admin Control Center, PROFESSOR → Professor dashboard,
    everyone else (ALUNO) → the Student portal dashboard. The reporting
    dashboard is a feature reachable from the navigation, never the default
    landing page, and we never drop a normal user onto Django Admin.
    """
    if getattr(request.user, "is_admin", None) and request.user.is_admin():
        return redirect("admin_control_center")
    if getattr(request.user, "is_professor", None) and request.user.is_professor():
        return redirect("professor_overview")
    return redirect("student_home")


@login_required
def profile(request):
    """Self-service profile for every role: edit display name, see role context."""
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile has been updated.")
        return redirect("profile")

    context = {"form": form}

    # Role-specific context (read-only) --------------------------------------
    if getattr(request.user, "is_aluno", lambda: False)():
        from academics.models import StudentSectionMembership
        from academics.report_service import get_student_attendance_summary
        from users.models import Device
        context["active_section"] = (
            StudentSectionMembership.objects
            .filter(student=request.user, is_active=True)
            .select_related("section").first()
        )
        context["device"] = Device.objects.filter(
            user=request.user, is_revoked=False
        ).order_by("-registered_at").first()
        context["summary"] = get_student_attendance_summary(request.user)
    elif getattr(request.user, "is_professor", lambda: False)():
        from academics.models import Routine
        context["routine_count"] = Routine.objects.filter(
            teacher=request.user, is_active=True
        ).count()

    return render(request, "users/profile.html", context)
