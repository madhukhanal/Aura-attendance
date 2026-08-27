"""Add the official student ID to ``StudentProfile``.

Additive, metadata-only for existing rows: ``student_id`` defaults to ``''`` so
every existing (and future) profile is valid with no backfill. The value is set
by the admin / data import and rendered READ-ONLY in the student portal.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0004_alter_user_role'),
    ]

    operations = [
        migrations.AddField(
            model_name='studentprofile',
            name='student_id',
            field=models.CharField(blank=True, default='', max_length=30),
        ),
    ]
