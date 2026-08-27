from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import time
from academics.models import Section, Subject, TeachingGroup, Routine, StudentSectionMembership

User = get_user_model()

class Command(BaseCommand):
    help = 'Seeds the database with fictional demo data for AURA demonstration.'

    def handle(self, *args, **kwargs):
        self.stdout.write("Starting to seed demo data...")

        # Create Admin
        admin_user, created = User.objects.get_or_create(
            username='admin',
            email='admin@example.edu',
            defaults={
                'first_name': 'Admin',
                'last_name': 'Demo',
                'role': User.Role.ADMIN,
                'is_staff': True,
                'is_superuser': True
            }
        )
        if created:
            admin_user.set_password('demo123')
            admin_user.save()
            self.stdout.write(self.style.SUCCESS('Created Admin user: admin@example.edu'))

        # Create Teacher
        teacher_user, created = User.objects.get_or_create(
            username='teacher',
            email='teacher@example.edu',
            defaults={
                'first_name': 'Teacher',
                'last_name': 'Demo',
                'role': User.Role.PROFESSOR
            }
        )
        if created:
            teacher_user.set_password('demo123')
            teacher_user.save()
            self.stdout.write(self.style.SUCCESS('Created Teacher user: teacher@example.edu'))

        # Create Students
        student1, created1 = User.objects.get_or_create(
            username='student1',
            email='student1@example.edu',
            defaults={'first_name': 'Student', 'last_name': 'One', 'role': User.Role.ALUNO}
        )
        if created1:
            student1.set_password('demo123')
            student1.save()

        student2, created2 = User.objects.get_or_create(
            username='student2',
            email='student2@example.edu',
            defaults={'first_name': 'Student', 'last_name': 'Two', 'role': User.Role.ALUNO}
        )
        if created2:
            student2.set_password('demo123')
            student2.save()
            self.stdout.write(self.style.SUCCESS('Created Students: student1@example.edu, student2@example.edu'))

        # Create Sections
        section_f251, _ = Section.objects.get_or_create(name="F251")
        section_f255, _ = Section.objects.get_or_create(name="F255")
        section_f257, _ = Section.objects.get_or_create(name="F257")
        self.stdout.write(self.style.SUCCESS('Created Sections: F251, F255, F257'))

        # Enroll Students
        StudentSectionMembership.objects.get_or_create(student=student1, section=section_f251, defaults={'is_active': True})
        StudentSectionMembership.objects.get_or_create(student=student2, section=section_f255, defaults={'is_active': True})
        self.stdout.write(self.style.SUCCESS('Enrolled student1 in F251, student2 in F255'))

        # Create Subjects
        ds_subject, _ = Subject.objects.get_or_create(code="CS201", defaults={'name': "Data Structures"})
        db_subject, _ = Subject.objects.get_or_create(code="CS301", defaults={'name': "Database Systems"})
        self.stdout.write(self.style.SUCCESS('Created Subjects: Data Structures, Database Systems'))

        # Create Teaching Group
        group, _ = TeachingGroup.objects.get_or_create(name="Combined Lecture F251 + F255")
        group.sections.add(section_f251, section_f255)
        self.stdout.write(self.style.SUCCESS('Created Teaching Group: Combined Lecture F251 + F255'))

        # Create Routine (Today)
        today = timezone.localtime().date()
        current_weekday = today.weekday() # 0 = Monday, 6 = Sunday

        routine, created = Routine.objects.get_or_create(
            teacher=teacher_user,
            subject=ds_subject,
            teaching_group=group,
            weekday=current_weekday,
            defaults={
                'start_time': time(8, 0), # 08:00 AM
                'end_time': time(23, 59)  # Active all day for demo purposes
            }
        )
        
        if created:
            self.stdout.write(self.style.SUCCESS(f'Created Routine for today (weekday {current_weekday}) with Data Structures'))

        self.stdout.write(self.style.SUCCESS("Demo data seeding completed successfully!"))
