import hashlib
import json
import logging
import secrets
from datetime import datetime, timedelta
from functools import wraps

from django.http import JsonResponse

from .models import Assistant, Device, PairCode, Person

logger = logging.getLogger(__name__)
COOKIE = "trip_sorter"
MAX_AGE = timedelta(days=180)
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
# Where assistants ask. Next only passes on /api and /files, so nobody on the Wi-Fi can reach these.
ASSISTANTS = "/assistant/"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_code(person, minutes=10):
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    PairCode.objects.filter(expires_at__lt=datetime.now()).delete()
    PairCode.objects.create(person=person, code_hash=digest(code), expires_at=datetime.now() + timedelta(minutes=minutes))
    return code


def redeem(code, label):
    """Swap a one-time code for a device cookie. Returns (person, token) or None."""
    code = "".join(c for c in code.upper() if c in ALPHABET)
    pair = PairCode.objects.filter(code_hash=digest(code), expires_at__gt=datetime.now()).select_related("person").first()
    if not pair or not PairCode.objects.filter(id=pair.id).delete()[0]:
        return None
    token = secrets.token_urlsafe(32)
    Device.objects.create(person=pair.person, token_hash=digest(token), label=label[:120])
    return pair.person, token


class DeviceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        scheme, _, sent = request.headers.get("Authorization", "").partition(" ")
        if request.path_info.startswith(ASSISTANTS):
            # Only the token counts here, whatever cookie comes with it.
            found = scheme == "Bearer" and Assistant.objects.filter(token_hash=digest(sent.strip())).select_related("person").first()
            request.person = found.person if found else None
        elif scheme == "Bearer":
            # Everything else is closed to assistants, also addresses that are added later.
            return JsonResponse({"error": "Assistants can't do this"}, status=403)
        else:
            token = request.COOKIES.get(COOKIE)
            device = token and Device.objects.filter(token_hash=digest(token), created_at__gt=datetime.now() - MAX_AGE).select_related("person").first()
            request.person = device.person if device else None
        # Other sites can't send these content types without a CORS check, which we never pass. PUT is for pieces of a file from a phone.
        if request.method not in ("GET", "HEAD") and request.content_type != ("application/octet-stream" if request.method == "PUT" else "application/json"):
            return JsonResponse({"error": "JSON only"}, status=415)
        response = self.get_response(request)
        # Next.js doesn't add its own headers to responses it passes along.
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Frame-Options"] = "DENY"
        response["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        response.setdefault("Cache-Control", "no-store")
        return response


def api(*methods, owner=False, public=False, assistant=False):
    def wrap(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            if request.method not in methods:
                return JsonResponse({"error": "Method not allowed"}, status=405)
            if not public and not request.person:
                return JsonResponse({"error": "Assistants are turned off" if assistant else "Pair this device first"}, status=401)
            if request.person and (request.person.role == Person.ASSISTANT) != assistant:
                return JsonResponse({"error": "This is only for assistants" if assistant else "Assistants can't do this"}, status=403)
            if owner and request.person.role != Person.OWNER:
                return JsonResponse({"error": "Only the trip owner can do this"}, status=403)
            if request.method != "GET":
                try:
                    request.data = json.loads(request.body or b"{}")
                except ValueError:
                    request.data = None
                if not isinstance(request.data, dict):
                    return JsonResponse({"error": "Invalid JSON"}, status=400)
            try:
                result = view(request, *args, **kwargs)
            except UserError as e:
                return JsonResponse({"error": str(e)}, status=400)
            except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
                logger.exception("Bad request to %s", request.path)
                return JsonResponse({"error": "That request didn't make sense"}, status=400)
            return JsonResponse(result) if isinstance(result, dict) else result
        return inner
    return wrap


class UserError(Exception):
    """A problem to show to the person using the app. `problems` says what's with each file, if it's about some."""
    def __init__(self, message, problems=()):
        super().__init__(message)
        self.problems = list(problems)
