from __future__ import annotations
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from . import dates
from .exceptions import (
    ServiceConflict,
    ServiceError,
    ServiceNotFound,
    ServicePermissionError,
    translate_integrity_error,
)
from .models import (
    Account,
    BudgetUsage,
    Category,
    GoalContribution,
    Household,
    HouseholdMember,
    MonthlyLimit,
    RecurringRule,
    SavingsGoal,
    Tag,
    Transaction,
    User,
    UserProfile,
)

logger = logging.getLogger("budget")

_UNSET = object()

DEFAULT_CATEGORIES = [
    ("Jedzenie", "expense"),
    ("Mieszkanie", "expense"),
    ("Transport", "expense"),
    ("Zdrowie", "expense"),
    ("Rozrywka", "expense"),
    ("Rachunki i abonamenty", "expense"),
    ("Inne wydatki", "expense"),
    ("Wynagrodzenie", "income"),
    ("Inne przychody", "income"),
]

def get_active_membership(user: User, household_id: int) -> HouseholdMember:
    membership = (
        HouseholdMember.objects.select_related("household")
        .filter(
            user=user,
            household_id=household_id,
            household__is_active=True,
            status=HouseholdMember.Status.ACTIVE,
            is_active=True,
        )
        .first()
    )
    if membership is None:
        raise ServiceNotFound("Gospodarstwo nie istnieje lub nie jesteś jego członkiem.")
    return membership

def assert_member(user: User, household_id: int) -> HouseholdMember:
    return get_active_membership(user, household_id)

def assert_admin(user: User, household_id: int) -> HouseholdMember:
    membership = get_active_membership(user, household_id)
    if membership.role != HouseholdMember.Role.ADMIN:
        raise ServicePermissionError("Operacja wymaga roli administratora gospodarstwa.")
    return membership

def _validate_amount(amount_gr, field_name="amount_gr"):
    if isinstance(amount_gr, bool) or not isinstance(amount_gr, int):
        raise ServiceError("Kwota musi być liczbą całkowitą w groszach.", field=field_name)
    if amount_gr <= 0:
        raise ServiceError("Kwota musi być większa od zera.", field=field_name)
    if amount_gr > 10**12:
        raise ServiceError("Kwota jest zbyt duża.", field=field_name)

def _validate_account(account: Account, household_id: int, field_name="account"):
    if account.household_id != household_id:
        raise ServiceError("Konto nie należy do tego gospodarstwa.", field=field_name)
    if not account.is_active:
        raise ServiceError("Konto jest nieaktywne.", field=field_name)

def _validate_category(category: Category, household_id: int, tx_type: str, field_name="category"):
    if category.household_id != household_id:
        raise ServiceError("Kategoria nie należy do tego gospodarstwa.", field=field_name)
    if not category.is_active:
        raise ServiceError("Kategoria jest nieaktywna.", field=field_name)
    if category.category_type != tx_type:
        raise ServiceError(
            "Typ kategorii musi być zgodny z typem transakcji "
            f"(kategoria: {category.category_type}, transakcja: {tx_type}).",
            field=field_name,
        )

def _validate_tags(tags, household_id: int):
    tags = list(tags or [])
    for tag in tags:
        if tag.household_id != household_id or not tag.is_active:
            raise ServiceError(f"Tag „{tag.name}” nie należy do gospodarstwa lub jest nieaktywny.", field="tag_ids")
    return tags

def _validate_date(value, field_name="tx_date"):
    if not isinstance(value, date):
        raise ServiceError("Data jest wymagana.", field=field_name)

def _change_balance(account_id: int, delta: int):
    if delta:
        Account.objects.filter(pk=account_id).update(
            balance_gr=F("balance_gr") + delta, updated_at=timezone.now()
        )

def _balance_effects(tx: Transaction) -> list[tuple[int, int]]:
    if tx.tx_type == Transaction.Type.INCOME:
        return [(tx.account_id, tx.amount_gr)]
    if tx.tx_type == Transaction.Type.EXPENSE:
        return [(tx.account_id, -tx.amount_gr)]
    return [(tx.account_id, -tx.amount_gr), (tx.target_account_id, tx.amount_gr)]

def _apply(tx: Transaction, sign: int = 1):
    for account_id, delta in _balance_effects(tx):
        _change_balance(account_id, sign * delta)

def budget_warning(category: Category | None, tx_date: date) -> dict | None:
    if category is None or category.category_type != Category.Type.EXPENSE:
        return None
    usage = BudgetUsage.objects.filter(category_id=category.id, month=dates.first_of_month(tx_date)).first()
    if usage is None or usage.status == "ok":
        return None
    message = (
        f"Przekroczono limit kategorii „{usage.category_name}”"
        if usage.status == "exceeded"
        else f"Wykorzystano {usage.usage_pct:.0f}% limitu kategorii „{usage.category_name}”"
    )
    return {
        "status": usage.status,
        "message": message,
        "category_id": usage.category_id,
        "category_name": usage.category_name,
        "month": usage.month.isoformat(),
        "limit_gr": usage.limit_gr,
        "spent_gr": usage.spent_gr,
        "remaining_gr": usage.remaining_gr,
        "usage_pct": usage.usage_pct,
        "warning_pct": usage.warning_pct,
    }

@transaction.atomic
def register_user(*, username: str, email: str, password: str, first_name="", last_name="", display_name=""):
    if User.objects.filter(username__iexact=username).exists():
        raise ServiceError("Login jest już zajęty.", field="username")
    if User.objects.filter(email__iexact=email).exists():
        raise ServiceError("Adres e-mail jest już zarejestrowany.", field="email")
    user = User(username=username, email=email.lower(), first_name=first_name, last_name=last_name)
    validate_password(password, user)
    user.set_password(password)
    user.save()
    profile = user.profile
    profile.display_name = display_name or f"{first_name} {last_name}".strip() or username
    profile.save()
    return user

@transaction.atomic
def create_household(*, user: User, name: str, currency_code: str = "PLN", with_default_categories=True):
    household = Household.objects.create(name=name, currency_code=currency_code.upper())
    HouseholdMember.objects.create(
        household=household,
        user=user,
        role=HouseholdMember.Role.ADMIN,
        status=HouseholdMember.Status.ACTIVE,
        joined_at=timezone.now(),
    )
    if with_default_categories:
        Category.objects.bulk_create(
            [Category(household=household, name=n, category_type=t) for n, t in DEFAULT_CATEGORIES]
        )
    profile = UserProfile.objects.filter(user=user).first()
    if profile and profile.default_household_id is None:
        profile.default_household = household
        profile.save(update_fields=["default_household", "updated_at"])
    return household

@transaction.atomic
def invite_member(*, admin: User, household_id: int, identifier: str) -> HouseholdMember:
    assert_admin(admin, household_id)
    identifier = (identifier or "").strip()
    invitee = (
        User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier), is_active=True).first()
    )
    if invitee is None:
        raise ServiceNotFound("Użytkownik o podanym loginie lub adresie e-mail nie istnieje.", field="identifier")

    membership = HouseholdMember.objects.filter(household_id=household_id, user=invitee).first()
    if membership and membership.is_active:
        if membership.status == HouseholdMember.Status.ACTIVE:
            raise ServiceConflict("Użytkownik jest już członkiem gospodarstwa.", field="identifier")
        raise ServiceConflict("Użytkownik ma już oczekujące zaproszenie.", field="identifier")

    if membership:
        membership.role = HouseholdMember.Role.MEMBER
        membership.status = HouseholdMember.Status.INVITED
        membership.invited_by = admin
        membership.joined_at = None
        membership.is_active = True
        membership.save()
        return membership
    return HouseholdMember.objects.create(
        household_id=household_id,
        user=invitee,
        role=HouseholdMember.Role.MEMBER,
        status=HouseholdMember.Status.INVITED,
        invited_by=admin,
    )
def _get_invitation(user: User, membership_id: int) -> HouseholdMember:
    membership = HouseholdMember.objects.filter(
        pk=membership_id, user=user, status=HouseholdMember.Status.INVITED, is_active=True
    ).first()
    if membership is None:
        raise ServiceNotFound("Zaproszenie nie istnieje lub zostało już rozpatrzone.")
    return membership

@transaction.atomic
def accept_invitation(*, user: User, membership_id: int) -> HouseholdMember:
    membership = _get_invitation(user, membership_id)
    membership.status = HouseholdMember.Status.ACTIVE
    membership.joined_at = timezone.now()
    membership.save(update_fields=["status", "joined_at", "updated_at"])
    profile = UserProfile.objects.filter(user=user).first()
    if profile and profile.default_household_id is None:
        profile.default_household_id = membership.household_id
        profile.save(update_fields=["default_household", "updated_at"])
    return membership

@transaction.atomic
def decline_invitation(*, user: User, membership_id: int) -> HouseholdMember:
    membership = _get_invitation(user, membership_id)
    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])
    return membership

def _active_admin_count(household_id: int) -> int:
    return HouseholdMember.objects.filter(
        household_id=household_id,
        role=HouseholdMember.Role.ADMIN,
        status=HouseholdMember.Status.ACTIVE,
        is_active=True,
    ).count()

@transaction.atomic
def remove_member(*, actor: User, household_id: int, membership_id: int) -> HouseholdMember:
    actor_membership = assert_member(actor, household_id)
    membership = HouseholdMember.objects.filter(pk=membership_id, household_id=household_id, is_active=True).first()
    if membership is None:
        raise ServiceNotFound("Członek gospodarstwa nie istnieje.")
    leaving_self = membership.user_id == actor.id
    if not leaving_self and actor_membership.role != HouseholdMember.Role.ADMIN:
        raise ServicePermissionError("Tylko administrator może usuwać członków gospodarstwa.")
    if (
        membership.role == HouseholdMember.Role.ADMIN
        and membership.status == HouseholdMember.Status.ACTIVE
        and _active_admin_count(household_id) <= 1
    ):
        raise ServiceConflict("Nie można usunąć ostatniego administratora gospodarstwa.")
    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])
    UserProfile.objects.filter(user_id=membership.user_id, default_household_id=household_id).update(
        default_household=None, updated_at=timezone.now()
    )
    return membership

@transaction.atomic
def change_member_role(*, admin: User, household_id: int, membership_id: int, role: str) -> HouseholdMember:
    assert_admin(admin, household_id)
    if role not in HouseholdMember.Role.values:
        raise ServiceError("Nieprawidłowa rola.", field="role")
    membership = HouseholdMember.objects.filter(
        pk=membership_id, household_id=household_id, is_active=True, status=HouseholdMember.Status.ACTIVE
    ).first()
    if membership is None:
        raise ServiceNotFound("Aktywny członek gospodarstwa nie istnieje.")
    if membership.role == HouseholdMember.Role.ADMIN and role != HouseholdMember.Role.ADMIN:
        if _active_admin_count(household_id) <= 1:
            raise ServiceConflict("Gospodarstwo musi mieć co najmniej jednego administratora.")
    membership.role = role
    membership.save(update_fields=["role", "updated_at"])
    return membership

@transaction.atomic
def create_account(*, user: User, household_id: int, name: str, account_type: str, initial_balance_gr: int = 0):
    assert_member(user, household_id)
    return Account.objects.create(
        household_id=household_id,
        name=name,
        account_type=account_type,
        initial_balance_gr=initial_balance_gr,
        balance_gr=initial_balance_gr,
    )

@transaction.atomic
def update_account(*, user: User, account: Account, **changes) -> Account:
    assert_member(user, account.household_id)
    account = Account.objects.get(pk=account.pk)
    if "initial_balance_gr" in changes:
        delta = changes["initial_balance_gr"] - account.initial_balance_gr
        _change_balance(account.pk, delta)
        account.refresh_from_db(fields=["balance_gr"])
    for name in ("name", "account_type", "initial_balance_gr", "is_active"):
        if name in changes:
            setattr(account, name, changes[name])
    account.save()
    return account

@transaction.atomic
def add_transaction(
    *, user: User, account: Account, category: Category, tx_type: str, amount_gr: int, tx_date: date,
    description: str = "", tags=(), recurring_rule: RecurringRule | None = None,
):
    if tx_type not in (Transaction.Type.INCOME, Transaction.Type.EXPENSE):
        raise ServiceError("Typ transakcji musi być „income” lub „expense”. Do przelewu użyj T4.", field="tx_type")
    if recurring_rule is None:
        assert_member(user, account.household_id)
    _validate_account(account, account.household_id)
    _validate_category(category, account.household_id, tx_type)
    _validate_amount(amount_gr)
    _validate_date(tx_date)
    tags = _validate_tags(tags, account.household_id)
    tx = Transaction.objects.create(
        account=account,
        category=category,
        created_by=user,
        recurring_rule=recurring_rule,
        tx_type=tx_type,
        amount_gr=amount_gr,
        tx_date=tx_date,
        description=description,
    )
    _apply(tx, +1)
    if tags:
        tx.tags.set(tags)
    return tx, budget_warning(category, tx_date)

@transaction.atomic
def transfer_between_accounts(
    *, user: User, source: Account, target: Account, amount_gr: int, tx_date: date, description: str = "", tags=()
):
    assert_member(user, source.household_id)
    _validate_account(source, source.household_id, "account")
    _validate_account(target, source.household_id, "target_account")
    if source.pk == target.pk:
        raise ServiceError("Konto źródłowe i docelowe muszą być różne.", field="target_account")
    _validate_amount(amount_gr)
    _validate_date(tx_date)
    tags = _validate_tags(tags, source.household_id)
    tx = Transaction.objects.create(
        account=source,
        target_account=target,
        category=None,
        created_by=user,
        tx_type=Transaction.Type.TRANSFER,
        amount_gr=amount_gr,
        tx_date=tx_date,
        description=description,
    )
    _apply(tx, +1)
    if tags:
        tx.tags.set(tags)
    return tx

@transaction.atomic
def update_transaction(
    *, user: User, tx: Transaction, account=_UNSET, target_account=_UNSET, category=_UNSET,
    amount_gr=_UNSET, tx_date=_UNSET, description=_UNSET, tags=_UNSET, tx_type=_UNSET,):
    tx = Transaction.objects.select_related("account").get(pk=tx.pk)
    household_id = tx.account.household_id
    assert_member(user, household_id)
    if not tx.is_active:
        raise ServiceConflict("Nie można edytować usuniętej transakcji.")
    if tx_type is not _UNSET and tx_type != tx.tx_type:
        raise ServiceError("Zmiana typu transakcji nie jest dozwolona.", field="tx_type")
    _apply(tx, -1)
    if account is not _UNSET:
        _validate_account(account, household_id, "account")
        tx.account = account
    if amount_gr is not _UNSET:
        _validate_amount(amount_gr)
        tx.amount_gr = amount_gr
    if tx_date is not _UNSET:
        _validate_date(tx_date)
        tx.tx_date = tx_date
    if description is not _UNSET:
        tx.description = description
    if tx.tx_type == Transaction.Type.TRANSFER:
        if category is not _UNSET and category is not None:
            raise ServiceError("Przelew nie może mieć kategorii.", field="category")
        if target_account is not _UNSET:
            _validate_account(target_account, household_id, "target_account")
            tx.target_account = target_account
        if tx.account_id == tx.target_account_id:
            raise ServiceError("Konto źródłowe i docelowe muszą być różne.", field="target_account")
    else:
        if target_account is not _UNSET and target_account is not None:
            raise ServiceError("Konto docelowe dotyczy tylko przelewu.", field="target_account")
        if category is not _UNSET:
            if category is None:
                raise ServiceError("Kategoria jest wymagana.", field="category")
            tx.category = category
        _validate_category(tx.category, household_id, tx.tx_type)
    tx.save()
    _apply(tx, +1)
    if tags is not _UNSET:
        tx.tags.set(_validate_tags(tags, household_id))
    return tx, budget_warning(tx.category, tx.tx_date)

@transaction.atomic
def delete_transaction(*, user: User, tx: Transaction) -> Transaction:
    tx = Transaction.objects.select_related("account").get(pk=tx.pk)
    assert_member(user, tx.account.household_id)
    changed = Transaction.objects.filter(pk=tx.pk, is_active=True).update(is_active=False, updated_at=timezone.now())
    if changed:
        _apply(tx, -1)
    tx.refresh_from_db()
    return tx

@transaction.atomic
def restore_transaction(*, user: User, tx: Transaction) -> Transaction:
    tx = Transaction.objects.select_related("account", "target_account", "category").get(pk=tx.pk)
    household_id = tx.account.household_id
    assert_member(user, household_id)
    _validate_account(tx.account, household_id, "account")
    if tx.target_account_id:
        _validate_account(tx.target_account, household_id, "target_account")
    changed = Transaction.objects.filter(pk=tx.pk, is_active=False).update(is_active=True, updated_at=timezone.now())
    if changed:
        _apply(tx, +1)
    tx.refresh_from_db()
    return tx

@transaction.atomic
def set_monthly_limit(*, user: User, category: Category, month: date, limit_gr: int, warning_pct: int = 80):
    assert_member(user, category.household_id)
    if category.category_type != Category.Type.EXPENSE:
        raise ServiceError("Limit można ustawić tylko dla kategorii wydatków.", field="category")
    if not category.is_active:
        raise ServiceError("Kategoria jest nieaktywna.", field="category")
    _validate_amount(limit_gr, "limit_gr")
    if not isinstance(warning_pct, int) or not 1 <= warning_pct <= 100:
        raise ServiceError("Próg ostrzeżenia musi mieścić się w zakresie 1–100%.", field="warning_pct")
    month = dates.first_of_month(month)
    limit, created = MonthlyLimit.objects.update_or_create(
        category=category,
        month=month,
        defaults={"limit_gr": limit_gr, "warning_pct": warning_pct, "is_active": True},
    )
    return limit, created

@transaction.atomic
def deactivate_monthly_limit(*, user: User, limit: MonthlyLimit) -> MonthlyLimit:
    assert_member(user, limit.category.household_id)
    limit.is_active = False
    limit.save(update_fields=["is_active", "updated_at"])
    return limit
    
def _validate_rule_schedule(frequency, day_of_month, start_date, end_date):
    if frequency not in RecurringRule.Frequency.values:
        raise ServiceError("Nieprawidłowa częstotliwość.", field="frequency")
    if frequency != RecurringRule.Frequency.WEEKLY and day_of_month is None:
        raise ServiceError("Dzień miesiąca jest wymagany dla reguły miesięcznej i rocznej.", field="day_of_month")
    if day_of_month is not None and not 1 <= day_of_month <= 31:
        raise ServiceError("Dzień miesiąca musi mieścić się w zakresie 1–31.", field="day_of_month")
    _validate_date(start_date, "start_date")
    if end_date is not None and end_date < start_date:
        raise ServiceError("Data końca nie może być wcześniejsza niż data początku.", field="end_date")

@transaction.atomic
def create_recurring_rule(
    *, user: User, account: Account, category: Category, amount_gr: int, frequency: str,
    start_date: date, day_of_month: int | None = None, end_date: date | None = None, description: str = "",
):
    household_id = account.household_id
    assert_member(user, household_id)
    _validate_account(account, household_id)
    tx_type = category.category_type
    _validate_category(category, household_id, tx_type)
    _validate_amount(amount_gr)
    if frequency == RecurringRule.Frequency.WEEKLY:
        day_of_month = None
    _validate_rule_schedule(frequency, day_of_month, start_date, end_date)
    next_run = dates.occurrence_on_or_after(
        frequency=frequency, start_date=start_date, day_of_month=day_of_month, d=start_date
    )
    return RecurringRule.objects.create(
        account=account,
        category=category,
        created_by=user,
        tx_type=tx_type,
        amount_gr=amount_gr,
        description=description,
        frequency=frequency,
        day_of_month=day_of_month,
        start_date=start_date,
        end_date=end_date,
        next_run_date=next_run,
    )

@transaction.atomic
def update_recurring_rule(*, user: User, rule: RecurringRule, **changes) -> RecurringRule:
    rule = RecurringRule.objects.select_related("account", "category").get(pk=rule.pk)
    household_id = rule.account.household_id
    assert_member(user, household_id)
    if not rule.is_active:
        raise ServiceConflict("Reguła jest nieaktywna.")
    if "account" in changes:
        _validate_account(changes["account"], household_id)
        rule.account = changes["account"]
    if "category" in changes:
        _validate_category(changes["category"], household_id, changes["category"].category_type)
        rule.category = changes["category"]
        rule.tx_type = rule.category.category_type
    if "amount_gr" in changes:
        _validate_amount(changes["amount_gr"])
        rule.amount_gr = changes["amount_gr"]
    if "description" in changes:
        rule.description = changes["description"]
    schedule_fields = {"frequency", "day_of_month", "start_date", "end_date"}
    if schedule_fields & changes.keys():
        for name in schedule_fields & changes.keys():
            setattr(rule, name, changes[name])
        if rule.frequency == RecurringRule.Frequency.WEEKLY:
            rule.day_of_month = None
        _validate_rule_schedule(rule.frequency, rule.day_of_month, rule.start_date, rule.end_date)
        last = rule.transactions.order_by("-tx_date").values_list("tx_date", flat=True).first()
        from_date = rule.start_date if last is None else max(rule.start_date, last + timedelta(days=1))
        rule.next_run_date = dates.occurrence_on_or_after(
            frequency=rule.frequency, start_date=rule.start_date, day_of_month=rule.day_of_month, d=from_date
        )
    rule.save()
    return rule

@transaction.atomic
def set_rule_status(*, user: User, rule: RecurringRule, status: str) -> RecurringRule:
    """Wstrzymanie / wznowienie reguły. Po wznowieniu zaległe terminy są nadrabiane przez T7."""
    assert_member(user, rule.account.household_id)
    if not rule.is_active:
        raise ServiceConflict("Reguła jest nieaktywna.")
    if status not in RecurringRule.Status.values:
        raise ServiceError("Nieprawidłowy status reguły.", field="status")
    rule.status = status
    rule.save(update_fields=["status", "updated_at"])
    return rule

@transaction.atomic
def deactivate_rule(*, user: User, rule: RecurringRule) -> RecurringRule:
    assert_member(user, rule.account.household_id)
    rule.is_active = False
    rule.save(update_fields=["is_active", "updated_at"])
    return rule

@dataclass
class GenerationResult:
    rules_processed: int = 0
    created: int = 0
    skipped: int = 0
    rules_finished: int = 0
    errors: list = field(default_factory=list)
    def as_dict(self):
        return {
            "rules_processed": self.rules_processed,
            "created": self.created,
            "skipped": self.skipped,
            "rules_finished": self.rules_finished,
            "errors": self.errors,
        }

MAX_OCCURRENCES_PER_RUN = 1000
def _process_rule(rule_id: int, today: date, result: GenerationResult):
    with transaction.atomic():
        rule = RecurringRule.objects.select_related("account", "category", "created_by").get(pk=rule_id)
        household_id = rule.account.household_id
        iterations = 0
        while rule.next_run_date <= today and (rule.end_date is None or rule.next_run_date <= rule.end_date):
            iterations += 1
            if iterations > MAX_OCCURRENCES_PER_RUN:
                raise ServiceError("Przekroczono limit generowanych wystąpień w jednym przebiegu.")
            run_date = rule.next_run_date
            if Transaction.objects.filter(recurring_rule=rule, tx_date=run_date).exists():
                result.skipped += 1
            else:
                _validate_account(rule.account, household_id)
                _validate_category(rule.category, household_id, rule.tx_type)
                tx = Transaction.objects.create(
                    account=rule.account,
                    category=rule.category,
                    created_by=rule.created_by,
                    recurring_rule=rule,
                    tx_type=rule.tx_type,
                    amount_gr=rule.amount_gr,
                    tx_date=run_date,
                    description=rule.description,
                )
                _apply(tx, +1)
                result.created += 1
            rule.next_run_date = dates.next_occurrence(
                frequency=rule.frequency, start_date=rule.start_date, day_of_month=rule.day_of_month, after=run_date
            )
        if rule.end_date is not None and rule.next_run_date > rule.end_date:
            rule.is_active = False
            result.rules_finished += 1
        rule.save(update_fields=["next_run_date", "is_active", "updated_at"])

def generate_recurring_transactions(*, today: date | None = None, household_id: int | None = None) -> GenerationResult:
    today = today or timezone.localdate()
    due = RecurringRule.objects.filter(
        is_active=True, status=RecurringRule.Status.ACTIVE, next_run_date__lte=today
    )
    if household_id is not None:
        due = due.filter(account__household_id=household_id)
    result = GenerationResult()
    for rule_id in due.order_by("next_run_date", "id").values_list("id", flat=True):
        result.rules_processed += 1
        try:
            _process_rule(rule_id, today, result)
        except (ServiceError, IntegrityError) as exc:
            message = exc.message if isinstance(exc, ServiceError) else translate_integrity_error(exc)
            logger.error("Reguła cykliczna %s: %s", rule_id, message)
            result.errors.append({"rule_id": rule_id, "message": message})
    return result

def _goal_saved_gr(goal_id: int) -> int:
    return (
        GoalContribution.objects.filter(goal_id=goal_id, is_active=True).aggregate(s=Sum("amount_gr"))["s"] or 0
    )

def _refresh_goal_status(goal: SavingsGoal) -> SavingsGoal:

    if goal.status == SavingsGoal.Status.CANCELLED:
        return goal
    saved = _goal_saved_gr(goal.pk)
    if saved >= goal.target_gr and goal.status != SavingsGoal.Status.ACHIEVED:
        goal.status = SavingsGoal.Status.ACHIEVED
        goal.achieved_at = timezone.now()
        goal.save(update_fields=["status", "achieved_at", "updated_at"])
    elif saved < goal.target_gr and goal.status == SavingsGoal.Status.ACHIEVED:
        goal.status = SavingsGoal.Status.IN_PROGRESS
        goal.achieved_at = None
        goal.save(update_fields=["status", "achieved_at", "updated_at"])
    return goal

@transaction.atomic
def create_goal(*, user: User, household_id: int, name: str, target_gr: int, deadline: date) -> SavingsGoal:
    assert_member(user, household_id)
    _validate_amount(target_gr, "target_gr")
    _validate_date(deadline, "deadline")
    return SavingsGoal.objects.create(household_id=household_id, name=name, target_gr=target_gr, deadline=deadline)

@transaction.atomic
def update_goal(*, user: User, goal: SavingsGoal, **changes) -> SavingsGoal:
    goal = SavingsGoal.objects.get(pk=goal.pk)
    assert_member(user, goal.household_id)
    if goal.status == SavingsGoal.Status.CANCELLED:
        raise ServiceConflict("Nie można edytować anulowanego celu.")
    if "target_gr" in changes:
        _validate_amount(changes["target_gr"], "target_gr")
    for name in ("name", "target_gr", "deadline"):
        if name in changes:
            setattr(goal, name, changes[name])
    goal.save()
    return _refresh_goal_status(goal)

@transaction.atomic
def cancel_goal(*, user: User, goal: SavingsGoal) -> SavingsGoal:
    goal = SavingsGoal.objects.get(pk=goal.pk)
    assert_member(user, goal.household_id)
    if goal.status != SavingsGoal.Status.IN_PROGRESS:
        raise ServiceConflict("Anulować można tylko cel w toku.")
    goal.status = SavingsGoal.Status.CANCELLED
    goal.save(update_fields=["status", "updated_at"])
    return goal

@transaction.atomic
def add_goal_contribution(
    *, user: User, goal: SavingsGoal, amount_gr: int, contributed_on: date, note: str = ""
) -> tuple[GoalContribution, SavingsGoal]:
    goal = SavingsGoal.objects.get(pk=goal.pk)
    assert_member(user, goal.household_id)
    if not goal.is_active or goal.status != SavingsGoal.Status.IN_PROGRESS:
        raise ServiceConflict("Wpłaty można dodawać tylko do celu w toku (nie zrealizowanego ani anulowanego).")
    _validate_amount(amount_gr)
    _validate_date(contributed_on, "contributed_on")
    contribution = GoalContribution.objects.create(
        goal=goal, user=user, amount_gr=amount_gr, contributed_on=contributed_on, note=note
    )
    return contribution, _refresh_goal_status(goal)

@transaction.atomic
def delete_goal_contribution(*, user: User, contribution: GoalContribution) -> SavingsGoal:
    goal = SavingsGoal.objects.get(pk=contribution.goal_id)
    assert_member(user, goal.household_id)
    if goal.status == SavingsGoal.Status.CANCELLED:
        raise ServiceConflict("Nie można zmieniać wpłat anulowanego celu.")
    GoalContribution.objects.filter(pk=contribution.pk).update(is_active=False, updated_at=timezone.now())
    return _refresh_goal_status(goal)
