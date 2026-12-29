from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("media", "0011_rescues_and_vote_tags"),
    ]

    operations = [
        migrations.AddField(
            model_name="media",
            name="beside",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
