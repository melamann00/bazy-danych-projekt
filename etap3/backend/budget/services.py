"""Transakcje T1-T8 (odpowiednik procedur składowanych). Każda operacja = jedna transakcja bazy
(@transaction.atomic + BEGIN IMMEDIATE); saldo zmieniane wyrażeniem UPDATE ... SET balance_gr = balance_gr + ?."""
import logging
from datetime import date

from django.db import IntegrityError, connection, transaction
from django.db.models import F, Sum
from django.utils import timezone

from . import dates
from .exceptions import BusinessRuleViolation, Conflict, Forbidden, NotFound
from .models import (Account, BudgetUsageView, Category, GoalContribution, Household, HouseholdMember,
                     MonthlyLimit, RecurringRule, SavingsGoal, Tag, Transaction, TransactionTag, AppUser)

log = logging.getLogger(__name__)
MAX_AMOUNT_GR = 10**12


# ---------- autoryzacja i walidacje wspólne ----------
def get_membership(user, household_id, *, admin=False):
    m = HouseholdMember.objects.filter(household_id=household_id, user=user, status="active", is_active=True,
                                       household__is_active=True).first()
    if not m:
        raise NotFound("Nie znaleziono gospodarstwa.")
    if admin and m.role != "admin":
        raise Forbidden("Ta operacja wymaga roli administratora.")
    return m


def assert_member(user, household_id):
    return get_membership(user, household_id)


def _validate_amount(amount_gr, field="amount_gr"):
    if not isinstance(amount_gr, int) or isinstance(amount_gr, bool) or amount_gr <= 0:
        raise BusinessRuleViolation("Kwota musi być dodatnią liczbą całkowitą (w groszach).", field)
    if amount_gr > MAX_AMOUNT_GR:
        raise BusinessRuleViolation("Kwota jest zbyt duża.", field)


def _validate_date(d, field="tx_date"):
    if not isinstance(d, date):
        raise BusinessRuleViolation("Nieprawidłowa data.", field)


def _validate_account(account, household_id, field="account"):
    if account.household_id != household_id:
        raise BusinessRuleViolation("Konto nie należy do tego gospodarstwa.", field)
    if not account.is_active:
        raise BusinessRuleViolation("Konto jest nieaktywne.", field)


def _validate_category(category, household_id, tx_type, field="category"):
    if category.household_id != household_id:
        raise BusinessRuleViolation("Kategoria nie należy do tego gospodarstwa.", field)
    if not category.is_active:
        raise BusinessRuleViolation("Kategoria jest nieaktywna.", field)
    if category.category_type != tx_type:
        raise BusinessRuleViolation("Typ kategorii nie zgadza się z typem transakcji.", field)


def _validate_tags(tags, household_id):
    for t in tags:
        if t.household_id != household_id:
            raise BusinessRuleViolation("Tag pochodzi z innego gospodarstwa.", "tag_ids")


def _apply(tx, sign):
    """Wpływ transakcji na salda; sign=+1 zastosuj, -1 cofnij. Atomowy UPDATE w SQL."""
    amt = sign * tx.amount_gr
    if tx.tx_type == "income":
        Account.objects.filter(pk=tx.account_id).update(balance_gr=F("balance_gr") + amt)
    elif tx.tx_type == "expense":
        Account.objects.filter(pk=tx.account_id).update(balance_gr=F("balance_gr") - amt)
    else:
        Account.objects.filter(pk=tx.account_id).update(balance_gr=F("balance_gr") - amt)
        Account.objects.filter(pk=tx.target_account_id).update(balance_gr=F("balance_gr") + amt)


def balances(*account_ids):
    return [{"account_id": a.id, "name": a.name, "balance_gr": a.balance_gr}
            for a in Account.objects.filter(pk__in=set(account_ids)).order_by("id")]


def budget_warning(category, tx_date):
    """Odczyt v_budget_usage; ostrzeżenie gdy status warning/exceeded."""
    if category is None:
        return None
    row = BudgetUsageView.objects.filter(category_id=category.id, month=dates.month_start(tx_date)).first()
    if not row or row.status == "ok":
        return None
    name = category.name
    msg = (f"Przekroczono limit kategorii „{name}”" if row.status == "exceeded"
           else f"Wykorzystano {round(row.usage_pct)}% limitu kategorii „{name}”")
    return {"status": row.status, "message": msg, "limit_gr": row.limit_gr, "spent_gr": row.spent_gr,
            "remaining_gr": row.remaining_gr, "usage_pct": row.usage_pct, "category_id": category.id,
            "month": row.month.isoformat() if hasattr(row.month, "isoformat") else row.month}


def _create_tx(*, user, account, category, tx_type, amount_gr, tx_date, description="", tags=(),
               recurring_rule=None, target_account=None):
    tx = Transaction.objects.create(account=account, target_account=target_account, category=category,
                                    created_by=user, tx_type=tx_type, amount_gr=amount_gr, tx_date=tx_date,
                                    description=description or "", recurring_rule=recurring_rule)
    _apply(tx, +1)
    for t in tags:
        TransactionTag.objects.create(transaction=tx, tag=t)
    return tx


# ---------- T1 ----------
@transaction.atomic
def add_transaction(*, user, account, category, tx_type, amount_gr, tx_date, description="", tags=()):
    assert_member(user, account.household_id)
    if tx_type not in ("income", "expense"):
        raise BusinessRuleViolation("Typ musi być 'income' lub 'expense' (przelewy: osobny endpoint).", "tx_type")
    _validate_account(account, account.household_id)
    _validate_category(category, account.household_id, tx_type)
    _validate_amount(amount_gr); _validate_date(tx_date); _validate_tags(tags, account.household_id)
    tx = _create_tx(user=user, account=account, category=category, tx_type=tx_type, amount_gr=amount_gr,
                    tx_date=tx_date, description=description, tags=tags)
    warning = budget_warning(category, tx_date) if tx_type == "expense" else None
    return tx, warning, balances(account.id)


# ---------- T2 ----------
@transaction.atomic
def update_transaction(*, user, tx, **changes):
    assert_member(user, tx.account.household_id)
    if not tx.is_active:
        raise Conflict("Nie można edytować usuniętej transakcji.")
    if "tx_type" in changes and changes["tx_type"] != tx.tx_type:
        raise BusinessRuleViolation("Typu istniejącej transakcji nie można zmienić.", "tx_type")
    hid = tx.account.household_id
    old_accounts = [tx.account_id] + ([tx.target_account_id] if tx.target_account_id else [])
    new_account = changes.get("account", tx.account)
    new_cat = changes.get("category", tx.category)
    new_target = changes.get("target_account", tx.target_account)
    new_amount = changes.get("amount_gr", tx.amount_gr)
    new_date = changes.get("tx_date", tx.tx_date)
    _validate_account(new_account, hid)
    if tx.tx_type == "transfer":
        if "category" in changes and changes["category"] is not None:
            raise BusinessRuleViolation("Przelew nie ma kategorii.", "category")
        _validate_account(new_target, hid, "target_account")
        if new_target.id == new_account.id:
            raise BusinessRuleViolation("Konto źródłowe i docelowe muszą być różne.", "target_account")
    else:
        _validate_category(new_cat, hid, tx.tx_type)
    _validate_amount(new_amount); _validate_date(new_date)
    tags = changes.get("tags")
    if tags is not None:
        _validate_tags(tags, hid)
    _apply(tx, -1)  # cofnij wpływ starej wersji
    tx.refresh_from_db()
    tx.account, tx.category, tx.target_account = new_account, new_cat, new_target
    tx.amount_gr, tx.tx_date = new_amount, new_date
    if "description" in changes:
        tx.description = changes["description"] or ""
    tx.save()
    _apply(tx, +1)
    if tags is not None:
        TransactionTag.objects.filter(transaction=tx).delete()
        for t in tags:
            TransactionTag.objects.create(transaction=tx, tag=t)
    warning = budget_warning(tx.category, tx.tx_date) if tx.tx_type == "expense" else None
    return tx, warning, balances(*old_accounts, tx.account_id, *( [tx.target_account_id] if tx.target_account_id else []))


# ---------- T3 ----------
@transaction.atomic
def delete_transaction(*, user, tx):
    assert_member(user, tx.account.household_id)
    changed = Transaction.objects.filter(pk=tx.pk, is_active=True).update(is_active=False)
    if changed:  # powtórne wywołanie nie zmienia salda
        _apply(tx, -1)
    return balances(tx.account_id, *([tx.target_account_id] if tx.target_account_id else []))


@transaction.atomic
def restore_transaction(*, user, tx):
    assert_member(user, tx.account.household_id)
    for acc in filter(None, [tx.account, tx.target_account]):
        if not acc.is_active:
            raise BusinessRuleViolation("Nie można przywrócić transakcji z nieaktywnym kontem.", "account")
    if Transaction.objects.filter(pk=tx.pk, is_active=False).update(is_active=True):
        _apply(tx, +1)
    return balances(tx.account_id, *([tx.target_account_id] if tx.target_account_id else []))


# ---------- T4 ----------
@transaction.atomic
def transfer_between_accounts(*, user, source, target, amount_gr, tx_date, description="", tags=()):
    hid = source.household_id
    assert_member(user, hid)
    if source.id == target.id:
        raise BusinessRuleViolation("Konto źródłowe i docelowe muszą być różne.", "target_account")
    _validate_account(source, hid, "account"); _validate_account(target, hid, "target_account")
    _validate_amount(amount_gr); _validate_date(tx_date); _validate_tags(tags, hid)
    tx = _create_tx(user=user, account=source, target_account=target, category=None, tx_type="transfer",
                    amount_gr=amount_gr, tx_date=tx_date, description=description, tags=tags)
    return tx, balances(source.id, target.id)


# ---------- T5: gospodarstwa i członkowie ----------
@transaction.atomic
def create_household(*, user, name):
    h = Household.objects.create(name=name, created_by=user)
    HouseholdMember.objects.create(household=h, user=user, role="admin", status="active",
                                   joined_at=timezone.now())
    return h


def _active_admins(household_id):
    return HouseholdMember.objects.filter(household_id=household_id, role="admin", status="active", is_active=True)


@transaction.atomic
def invite_member(*, user, household_id, identifier, role="member"):
    get_membership(user, household_id, admin=True)
    invitee = (AppUser.objects.filter(username__iexact=identifier).first()
               or AppUser.objects.filter(email__iexact=identifier).first())
    if not invitee or not invitee.is_active:
        raise NotFound("Nie znaleziono użytkownika.")
    existing = HouseholdMember.objects.filter(household_id=household_id, user=invitee).first()
    if existing and existing.is_active:
        raise Conflict("Użytkownik jest już członkiem gospodarstwa." if existing.status == "active"
                       else "Użytkownik ma już oczekujące zaproszenie.")
    if existing:  # ponowne zaproszenie przez reaktywację wiersza (UNIQUE)
        existing.is_active, existing.status, existing.role = True, "invited", role
        existing.joined_at, existing.invited_by = None, user
        existing.save()
        return existing
    return HouseholdMember.objects.create(household_id=household_id, user=invitee, role=role,
                                          status="invited", invited_by=user)


@transaction.atomic
def accept_invitation(*, user, member):
    if member.user_id != user.id:
        raise NotFound("Nie znaleziono zaproszenia.")
    if member.status != "invited" or not member.is_active:
        raise Conflict("To zaproszenie nie jest już aktualne.")
    member.status, member.joined_at = "active", timezone.now()
    member.save()
    return member


@transaction.atomic
def decline_invitation(*, user, member):
    if member.user_id != user.id:
        raise NotFound("Nie znaleziono zaproszenia.")
    if member.status != "invited" or not member.is_active:
        raise Conflict("To zaproszenie nie jest już aktualne.")
    member.is_active = False
    member.save()
    return member


def _guard_last_admin(member):
    if member.role == "admin" and member.status == "active" and _active_admins(member.household_id).count() <= 1:
        raise Conflict("Nie można usunąć ani zdegradować ostatniego administratora.")


@transaction.atomic
def remove_member(*, user, household_id, member):
    if member.household_id != household_id or not member.is_active:
        raise NotFound("Nie znaleziono członka.")
    if member.user_id != user.id:  # opuszczenie gospodarstwa nie wymaga roli admina
        get_membership(user, household_id, admin=True)
    else:
        get_membership(user, household_id)
    _guard_last_admin(member)
    member.is_active = False
    member.save()
    return member


@transaction.atomic
def change_member_role(*, user, household_id, member, role):
    get_membership(user, household_id, admin=True)
    if member.household_id != household_id or not member.is_active or member.status != "active":
        raise NotFound("Nie znaleziono członka.")
    if role != "admin":
        _guard_last_admin(member)
    member.role = role
    member.save()
    return member


# ---------- T6 ----------
@transaction.atomic
def set_monthly_limit(*, user, category, month, limit_gr, warning_pct=80):
    assert_member(user, category.household_id)
    if category.category_type != "expense":
        raise BusinessRuleViolation("Limit można ustawić tylko dla kategorii wydatków.", "category")
    if not category.is_active:
        raise BusinessRuleViolation("Kategoria jest nieaktywna.", "category")
    _validate_amount(limit_gr, "limit_gr")
    if not 1 <= warning_pct <= 100:
        raise BusinessRuleViolation("Próg ostrzeżenia musi mieścić się w zakresie 1–100.", "warning_pct")
    month = dates.month_start(month)
    obj, created = MonthlyLimit.objects.update_or_create(
        category=category, month=month,
        defaults={"limit_gr": limit_gr, "warning_pct": warning_pct, "is_active": True})
    return obj, created


# ---------- T7 ----------
def create_rule(*, user, account, category, tx_type, amount_gr, frequency, start_date, day_of_month=None,
                end_date=None, description=""):
    hid = account.household_id
    assert_member(user, hid)
    _validate_account(account, hid); _validate_category(category, hid, tx_type)
    _validate_amount(amount_gr)
    if frequency in ("monthly", "yearly") and not day_of_month:
        raise BusinessRuleViolation("Reguła miesięczna i roczna wymaga dnia miesiąca.", "day_of_month")
    if end_date and end_date < start_date:
        raise BusinessRuleViolation("Data końca nie może być wcześniejsza niż początku.", "end_date")
    first = dates.first_run(frequency, start_date, day_of_month)
    with transaction.atomic():
        return RecurringRule.objects.create(
            account=account, category=category, created_by=user, tx_type=tx_type, amount_gr=amount_gr,
            description=description, frequency=frequency, day_of_month=day_of_month, start_date=start_date,
            end_date=end_date, next_run_date=first,
            status="ended" if end_date and first > end_date else "active")


def _process_rule(rule, today):
    created = 0
    with transaction.atomic():
        rule = RecurringRule.objects.select_related("account", "category").get(pk=rule.pk)
        if rule.status != "active" or not rule.is_active:
            return 0
        run = rule.next_run_date
        while run <= today and (rule.end_date is None or run <= rule.end_date):
            _validate_account(rule.account, rule.account.household_id)
            _validate_category(rule.category, rule.account.household_id, rule.tx_type)
            if not Transaction.objects.filter(recurring_rule=rule, tx_date=run).exists():
                _create_tx(user=rule.created_by, account=rule.account, category=rule.category,
                           tx_type=rule.tx_type, amount_gr=rule.amount_gr, tx_date=run,
                           description=rule.description, recurring_rule=rule)
                created += 1
            run = dates.next_run(rule.frequency, run, rule.day_of_month, rule.start_date)
        rule.next_run_date = run
        if rule.end_date and run > rule.end_date:
            rule.status = "ended"
        rule.save()
    return created


def generate_recurring_transactions(*, today=None, household_id=None):
    """Dla każdej reguły osobna transakcja bazy; błąd jednej reguły nie blokuje pozostałych."""
    today = today or timezone.localdate()
    rules = RecurringRule.objects.filter(status="active", is_active=True, next_run_date__lte=today)
    if household_id:
        rules = rules.filter(account__household_id=household_id)
    result = {"created": 0, "rules_processed": 0, "errors": []}
    for rule in rules.order_by("id"):
        try:
            result["created"] += _process_rule(rule, today)
            result["rules_processed"] += 1
        except (BusinessRuleViolation, IntegrityError) as exc:
            log.error("Reguła %s pominięta: %s", rule.pk, exc)
            result["errors"].append({"rule_id": rule.pk, "error": str(exc)})
    return result


# ---------- T8 ----------
def _goal_saved(goal):
    return GoalContribution.objects.filter(goal=goal, is_active=True).aggregate(s=Sum("amount_gr"))["s"] or 0


def _recalc_goal(goal):
    saved = _goal_saved(goal)
    if goal.status == "in_progress" and saved >= goal.target_gr:
        goal.status, goal.achieved_at = "achieved", timezone.now()
    elif goal.status == "achieved" and saved < goal.target_gr:
        goal.status, goal.achieved_at = "in_progress", None
    goal.save()
    return saved


@transaction.atomic
def add_goal_contribution(*, user, goal, amount_gr, contributed_on):
    assert_member(user, goal.household_id)
    goal = SavingsGoal.objects.get(pk=goal.pk)
    if not goal.is_active or goal.status != "in_progress":
        raise Conflict("Wpłaty są możliwe tylko na cel w toku (nie zrealizowany ani anulowany).")
    _validate_amount(amount_gr); _validate_date(contributed_on, "contributed_on")
    c = GoalContribution.objects.create(goal=goal, user=user, amount_gr=amount_gr, contributed_on=contributed_on)
    saved = _recalc_goal(goal)
    return c, goal, saved


@transaction.atomic
def delete_goal_contribution(*, user, contribution):
    goal = contribution.goal
    assert_member(user, goal.household_id)
    if goal.status == "cancelled":
        raise Conflict("Cel został anulowany.")
    contribution.is_active = False
    contribution.save()
    return goal, _recalc_goal(goal)


@transaction.atomic
def cancel_goal(*, user, goal):
    assert_member(user, goal.household_id)
    if goal.status == "achieved":
        raise Conflict("Nie można anulować zrealizowanego celu.")
    goal.status, goal.achieved_at = "cancelled", None
    goal.save()
    return goal


def balance_check(household_id):
    from .models import AccountBalanceCheckView
    return list(AccountBalanceCheckView.objects.filter(household_id=household_id).values())
