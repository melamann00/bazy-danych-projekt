"""Dane demonstracyjne tworzone wyłącznie przez warstwę serwisową (salda zawsze spójne)."""
import random
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from budget import dates, services as svc
from budget.models import Account, AppUser, Category, HouseholdMember, RecurringRule, SavingsGoal, Tag, Transaction, UserProfile

PASSWORD = "Budzet2026!"
EXPENSE_CATS = ["Jedzenie", "Transport", "Rachunki", "Rozrywka", "Zdrowie", "Dom", "Ubrania"]
INCOME_CATS = ["Wynagrodzenie", "Inne przychody"]


class Command(BaseCommand):
    help = "Tworzy użytkowników jan/kacper/ewa (hasło Budzet2026!), gospodarstwo i ~6 miesięcy historii."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Dopisz dane mimo istniejących użytkowników.")

    @transaction.atomic
    def handle(self, *args, **opts):
        if AppUser.objects.filter(username="jan").exists() and not opts["force"]:
            raise CommandError("Dane demonstracyjne już istnieją (użyj --force lub usuń db.sqlite3).")
        rnd = random.Random(2026)
        today = timezone.localdate()
        users = {}
        for name, disp in [("jan", "Jan Nowak"), ("kacper", "Kacper Kobylarczyk"), ("ewa", "Ewa Test")]:
            u = AppUser.objects.create_user(username=name, email=f"{name}@example.com", password=PASSWORD)
            UserProfile.objects.create(user=u, display_name=disp)
            users[name] = u
        jan, kacper, ewa = users["jan"], users["kacper"], users["ewa"]

        h = svc.create_household(user=jan, name="Dom Nowaków")
        svc.accept_invitation(user=kacper, member=svc.invite_member(user=jan, household_id=h.id, identifier="kacper"))
        svc.create_household(user=ewa, name="Gospodarstwo Ewy")          # test izolacji
        svc.invite_member(user=jan, household_id=h.id, identifier="ewa")  # oczekujące zaproszenie

        acc = {n: Account.objects.create(household=h, name=n, initial_balance_gr=ib, balance_gr=ib)
               for n, ib in [("Konto wspólne", 800000), ("Oszczędności", 1500000), ("Gotówka", 50000)]}
        cats = {n: Category.objects.create(household=h, name=n, category_type="expense") for n in EXPENSE_CATS}
        cats.update({n: Category.objects.create(household=h, name=n, category_type="income") for n in INCOME_CATS})
        tags = [Tag.objects.create(household=h, name=n) for n in ["wspólne", "Jan", "Kacper", "pilne", "wakacje"]]

        # reguły cykliczne (5) – m.in. z dniem 31 i tygodniowa, później wstrzymana
        start = today - timedelta(days=180)
        def rule(cat, tx_type, amt, freq, dom=None, desc="", account="Konto wspólne"):
            return svc.create_rule(user=jan, account=acc[account], category=cats[cat], tx_type=tx_type,
                                   amount_gr=amt, frequency=freq, day_of_month=dom, start_date=start, description=desc)
        rule("Wynagrodzenie", "income", 650000, "monthly", 10, "Pensja")
        rule("Rachunki", "expense", 220000, "monthly", 5, "Czynsz")
        rule("Rozrywka", "expense", 4999, "monthly", 31, "Subskrypcje")
        weekly = rule("Jedzenie", "expense", 25000, "weekly", None, "Zakupy tygodniowe")
        rule("Rachunki", "expense", 180000, "yearly", 15, "Ubezpieczenie")
        svc.generate_recurring_transactions(today=today - timedelta(days=60))
        RecurringRule.objects.filter(pk=weekly.pk).update(status="paused")
        svc.generate_recurring_transactions(today=today)

        # ~150 transakcji jednorazowych
        spend = [("Jedzenie", 2000, 18000), ("Transport", 1500, 12000), ("Rozrywka", 2500, 15000),
                 ("Zdrowie", 3000, 25000), ("Dom", 4000, 30000), ("Ubrania", 5000, 40000)]
        for _ in range(150):
            cname, lo, hi = rnd.choice(spend)
            d = today - timedelta(days=rnd.randint(0, 175))
            svc.add_transaction(user=rnd.choice([jan, kacper]), account=acc[rnd.choice(["Konto wspólne", "Gotówka"])],
                                category=cats[cname], tx_type="expense", amount_gr=rnd.randint(lo, hi),
                                tx_date=d, description=f"{cname} – zakup", tags=[rnd.choice(tags)])
        # comiesięczne przelewy na oszczędności
        for i in range(6):
            d = dates.clamp_day(*dates.add_months(today.year, today.month, -i), 12)
            if d <= today:
                svc.transfer_between_accounts(user=jan, source=acc["Konto wspólne"], target=acc["Oszczędności"],
                                              amount_gr=50000, tx_date=d, description="Odkładanie")
        # limity (część przekroczona)
        for i in range(3):
            m = dates.month_start(today.replace(day=1) - timedelta(days=31 * i))
            for cname, lim in [("Jedzenie", 120000), ("Rozrywka", 30000), ("Transport", 60000)]:
                svc.set_monthly_limit(user=jan, category=cats[cname], month=m, limit_gr=lim)
        # cele: w toku, zrealizowany, anulowany
        g1 = SavingsGoal.objects.create(household=h, name="Wakacje", target_gr=800000)
        g2 = SavingsGoal.objects.create(household=h, name="Rower", target_gr=300000)
        g3 = SavingsGoal.objects.create(household=h, name="Telewizor", target_gr=250000)
        svc.add_goal_contribution(user=jan, goal=g1, amount_gr=200000, contributed_on=today)
        svc.add_goal_contribution(user=kacper, goal=g2, amount_gr=300000, contributed_on=today)
        svc.add_goal_contribution(user=jan, goal=g3, amount_gr=50000, contributed_on=today)
        svc.cancel_goal(user=jan, goal=g3)
        # jedna edytowana (T2) i jedna usunięta (T3)
        txs = list(Transaction.objects.filter(account__household=h, tx_type="expense", recurring_rule__isnull=True)[:2])
        svc.update_transaction(user=jan, tx=txs[0], amount_gr=txs[0].amount_gr + 1000, description="Poprawiona kwota")
        svc.delete_transaction(user=jan, tx=txs[1])
        self.stdout.write(self.style.SUCCESS(
            f"Gotowe. Użytkownicy: jan, kacper, ewa (hasło {PASSWORD}); transakcji: {Transaction.objects.count()}."))
