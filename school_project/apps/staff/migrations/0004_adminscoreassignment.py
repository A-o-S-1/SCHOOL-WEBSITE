from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


def create_score_entry_admin_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    content_type, _ = ContentType.objects.using(schema_editor.connection.alias).get_or_create(
        app_label="staff", model="adminscoreassignment"
    )
    permission, _ = Permission.objects.using(schema_editor.connection.alias).get_or_create(
        content_type=content_type, codename="manage_admin_score_assignments",
        defaults={"name": "Can self-assign subjects and enter scores as an administrator"},
    )
    group, _ = Group.objects.using(schema_editor.connection.alias).get_or_create(
        name="Score Entry Administrators"
    )
    group.permissions.add(permission)


def remove_score_entry_admin_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.using(schema_editor.connection.alias).filter(
        name="Score Entry Administrators"
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("academics", "0006_alter_subject_track"),
        ("results", "0018_promotion_decision_audit"),
        ("staff", "0003_remove_classteacherassignment_unique_class_teacher_per_session_class_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="AdminScoreAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("academic_session", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="admin_score_assignments", to="results.academicsession")),
                ("classroom", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="admin_score_assignments", to="results.classroom")),
                ("subject", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="admin_score_assignments", to="academics.subject")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="admin_score_assignments", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["academic_session__start_date", "classroom__order", "classroom__name", "subject__name"],
                "permissions": [("manage_admin_score_assignments", "Can self-assign subjects and enter scores as an administrator")],
            },
        ),
        migrations.AddConstraint(
            model_name="adminscoreassignment",
            constraint=models.UniqueConstraint(condition=Q(is_active=True), fields=("user", "academic_session", "classroom", "subject"), name="unique_active_admin_score_assignment"),
        ),
        migrations.RunPython(create_score_entry_admin_group, remove_score_entry_admin_group),
    ]
