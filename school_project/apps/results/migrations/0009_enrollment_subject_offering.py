import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0002_phase2_subject_catalogue"),
        ("results", "0008_strict_reconciliation_resolution"),
    ]

    operations = [
        migrations.CreateModel(
            name="EnrollmentSubjectOffering",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(choices=[("offered", "Offered"), ("not_offered", "Not Offered")], default="offered", max_length=12)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("enrollment", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="subject_offerings", to="results.studentenrollment")),
                ("subject", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="enrollment_offerings", to="academics.subject")),
            ],
            options={
                "ordering": ["subject__level", "subject__track", "subject__name"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("enrollment", "subject"),
                        name="unique_subject_offering_per_enrollment",
                    ),
                ],
            },
        ),
    ]
