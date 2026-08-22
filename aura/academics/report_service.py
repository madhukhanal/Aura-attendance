from django.db.models import Count, Q
from django.contrib.auth import get_user_model
from academics.models import AttendanceSession, AttendanceRecord, StudentSectionMembership

User = get_user_model()

def get_student_attendance_summary(student, subject=None):
    """
    Returns the total eligible sessions, present sessions, and attendance percentage 
    for a specific student. Optionally filtered by subject.
    """
    # 1. Find all sections the student is active in
    active_sections = StudentSectionMembership.objects.filter(
        student=student, is_active=True
    ).values_list('section', flat=True)

    # 2. Find all AttendanceSessions linked to Routines that include those sections
    sessions_query = AttendanceSession.objects.filter(
        routine__teaching_group__sections__in=active_sections,
        is_active=False # Only count completed sessions
    ).distinct()

    if subject:
        sessions_query = sessions_query.filter(routine__subject=subject)

    total_eligible = sessions_query.count()

    # 3. Find how many of those sessions the student was PRESENT
    total_present = AttendanceRecord.objects.filter(
        student=student,
        session__in=sessions_query,
        status="PRESENT"
    ).count()

    percentage = (total_present / total_eligible * 100) if total_eligible > 0 else 100.0

    return {
        "student": student,
        "total_eligible": total_eligible,
        "total_present": total_present,
        "total_absent": total_eligible - total_present,
        "percentage": round(percentage, 2)
    }

def get_at_risk_students(threshold_percentage=75):
    """
    Identifies all active students whose overall attendance falls below the threshold.
    Returns a list of summary dictionaries.
    """
    students = User.objects.filter(role=User.Role.ALUNO, is_active=True)
    at_risk = []
    
    for student in students:
        summary = get_student_attendance_summary(student)
        # Only consider students who have had at least one session
        if summary['total_eligible'] > 0 and summary['percentage'] < threshold_percentage:
            at_risk.append(summary)
            
    # Sort by lowest percentage first
    return sorted(at_risk, key=lambda x: x['percentage'])
