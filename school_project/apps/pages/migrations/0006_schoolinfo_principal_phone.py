from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("pages", "0005_merge_20260831_0504")]

    operations = [
        migrations.AddField(
            model_name="schoolinfo",
            name="principal_phone",
            field=models.CharField(blank=True, help_text="Phone number printed below the Principal's signature on student results.", max_length=30),
        ),
    ]
