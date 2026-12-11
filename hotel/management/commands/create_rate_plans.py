from django.core.management.base import BaseCommand

from hotel.models import RoomType
from hotel.rate_setup import create_standard_plans


class Command(BaseCommand):
    help = "Создаёт стандартные тарифы (без завтрака, с завтраком, комплексное, с кымызом) для всех типов домиков."

    def add_arguments(self, parser):
        parser.add_argument("--summer", action="store_true", help="Сразу включить летние тарифы")

    def handle(self, *args, **options):
        for room_type in RoomType.objects.filter(is_active=True).order_by("name"):
            self.stdout.write(self.style.MIGRATE_HEADING(room_type.name))
            for line in create_standard_plans(room_type, summer_active=options["summer"]):
                self.stdout.write(f"  {line}")
