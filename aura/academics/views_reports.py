import csv
from django.shortcuts import render
from django.http import HttpResponseForbidden, HttpResponse
from django.contrib.auth.decorators import login_required
from django.utils.translation import gettext_lazy as _

from academics.report_service import get_at_risk_students


def _is_admin(user):
    return getattr(user, "is_admin", lambda: False)()


@login_required
def admin_dashboard(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    threshold = int(request.GET.get('threshold', 75))
    at_risk = get_at_risk_students(threshold)

    from django.contrib.auth import get_user_model
    from academics.models import Section, AttendanceSession
    UserModel = get_user_model()

    stats = {
        "students": UserModel.objects.filter(role=UserModel.Role.ALUNO, is_active=True).count(),
        "teachers": UserModel.objects.filter(role=UserModel.Role.PROFESSOR, is_active=True).count(),
        "sections": Section.objects.count(),
        "active_sessions": AttendanceSession.objects.filter(is_active=True).count(),
        "at_risk": len(at_risk),
    }

    return render(request, "academics/reports/admin_dashboard.html", {
        "at_risk_students": at_risk,
        "threshold": threshold,
        "stats": stats,
    })


@login_required
def admin_section_report(request):
    """Section-wise attendance report with an all-students / single-student view (§14).

    Admin-only. The admin first picks a Section; by default they see every
    active student in that section with their attendance percentage ("all
    students"). They may then narrow to one student to see that student's
    per-subject breakdown. Selecting a student who is not in the chosen section
    is ignored (falls back to the roster) so a hand-edited URL can't leak an
    unrelated student's report through this screen.
    """
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))

    from django.contrib.auth import get_user_model
    from academics.models import Section
    from academics.report_service import (
        get_section_attendance, get_student_attendance_summary, get_student_subject_breakdown,
    )
    UserModel = get_user_model()

    try:
        threshold = int(request.GET.get('threshold', 75))
    except (ValueError, TypeError):
        threshold = 75

    sections = Section.objects.all().order_by('name')

    selected_section = None
    section_students = []
    section_rows = []
    section_stats = None
    selected_student = None
    student_summary = None
    student_breakdown = None

    section_id = request.GET.get('section')
    student_id = request.GET.get('student')

    if section_id:
        selected_section = sections.filter(id=section_id).first()

    if selected_section:
        # Active roster of this section — also feeds the student picker.
        section_students = sorted(
            [m.student for m in selected_section.memberships.filter(is_active=True).select_related('student')],
            key=lambda s: (s.get_full_name() or s.username or '').lower()
        )

        if student_id and student_id not in ('', 'all'):
            candidate = UserModel.objects.filter(id=student_id).first()
            # Only honour the selection if the student really is in this section.
            if candidate and any(s.id == candidate.id for s in section_students):
                selected_student = candidate

        if selected_student:
            student_summary = get_student_attendance_summary(selected_student)
            student_breakdown = get_student_subject_breakdown(selected_student, threshold)
        else:
            section_rows = get_section_attendance(selected_section, threshold)
            graded = [r for r in section_rows if r['total_eligible'] > 0]
            avg = round(sum(r['percentage'] for r in graded) / len(graded), 2) if graded else None
            section_stats = {
                "students": len(section_rows),
                "avg": avg,
                "at_risk": sum(1 for r in graded if r['percentage'] < threshold),
            }

    return render(request, "academics/reports/section_report.html", {
        "sections": sections,
        "selected_section": selected_section,
        "section_students": section_students,
        "section_rows": section_rows,
        "section_stats": section_stats,
        "selected_student": selected_student,
        "student_summary": student_summary,
        "student_breakdown": student_breakdown,
        "threshold": threshold,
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

    from academics.report_service import get_student_attendance_summary, get_student_subject_breakdown
    summary = get_student_attendance_summary(request.user)
    subject_breakdown = get_student_subject_breakdown(request.user)

    # Detailed history
    records = AttendanceRecord.objects.filter(student=request.user).select_related('session__routine__subject', 'session__routine__teaching_group', 'session__teacher').order_by('-session__date', '-timestamp')

    return render(request, "academics/reports/student_dashboard.html", {
        "summary": summary,
        "subject_breakdown": subject_breakdown,
        "records": records
    })

@login_required
def teacher_dashboard(request):
    """"My Reports" — a professor's own attendance session history (§18/§19).
    """
    if getattr(request.user, 'role', None) != User.Role.PROFESSOR:
        return HttpResponseForbidden()

    from academics.services import expire_overdue_sessions
    from django.db.models import Count, Q

    expire_overdue_sessions(teacher=request.user)

    sessions = (
        AttendanceSession.objects
        .filter(teacher=request.user)
        .select_related('routine__subject', 'routine__teaching_group')
        .prefetch_related('routine__teaching_group__sections')
        .order_by('-start_time')[:100]
    )
    
    session_list = list(sessions)
    session_ids = [s.id for s in session_list]
    
    eligible_counts = {}
    stats_map = {}
    if session_ids:
        eligible_counts = dict(AttendanceSession.objects.filter(id__in=session_ids)
            .annotate(total=Count('routine__teaching_group__sections__memberships__student', 
                                  filter=Q(routine__teaching_group__sections__memberships__is_active=True), 
                                  distinct=True))
            .values_list('id', 'total'))
            
        record_counts = AttendanceRecord.objects.filter(session_id__in=session_ids).values('session_id', 'status').annotate(count=Count('id'))
        
        stats_map = {sid: {'present': 0, 'late': 0} for sid in session_ids}
        for rc in record_counts:
            sid = rc['session_id']
            status = (rc['status'] or 'PRESENT').upper()
            if status == 'LATE':
                stats_map[sid]['late'] += rc['count']
            else:
                stats_map[sid]['present'] += rc['count']

    session_rows = []
    for s in session_list:
        total = eligible_counts.get(s.id, 0)
        present = stats_map.get(s.id, {}).get('present', 0)
        late = stats_map.get(s.id, {}).get('late', 0)
        attended = present + late
        absent = total - attended
        rate = round(attended / total * 100, 1) if total else 0.0
        
        session_rows.append({
            "session": s,
            "present": present,
            "late": late,
            "absent": absent,
            "attended": attended,
            "total": total,
            "rate": rate,
            "sections": list(s.routine.teaching_group.sections.all()),
            "class_type": s.routine.class_type,
        })

    return render(request, "academics/reports/teacher_dashboard.html", {
        "session_rows": session_rows,
    })
