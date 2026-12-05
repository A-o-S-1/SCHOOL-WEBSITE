from django.db import migrations


def correct_catalogue_tracks(apps, schema_editor):
    Subject = apps.get_model("academics", "Subject")
    database = schema_editor.connection.alias

    junior_tracks = [
        "Agricultural Science", "Basic Technology", "Business Studies", "C.C.A",
        "C.R.S", "Catholic Social Teaching", "Digital Technologies",
        "English Studies", "History", "Home Economics", "Intermediate Science",
        "Literature-in-English", "Mathematics", "P.H.E",
        "Citizenship & Social Studies", "Technical Drawing",
    ]
    Subject.objects.using(database).filter(
        level="junior",
        name__in=junior_tracks,
    ).exclude(track="").update(track="")

    unambiguous_science = {
        "Biology": "science",
        "Chemistry": "science",
        "Physics": "science",
        "Geography": "science",
        "Health Science": "science",
    }
    unambiguous_humanities = {
        "Economics": "arts",
        "Government": "arts",
        "Literature": "arts",
        "Commerce": "arts",
        "Financial Accounting": "arts",
        "History": "arts",
        "Marketing": "arts",
    }
    for name, track in {**unambiguous_science, **unambiguous_humanities}.items():
        Subject.objects.using(database).filter(
            name=name,
            level="senior",
        ).exclude(track=track).update(track=track)

    shared_core = [
        "English Studies", "Mathematics", "C.R.S",
        "Citizenship & Heritage Studies", "Catholic Social Teaching",
    ]
    Subject.objects.using(database).filter(
        level="senior",
        name__in=shared_core,
    ).exclude(track="core").update(track="core")


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0003_correct_phase2_subject_tracks"),
    ]

    operations = [
        migrations.RunPython(
            correct_catalogue_tracks,
            migrations.RunPython.noop,
        ),
    ]
