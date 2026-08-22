from django.test import TestCase
from django.contrib.auth import get_user_model
from datetime import time
from django.utils import timezone

from academics.models import (
    Section, StudentSectionMembership, TeachingGroup, 
    Routine, Subject, AttendanceSession, AttendanceRecord, TeachingGroupSection
)
from academics.report_service import get_student_attendance_summary, get_at_risk_students

User = get_user_model()

class ReportingEngineTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create(username="teacher", role=User.Role.PROFESSOR)
        self.student = User.objects.create(username="aluno", role=User.Role.ALUNO)

        self.section = Section.objects.create(name="F255")
        StudentSectionMembership.objects.create(student=self.student, section=self.section)
        
        self.subject = Subject.objects.create(code="CS101", name="Intro")
        self.tg = TeachingGroup.objects.create(name="CS101 Combo")
        TeachingGroupSection.objects.create(teaching_group=self.tg, section=self.section)

        now = timezone.localtime()
        self.routine = Routine.objects.create(
            teacher=self.teacher,
            subject=self.subject,
            teaching_group=self.tg,
            weekday=now.isoweekday(),
            start_time=time(0, 0),
            end_time=time(23, 59)
        )

    def test_attendance_percentage_calculation(self):
        # 1. No sessions yet (should be 100%)
        summary = get_student_attendance_summary(self.student)
        self.assertEqual(summary['percentage'], 100.0)
        self.assertEqual(summary['total_eligible'], 0)
        
        # 2. Create one session (Absent)
        session1 = AttendanceSession.objects.create(
            routine=self.routine, teacher=self.teacher, 
            teacher_lat=0, teacher_lon=0, is_active=False
        )
        
        summary = get_student_attendance_summary(self.student)
        self.assertEqual(summary['percentage'], 0.0)
        self.assertEqual(summary['total_absent'], 1)

        # 3. Create second session (Present)
        session2 = AttendanceSession.objects.create(
            routine=self.routine, teacher=self.teacher, 
            teacher_lat=0, teacher_lon=0, is_active=False
        )
        AttendanceRecord.objects.create(
            session=session2, student=self.student, status="PRESENT"
        )
        
        summary = get_student_attendance_summary(self.student)
        self.assertEqual(summary['percentage'], 50.0)
        self.assertEqual(summary['total_eligible'], 2)
        self.assertEqual(summary['total_present'], 1)
        self.assertEqual(summary['total_absent'], 1)

    def test_at_risk_students(self):
        # Create 4 sessions. Present for 1. (25%)
        for _ in range(4):
            AttendanceSession.objects.create(
                routine=self.routine, teacher=self.teacher, 
                teacher_lat=0, teacher_lon=0, is_active=False
            )
            
        session = AttendanceSession.objects.first()
        AttendanceRecord.objects.create(
            session=session, student=self.student, status="PRESENT"
        )
        
        # Risk threshold 75%
        at_risk = get_at_risk_students(75)
        self.assertEqual(len(at_risk), 1)
        self.assertEqual(at_risk[0]['student'], self.student)
        self.assertEqual(at_risk[0]['percentage'], 25.0)
        
        # Risk threshold 20% (Student is 25%, so shouldn't appear)
        at_risk_strict = get_at_risk_students(20)
        self.assertEqual(len(at_risk_strict), 0)
