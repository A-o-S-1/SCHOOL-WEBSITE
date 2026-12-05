from django.db import migrations


SHARED_SENIOR_SUBJECTS = ["Digital Technology", "Livestock Farming"]


def set_shared_tracks(apps, schema_editor):
    Subject = apps.get_model("academics", "Subject")
    Subject.objects.using(schema_editor.connection.alias).filter(
        level="senior",
        name__in=SHARED_SENIOR_SUBJECTS,
    ).exclude(track="shared").update(track="shared")


def restore_previous_tracks(apps, schema_editor):
    Subject = apps.get_model("academics", "Subject")
    Subject.objects.using(schema_editor.connection.alias).filter(
        level="senior",
        name__in=SHARED_SENIOR_SUBJECTS,
    ).exclude(track="science").update(track="science")


class Migration(migrations.Migration):
    dependencies = [
        ("academics", "0004_correct_phase2_subject_tracks_v2"),
    ]

    operations = [
        migrations.RunPython(set_shared_tracks, restore_previous_tracks),
    ]
