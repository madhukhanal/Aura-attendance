from django.db.models import Count, Q
from django.contrib.auth import get_user_model
from academics.models import AttendanceSession, AttendanceRecord, StudentSectionMembership

User = get_user_model()


def get_bulk_attendance_summaries(students, subject=None):
    """
    Computes attendance summaries for multiple students in ~2 queries instead of N+1.
    `students` can be a QuerySet or a list of User objects.
    """
    student_list = list(students)
    student_ids = [s.id for s in student_list]
    
    if not student_ids:
        return {}

    session_filters = Q(
        is_active=False,
        routine__teaching_group__sections__memberships__student_id__in=student_ids,
        routine__teaching_group__sections__memberships__is_active=True
    )
    if subject:
        session_filters &= Q(routine__subject=subject)

    # distinct() prevents transferring duplicate rows if multiple active memberships apply
    session_data = AttendanceSession.objects.filter(session_filters).values_list(
        'id', 
        'routine__teaching_group__sections__memberships__student_id'
    ).distinct()
    
    eligible_map = {sid: set() for sid in student_ids}
    valid_session_ids = set()
    for session_id, sid in session_data:
        eligible_map[sid].add(session_id)
        valid_session_ids.add(session_id)

    present_map = {sid: set() for sid in student_ids}
    if valid_session_ids:
        records_data = AttendanceRecord.objects.filter(
            student_id__in=student_ids,
            session_id__in=valid_session_ids,
            status='PRESENT'
        ).values_list('student_id', 'session_id')

        for sid, session_id in records_data:
            if session_id in eligible_map.get(sid, set()):
                present_map[sid].add(session_id)

    results = {}
    for student in student_list:
        sid = student.id
        total_eligible = len(eligible_map[sid])
        total_present = len(present_map[sid])
        percentage = (total_present / total_eligible * 100) if total_eligible > 0 else 100.0
        
        results[sid] = {
            "student": student,
            "total_eligible": total_eligible,
            "total_present": total_present,
            "total_absent": total_eligible - total_present,
            "percentage": round(percentage, 2)
        }
        
    return results


def get_student_attendance_summary(student, subject=None):
    """
    Returns the total eligible sessions, present sessions, and attendance percentage 
    for a specific student. Optionally filtered by subject.
    """
    return get_bulk_attendance_summaries([student], subject=subject).get(student.id, {
        "student": student,
        "total_eligible": 0,
        "total_present": 0,
        "total_absent": 0,
        "percentage": 100.0
    })


def get_at_risk_students(threshold_percentage=75):
    """
    Identifies all active students whose overall attendance falls below the threshold.
    Returns a list of summary dictionaries.
    """
    students = User.objects.filter(role=User.Role.ALUNO, is_active=True)
    summaries = get_bulk_attendance_summaries(students)
    
    at_risk = []
    for summary in summaries.values():
        if summary['total_eligible'] > 0 and summary['percentage'] < threshold_percentage:
            at_risk.append(summary)

    # Sort by lowest percentage first
    return sorted(at_risk, key=lambda x: x['percentage'])


def get_student_subject_breakdown(student, threshold_percentage=75):
    """
    Per-subject attendance for a student, each row classified with a risk status.

    status is one of: 'good' (>= threshold), 'warning' (>= 50%), 'risk' (< 50%).
    Calculated in bulk to avoid N+1 queries.
    """
    from academics.models import Subject

    active_sections = StudentSectionMembership.objects.filter(
        student=student, is_active=True
    ).values_list('section', flat=True)

    subject_ids = AttendanceSession.objects.filter(
        routine__teaching_group__sections__in=active_sections,
        is_active=False
    ).values_list('routine__subject', flat=True).distinct()

    subjects = Subject.objects.filter(id__in=subject_ids).order_by('code')
    
    session_filters = Q(
        is_active=False,
        routine__teaching_group__sections__in=active_sections
    )
    
    session_data = AttendanceSession.objects.filter(session_filters).values_list(
        'id', 'routine__subject_id'
    ).distinct()
    
    eligible_map = {subj.id: set() for subj in subjects}
    valid_session_ids = set()
    for session_id, subject_id in session_data:
        if subject_id in eligible_map:
            eligible_map[subject_id].add(session_id)
            valid_session_ids.add(session_id)
            
    present_map = {subj.id: set() for subj in subjects}
    if valid_session_ids:
        records_data = AttendanceRecord.objects.filter(
            student=student,
            session_id__in=valid_session_ids,
            status='PRESENT'
        ).values_list('session_id', 'session__routine__subject_id')
        
        for session_id, subject_id in records_data:
            if subject_id in present_map and session_id in eligible_map[subject_id]:
                present_map[subject_id].add(session_id)
                
    breakdown = []
    for subject in subjects:
        total_eligible = len(eligible_map[subject.id])
        total_present = len(present_map[subject.id])
        total_absent = total_eligible - total_present
        pct = (total_present / total_eligible * 100) if total_eligible > 0 else 100.0
        
        if pct >= threshold_percentage:
            status = 'good'
        elif pct >= 50:
            status = 'warning'
        else:
            status = 'risk'
            
        breakdown.append({
            'subject': subject,
            'total_eligible': total_eligible,
            "total_present": total_present,
            "total_absent": total_absent,
            "percentage": round(pct, 2),
            "status": status,
        })
    return breakdown


def get_section_attendance(section, threshold_percentage=75):
    """Section-wise attendance roster (brief §14 reporting).
    """
    memberships = (
        StudentSectionMembership.objects
        .filter(section=section, is_active=True)
        .select_related('student')
    )
    
    students = [m.student for m in memberships]
    summaries = get_bulk_attendance_summaries(students)
    
    rows = []
    for student in students:
        summary = summaries.get(student.id, {
            "student": student,
            "total_eligible": 0,
            "total_present": 0,
            "total_absent": 0,
            "percentage": 100.0
        })
        pct = summary['percentage']
        if summary['total_eligible'] == 0:
            status = 'none'
        elif pct >= threshold_percentage:
            status = 'good'
        elif pct >= 50:
            status = 'warning'
        else:
            status = 'risk'
        summary['status'] = status
        rows.append(summary)

    rows.sort(key=lambda r: (r['student'].get_full_name() or r['student'].username or '').lower())
    return rows
