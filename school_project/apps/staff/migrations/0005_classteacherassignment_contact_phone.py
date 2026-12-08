from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("staff", "0004_adminscoreassignment")]

    operations = [
        migrations.AddField(
            model_name="classteacherassignment",
            name="contact_phone",
            field=models.CharField(blank=True, help_text="Phone number printed on this class's student result sheets.", max_length=30),
        ),
    ]
