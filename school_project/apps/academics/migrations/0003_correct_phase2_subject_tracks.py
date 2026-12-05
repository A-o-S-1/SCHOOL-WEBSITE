from django.db import migrations


JUNIOR_NAMES = [
    "Agricultural Science", "Basic Technology", "Business Studies", "C.C.A",
    "C.R.S", "Catholic Social Teaching", "Digital Technologies",
    "English Studies", "History", "Home Economics", "Intermediate Science",
    "Literature-in-English", "Mathematics", "P.H.E",
    "Citizenship & Social Studies", "Technical Drawing",
]

SCIENCE_TRACKS = {
    "English Studies": "core",
    "Mathematics": "core",
    "Biology": "science",
    "Chemistry": "science",
    "Physics": "science",
    "Agricultural Science": "science",
    "Digital Technology": "science",
    "Citizenship & Heritage Studies": "core",
    "C.R.S": "core",
    "Geography": "science",
    "Health Science": "science",
    "Livestock Farming": "science",
    "Catholic Social Teaching": "core",
}

HUMANITIES_TRACKS = {
    "English Studies": "core",
    "Mathematics": "core",
    "Economics": "arts",
    "Government": "arts",
    "C.R.S": "core",
    "Literature": "arts",
    "Commerce": "arts",
    "Financial Accounting": "arts",
    "History": "arts",
    "Livestock Farming": "arts",
    "Digital Technology": "arts",
    "Citizenship & Heritage Studies": "core",
    "Catholic Social Teaching": "core",
    "Marketing": "arts",
}


def correct_phase2_subject_tracks(apps, schema_editor):
    Subject = apps.get_model("academics", "Subject")
    database = schema_editor.connection.alias

    for name in JUNIOR_NAMES:
        Subject.objects.using(database).filter(
            name=name,
            level="junior",
        ).exclude(track="").update(track="")

    all_senior_names = set(SCIENCE_TRACKS) | set(HUMANITIES_TRACKS)
    for name in all_senior_names:
        subjects = Subject.objects.using(database).filter(
            name=name,
            level="senior",
        )
        if subjects.count() == 1:
            subject = subjects.first()
            if name in SCIENCE_TRACKS:
                expected = SCIENCE_TRACKS[name]
            else:
                expected = HUMANITIES_TRACKS[name]
            if subject.track != expected:
                subject.track = expected
                subject.save(update_fields=["track"])


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0002_phase2_subject_catalogue"),
    ]

    operations = [
        migrations.RunPython(
            correct_phase2_subject_tracks,
            migrations.RunPython.noop,
        ),
    ]
