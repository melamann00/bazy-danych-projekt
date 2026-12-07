"""
Dane demonstracyjne do prezentacji Etapu 3.

Wszystkie operacje wykonywane są przez warstwę serwisową (T1–T8), więc salda kont
są spójne z transakcjami (widok v_account_balance_check pokazuje zgodność).

    python manage.py seed_demo            # dodaje dane (jeśli brak użytkownika 'jan')
    python manage.py seed_demo --reset    # czyści bazę i tworzy dane od nowa
"""

import random
from datetime import date, timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from budget import dates, services
from budget.models import Category, Tag, User

PASSWORD = "Budzet2026!"


class Command(BaseCommand):
    help = "Tworzy przykładowych użytkowników, gospodarstwo, konta, transakcje, limity, reguły i cele."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Wyczyść bazę przed utworzeniem danych")
        parser.add_argument("--months", type=int, default=6, help="Liczba miesięcy historii (domyślnie 6)")
        parser.add_argument("--seed", type=int, default=2026, help="Ziarno generatora losowego")

    def handle(self, *args, **opts):
        if opts["reset"]:
            call_command("flush", interactive=False, verbosity=0)
        if User.objects.filter(username="jan").exists():
            self.stdout.write(self.style.WARNING("Dane demo już istnieją (użyj --reset, aby odtworzyć)."))
            return
        rng = random.Random(opts["seed"])
        with transaction.atomic():
            summary = self._seed(rng, opts["months"])
        self.stdout.write(self.style.SUCCESS("Utworzono dane demonstracyjne:"))
        for line in summary:
            self.stdout.write(f"  {line}")

    def _seed(self, rng, months):
        today = timezone.localdate()
        start = dates.add_months(today, -(months - 1))  # pierwszy dzień najstarszego miesiąca

        jan = services.register_user(username="jan", email="jan.nowak@example.com", password=PASSWORD,
                                     first_name="Jan", last_name="Nowak")
        kacper = services.register_user(username="kacper", email="kacper.kobylarczyk@example.com", password=PASSWORD,
                                        first_name="Kacper", last_name="Kobylarczyk")
        ewa = services.register_user(username="ewa", email="ewa.zielinska@example.com", password=PASSWORD,
                                     first_name="Ewa", last_name="Zielińska")
        if not User.objects.filter(is_superuser=True).exists():
            User.objects.create_superuser("admin", "admin@example.com", PASSWORD)

        home = services.create_household(user=jan, name="Wspólne mieszkanie")
        hid = home.id
        invitation = services.invite_member(admin=jan, household_id=hid, identifier="kacper")
        services.accept_invitation(user=kacper, membership_id=invitation.id)
        services.invite_member(admin=jan, household_id=hid, identifier="ewa.zielinska@example.com")  # oczekujące

        own = services.create_household(user=ewa, name="Budżet Ewy")
        services.create_account(user=ewa, household_id=own.id, name="Konto Ewy", account_type="bank",
                                initial_balance_gr=320000)

        bank = services.create_account(user=jan, household_id=hid, name="Konto wspólne", account_type="bank",
                                       initial_balance_gr=450000)
        cash = services.create_account(user=jan, household_id=hid, name="Portfel", account_type="cash",
                                       initial_balance_gr=30000)
        savings = services.create_account(user=jan, household_id=hid, name="Oszczędności", account_type="savings",
                                          initial_balance_gr=800000)

        cat = {c.name: c for c in Category.objects.filter(household_id=hid)}
        tags = {name: Tag.objects.create(household_id=hid, name=name)
                for name in ["wspólne", "weekend", "zakupy online", "prezent", "studia"]}

        # --- reguły cykliczne (T7 wygeneruje historię od daty startu) --------
        services.create_recurring_rule(user=jan, account=bank, category=cat["Mieszkanie"], amount_gr=180000,
                                       frequency="monthly", day_of_month=10, start_date=start,
                                       description="Czynsz za mieszkanie")
        services.create_recurring_rule(user=kacper, account=bank, category=cat["Rachunki i abonamenty"],
                                       amount_gr=4900, frequency="monthly", day_of_month=15, start_date=start,
                                       description="Internet światłowodowy")
        services.create_recurring_rule(user=jan, account=bank, category=cat["Wynagrodzenie"], amount_gr=520000,
                                       frequency="monthly", day_of_month=31, start_date=start,
                                       description="Wynagrodzenie Jan (ostatni dzień miesiąca)")
        services.create_recurring_rule(user=kacper, account=bank, category=cat["Wynagrodzenie"], amount_gr=310000,
                                       frequency="monthly", day_of_month=1, start_date=start,
                                       description="Wynagrodzenie Kacper")
        gym = services.create_recurring_rule(user=kacper, account=cash, category=cat["Zdrowie"], amount_gr=2500,
                                             frequency="weekly", start_date=start + timedelta(days=2),
                                             description="Basen")
        generated = services.generate_recurring_transactions(today=today)
        services.set_rule_status(user=kacper, rule=gym, status="paused")

        # --- transakcje jednorazowe (T1) ------------------------------------
        templates = [
            ("Jedzenie", (1500, 18000), ["Biedronka", "Lidl", "Żabka", "Piekarnia", "Pizza"], 12, None),
            ("Transport", (400, 9000), ["Bilet MPK", "Paliwo", "Bolt", "Bilet PKP"], 5, None),
            ("Rozrywka", (2000, 15000), ["Kino", "Koncert", "Kręgle", "Steam"], 3, "weekend"),
            ("Zdrowie", (1500, 12000), ["Apteka", "Dentysta"], 1, None),
            ("Inne wydatki", (1000, 25000), ["Allegro", "IKEA", "Drogeria"], 2, "zakupy online"),
        ]
        users = [jan, kacper]
        tx_count = 0
        month = start
        while month <= today:
            month_end = min(dates.add_months(month, 1) - timedelta(days=1), today)
            for category, (lo, hi), descriptions, per_month, tag in templates:
                for _ in range(per_month):
                    day = month + timedelta(days=rng.randint(0, (month_end - month).days))
                    account = cash if rng.random() < 0.15 else bank
                    tx_tags = [tags[tag]] if tag and rng.random() < 0.7 else []
                    if rng.random() < 0.3:
                        tx_tags.append(tags["wspólne"])
                    services.add_transaction(
                        user=rng.choice(users), account=account, category=cat[category], tx_type="expense",
                        amount_gr=rng.randint(lo, hi), tx_date=day, description=rng.choice(descriptions),
                        tags=tx_tags,
                    )
                    tx_count += 1
            # przelew: zasilenie portfela i odkładanie na oszczędności (T4)
            services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=60000,
                                               tx_date=min(month + timedelta(days=4), today),
                                               description="Wypłata z bankomatu")
            services.transfer_between_accounts(user=kacper, source=bank, target=savings, amount_gr=50000,
                                               tx_date=min(month + timedelta(days=11), today),
                                               description="Odkładanie na oszczędności", tags=[tags["wspólne"]])
            tx_count += 2
            # limity miesięczne (T6)
            services.set_monthly_limit(user=jan, category=cat["Jedzenie"], month=month, limit_gr=120000)
            services.set_monthly_limit(user=jan, category=cat["Rozrywka"], month=month, limit_gr=25000, warning_pct=75)
            services.set_monthly_limit(user=kacper, category=cat["Transport"], month=month, limit_gr=30000)
            month = dates.add_months(month, 1)

        services.add_transaction(user=kacper, account=bank, category=cat["Inne przychody"], tx_type="income",
                                 amount_gr=60000, tx_date=start + timedelta(days=20),
                                 description="Stypendium naukowe", tags=[tags["studia"]])
        # edycja (T2) i usunięcie logiczne (T3) – historia operacji widoczna z include_deleted=true
        tx, _ = services.add_transaction(user=jan, account=bank, category=cat["Rozrywka"], tx_type="expense",
                                         amount_gr=99900, tx_date=today, description="Bilet na festiwal (pomyłka)")
        services.update_transaction(user=jan, tx=tx, amount_gr=29900, description="Bilet na festiwal")
        wrong, _ = services.add_transaction(user=kacper, account=cash, category=cat["Jedzenie"], tx_type="expense",
                                            amount_gr=5000, tx_date=today, description="Duplikat paragonu")
        services.delete_transaction(user=kacper, tx=wrong)

        # --- cele oszczędnościowe (T8) --------------------------------------
        trip = services.create_goal(user=jan, household_id=hid, name="Wakacje w Chorwacji", target_gr=600000,
                                    deadline=date(today.year + 1, 7, 1))
        for i, amount in enumerate([50000, 80000, 50000, 70000]):
            services.add_goal_contribution(user=users[i % 2], goal=trip, amount_gr=amount,
                                           contributed_on=start + timedelta(days=25 + 30 * i), note="Miesięczna wpłata")
        laptop = services.create_goal(user=kacper, household_id=hid, name="Laptop do nauki", target_gr=350000,
                                      deadline=today + timedelta(days=60))
        services.add_goal_contribution(user=kacper, goal=laptop, amount_gr=200000, contributed_on=start + timedelta(days=40))
        services.add_goal_contribution(user=jan, goal=laptop, amount_gr=150000, contributed_on=today, note="Dopłata")
        sofa = services.create_goal(user=jan, household_id=hid, name="Nowa kanapa", target_gr=250000,
                                    deadline=today + timedelta(days=200))
        services.cancel_goal(user=jan, goal=sofa)

        return [
            f"użytkownicy: jan, kacper, ewa (hasło: {PASSWORD}), superużytkownik admin (to samo hasło)",
            f"gospodarstwo #{hid} „Wspólne mieszkanie”: jan (admin), kacper (członek), ewa (zaproszona)",
            f"gospodarstwo #{own.id} „Budżet Ewy” (do testu izolacji danych)",
            f"transakcje jednorazowe: {tx_count + 3}, z reguł cyklicznych: {generated.created}",
            f"okres danych: {start} – {today}",
        ]
