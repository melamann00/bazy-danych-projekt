"""13 tabel ze słownika danych (Etap 2). Kwoty w groszach (*_gr)."""
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Lower
from django.db.models.lookups import Exact


class AuditModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True


class Strftime(Func):
    """strftime(fmt, kolumna) – używane w CHECK (dostępne także poza Django)."""
    function = "strftime"
    output_field = models.CharField()


class AppUser(AbstractUser):
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "app_user"


class UserProfile(AuditModel):
    user = models.OneToOneField(AppUser, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField(max_length=100, blank=True)
    currency = models.CharField(max_length=3, default="PLN")

    class Meta:
        db_table = "user_profile"


class Household(AuditModel):
    name = models.CharField(max_length=100)
    created_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "household"


class HouseholdMember(AuditModel):
    ROLES = [("admin", "admin"), ("member", "member")]
    STATUSES = [("invited", "invited"), ("active", "active")]
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(AppUser, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=ROLES, default="member")
    status = models.CharField(max_length=10, choices=STATUSES, default="invited")
    invited_by = models.ForeignKey(AppUser, null=True, on_delete=models.SET_NULL, related_name="+")
    joined_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "household_member"
        constraints = [
            models.UniqueConstraint(fields=["household", "user"], name="uq_member_household_user"),
            models.CheckConstraint(condition=Q(role__in=["admin", "member"]), name="ck_member_role"),
            models.CheckConstraint(condition=Q(status__in=["invited", "active"]), name="ck_member_status"),
            models.CheckConstraint(condition=Q(status="invited") | Q(joined_at__isnull=False),
                                   name="ck_member_joined_at"),
        ]


class Account(AuditModel):
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="accounts")
    name = models.CharField(max_length=100)
    account_type = models.CharField(max_length=20, default="checking")
    initial_balance_gr = models.BigIntegerField(default=0)
    balance_gr = models.BigIntegerField(default=0)  # kontrolowana denormalizacja (WF.10)

    class Meta:
        db_table = "account"
        constraints = [models.UniqueConstraint(Lower("name"), "household", name="uq_account_household_name")]


class Category(AuditModel):
    TYPES = [("income", "income"), ("expense", "expense")]
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=100)
    category_type = models.CharField(max_length=10, choices=TYPES)

    class Meta:
        db_table = "category"
        constraints = [
            models.UniqueConstraint(Lower("name"), "household", name="uq_category_household_name"),
            models.CheckConstraint(condition=Q(category_type__in=["income", "expense"]), name="ck_category_type"),
        ]


class Tag(AuditModel):
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=50)

    class Meta:
        db_table = "tag"
        constraints = [models.UniqueConstraint(Lower("name"), "household", name="uq_tag_household_name")]


class RecurringRule(AuditModel):
    FREQ = [("weekly", "weekly"), ("monthly", "monthly"), ("yearly", "yearly")]
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="rules")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="rules")
    created_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="+")
    tx_type = models.CharField(max_length=10)
    amount_gr = models.BigIntegerField()
    description = models.CharField(max_length=255, blank=True, default="")
    frequency = models.CharField(max_length=10, choices=FREQ)
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    next_run_date = models.DateField()
    status = models.CharField(max_length=10, default="active")  # active | paused | ended

    class Meta:
        db_table = "recurring_rule"
        indexes = [models.Index(fields=["status", "next_run_date"], name="ix_rule_status_next_run")]
        constraints = [
            models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_rule_amount"),
            models.CheckConstraint(condition=Q(tx_type__in=["income", "expense"]), name="ck_rule_tx_type"),
            models.CheckConstraint(condition=Q(frequency__in=["weekly", "monthly", "yearly"]), name="ck_rule_frequency"),
            models.CheckConstraint(condition=Q(status__in=["active", "paused", "ended"]), name="ck_rule_status"),
            models.CheckConstraint(condition=Q(frequency="weekly") | Q(day_of_month__isnull=False),
                                   name="ck_rule_day_required"),
            models.CheckConstraint(condition=Q(day_of_month__isnull=True) | Q(day_of_month__range=(1, 31)),
                                   name="ck_rule_day_range"),
            models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                                   name="ck_rule_end_after_start"),
        ]


class Transaction(AuditModel):
    TYPES = [("income", "income"), ("expense", "expense"), ("transfer", "transfer")]
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="transactions")
    target_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="incoming")
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.PROTECT, related_name="transactions")
    created_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="transactions")
    recurring_rule = models.ForeignKey(RecurringRule, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="transactions")
    tx_type = models.CharField(max_length=10, choices=TYPES)
    amount_gr = models.BigIntegerField()
    tx_date = models.DateField()
    description = models.CharField(max_length=255, blank=True, default="")
    tags = models.ManyToManyField(Tag, through="TransactionTag", related_name="transactions", blank=True)

    class Meta:
        db_table = "fin_transaction"
        indexes = [
            models.Index(fields=["account", "tx_date"], name="ix_tx_account_date"),
            models.Index(fields=["category", "tx_date"], name="ix_tx_category_date"),
            models.Index(fields=["target_account", "tx_date"], name="ix_tx_target_date"),
            models.Index(fields=["created_by", "tx_date"], name="ix_tx_user_date"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_tx_amount"),
            models.CheckConstraint(condition=Q(tx_type__in=["income", "expense", "transfer"]), name="ck_tx_type"),
            models.CheckConstraint(
                condition=(Q(tx_type="transfer", target_account__isnull=False, category__isnull=True)
                           & ~Q(target_account=F("account")))
                | (~Q(tx_type="transfer") & Q(target_account__isnull=True, category__isnull=False)),
                name="ck_tx_transfer_shape"),
            models.UniqueConstraint(fields=["recurring_rule", "tx_date"], name="uq_tx_rule_date"),
        ]


class TransactionTag(models.Model):
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)

    class Meta:
        db_table = "transaction_tag"
        constraints = [models.UniqueConstraint(fields=["transaction", "tag"], name="uq_txtag")]


class MonthlyLimit(AuditModel):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="limits")
    month = models.DateField()  # zawsze pierwszy dzień miesiąca
    limit_gr = models.BigIntegerField()
    warning_pct = models.PositiveSmallIntegerField(default=80)

    class Meta:
        db_table = "monthly_limit"
        constraints = [
            models.UniqueConstraint(fields=["category", "month"], name="uq_limit_category_month"),
            models.CheckConstraint(condition=Q(limit_gr__gt=0), name="ck_limit_amount"),
            models.CheckConstraint(condition=Q(warning_pct__range=(1, 100)), name="ck_limit_warning_pct"),
            models.CheckConstraint(condition=Exact(Strftime(Value("%d"), F("month")), Value("01")),
                                   name="ck_limit_first_day"),
        ]


class SavingsGoal(AuditModel):
    STATUSES = [("in_progress", "in_progress"), ("achieved", "achieved"), ("cancelled", "cancelled")]
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="goals")
    name = models.CharField(max_length=100)
    target_gr = models.BigIntegerField()
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="in_progress")
    achieved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "savings_goal"
        constraints = [
            models.CheckConstraint(condition=Q(target_gr__gt=0), name="ck_goal_target"),
            models.CheckConstraint(condition=Q(status__in=["in_progress", "achieved", "cancelled"]),
                                   name="ck_goal_status"),
            models.CheckConstraint(
                condition=(Q(status="achieved") & Q(achieved_at__isnull=False))
                | (~Q(status="achieved") & Q(achieved_at__isnull=True)),
                name="ck_goal_achieved_at"),
        ]


class GoalContribution(AuditModel):
    goal = models.ForeignKey(SavingsGoal, on_delete=models.CASCADE, related_name="contributions")
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="+")
    amount_gr = models.BigIntegerField()
    contributed_on = models.DateField()

    class Meta:
        db_table = "goal_contribution"
        constraints = [models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_contribution_amount")]


# Modele niezarządzane dla widoków (migracja 0002)
class BudgetUsageView(models.Model):
    limit_id = models.BigIntegerField(primary_key=True)
    household_id = models.BigIntegerField()
    category_id = models.BigIntegerField()
    category_name = models.CharField(max_length=100)
    month = models.DateField()
    limit_gr = models.BigIntegerField()
    warning_pct = models.IntegerField()
    spent_gr = models.BigIntegerField()
    remaining_gr = models.BigIntegerField()
    usage_pct = models.FloatField()
    status = models.CharField(max_length=10)

    class Meta:
        managed = False
        db_table = "v_budget_usage"


class GoalProgressView(models.Model):
    goal_id = models.BigIntegerField(primary_key=True)
    household_id = models.BigIntegerField()
    name = models.CharField(max_length=100)
    target_gr = models.BigIntegerField()
    saved_gr = models.BigIntegerField()
    remaining_gr = models.BigIntegerField()
    progress_pct = models.FloatField()
    status = models.CharField(max_length=12)

    class Meta:
        managed = False
        db_table = "v_goal_progress"


class AccountBalanceCheckView(models.Model):
    account_id = models.BigIntegerField(primary_key=True)
    household_id = models.BigIntegerField()
    name = models.CharField(max_length=100)
    stored_gr = models.BigIntegerField()
    computed_gr = models.BigIntegerField()
    diff_gr = models.BigIntegerField()
    is_consistent = models.IntegerField()

    class Meta:
        managed = False
        db_table = "v_account_balance_check"
