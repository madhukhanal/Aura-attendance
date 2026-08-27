"""Add the optional ``Subject.professors`` many-to-many field.

Additive only. This creates a new join table (``academics_subject_professors``)
and leaves every existing table, column, row and migration untouched — no data
is altered or deleted, so it is safe against the existing db.sqlite3.

The field is ``blank=True`` and purely informational: the attendance pipeline
continues to rely solely on ``Routine.teacher`` for eligibility and check-in.

The ``AddField`` below mirrors ``Subject.professors`` in models.py exactly
(same ``to``, ``related_name``, ``limit_choices_to`` and ``blank``) so that
``python manage.py makemigrations --check`` reports no outstanding changes.
"""
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0007_alter_classgroup_name'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='subject',
            name='professors',
            field=models.ManyToManyField(blank=True, limit_choices_to={'role': 'PROFESSOR'}, related_name='teaching_subjects', to=settings.AUTH_USER_MODEL),
        ),
    ]
