import json
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.views.decorators.csrf import csrf_exempt

from academics.models import Routine, AttendanceSession, AttendanceRecord
from academics.services import (
    get_active_routine, start_attendance_session, 
    generate_qr_payload, process_checkin, get_eligible_students
)


def _is_professor(user):
    return getattr(user, "is_professor", lambda: False)()


def _is_aluno(user):
    return getattr(user, "is_aluno", lambda: False)()


@login_required
def teacher_dashboard(request):
    if not _is_professor(request.user):
        return HttpResponseForbidden("Acesso restrito a professores.")
        
    routine = get_active_routine(request.user)
    active_session = AttendanceSession.objects.filter(
        teacher=request.user, is_active=True
    ).first()
    
    return render(request, "academics/attendance/teacher_dashboard.html", {
        "routine": routine,
        "active_session": active_session
    })


@login_required
def start_session(request):
    if not _is_professor(request.user) or request.method != "POST":
        return HttpResponseForbidden()
        
    lat = request.POST.get('lat')
    lon = request.POST.get('lon')
    
    try:
        lat = float(lat)
        lon = float(lon)
        session = start_attendance_session(request.user, lat, lon)
        return redirect('active_session', session_id=session.id)
    except (ValueError, TypeError):
        return render(request, "academics/attendance/teacher_dashboard.html", {
            "error": "Localização GPS inválida ou não fornecida.",
            "routine": get_active_routine(request.user)
        })
    except ValidationError as e:
        return render(request, "academics/attendance/teacher_dashboard.html", {
            "error": e.message,
            "routine": get_active_routine(request.user)
        })


@login_required
def active_session(request, session_id):
    if not _is_professor(request.user):
        return HttpResponseForbidden()
        
    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)
    return render(request, "academics/attendance/active_session.html", {
        "session": session,
        "qr_refresh_interval": session.config_snapshot.get('qr_expiry_seconds', 15) * 1000
    })


@login_required
def end_session(request, session_id):
    if not _is_professor(request.user) or request.method != "POST":
        return HttpResponseForbidden()
        
    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)
    session.is_active = False
    session.save(update_fields=['is_active'])
    return redirect('teacher_dashboard')


@login_required
def api_session_qr(request, session_id):
    if not _is_professor(request.user):
        return JsonResponse({"error": "Unauthorized"}, status=403)
        
    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)
    
    try:
        payload = generate_qr_payload(session)
        return JsonResponse({"payload": payload})
    except ValidationError as e:
        return JsonResponse({"error": e.message}, status=400)


@login_required
def api_session_status(request, session_id):
    if not _is_professor(request.user):
        return JsonResponse({"error": "Unauthorized"}, status=403)
        
    session = get_object_or_404(AttendanceSession, id=session_id, teacher=request.user)
    records = session.records.all().select_related('student')
    
    present_students = [{"name": r.student.get_full_name() or r.student.username, "time": r.timestamp.strftime("%H:%M:%S")} for r in records]
    
    eligible = get_eligible_students(session.routine)
    absent_count = len(eligible) - len(present_students)
    
    return JsonResponse({
        "present": present_students,
        "absent_count": max(0, absent_count)
    })


@login_required
def student_scanner(request):
    if not _is_aluno(request.user):
        return HttpResponseForbidden("Acesso restrito a alunos.")
    return render(request, "academics/attendance/student_scanner.html")


@csrf_exempt
@login_required
def api_student_checkin(request):
    if not _is_aluno(request.user) or request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
        
    try:
        data = json.loads(request.body)
        qr_payload = data.get('qr_payload')
        raw_device_token = data.get('device_token')
        lat = data.get('lat')
        lon = data.get('lon')
        
        if lat is not None:
            lat = float(lat)
        if lon is not None:
            lon = float(lon)
            
        record = process_checkin(
            student=request.user,
            qr_payload=qr_payload,
            raw_device_token=raw_device_token,
            student_lat=lat,
            student_lon=lon,
            ip_address=request.META.get('REMOTE_ADDR'),
            request=request
        )
        return JsonResponse({"success": True, "message": "Presença registrada com sucesso!"})
        
    except ValidationError as e:
        return JsonResponse({"error": e.message}, status=400)
    except (ValueError, TypeError):
        return JsonResponse({"error": "Dados inválidos."}, status=400)
    except Exception as e:
        return JsonResponse({"error": "Erro interno no servidor."}, status=500)
