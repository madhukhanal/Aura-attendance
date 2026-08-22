import io
import csv
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from academics.models import DataImportJob, Section, StudentSectionMembership
from academics.import_service import execute_import_transaction

User = get_user_model()

class ImportEngineTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username="admin", role=User.Role.ADMIN)
        
        # Valid CSV
        csv_content = "first_name,last_name,email,section\nAlice,Smith,alice@techspire.edu.np,F255\nBob,Jones,bob@techspire.edu.np,F255\n"
        self.file = SimpleUploadedFile("students.csv", csv_content.encode('utf-8-sig'))
        
        self.job = DataImportJob.objects.create(
            import_type=DataImportJob.ImportType.STUDENT,
            file=self.file,
            mapping_config={
                'first_name': 'first_name',
                'last_name': 'last_name',
                'email': 'email',
                'section': 'section'
            },
            created_by=self.admin
        )

    def test_dry_run_rollback(self):
        # Execute dry run
        valid_count, error_count = execute_import_transaction(self.job, commit=False)
        self.assertEqual(valid_count, 2)
        self.assertEqual(error_count, 0)
        self.assertEqual(self.job.status, DataImportJob.Status.DRY_RUN_COMPLETE)
        
        # Verify it actually rolled back
        self.assertFalse(User.objects.filter(email="alice@techspire.edu.np").exists())
        self.assertFalse(Section.objects.filter(name="F255").exists())

    def test_commit_success(self):
        # Execute commit
        valid_count, error_count = execute_import_transaction(self.job, commit=True)
        self.assertEqual(valid_count, 2)
        self.assertEqual(error_count, 0)
        self.assertEqual(self.job.status, DataImportJob.Status.COMMITTED)
        
        # Verify it persisted
        alice = User.objects.get(email="alice@techspire.edu.np")
        self.assertEqual(alice.first_name, "Alice")
        
        section = Section.objects.get(name="F255")
        membership = StudentSectionMembership.objects.get(student=alice, section=section)
        self.assertTrue(membership.is_active)

    def test_validation_errors_captured(self):
        # Invalid CSV (missing email, duplicate)
        bad_csv = "first_name,email,section\nAlice,,F255\nBob,bob@techspire.edu.np,F255\nBob2,bob@techspire.edu.np,F251\n"
        bad_file = SimpleUploadedFile("bad.csv", bad_csv.encode('utf-8-sig'))
        self.job.file = bad_file
        self.job.save()
        
        valid_count, error_count = execute_import_transaction(self.job, commit=True)
        # Row 2: Missing email
        # Row 3: Valid Bob
        # Row 4: Duplicate Bob email
        
        self.assertEqual(valid_count, 1)
        self.assertEqual(error_count, 2)
        self.assertEqual(self.job.status, DataImportJob.Status.FAILED)
        
        self.assertIn(2, self.job.error_log)
        self.assertIn("required", self.job.error_log[2].lower())
        
        self.assertIn(4, self.job.error_log)
        self.assertIn("already exists", self.job.error_log[4].lower())
