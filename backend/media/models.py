from django.db import models, transaction


class Person(models.Model):
    # An assistant is an AI that came in through MCP. Its votes are only advice, and it opens nothing but its own addresses.
    # `choices.reviewers()` leaves them out: use it to count or list people.
    OWNER, VOTER, ASSISTANT = "owner", "voter", "assistant"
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


class Lut(models.Model):
    """A look the owner loaded, from a .cube file or a Lightroom preset. The app keeps its own copy, named by its sum."""
    name = models.CharField(max_length=80)
    sha256 = models.CharField(max_length=64, unique=True)
    # The name of the file it came from.
    file = models.CharField(max_length=255)
    # What it's made for, as in `cube.TAKES` or `adobe.KINDS`. Empty until the owner says, when the file doesn't. And the words in the file about it.
    takes = models.CharField(max_length=10, blank=True)
    said = models.CharField(max_length=300, blank=True)
    size = models.CharField(max_length=20)


class Trip(models.Model):
    EVERYONE, SPLIT = "everyone", "split"
    name = models.CharField(max_length=120, unique=True)
    # Everyone reviews everything and the owner decides, or the deck is split and the first decision stands.
    mode = models.CharField(max_length=10, default=EVERYONE)
    # Goes up with every change someone could see. Phones ask for what changed since the number they have.
    revision = models.IntegerField(default=0)
    # The revision of the last change that touched the whole trip, so older lists have to be loaded again.
    reset = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # The owner asked to find who is in the photos. Off until then.
    find_faces = models.BooleanField(default=False)
    # The owner asked to split the trip into parts, so new photos are put in one too.
    find_parts = models.BooleanField(default=False)
    # The owner asked to find photos by what's in them. Off until then.
    find_things = models.BooleanField(default=False)
    # The parts changed since their albums in Google Photos were last updated.
    parts_changed = models.BooleanField(default=False)
    google_album_id = models.CharField(max_length=200, blank=True)
    google_album_url = models.URLField(max_length=500, blank=True)
    album_verified_at = models.DateTimeField(null=True, blank=True)
    # The look its copies get, and how strongly, from 0 to 100. None until the owner picks one.
    lut = models.ForeignKey(Lut, models.SET_NULL, null=True, blank=True, related_name="trips")
    lut_strength = models.IntegerField(default=100)
    # What the owner wants in its moving map, as `journey.story.wishes` reads it. Empty until they ask for one.
    journey = models.JSONField(default=dict, blank=True)


class Source(models.Model):
    FOLDER, CARD, CAMERA, TAKEOUT, GOOGLE, DROPBOX, DRIVE, PHONE, AIRDROP = "folder", "card", "camera", "takeout", "google", "dropbox", "drive", "phone", "airdrop"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="sources")
    kind = models.CharField(max_length=10)
    label = models.CharField(max_length=200)
    location = models.TextField()
    # Linked sources are read in place. Finishing never moves their files.
    managed = models.BooleanField(default=True)
    skipped = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class Group(models.Model):
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="groups")
    resolved = models.BooleanField(default=False)


class Part(models.Model):
    """A place or an activity in a trip, like Sintra. Without a name it's only a suggestion."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="parts")
    name = models.CharField(max_length=80, blank=True)
    # What Apple calls where it is, and why these photos are together. Only to help the owner name it.
    about = models.JSONField(default=dict)
    # Where the owner said it was, as [latitude, longitude]. Only its moving map uses it.
    spot = models.JSONField(null=True, blank=True)
    google_album_id = models.CharField(max_length=200, blank=True)
    google_album_url = models.URLField(max_length=500, blank=True)


class Media(models.Model):
    PHOTO, VIDEO = "photo", "video"
    # Away means that only a drive still has the file, and `Away` says which. It's looked at and chosen like any other.
    ACTIVE, REJECTED, TRASHED, AWAY = "active", "rejected", "trashed", "away"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="media")
    source = models.ForeignKey(Source, models.CASCADE, related_name="media")
    group = models.ForeignKey(Group, models.SET_NULL, null=True, blank=True, related_name="media")
    part = models.ForeignKey(Part, models.SET_NULL, null=True, blank=True, related_name="media")
    # The owner said which part this belongs to, or that it belongs to none.
    part_fixed = models.BooleanField(default=False)
    kind = models.CharField(max_length=5, default=PHOTO)
    state = models.CharField(max_length=10, default=ACTIVE, db_index=True)
    managed = models.BooleanField(default=True)
    filename = models.CharField(max_length=255)
    path = models.TextField()
    # Where it came from: a card path, a camera file, a Takeout member, a file in a cloud with its version, or a phone's file by its contents.
    origin = models.TextField(blank=True)
    companions = models.JSONField(default=list)
    # What's known of each companion, by its ending in small letters: {".jpg": {"sha", "size", "source", "origin"}}, with "gone" once it was deleted from the
    # card. The photo's own file has "gone" under "" while something of it is still there. Companions from before this was noted aren't in it.
    beside = models.JSONField(default=dict, blank=True)
    # A Live Photo is a photo and a clip that share an ID. The clip follows its photo and is never chosen on its own.
    live_id = models.CharField(max_length=64, blank=True)
    still = models.OneToOneField("self", models.SET_NULL, null=True, blank=True, related_name="clip")
    # Seconds into the clip, when one of its frames was picked over the photo itself.
    frame = models.FloatField(null=True, blank=True)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, db_index=True)
    # When it was taken, which everything goes by. With a clock that was put right, `read_at` is what the file says, and otherwise nothing. Only `clock.py` sets that.
    taken_at = models.DateTimeField(null=True, blank=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    camera = models.CharField(max_length=120, blank=True)
    # The camera's own number, which tells two of one model apart. Nothing when nobody looked yet, and empty if the file doesn't say.
    serial = models.CharField(max_length=60, null=True, blank=True)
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
    # The color it's remembered by, as [lightness, strength, hue] in OKLCH. Nothing until it's known, and empty if there's no preview to see it in.
    color = models.JSONField(null=True, blank=True)
    version = models.IntegerField(default=0)
    source_deleted_at = models.DateTimeField(null=True, blank=True)
    # The owner picked a look for this one, or none, whatever the trip has.
    lut_own = models.BooleanField(default=False)
    lut = models.ForeignKey(Lut, models.SET_NULL, null=True, blank=True, related_name="media")
    lut_strength = models.IntegerField(default=100)
    # What's left of it after cropping and straightening, as `trim.py` says, or nothing for all of it.
    trim = models.JSONField(null=True, blank=True)
    # Brightness, contrast and a curve for its copies, as `tone.clean` gives them, or nothing.
    tone = models.JSONField(null=True, blank=True)
    # The kind of log a video is in, as `formats.video_look` says. Nothing when nobody looked yet.
    log = models.CharField(max_length=10, null=True, blank=True)
    # What `video.about` says of a video, once someone needed it. And whether the owner wants a fast one as slow motion, or nothing to go by the phone.
    facts = models.JSONField(null=True, blank=True)
    slow = models.BooleanField(null=True, blank=True)
    # The trip's revision when anything about this last changed.
    changed = models.IntegerField(default=0)

    class Meta:
        ordering = ["taken_at", "filename", "id"]
        constraints = [models.UniqueConstraint(fields=["trip", "sha256"], name="one_copy_per_trip")]

    @property
    def said_at(self):
        """The time in the file, whatever the owner said about its camera's clock. This tells which file it is, and `taken_at` when it was taken."""
        return self.read_at or self.taken_at

    @property
    def shift(self):
        """How many seconds later it was taken than its file says."""
        return round((self.taken_at - self.read_at).total_seconds()) if self.read_at else 0


class Clock(models.Model):
    """How far off the clock of one camera was in a trip, as the owner said. Only `clock.py` makes and uses these."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="clocks")
    # The model, and the numbers of the camera, with an empty one for files of it that don't say theirs. Files that name no camera have no model here either,
    # and the source they came from as their number.
    camera = models.CharField(max_length=120, blank=True)
    serials = models.JSONField(default=list)
    # How much later its photos were taken than they say. With 0 the owner said that it was right.
    seconds = models.BigIntegerField(default=0)
    # Only for photos from this day on, or up to this day, by the camera's own clock.
    since = models.DateField(null=True, blank=True)
    until = models.DateField(null=True, blank=True)


class DriveFile(models.Model):
    """The file in Google Drive that a photo, or a file next to it, was imported from. `sources/drive.py` writes these."""
    media = models.ForeignKey(Media, models.CASCADE, related_name="in_drive")
    source = models.ForeignKey(Source, models.CASCADE, related_name="in_drive")
    # Its ID in Drive, and what it's called there.
    file = models.CharField(max_length=200, db_index=True)
    name = models.TextField()
    # Empty for the photo itself, otherwise the ending of the file next to it, as in `Media.beside`.
    ending = models.CharField(max_length=10, blank=True)
    # What Drive said of exactly what was imported: what it adds up to, its size, the number of its version, and the ID of the folder it was in.
    digest = models.CharField(max_length=64)
    size = models.BigIntegerField()
    version = models.CharField(max_length=30, blank=True)
    folder = models.CharField(max_length=200)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["media", "file"], name="one_note_per_drive_file")]


class Finished(models.Model):
    """What the app put in a folder in Google Drive itself: a folder of its own there, and the finished photos in it. `finished.py` writes these."""
    source = models.ForeignKey(Source, models.CASCADE, related_name="finished")
    # Its ID in Drive, which is written down before it's there, and its name there. The folder itself has no `sha256`.
    file = models.CharField(max_length=200, unique=True)
    name = models.TextField()
    sha256 = models.CharField(max_length=64, blank=True)
    # Drive has it, and what it has was compared.
    done = models.BooleanField(default=False)


class Collection(models.Model):
    """Photos the owner put together under a name, like "Portugal tiles". A photo can be in several, whatever part of the trip it's from."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="collections")
    name = models.CharField(max_length=80)
    media = models.ManyToManyField(Media, related_name="collections")
    # When the album is divided, these get a section of their own instead of staying in the ones of their part or day.
    section = models.BooleanField(default=True)
    google_album_id = models.CharField(max_length=200, blank=True)
    google_album_url = models.URLField(max_length=500, blank=True)


class Vote(models.Model):
    SHARE, ALBUM, MAYBE, REJECT = "share", "album", "maybe", "reject"
    CHOICES = (SHARE, ALBUM, MAYBE, REJECT)
    person = models.ForeignKey(Person, models.CASCADE, related_name="votes")
    media = models.ForeignKey(Media, models.CASCADE, related_name="votes")
    choice = models.CharField(max_length=10)
    # Names this exact choice, so an undo only ever takes back the one it's about. Empty after an undo, and for votes from before there were names.
    tag = models.CharField(max_length=40, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["person", "media"], name="one_vote_each")]


class Decision(models.Model):
    """What a split deck decided for a photo. Votes stay each person's own record next to it."""
    media = models.OneToOneField(Media, models.CASCADE, related_name="decision")
    # The last person to change it, and how. No choice means a decision was taken back on purpose.
    person = models.ForeignKey(Person, models.CASCADE, related_name="decisions")
    choice = models.CharField(max_length=10, blank=True)
    # Names this exact decision, so a change can say which one it replaces.
    tag = models.CharField(max_length=40)
    decided_at = models.DateTimeField()
    # The decisions this one replaced, oldest first, as [person, choice, tag, time]. Undo goes back through them.
    earlier = models.JSONField(default=list)


class Arrangement(models.Model):
    """How the owner arranged what's in Share, as they left it. `arrange.py` says what of it is used."""
    trip = models.OneToOneField(Trip, models.CASCADE, related_name="arrangement")
    # The posts as lists of photos, in order. And the stories, as {"photos", "layout", "lines", "gap"}.
    posts = models.JSONField(default=list)
    stories = models.JSONField(default=list)
    # {"feed" or "story": {photo: crop}}, as `instagram.read_crop` makes them. Photos that aren't in it are cropped by the app.
    crops = models.JSONField(default=dict)
    # {"feed" or "story": photos}, for what the owner chose from everything that's Share. All of them are in one that isn't here.
    picks = models.JSONField(default=dict)
    # {"feed" or "story": {"ref", "strength", "glow", "grain", "out"}}: the picture that a place looks like, as `reference.py` keeps it, and the photos that stay as they are.
    matches = models.JSONField(default=dict)
    # Goes up with every change, so an older page can't undo what another device did.
    revision = models.IntegerField(default=0)


class Rescue(models.Model):
    """That someone other than the owner kept this photo in a split deck. It outlives the decision, and keeps the photo out of the Trash until the
    owner or that person says no again. Only `choices.py` makes and ends them."""
    media = models.OneToOneField(Media, models.CASCADE, related_name="rescue")
    person = models.ForeignKey(Person, models.CASCADE, related_name="rescues")


class Upload(models.Model):
    """A file from the Album folder that Google Photos confirmed receiving."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="uploads")
    name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    google_id = models.CharField(max_length=300)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trip", "name"], name="one_upload_per_file")]


class Lookalike(models.Model):
    """Faces that belong to one person in a trip. Without a name it's only a suggestion."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="lookalikes")
    name = models.CharField(max_length=60, blank=True)


class Face(models.Model):
    media = models.ForeignKey(Media, models.CASCADE, related_name="found")
    # Where it is in the stored picture, before turning, as shares of its size.
    box = models.JSONField()
    # What the face looks like, as 128 numbers. Never logged or sent anywhere.
    vector = models.BinaryField()
    # How well the face shows, from 0 to 1, as Apple Vision judges it.
    quality = models.FloatField(default=0)
    who = models.ForeignKey(Lookalike, models.SET_NULL, null=True, related_name="faces")
    # The owner said who this is, or who it isn't.
    fixed = models.BooleanField(default=False)
    never = models.JSONField(default=list)
    # Someone the owner doesn't want to find, like a stranger in the background.
    ignored = models.BooleanField(default=False)


class Look(models.Model):
    """That a photo was looked at for faces, and what it was like then."""
    media = models.OneToOneField(Media, models.CASCADE, related_name="look")
    key = models.CharField(max_length=60)


class Gist(models.Model):
    """What a photo or video shows, as numbers that can be compared with words. Never logged or sent anywhere."""
    media = models.OneToOneField(Media, models.CASCADE, related_name="gist")
    # What it was like when it was looked at.
    key = models.CharField(max_length=60)
    vectors = models.BinaryField()


class Job(models.Model):
    FACES = "faces"
    THINGS = "things"
    # Finding people and things only runs when nothing else is waiting, and nothing waits for it.
    QUIET = (FACES, THINGS)
    PARTS = "parts"
    # Copying a trip to a drive and reading it again there. Like an import, these can be stopped.
    ARCHIVING = ("archive", "archive-check", "remove-check", "remove", "bring-back")
    # Looking at what may go from a folder in Google Drive, moving it to the trash there, settling what an interruption left, putting it back, and
    # adding the finished ones. These can be stopped too.
    TIDYING = ("drive-check", "drive-trash", "drive-settle", "drive-back", "drive-add")
    STOPPABLE = (*ARCHIVING, *TIDYING)
    # Fetching the map of a trip's journey, and making its page or video.
    LAND, JOURNEY = "land", "journey"
    # Stopping is running until the worker notices. Stopped is how it ended, because its owner asked.
    QUEUED, RUNNING, DONE, FAILED, STOPPING, STOPPED = "queued", "running", "done", "failed", "stopping", "stopped"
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
    """Log of file moves, so finishing a trip can be undone.

    The log of a finish is saved before each file gets its name, and with thousands of files it's megabytes. So `add` only saves the end of a list, in a small
    row whose kind is `STEP` and the number of the finish. Loading a finish puts those in their place, also after an interruption, and saving it takes them
    away. So never read the `details` of a finish with `values`, which knows nothing of them. While there can be any, `details` says so with `ADDING`.
    """
    STEP, MOST, ADDING = "step:", 200, "adding"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="actions")
    kind = models.CharField(max_length=20)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True)
    # How long each list was when it was last saved, and in how many steps since all of it was.
    saved, small = None, 0

    @classmethod
    def from_db(cls, db, field_names, values):
        action = super().from_db(db, field_names, values)
        if action.__dict__.get("kind") == "finish" and "details" in action.__dict__:
            if action.details.get(cls.ADDING) or action.steps().exists():
                action.gather()
        return action

    def gather(self):
        """Read the log and its steps in one question. The worker can put them together at any moment, and between two questions half of it would be missing."""
        for i, details in (Action.objects.filter(id=self.id) | self.steps()).order_by("id").values_list("id", "details"):
            if i == self.id:
                self.details = details
            else:
                self.details[details["key"]][details["from"]:] = details["rows"]

    def steps(self):
        # Not by anything in `details`, or SQLite would read the megabytes of every finish to see if it's one of these.
        return Action.objects.filter(trip=self.trip_id, kind=f"{self.STEP}{self.id}")

    def save(self, *args, adding=False, **kwargs):
        if self.kind != "finish":
            return super().save(*args, **kwargs)
        self.details.pop(self.ADDING, None)
        if adding:
            self.details[self.ADDING] = True
        with transaction.atomic():
            super().save(*args, **kwargs)
            if whole := "details" in (kwargs.get("update_fields") or ["details"]):
                self.steps().delete()
        if whole:
            # Only now, because on a full disk it can still fail when it's done, and then none of it was saved.
            self.saved, self.small = {key: len(rows) for key, rows in self.details.items() if isinstance(rows, list)}, 0

    def add(self, key):
        """Save what was just put at the end of a list in `details`, or taken from it. The one before goes along, because it may have changed."""
        rows = self.details[key]
        if self.saved is None or not self.details.get(self.ADDING) or self.small >= self.MOST or any(len(self.details[k]) != n for k, n in self.saved.items() if k != key):
            return self.save(adding=True)
        start = max(0, min(self.saved[key], len(rows)) - 1)
        Action(trip_id=self.trip_id, kind=f"{self.STEP}{self.id}", details={"key": key, "from": start, "rows": rows[start:]}).save()
        self.saved[key], self.small = len(rows), self.small + 1


class Archive(models.Model):
    """Where a trip was copied to on an external drive. The drive is known by its own ID, because names change and two can have the same."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="archives")
    drive = models.CharField(max_length=64)
    # What the drive was called when it was last seen.
    name = models.CharField(max_length=255)
    # The trip's own folder, seen from the top of the drive.
    folder = models.TextField()
    # Whether the owner asked for the originals too, the last time.
    originals = models.BooleanField(default=True)
    # The hidden file on the drive that's being written. Its name is here before the file is there, so only the app's own is ever cleared.
    making = models.CharField(max_length=60, blank=True)
    # When it last went through to the end, and whether the time after that did too.
    archived_at = models.DateTimeField(null=True, blank=True)
    whole = models.BooleanField(default=False)
    # What the last time had trouble with.
    problems = models.JSONField(default=list)
    # When everything on it was last read again, and what was missing or different then.
    checked_at = models.DateTimeField(null=True, blank=True)
    damage = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["drive", "folder"], name="one_archive_per_folder")]


class Archived(models.Model):
    """A file the app put on a drive. It stays listed when it's edited or lost there, so a check can tell."""
    ALBUM, ORIGINAL, BESIDE, LIST = "album", "original", "beside", "list"
    archive = models.ForeignKey(Archive, models.CASCADE, related_name="files")
    media = models.ForeignKey(Media, models.SET_NULL, null=True, blank=True, related_name="archived")
    # A finished copy, an original, a file next to an original, or the list of checksums.
    role = models.CharField(max_length=10)
    # Seen from the trip's folder on the drive.
    path = models.TextField()
    sha256 = models.CharField(max_length=64)
    size = models.BigIntegerField()
    # It has its name on the drive. Before that it's only written down, so an interruption leaves nothing unknown.
    named = models.BooleanField(default=False)
    # What tells whether the file there, and the one here it was made from, were written to since.
    look = models.JSONField(default=list)
    source = models.JSONField(default=list)


class Away(models.Model):
    """A file that went from this Mac to the Trash, because its copy on a drive was just read and is the same. Only `away.py` makes and ends these."""
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="away")
    # Nothing for a title picture.
    media = models.ForeignKey(Media, models.CASCADE, null=True, blank=True, related_name="away")
    # The only copy the app knows of, so it can't be forgotten while this is here.
    copy = models.ForeignKey(Archived, models.RESTRICT, related_name="away")
    # Where it was on this Mac, and when it was last changed, in nanoseconds.
    path = models.TextField()
    changed = models.BigIntegerField()
    # It really went. Before that it's only written down, so `away.recover` can tell what an interruption left.
    gone = models.BooleanField(default=False)


class Assistant(models.Model):
    """The way in for AI assistants. There's one at most, and it's open only while it has a token."""
    person = models.OneToOneField(Person, models.CASCADE)
    # The token itself is only in a private file in the data folder. Empty means assistants are turned off.
    token_hash = models.CharField(max_length=64, blank=True)
    # The owner also lets them change things, not only look and suggest.
    may_change = models.BooleanField(default=False)


class AssistantChange(models.Model):
    """What an assistant changed, for the owner to read and undo."""
    SUGGEST, PARTS, TURN, IMPORT, STOP, FINISH, UNDO = "suggest", "parts", "turn", "import", "stop", "finish", "undo"
    trip = models.ForeignKey(Trip, models.CASCADE, related_name="assistant_changes")
    kind = models.CharField(max_length=10)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True)
