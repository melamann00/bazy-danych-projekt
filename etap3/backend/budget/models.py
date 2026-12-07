from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import CharField, Q
from django.db.models.functions import Length

CharField.register_lookup(Length)

class AuditModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    class Meta:
        abstract = True

class User(AbstractUser):
    email = models.EmailField("adres e-mail", max_length=254, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    REQUIRED_FIELDS = ["email"]
    class Meta:
        db_table = "app_user"
        verbose_name = "użytkownik"
        verbose_name_plural = "użytkownicy"
    def __str__(self):
        return self.username

class Household(AuditModel):
    name = models.CharField(max_length=100)
    currency_code = models.CharField(max_length=3, default="PLN")
    members = models.ManyToManyField(
        User, through="HouseholdMember", through_fields=("household", "user"), related_name="households"
    )
    class Meta:
        db_table = "household"
        verbose_name = "gospodarstwo"
        verbose_name_plural = "gospodarstwa"
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="ck_household_name_not_empty"),
            models.CheckConstraint(condition=Q(currency_code__length=3), name="ck_household_currency"),
        ]

    def __str__(self):
        return self.name

class UserProfile(AuditModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField(max_length=80)
    language = models.CharField(max_length=5, default="pl")
    default_household = models.ForeignKey(
        Household, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        db_table = "user_profile"
        verbose_name = "profil użytkownika"
        verbose_name_plural = "profile użytkowników"

    def __str__(self):
        return self.display_name

class HouseholdMember(AuditModel):
    class Role(models.TextChoices):
        ADMIN = "admin", "administrator"
        MEMBER = "member", "członek"

    class Status(models.TextChoices):
        INVITED = "invited", "zaproszony"
        ACTIVE = "active", "aktywny"

    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INVITED)
    invited_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    joined_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        db_table = "household_member"
        verbose_name = "członkostwo"
        verbose_name_plural = "członkostwa"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["household", "user"], name="uq_member_household_user"),
            models.CheckConstraint(condition=Q(role__in=["admin", "member"]), name="ck_member_role"),
            models.CheckConstraint(condition=Q(status__in=["invited", "active"]), name="ck_member_status"),
            models.CheckConstraint(
                condition=Q(status="invited") | Q(joined_at__isnull=False), name="ck_member_joined_at"
            ),
        ]

    def __str__(self):
        return f"{self.user} @ {self.household} ({self.role}/{self.status})"

class Account(AuditModel):
    class Type(models.TextChoices):
        CASH = "cash", "gotówka"
        BANK = "bank", "rachunek bankowy"
        SAVINGS = "savings", "oszczędności"
    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="accounts")
    name = models.CharField(max_length=80)
    account_type = models.CharField(max_length=10, choices=Type.choices)
    initial_balance_gr = models.IntegerField(default=0)
    balance_gr = models.IntegerField(default=0)

    class Meta:
        db_table = "account"
        verbose_name = "konto"
        verbose_name_plural = "konta"
        ordering = ["name"]
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["household", "name"], name="uq_account_household_name"),
            models.CheckConstraint(
                condition=Q(account_type__in=["cash", "bank", "savings"]), name="ck_account_type"
            ),
            models.CheckConstraint(condition=~Q(name=""), name="ck_account_name_not_empty"),
        ]
    def __str__(self):
        return self.name

class Category(AuditModel):
    class Type(models.TextChoices):
        INCOME = "income", "przychód"
        EXPENSE = "expense", "wydatek"

    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="categories")
    name = models.CharField(max_length=60)
    category_type = models.CharField(max_length=10, choices=Type.choices)
    class Meta:
        db_table = "category"
        verbose_name = "kategoria"
        verbose_name_plural = "kategorie"
        ordering = ["category_type", "name"]
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["household", "name", "category_type"], name="uq_category_household_name_type"
            ),
            models.CheckConstraint(
                condition=Q(category_type__in=["income", "expense"]), name="ck_category_type"
            ),
            models.CheckConstraint(condition=~Q(name=""), name="ck_category_name_not_empty"),
        ]

    def __str__(self):
        return f"{self.name} ({self.category_type})"

class RecurringRule(AuditModel):
    class Frequency(models.TextChoices):
        WEEKLY = "weekly", "co tydzień"
        MONTHLY = "monthly", "co miesiąc"
        YEARLY = "yearly", "co rok"
    class Status(models.TextChoices):
        ACTIVE = "active", "aktywna"
        PAUSED = "paused", "wstrzymana"
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="recurring_rules")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="recurring_rules")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    tx_type = models.CharField(max_length=10)
    amount_gr = models.IntegerField()
    description = models.CharField(max_length=255, blank=True, default="")
    frequency = models.CharField(max_length=10, choices=Frequency.choices)
    day_of_month = models.SmallIntegerField(null=True, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    next_run_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    class Meta:
        db_table = "recurring_rule"
        verbose_name = "reguła cykliczna"
        verbose_name_plural = "reguły cykliczne"
        indexes = [  # noqa: RUF012
            models.Index(fields=["status", "next_run_date"], name="ix_rule_status_next_run"),
        ]
        constraints = [  # noqa: RUF012
            models.CheckConstraint(condition=Q(tx_type__in=["income", "expense"]), name="ck_rule_tx_type"),
            models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_rule_amount_positive"),
            models.CheckConstraint(
                condition=Q(frequency__in=["weekly", "monthly", "yearly"]), name="ck_rule_frequency"
            ),
            models.CheckConstraint(
                condition=Q(day_of_month__isnull=True) | Q(day_of_month__gte=1, day_of_month__lte=31),
                name="ck_rule_day_of_month_range",
            ),
            models.CheckConstraint(condition=Q(status__in=["active", "paused"]), name="ck_rule_status"),
            models.CheckConstraint(
                condition=Q(frequency="weekly") | Q(day_of_month__isnull=False), name="ck_rule_day_required"
            ),
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=models.F("start_date")),
                name="ck_rule_end_after_start",
            ),
        ]
    def __str__(self):
        return f"{self.description or self.category.name} ({self.frequency})"

class Tag(AuditModel):
    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="tags")
    name = models.CharField(max_length=40)
    class Meta:
        db_table = "tag"
        verbose_name = "tag"
        verbose_name_plural = "tagi"
        ordering = ["name"]
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["household", "name"], name="uq_tag_household_name"),
            models.CheckConstraint(condition=~Q(name=""), name="ck_tag_name_not_empty"),
        ]
    def __str__(self):
        return self.name

class Transaction(AuditModel):
    class Type(models.TextChoices):
        INCOME = "income", "przychód"
        EXPENSE = "expense", "wydatek"
        TRANSFER = "transfer", "przelew"

    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="transactions")
    target_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="incoming_transfers"
    )
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.PROTECT, related_name="transactions"
    )
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="transactions")
    recurring_rule = models.ForeignKey(
        RecurringRule, null=True, blank=True, on_delete=models.SET_NULL, related_name="transactions"
    )
    tx_type = models.CharField(max_length=10, choices=Type.choices)
    amount_gr = models.IntegerField()
    tx_date = models.DateField()
    description = models.CharField(max_length=255, blank=True, default="")
    tags = models.ManyToManyField(Tag, through="TransactionTag", related_name="transactions", blank=True)
    class Meta:
        db_table = "fin_transaction"
        verbose_name = "transakcja"
        verbose_name_plural = "transakcje"
        ordering = ["-tx_date", "-id"]
        indexes = [  # noqa: RUF012
            models.Index(fields=["account", "tx_date"], name="ix_tx_account_date"),
            models.Index(fields=["category", "tx_date"], name="ix_tx_category_date"),
            models.Index(fields=["target_account", "tx_date"], name="ix_tx_target_date"),
            models.Index(fields=["created_by", "tx_date"], name="ix_tx_user_date"),
        ]
        constraints = [  # noqa: RUF012
            models.CheckConstraint(
                condition=Q(tx_type__in=["income", "expense", "transfer"]), name="ck_tx_type"
            ),
            models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_tx_amount_positive"),
            models.CheckConstraint(
                condition=(
                    Q(
                        tx_type="transfer",
                        target_account__isnull=False,
                        category__isnull=True,
                    )
                    & ~Q(target_account=models.F("account"))
                )
                | (~Q(tx_type="transfer") & Q(target_account__isnull=True, category__isnull=False)),
                name="ck_tx_transfer_shape",
            ),
            models.UniqueConstraint(fields=["recurring_rule", "tx_date"], name="uq_tx_rule_date"),
        ]

    def __str__(self):
        return f"{self.tx_type} {self.amount_gr} gr {self.tx_date}"

class TransactionTag(models.Model):
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="+")
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "fin_transaction_tag"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["transaction", "tag"], name="uq_tx_tag"),
        ]

class MonthlyLimit(AuditModel):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="monthly_limits")
    month = models.DateField(help_text="pierwszy dzień miesiąca")
    limit_gr = models.IntegerField()
    warning_pct = models.SmallIntegerField(default=80)
    class Meta:
        db_table = "monthly_limit"
        verbose_name = "limit miesięczny"
        verbose_name_plural = "limity miesięczne"
        ordering = ["-month", "category__name"]
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(fields=["category", "month"], name="uq_limit_category_month"),
            models.CheckConstraint(condition=Q(month__endswith="-01"), name="ck_limit_first_day"),
            models.CheckConstraint(condition=Q(limit_gr__gt=0), name="ck_limit_positive"),
            models.CheckConstraint(
                condition=Q(warning_pct__gte=1, warning_pct__lte=100), name="ck_limit_warning_pct"
            ),
        ]

    def __str__(self):
        return f"{self.category.name} {self.month:%Y-%m}: {self.limit_gr} gr"

class SavingsGoal(AuditModel):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "w toku"
        ACHIEVED = "achieved", "zrealizowany"
        CANCELLED = "cancelled", "anulowany"

    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="goals")
    name = models.CharField(max_length=100)
    target_gr = models.IntegerField()
    deadline = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IN_PROGRESS)
    achieved_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        db_table = "savings_goal"
        verbose_name = "cel oszczędnościowy"
        verbose_name_plural = "cele oszczędnościowe"
        ordering = ["deadline"]
        constraints = [  # noqa: RUF012
            models.CheckConstraint(condition=Q(target_gr__gt=0), name="ck_goal_target_positive"),
            models.CheckConstraint(
                condition=Q(status__in=["in_progress", "achieved", "cancelled"]), name="ck_goal_status"
            ),
            models.CheckConstraint(
                condition=(Q(status="achieved") & Q(achieved_at__isnull=False))
                | (~Q(status="achieved") & Q(achieved_at__isnull=True)),
                name="ck_goal_achieved_at",
            ),
            models.CheckConstraint(condition=~Q(name=""), name="ck_goal_name_not_empty"),
        ]

    def __str__(self):
        return self.name

class GoalContribution(AuditModel):
    goal = models.ForeignKey(SavingsGoal, on_delete=models.PROTECT, related_name="contributions")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    amount_gr = models.IntegerField()
    contributed_on = models.DateField()
    note = models.CharField(max_length=255, blank=True, default="")
    class Meta:
        db_table = "goal_contribution"
        verbose_name = "wpłata na cel"
        verbose_name_plural = "wpłaty na cele"
        ordering = ["-contributed_on", "-id"]
        constraints = [  # noqa: RUF012
            models.CheckConstraint(condition=Q(amount_gr__gt=0), name="ck_contribution_positive"),
        ]


class BudgetUsage(models.Model):
    limit = models.OneToOneField(MonthlyLimit, primary_key=True, db_column="limit_id", on_delete=models.DO_NOTHING)
    household_id = models.IntegerField()
    category_id = models.IntegerField()
    category_name = models.CharField(max_length=60)
    month = models.DateField()
    limit_gr = models.IntegerField()
    warning_pct = models.IntegerField()
    spent_gr = models.IntegerField()
    remaining_gr = models.IntegerField()
    usage_pct = models.FloatField()
    status = models.CharField(max_length=10)

    class Meta:
        managed = False
        db_table = "v_budget_usage"

class GoalProgress(models.Model):
    goal = models.OneToOneField(SavingsGoal, primary_key=True, db_column="goal_id", on_delete=models.DO_NOTHING)
    household_id = models.IntegerField()
    name = models.CharField(max_length=100)
    target_gr = models.IntegerField()
    deadline = models.DateField()
    status = models.CharField(max_length=12)
    saved_gr = models.IntegerField()
    missing_gr = models.IntegerField()
    progress_pct = models.FloatField()
    class Meta:
        managed = False
        db_table = "v_goal_progress"

class AccountBalanceCheck(models.Model):
    account = models.OneToOneField(Account, primary_key=True, db_column="account_id", on_delete=models.DO_NOTHING)
    household_id = models.IntegerField()
    name = models.CharField(max_length=80)
    stored_balance_gr = models.IntegerField()
    computed_balance_gr = models.IntegerField()
    difference_gr = models.IntegerField()
    is_consistent = models.BooleanField()
    class Meta:
        managed = False
        db_table = "v_account_balance_check"
