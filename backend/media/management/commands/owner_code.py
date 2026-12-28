import subprocess

from django.core.management.base import BaseCommand

from media.auth import new_code
from media.models import Person


class Command(BaseCommand):
    help = "Prints a one-time code that signs in the trip owner."

    def add_arguments(self, parser):
        parser.add_argument("--name", default="")

    def mac_name(self):
        full = subprocess.run(["id", "-F"], capture_output=True, text=True).stdout.split()
        return full[0] if full else "Owner"

    def handle(self, name, **options):
        owner = Person.objects.filter(role=Person.OWNER).first() or Person.objects.create(name=name or self.mac_name(), role=Person.OWNER)
        self.stdout.write(new_code(owner))
