from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("results", "0014_merge_phase3_branches")]

    operations = [
        migrations.AlterField(
            model_name="studentenrollment",
            name="enrollment_type",
            field=models.CharField(
                choices=[
                    ("new", "New admission"),
                    ("returning", "Returning student"),
                    ("promoted", "Promoted"),
                    ("repeating", "Repeating student"),
                    ("manual", "Manual placement"),
                    ("imported", "Workbook import"),
                ],
                default="new",
                max_length=12,
            ),
        ),
    ]
