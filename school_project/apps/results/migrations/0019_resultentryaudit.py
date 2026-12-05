from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("results", "0018_promotion_decision_audit"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ResultEntryAudit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("action", models.CharField(choices=[("created", "Created"), ("updated", "Updated")], max_length=10)),
                ("source", models.CharField(choices=[("teacher", "Teacher Portal"), ("admin", "Administrator Portal")], max_length=10)),
                ("previous_ca_score", models.DecimalField(blank=True, decimal_places=1, max_digits=5, null=True)),
                ("previous_exam_score", models.DecimalField(blank=True, decimal_places=1, max_digits=5, null=True)),
                ("new_ca_score", models.DecimalField(decimal_places=1, max_digits=5)),
                ("new_exam_score", models.DecimalField(decimal_places=1, max_digits=5)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="score_entry_audit_events", to=settings.AUTH_USER_MODEL)),
                ("result_entry", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="score_audit_events", to="results.resultentry")),
            ],
            options={"ordering": ["created_at", "pk"]},
        ),
    ]
