"""Student portal — additive schema for the semester label and leave requests.

Hand-authored to exactly mirror the model changes in ``academics/models.py`` so
that ``python manage.py makemigrations --check`` reports no outstanding changes.

Additive only — no existing table, column or row is altered or removed, so it is
safe against the current ``db.sqlite3``:

* ``Section.semester`` — optional, display-only academic term label. Defaults to
  ``''`` so every existing section keeps working with no backfill.
* ``LeaveRequest`` — a brand-new, standalone table. It has no bearing on the
  attendance engine: it references ``User`` (the submitting student) and,
  optionally, a ``Subject`` (NULL = "all subjects"). Deleting a subject or the
  reviewer sets the FK NULL rather than cascading, so history is preserved.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0009_attendancerecord_manual_fields'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='section',
            name='semester',
            field=models.CharField(blank=True, default='', help_text='Ex.: Semester 4', max_length=50),
        ),
        migrations.CreateModel(
            name='LeaveRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reason_type', models.CharField(choices=[('SICK', 'Sick Leave'), ('MEDICAL', 'Medical Appointment'), ('FAMILY', 'Family / Personal Emergency'), ('PERSONAL', 'Personal Leave'), ('ACADEMIC', 'Academic / Official'), ('OTHER', 'Other')], default='SICK', max_length=20)),
                ('num_days', models.PositiveIntegerField(default=1)),
                ('start_date', models.DateField()),
                ('end_date', models.DateField()),
                ('description', models.TextField(blank=True, default='')),
                ('attachment', models.FileField(blank=True, null=True, upload_to='leave_attachments/')),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')], default='PENDING', max_length=20)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('student', models.ForeignKey(limit_choices_to={'role': 'ALUNO'}, on_delete=django.db.models.deletion.CASCADE, related_name='leave_requests', to=settings.AUTH_USER_MODEL)),
                ('subject', models.ForeignKey(blank=True, help_text='Leave blank for all subjects.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='leave_requests', to='academics.subject')),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reviewed_leave_requests', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-created_at',),
            },
        ),
    ]
