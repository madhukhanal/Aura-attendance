import csv
from django.shortcuts import render
from django.http import HttpResponseForbidden, HttpResponse
from django.contrib.auth.decorators import login_required

from academics.report_service import get_at_risk_students


def _is_admin(user):
    return getattr(user, "is_admin", lambda: False)()


@login_required
def admin_dashboard(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden("Acesso restrito a administradores.")
        
    threshold = int(request.GET.get('threshold', 75))
    at_risk = get_at_risk_students(threshold)
    
    return render(request, "academics/reports/admin_dashboard.html", {
        "at_risk_students": at_risk,
        "threshold": threshold
    })


import pandas as pd
from django.contrib.auth import get_user_model
from academics.models import AttendanceRecord, Routine, AttendanceSession

User = get_user_model()

@login_required
def export_risk_report(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden()
        
    threshold = int(request.GET.get('threshold', 75))
    at_risk = get_at_risk_students(threshold)
    export_format = request.GET.get('format', 'csv')
    
    data = []
    for row in at_risk:
        student = row['student']
        data.append({
            "Student ID": student.id,
            "Name": student.get_full_name() or student.username,
            "Email": student.email,
            "Total Eligible": row['total_eligible'],
            "Total Present": row['total_present'],
            "Attendance %": f"{row['percentage']}%"
        })
        
    df = pd.DataFrame(data)
    
    if export_format == 'excel':
        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="risk_report.xlsx"'
        df.to_excel(response, index=False)
        return response
    else:
        response = HttpResponse(content_type="text/csv")
        response['Content-Disposition'] = 'attachment; filename="risk_report.csv"'
        df.to_csv(response, index=False)
        return response

@login_required
def student_dashboard(request):
    if getattr(request.user, 'role', None) != User.Role.ALUNO:
        return HttpResponseForbidden()
        
    from academics.report_service import get_student_attendance_summary
    summary = get_student_attendance_summary(request.user)
    
    # Detailed history
    records = AttendanceRecord.objects.filter(student=request.user).select_related('session__routine__subject')
    
    return render(request, "academics/reports/student_dashboard.html", {
        "summary": summary,
        "records": records
    })

@login_required
def teacher_dashboard(request):
    if getattr(request.user, 'role', None) != User.Role.PROFESSOR:
        return HttpResponseForbidden()
        
    routines = Routine.objects.filter(teacher=request.user).select_related('subject', 'teaching_group')
    sessions = AttendanceSession.objects.filter(teacher=request.user).order_by('-date', '-start_time')
    
    return render(request, "academics/reports/teacher_dashboard.html", {
        "routines": routines,
        "sessions": sessions
    })
