from django.db import migrations, models


class Migration(migrations.Migration):
    """English-label sweep follow-up.

    The ALUNO role's human-readable label was changed from "Aluno" to
    "Student". Django stores choices (including their labels) in migration
    state, so this AlterField records the new label. It is a metadata-only
    change — the stored value is still "ALUNO" — so existing rows and the
    db.sqlite3 schema are untouched.
    """

    dependencies = [
        ('users', '0003_allowednetwork_systemsetting'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='role',
            field=models.CharField(
                choices=[('ADMIN', 'Admin'), ('PROFESSOR', 'Professor'), ('ALUNO', 'Student')],
                default='ALUNO',
                max_length=20,
            ),
        ),
    ]
