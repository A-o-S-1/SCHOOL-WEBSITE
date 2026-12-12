from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("results", "0030_allow_published_score_corrections_and_ranking_repairs")]

    operations = [
        migrations.AddField(
            model_name="academicsession",
            name="ss3_ranking_mode",
            field=models.CharField(
                choices=[
                    ("combined", "Combined SS3 — rank all SS3 students together"),
                    ("separate", "Separate SS3 arms — use normal classroom rankings"),
                ],
                default="combined",
                help_text=(
                    "Controls SS3 ranking for this academic session. Combined is the default; "
                    "select Separate SS3 arms only when SS3 has been split into distinct arms."
                ),
                max_length=12,
            ),
        ),
    ]
