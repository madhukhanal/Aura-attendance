"""
Final-integration test suite.

Covers the behaviour added while wiring AURA together end to end, without
weakening any server-side security:

  * The login page renders even when no Google ``SocialApp`` is configured
    (integration §1 — the allauth ``provider_login_url`` crash).
  * ``Subject.professors`` optional many-to-many (academic-structure prompt):
    a subject needs only a code and a name, may carry zero, one or many
    professors, and that association never feeds attendance eligibility.
  * "Today's classes" panels on both dashboards, and the ``_class_row`` status
    helper (upcoming / live / finished).
  * Server-authoritative eligibility for a combined lecture (F251+F252+F253)
    versus a single-section practical (F251 only) — the prompt's E2E scenario.
  * CSV routine import "smart-merge": rows that differ only by section extend
    one routine's teaching group, while a genuine double-booking still errors.

These tests are written to run against the existing backend as-is; they add no
migrations and create no production data.
"""
from datetime import time
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.forms import AdminSubjectForm
from academics.import_service import execute_import_transaction
from academics.models import (
    DataImportJob, Routine, Section, StudentSectionMembership,
    Subject, TeachingGroup, TeachingGroupSection,
)
from academics.services import get_eligible_students
from academics.views import _class_row

User = get_user_model()


# ===========================================================================
# Integration §1 — login renders without a configured Google SocialApp
# ===========================================================================
class LoginPageRendersWithoutGoogleTests(TestCase):
    """`/login/` must always render. With no Google SocialApp configured the
    "Continue with Google" button is shown disabled with an explanation — the
    page never 500s on ``provider_login_url``."""

    def test_login_page_renders_and_flags_google_unconfigured(self):
        resp = self.client.get(reverse("login"))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "registration/login.html")
        # The context processor reports Google as not configured...
        self.assertFalse(resp.context["google_login_configured"])
        # ...and the template shows the explanatory, non-crashing message.
        self.assertContains(resp, "Google sign-in is not configured")

    def test_login_page_still_offers_local_login(self):
        resp = self.client.get(reverse("login"))
        # Username/password fields from the local auth form are present.
        self.assertContains(resp, 'name="username"')
        self.assertContains(resp, 'name="password"')


# ===========================================================================
# Academic structure — optional Subject.professors many-to-many
# ===========================================================================
class SubjectProfessorsM2MTests(TestCase):
    def setUp(self):
        self.prof1 = User.objects.create(username="prof1", role=User.Role.PROFESSOR)
        self.prof2 = User.objects.create(username="prof2", role=User.Role.PROFESSOR)

    def test_subject_valid_with_only_code_and_name(self):
        # A subject must NOT require a professor — code + name is enough.
        form = AdminSubjectForm(data={"code": "CS300", "name": "Algorithms"})
        self.assertTrue(form.is_valid(), form.errors.as_json())
        subject = form.save()
        self.assertEqual(subject.professors.count(), 0)
        self.assertIsNone(subject.professor_id)  # legacy FK stays empty too

    def test_subject_can_carry_many_professors(self):
        form = AdminSubjectForm(data={
            "code": "CS301", "name": "Databases",
            "professors": [self.prof1.pk, self.prof2.pk],
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        subject = form.save()
        self.assertEqual(set(subject.professors.all()), {self.prof1, self.prof2})

    def test_professors_field_is_optional_on_edit(self):
        subject = Subject.objects.create(code="CS302", name="OS")
        subject.professors.add(self.prof1)
        # Re-saving via the form with no professors clears the association
        # (the field is optional, not required).
        form = AdminSubjectForm(data={"code": "CS302", "name": "OS"}, instance=subject)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        form.save()
        subject.refresh_from_db()
        self.assertEqual(subject.professors.count(), 0)

    def test_professors_m2m_does_not_affect_eligibility(self):
        # Attendance eligibility is driven by the routine's teaching group,
        # never by Subject.professors. Prove it: associate the subject with a
        # professor who does NOT teach the routine, and confirm eligibility is
        # unchanged.
        teacher = User.objects.create(username="realteacher", role=User.Role.PROFESSOR)
        student = User.objects.create(username="stud", role=User.Role.ALUNO)
        section = Section.objects.create(name="F260")
        StudentSectionMembership.objects.create(student=student, section=section)

        subject = Subject.objects.create(code="CS303", name="Networks")
        subject.professors.add(self.prof1, self.prof2)  # unrelated to the routine

        group = TeachingGroup.objects.create(name="CS303 Lecture")
        TeachingGroupSection.objects.create(teaching_group=group, section=section)
        routine = Routine.objects.create(
            teacher=teacher, subject=subject, teaching_group=group,
            weekday=timezone.localdate().isoweekday(),
            start_time=time(0, 0), end_time=time(23, 59, 59),
        )

        eligible = get_eligible_students(routine)
        self.assertIn(student, eligible)
        # The subject's associated professors are not students and never appear.
        self.assertNotIn(self.prof1, eligible)


# ===========================================================================
# Dashboards — "Today's classes" status helper + context
# ===========================================================================
class ClassStatusHelperTests(TestCase):
    """Unit-test the presentation-only status helper directly so it is not
    timing-fragile."""

    def _routine(self, start, end):
        return SimpleNamespace(start_time=start, end_time=end)

    def test_live_when_now_within_window(self):
        row = _class_row(self._routine(time(8, 0), time(10, 0)), time(9, 0))
        self.assertEqual(row["status"], "live")

    def test_upcoming_before_start(self):
        row = _class_row(self._routine(time(8, 0), time(10, 0)), time(7, 0))
        self.assertEqual(row["status"], "upcoming")

    def test_finished_after_end(self):
        row = _class_row(self._routine(time(8, 0), time(10, 0)), time(11, 0))
        self.assertEqual(row["status"], "finished")


class TodayClassesDashboardTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create(username="teach", role=User.Role.PROFESSOR)
        self.student = User.objects.create(username="learn", role=User.Role.ALUNO)
        self.section = Section.objects.create(name="F261")
        StudentSectionMembership.objects.create(student=self.student, section=self.section)

        self.subject = Subject.objects.create(code="CS400", name="Compilers")
        self.group = TeachingGroup.objects.create(name="CS400 Lecture")
        TeachingGroupSection.objects.create(teaching_group=self.group, section=self.section)

        # All-day routine for today so it is always "live" while the test runs.
        self.routine = Routine.objects.create(
            teacher=self.teacher, subject=self.subject, teaching_group=self.group,
            weekday=timezone.localdate().isoweekday(),
            start_time=time(0, 0), end_time=time(23, 59, 59),
        )

    def test_professor_dashboard_lists_todays_live_class(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("professor_overview"))
        self.assertEqual(resp.status_code, 200)
        rows = resp.context["today_classes"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["routine"], self.routine)
        self.assertEqual(rows[0]["status"], "live")

    def test_student_dashboard_lists_todays_class_for_their_section(self):
        self.client.force_login(self.student)
        resp = self.client.get(reverse("aluno_overview"))
        self.assertEqual(resp.status_code, 200)
        rows = resp.context["today_classes"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["routine"], self.routine)

    def test_student_not_in_section_sees_no_class(self):
        outsider = User.objects.create(username="outsider", role=User.Role.ALUNO)
        self.client.force_login(outsider)
        resp = self.client.get(reverse("aluno_overview"))
        self.assertEqual(list(resp.context["today_classes"]), [])


# ===========================================================================
# Eligibility — combined lecture vs single-section practical (E2E scenario)
# ===========================================================================
class EligibilityScenarioTests(TestCase):
    """Prompt E2E: Professor A teaches CS101 as a combined lecture for
    F251+F252+F253, and a practical for F251 only. Eligibility must follow the
    teaching group's sections exactly."""

    def setUp(self):
        self.profA = User.objects.create(username="profA", role=User.Role.PROFESSOR)

        self.f251 = Section.objects.create(name="F251")
        self.f252 = Section.objects.create(name="F252")
        self.f253 = Section.objects.create(name="F253")
        self.f257 = Section.objects.create(name="F257")

        self.s251 = User.objects.create(username="s251", role=User.Role.ALUNO)
        self.s252 = User.objects.create(username="s252", role=User.Role.ALUNO)
        self.s253 = User.objects.create(username="s253", role=User.Role.ALUNO)
        self.s257 = User.objects.create(username="s257", role=User.Role.ALUNO)
        StudentSectionMembership.objects.create(student=self.s251, section=self.f251)
        StudentSectionMembership.objects.create(student=self.s252, section=self.f252)
        StudentSectionMembership.objects.create(student=self.s253, section=self.f253)
        StudentSectionMembership.objects.create(student=self.s257, section=self.f257)

        self.subject = Subject.objects.create(code="CS101", name="Intro to CS")
        weekday = timezone.localdate().isoweekday()

        # Combined lecture group: F251 + F252 + F253 at 08:00.
        self.lecture_group = TeachingGroup.objects.create(name="CS101 Lecture")
        for sec in (self.f251, self.f252, self.f253):
            TeachingGroupSection.objects.create(teaching_group=self.lecture_group, section=sec)
        self.lecture = Routine.objects.create(
            teacher=self.profA, subject=self.subject, teaching_group=self.lecture_group,
            weekday=weekday, start_time=time(8, 0), end_time=time(9, 0),
        )

        # Practical group: F251 only at 09:00.
        self.practical_group = TeachingGroup.objects.create(name="CS101 Practical")
        TeachingGroupSection.objects.create(teaching_group=self.practical_group, section=self.f251)
        self.practical = Routine.objects.create(
            teacher=self.profA, subject=self.subject, teaching_group=self.practical_group,
            weekday=weekday, start_time=time(9, 0), end_time=time(10, 0),
        )

    def test_lecture_eligibility_spans_three_sections(self):
        eligible = get_eligible_students(self.lecture)
        self.assertIn(self.s251, eligible)
        self.assertIn(self.s252, eligible)
        self.assertIn(self.s253, eligible)
        self.assertNotIn(self.s257, eligible)

    def test_practical_eligibility_is_single_section(self):
        eligible = get_eligible_students(self.practical)
        self.assertIn(self.s251, eligible)
        self.assertNotIn(self.s252, eligible)
        self.assertNotIn(self.s253, eligible)
        self.assertNotIn(self.s257, eligible)


# ===========================================================================
# CSV import — routine smart-merge
# ===========================================================================
class RoutineImportSmartMergeTests(TestCase):
    ROUTINE_MAPPING = {
        "teacher_email": "teacher_email",
        "subject_code": "subject_code",
        "teaching_group": "teaching_group",
        "sections": "sections",
        "weekday": "weekday",
        "start_time": "start_time",
        "end_time": "end_time",
    }

    def setUp(self):
        self.admin = User.objects.create(username="admin", role=User.Role.ADMIN)
        self.profA = User.objects.create(
            username="profA", email="profa@techspire.edu.np", role=User.Role.PROFESSOR
        )

    def _import(self, csv_content):
        f = SimpleUploadedFile("routines.csv", csv_content.encode("utf-8"))
        job = DataImportJob.objects.create(
            import_type=DataImportJob.ImportType.ROUTINE,
            file=f,
            mapping_config=self.ROUTINE_MAPPING,
            created_by=self.admin,
        )
        valid_count, error_count = execute_import_transaction(job, commit=True)
        job.refresh_from_db()
        return valid_count, error_count, job

    def test_rows_differing_only_by_section_merge_into_one_routine(self):
        csv_content = (
            "teacher_email,subject_code,teaching_group,sections,weekday,start_time,end_time\n"
            "profa@techspire.edu.np,CS101,CS101 Lecture,F251,3,08:00,09:00\n"
            "profa@techspire.edu.np,CS101,CS101 Lecture,F252,3,08:00,09:00\n"
            "profa@techspire.edu.np,CS101,CS101 Lecture,F253,3,08:00,09:00\n"
        )
        valid_count, error_count, job = self._import(csv_content)

        self.assertEqual(error_count, 0, job.error_log)
        self.assertEqual(valid_count, 3)
        # One routine, one teaching group spanning all three sections.
        self.assertEqual(Routine.objects.filter(teacher=self.profA).count(), 1)
        routine = Routine.objects.get(teacher=self.profA)
        self.assertEqual(
            set(routine.teaching_group.sections.values_list("name", flat=True)),
            {"F251", "F252", "F253"},
        )

    def test_same_timeslot_different_subject_is_a_conflict(self):
        csv_content = (
            "teacher_email,subject_code,teaching_group,sections,weekday,start_time,end_time\n"
            "profa@techspire.edu.np,CS101,CS101 Lecture,F251,3,08:00,09:00\n"
            "profa@techspire.edu.np,CS201,CS201 Lecture,F251,3,08:00,09:00\n"
        )
        valid_count, error_count, job = self._import(csv_content)

        self.assertEqual(valid_count, 1)
        self.assertEqual(error_count, 1)
        # Only the first routine was created; the double-booking was rejected.
        self.assertEqual(Routine.objects.filter(teacher=self.profA).count(), 1)
        # error_log is a JSONField, so its row-number keys come back as strings
        # after reload — assert on the recorded message rather than the key type.
        messages = " ".join(str(v).lower() for v in job.error_log.values())
        self.assertIn("already occupied", messages)

    def test_distinct_timeslots_create_separate_routines(self):
        # The lecture (08:00) and practical (09:00) are different classes and
        # must NOT be merged just because they share a teacher and weekday.
        csv_content = (
            "teacher_email,subject_code,teaching_group,sections,weekday,start_time,end_time\n"
            "profa@techspire.edu.np,CS101,CS101 Lecture,F251,3,08:00,09:00\n"
            "profa@techspire.edu.np,CS101,CS101 Practical,F251,3,09:00,10:00\n"
        )
        valid_count, error_count, job = self._import(csv_content)

        self.assertEqual(error_count, 0, job.error_log)
        self.assertEqual(Routine.objects.filter(teacher=self.profA).count(), 2)
