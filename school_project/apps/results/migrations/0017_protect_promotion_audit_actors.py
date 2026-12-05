from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("results", "0016_alter_promotiondecision_session_average")]

    operations = [
        migrations.AlterField(
            model_name="promotionbatch",
            name="created_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_promotion_batches", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name="promotionbatch",
            name="confirmed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="confirmed_promotion_batches", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name="promotiondecision",
            name="decided_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="promotion_decisions_made", to=settings.AUTH_USER_MODEL),
        ),
    ]
