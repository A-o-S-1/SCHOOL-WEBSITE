from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("results", "0023_verification_audit_and_publication_guards"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="termresult",
            options={
                "ordering": ["-term__session__start_date", "position_in_class"],
                "permissions": [
                    (
                        "approve_term_results",
                        "Can approve, publish, and unpublish term results",
                    ),
                ],
            },
        ),
    ]
