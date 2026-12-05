from django.db import migrations


JUNIOR_SUBJECTS = [
    "Agricultural Science",
    "Basic Technology",
    "Business Studies",
    "C.C.A",
    "C.R.S",
    "Catholic Social Teaching",
    "Digital Technologies",
    "English Studies",
    "History",
    "Home Economics",
    "Intermediate Science",
    "Literature-in-English",
    "Mathematics",
    "P.H.E",
    "Citizenship & Social Studies",
    "Technical Drawing",
]

SCIENCE_SUBJECTS = [
    ("English Studies", "core"),
    ("Mathematics", "core"),
    ("Biology", "science"),
    ("Chemistry", "science"),
    ("Physics", "science"),
    ("Agricultural Science", "science"),
    ("Digital Technology", "science"),
    ("Citizenship & Heritage Studies", "core"),
    ("C.R.S", "core"),
    ("Geography", "science"),
    ("Health Science", "science"),
    ("Livestock Farming", "science"),
    ("Catholic Social Teaching", "core"),
]

HUMANITIES_SUBJECTS = [
    ("English Studies", "core"),
    ("Mathematics", "core"),
    ("Economics", "arts"),
    ("Government", "arts"),
    ("C.R.S", "core"),
    ("Literature", "arts"),
    ("Commerce", "arts"),
    ("Financial Accounting", "arts"),
    ("History", "arts"),
    ("Livestock Farming", "arts"),
    ("Digital Technology", "arts"),
    ("Citizenship & Heritage Studies", "core"),
    ("Catholic Social Teaching", "core"),
    ("Marketing", "arts"),
]


def seed_phase2_subject_catalogue(apps, schema_editor):
    Department = apps.get_model("academics", "Department")
    Subject = apps.get_model("academics", "Subject")
    database = schema_editor.connection.alias

    junior_department, _ = Department.objects.using(database).get_or_create(
        name="Junior Secondary",
        defaults={"description": "All JSS1-JSS3 subjects.", "order": 0},
    )
    senior_department, _ = Department.objects.using(database).get_or_create(
        name="Senior Secondary",
        defaults={"description": "All SS1-SS3 subjects.", "order": 1},
    )

    for name in JUNIOR_SUBJECTS:
        Subject.objects.using(database).get_or_create(
            name=name,
            level="junior",
            track="",
            department=junior_department,
        )

    for name, track in SCIENCE_SUBJECTS:
        subject, _ = Subject.objects.using(database).get_or_create(
            name=name,
            level="senior",
            department=senior_department,
            defaults={"track": track},
        )
        if subject.track == "":
            subject.track = track
            subject.save(update_fields=["track"])
    for name, track in HUMANITIES_SUBJECTS:
        subject, _ = Subject.objects.using(database).get_or_create(
            name=name,
            level="senior",
            department=senior_department,
            defaults={"track": track},
        )
        if subject.track == "":
            subject.track = track
            subject.save(update_fields=["track"])


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            seed_phase2_subject_catalogue,
            migrations.RunPython.noop,
        ),
    ]
