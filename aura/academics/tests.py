from django.test import TestCase
from django.contrib.auth import get_user_model
from django.db.utils import IntegrityError
from datetime import time
from .models import (
    Section, StudentSectionMembership, TeachingGroup, 
    Routine, Subject, ClassGroup, Schedule
)

User = get_user_model()

class AcademicCoreTests(TestCase):
    def setUp(self):
        self.aluno1 = User.objects.create(username="aluno1", role=User.Role.ALUNO)
        self.aluno2 = User.objects.create(username="aluno2", role=User.Role.ALUNO)
        self.prof1 = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        
        self.section_a = Section.objects.create(name="F255")
        self.section_b = Section.objects.create(name="F251")

    def test_section_creation(self):
        self.assertEqual(Section.objects.count(), 2)

    def test_student_section_assignment(self):
        mem1 = StudentSectionMembership.objects.create(student=self.aluno1, section=self.section_a)
        self.assertTrue(mem1.is_active)
        self.assertEqual(self.aluno1.section_memberships.count(), 1)

    def test_changing_student_section_preserves_history(self):
        # Assign to first section
        mem1 = StudentSectionMembership.objects.create(student=self.aluno1, section=self.section_a)
        self.assertTrue(mem1.is_active)

        # Reassign to second section
        mem2 = StudentSectionMembership.objects.create(student=self.aluno1, section=self.section_b)
        
        # Reload mem1
        mem1.refresh_from_db()

        self.assertFalse(mem1.is_active)
        self.assertTrue(mem2.is_active)
        self.assertEqual(self.aluno1.section_memberships.count(), 2)

    def test_teaching_group_with_multiple_sections(self):
        tg = TeachingGroup.objects.create(name="Combined Lecture")
        tg.sections.add(self.section_a, self.section_b)

        self.assertEqual(tg.sections.count(), 2)
        self.assertIn(self.section_a, tg.sections.all())
        self.assertIn(self.section_b, tg.sections.all())

    def test_routine_creation(self):
        subject = Subject.objects.create(code="CS101", name="Intro to CS", professor=None)
        tg = TeachingGroup.objects.create(name="CS101 Lecture")
        
        routine = Routine.objects.create(
            teacher=self.prof1,
            subject=subject,
            teaching_group=tg,
            weekday=1,
            start_time=time(10, 0),
            end_time=time(12, 0)
        )
        self.assertTrue(routine.is_active)
        self.assertEqual(routine.teacher, self.prof1)

    def test_existing_models_compatibility(self):
        # Test creating old models to ensure nothing broke
        subject = Subject.objects.create(code="CS102", name="Old Subject", professor=self.prof1)
        cg = ClassGroup.objects.create(subject=subject, name="Old CG", professor=self.prof1)
        sched = Schedule.objects.create(class_group=cg, weekday=2, start_time=time(14,0), end_time=time(16,0))
        
        self.assertEqual(ClassGroup.objects.count(), 1)
        self.assertEqual(sched.class_group, cg)
