from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("results", "0017_protect_promotion_audit_actors")]

    operations = [
        migrations.CreateModel(
            name="PromotionDecisionAudit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("previous_outcome", models.CharField(blank=True, max_length=24)),
                ("new_outcome", models.CharField(max_length=24)),
                ("previous_destination", models.CharField(blank=True, max_length=40)),
                ("new_destination", models.CharField(blank=True, max_length=40)),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="promotion_override_audits", to=settings.AUTH_USER_MODEL)),
                ("decision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="audit_events", to="results.promotiondecision")),
            ],
            options={"ordering": ["created_at", "pk"]},
        ),
    ]
