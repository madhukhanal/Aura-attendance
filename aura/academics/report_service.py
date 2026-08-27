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


def get_student_subject_breakdown(student, threshold_percentage=75):
    """
    Per-subject attendance for a student, each row classified with a risk status.

    status is one of: 'good' (>= threshold), 'warning' (>= 50%), 'risk' (< 50%).
    Reuses get_student_attendance_summary so the counting logic stays in one place.
    """
    from academics.models import Subject

    active_sections = StudentSectionMembership.objects.filter(
        student=student, is_active=True
    ).values_list('section', flat=True)

    subject_ids = AttendanceSession.objects.filter(
        routine__teaching_group__sections__in=active_sections,
        is_active=False
    ).values_list('routine__subject', flat=True).distinct()

    breakdown = []
    for subject in Subject.objects.filter(id__in=subject_ids).order_by('code'):
        summary = get_student_attendance_summary(student, subject=subject)
        pct = summary['percentage']
        if pct >= threshold_percentage:
            status = 'good'
        elif pct >= 50:
            status = 'warning'
        else:
            status = 'risk'
        breakdown.append({
            'subject': subject,
            'total_eligible': summary['total_eligible'],
            'total_present': summary['total_present'],
            'total_absent': summary['total_absent'],
            'percentage': pct,
            'status': status,
        })
    return breakdown


def get_section_attendance(section, threshold_percentage=75):
    """Section-wise attendance roster (brief §14 reporting).

    Returns one summary row per ACTIVE student in ``section``, each carrying the
    same fields as get_student_attendance_summary plus a ``status`` flag so the
    template can colour it. status is one of:
      'good'    — at or above the threshold
      'warning' — 50%..threshold
      'risk'    — below 50%
      'none'    — the student has no completed sessions yet (nothing to judge)

    Rows are sorted by student name so the output reads like a class roster.
    Counting is delegated to get_student_attendance_summary so section, subject
    and overall reports can never disagree on the numbers.
    """
    memberships = (
        StudentSectionMembership.objects
        .filter(section=section, is_active=True)
        .select_related('student')
    )

    rows = []
    for membership in memberships:
        summary = get_student_attendance_summary(membership.student)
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
