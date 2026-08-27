"""Add manual-attendance audit fields to ``AttendanceRecord`` (brief §14).

Additive only. Adds three columns — ``method``, ``marked_by`` and ``reason`` —
and leaves every existing table, column, row and migration untouched, so it is
safe against the existing db.sqlite3 (no data is altered or deleted).

* ``method`` defaults to ``'QR'`` so every pre-existing record (and every future
  student self-check-in) is correctly classified as a QR scan with no backfill.
* ``marked_by`` is nullable and set only for MANUAL records (the admin/teacher
  who recorded it); ``on_delete=SET_NULL`` preserves the record if that user is
  later removed.
* ``reason`` is an optional justification for a manual entry.

The three ``AddField`` operations mirror ``AttendanceRecord`` in models.py exactly
(same choices, defaults, help_text, null/blank and relation) so that
``python manage.py makemigrations --check`` reports no outstanding changes.
"""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0008_subject_professors'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='attendancerecord',
            name='method',
            field=models.CharField(
                choices=[('QR', 'QR Scan'), ('MANUAL', 'Manual')],
                default='QR',
                help_text='How this record was created: student QR scan or manual entry.',
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='attendancerecord',
            name='marked_by',
            field=models.ForeignKey(
                blank=True,
                help_text='For MANUAL records: the admin/teacher who recorded it.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='manual_attendance_marks',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='attendancerecord',
            name='reason',
            field=models.TextField(
                blank=True,
                default='',
                help_text='Optional justification for a manual attendance entry.',
            ),
        ),
    ]
