"""T7 – codzienne generowanie transakcji cyklicznych (uruchamiane z harmonogramu systemowego, np. cron).

Przykład wpisu cron (codziennie o 00:05):
    5 0 * * * cd /ścieżka/backend && python manage.py generate_recurring
"""

import json
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from budget.services import generate_recurring_transactions


class Command(BaseCommand):
    help = "Generuje zaległe transakcje z aktywnych reguł cyklicznych (idempotentnie)."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="Data, do której generować (RRRR-MM-DD); domyślnie dzisiaj")
        parser.add_argument("--household", type=int, help="Tylko reguły wskazanego gospodarstwa")

    def handle(self, *args, **options):
        try:
            today = date.fromisoformat(options["date"]) if options["date"] else None
        except ValueError as exc:
            raise CommandError("Nieprawidłowa data – użyj formatu RRRR-MM-DD.") from exc
        result = generate_recurring_transactions(today=today, household_id=options["household"])
        self.stdout.write(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
        if result.errors:
            self.stderr.write(self.style.WARNING(f"Błędy w {len(result.errors)} regułach – szczegóły w logu."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Utworzono {result.created} transakcji."))
