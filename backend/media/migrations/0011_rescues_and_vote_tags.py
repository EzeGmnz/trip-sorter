import django.db.models.deletion
from django.db import migrations, models


def remember(apps, schema_editor):
    """Rescues from before they were kept on their own, from what was decided for each photo so far. When in doubt it's one."""
    Decision, Rescue, Person = (apps.get_model("media", name) for name in ("Decision", "Rescue", "Person"))
    owners, found = set(Person.objects.filter(role="owner").values_list("id", flat=True)), []
    everyone = set(Person.objects.values_list("id", flat=True))
    for d in Decision.objects.iterator():
        who = None
        for person, choice, *_ in [*d.earlier, [d.person_id, d.choice]]:
            if choice in ("share", "album") and person not in owners:
                who = person
            elif choice == "reject" and (person in owners or person == who):
                who = None
        if who in everyone:
            found.append(Rescue(media_id=d.media_id, person_id=who))
    Rescue.objects.bulk_create(found)


class Migration(migrations.Migration):

    dependencies = [
        ("media", "0010_photo_color"),
    ]

    operations = [
        migrations.CreateModel(
            name="Rescue",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("media", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="rescue", to="media.media")),
                ("person", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="rescues", to="media.person")),
            ],
        ),
        migrations.AddField(
            model_name="vote",
            name="tag",
            field=models.CharField(blank=True, default="", max_length=40),
        ),
        migrations.RunPython(remember, migrations.RunPython.noop),
    ]
