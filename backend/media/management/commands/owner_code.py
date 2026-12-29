from django.core.management.base import BaseCommand

from media import system
from media.auth import new_code
from media.models import Person


class Command(BaseCommand):
    help = "Prints a one-time code that signs in the trip owner."

    def add_arguments(self, parser):
        parser.add_argument("--name", default="")

    def handle(self, name, **options):
        owner = Person.objects.filter(role=Person.OWNER).first() or Person.objects.create(name=name or system.owner_name(), role=Person.OWNER)
        self.stdout.write(new_code(owner))
