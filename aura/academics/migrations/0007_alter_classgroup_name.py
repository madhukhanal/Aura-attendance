from django.db import migrations, models


class Migration(migrations.Migration):
    """English-label sweep follow-up.

    The Portuguese→English UI pass changed ClassGroup.name's help_text
    ("Ex.: Turma A / 2026.1" → "Ex.: Class A / 2026.1"). Django tracks
    help_text in migration state, so this AlterField records that change.
    It alters metadata only — no column, index or data is affected — so it is
    safe against the existing db.sqlite3.
    """

    dependencies = [
        ('academics', '0006_alter_weekday_labels_english'),
    ]

    operations = [
        migrations.AlterField(
            model_name='classgroup',
            name='name',
            field=models.CharField(help_text='Ex.: Class A / 2026.1', max_length=80),
        ),
    ]
