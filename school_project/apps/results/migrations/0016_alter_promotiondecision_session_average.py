from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("results", "0015_studentenrollment_repeating_type")]

    operations = [
        migrations.AlterField(
            model_name="promotiondecision",
            name="session_average",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True),
        ),
    ]
