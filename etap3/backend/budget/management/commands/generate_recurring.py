from django.core.management.base import BaseCommand

from budget.services import generate_recurring_transactions


class Command(BaseCommand):
    help = "T7: generuje zaległe transakcje z reguł cyklicznych (uruchamiać codziennie z cron / Harmonogramu zadań)."

    def handle(self, *args, **opts):
        r = generate_recurring_transactions()
        self.stdout.write(f"Utworzono {r['created']} transakcji z {r['rules_processed']} reguł, błędów: {len(r['errors'])}")
        for e in r["errors"]:
            self.stderr.write(f"  reguła {e['rule_id']}: {e['error']}")
