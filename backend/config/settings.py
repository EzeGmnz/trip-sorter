import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE = Path(os.environ.get("SORTER_WORKSPACE", BASE_DIR.parent.parent))
DATA_DIR = Path(os.environ.get("SORTER_DATA", BASE_DIR.parent / "data"))
CACHE_DIR = DATA_DIR / "cache"
PHOTO_TRIPS = WORKSPACE / "Photos" / "02 Trips"
VIDEO_TRIPS = WORKSPACE / "Videos" / "02 Trips"
# A server without anyone sitting at it: the only folder to import from. A Mac doesn't need it.
INBOX = Path(os.environ["SORTER_INBOX"]) if os.environ.get("SORTER_INBOX") else None
# Where people open the app, when that isn't this Mac. Signing in to a cloud comes back here.
ADDRESS = os.environ.get("SORTER_ADDRESS", "").rstrip("/")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def load_secret():
    f = DATA_DIR / "secret.key"
    # An empty one is left when the app was closed while it made it, and with that it would never start again.
    if not f.exists() or not f.read_text():
        part = f.with_name(f".{secrets.token_hex(8)}.part")
        part.touch(mode=0o600)
        part.write_text(secrets.token_urlsafe(50))
        os.replace(part, f)
    return f.read_text()


SECRET_KEY = load_secret()
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", *os.environ.get("SORTER_HOSTS", "").split()]
INSTALLED_APPS = ["django.contrib.contenttypes", "media"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware", "media.auth.DeviceMiddleware"]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "sorter.sqlite3",
        "OPTIONS": {
            "timeout": 30,
            "transaction_mode": "IMMEDIATE",
            # What's written down has to outlive a power cut as well as the file moves that come after it. `wsgi.py` asks for more.
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA checkpoint_fullfsync=ON;",
        },
    }
}
# Photos carry local time without a zone, so times stay local throughout.
TIME_ZONE = None
USE_TZ = False
