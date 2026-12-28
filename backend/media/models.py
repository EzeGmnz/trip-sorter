from django.db import models


class Person(models.Model):
    OWNER, VOTER = "owner", "voter"
    name = models.CharField(max_length=60, unique=True)
    role = models.CharField(max_length=10, default=VOTER)


class Device(models.Model):
    """A paired browser. Only the hash of its cookie is stored."""
    person = models.ForeignKey(Person, models.CASCADE, related_name="devices")
    token_hash = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PairCode(models.Model):
    person = models.ForeignKey(Person, models.CASCADE)
    code_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()


class Trip(models.Model):
    name = models.CharField(max_length=120, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    google_album_id = models.CharField(max_length=200, blank=True)
    google_album_url = models.URLField(max_length=500, blank=True)
    album_verified_at = models.DateTimeField(null=True, blank=True)


class Source(models.Model):
    FOLDER, CARD, CAMERA, TAKEOUT, GOOGLE = "folder", "card", "camera", "takeout", "google"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="sources")
    kind = models.CharField(max_length=10)
    label = models.CharField(max_length=200)
    location = models.TextField()
    # Linked sources are read in place and their files are never moved.
    managed = models.BooleanField(default=True)
    skipped = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class Group(models.Model):
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="groups")
    resolved = models.BooleanField(default=False)


class Media(models.Model):
    PHOTO, VIDEO = "photo", "video"
    ACTIVE, REJECTED, TRASHED = "active", "rejected", "trashed"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="media")
    source = models.ForeignKey(Source, models.CASCADE, related_name="media")
    group = models.ForeignKey(Group, models.SET_NULL, null=True, blank=True, related_name="media")
    kind = models.CharField(max_length=5, default=PHOTO)
    state = models.CharField(max_length=10, default=ACTIVE, db_index=True)
    managed = models.BooleanField(default=True)
    filename = models.CharField(max_length=255)
    path = models.TextField()
    # Where it came from: a card path, a camera file or a Takeout member.
    origin = models.TextField(blank=True)
    companions = models.JSONField(default=list)
    # A Live Photo is a photo and a clip that share an ID. The clip follows its photo and is never chosen on its own.
    live_id = models.CharField(max_length=64, blank=True)
    still = models.OneToOneField("self", models.SET_NULL, null=True, blank=True, related_name="clip")
    # Seconds into the clip, when one of its frames was picked over the photo itself.
    frame = models.FloatField(null=True, blank=True)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, db_index=True)
    taken_at = models.DateTimeField(null=True, blank=True, db_index=True)
    camera = models.CharField(max_length=120, blank=True)
    iso = models.IntegerField(null=True, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    width = models.IntegerField(default=0)
    height = models.IntegerField(default=0)
    duration = models.FloatField(null=True, blank=True)
    orientation = models.IntegerField(default=1)
    # sidecar, camera, detected (upright faces), likely, guessed (worth a check) or manual
    orientation_source = models.CharField(max_length=10, blank=True)
    analyzed = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    sharpness = models.FloatField(null=True, blank=True)
    soft = models.BooleanField(default=False)
    faces = models.JSONField(default=list)
    focus = models.JSONField(default=list)
    fingerprint = models.BinaryField(null=True, blank=True)
    version = models.IntegerField(default=0)
    source_deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["taken_at", "filename", "id"]
        constraints = [models.UniqueConstraint(fields=["trip", "sha256"], name="one_copy_per_trip")]


class Vote(models.Model):
    SHARE, ALBUM, MAYBE, REJECT = "share", "album", "maybe", "reject"
    CHOICES = (SHARE, ALBUM, MAYBE, REJECT)
    person = models.ForeignKey(Person, models.CASCADE, related_name="votes")
    media = models.ForeignKey(Media, models.CASCADE, related_name="votes")
    choice = models.CharField(max_length=10)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["person", "media"], name="one_vote_each")]


class Upload(models.Model):
    """A file from the Album folder that Google Photos confirmed receiving."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="uploads")
    name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    google_id = models.CharField(max_length=300)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trip", "name"], name="one_upload_per_file")]


class Job(models.Model):
    QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
    trip = models.ForeignKey(Trip, models.CASCADE, null=True, related_name="jobs")
    kind = models.CharField(max_length=20)
    params = models.JSONField(default=dict)
    state = models.CharField(max_length=10, default=QUEUED, db_index=True)
    done = models.IntegerField(default=0)
    total = models.IntegerField(default=0)
    message = models.CharField(max_length=300, blank=True)
    error = models.TextField(blank=True)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class Action(models.Model):
    """Log of file moves, so finishing a trip can be undone."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="actions")
    kind = models.CharField(max_length=20)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True)
