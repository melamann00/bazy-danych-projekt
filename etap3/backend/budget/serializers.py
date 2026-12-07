from __future__ import annotations
import re
from datetime import date
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from . import dates
from .models import (
    Account,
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


def format_gr(amount_gr: int | None) -> str | None:
    if amount_gr is None:
        return None
    sign = "-" if amount_gr < 0 else ""
    return f"{sign}{abs(amount_gr) // 100}.{abs(amount_gr) % 100:02d}"

class HouseholdScopedPKField(serializers.PrimaryKeyRelatedField):
    household_lookup = "household_id"
    def get_queryset(self):
        household_id = self.context.get("household_id")
        qs = super().get_queryset()
        if household_id is None:
            return qs.none()
        return qs.filter(**{self.household_lookup: household_id})

class MonthField(serializers.Field):
    default_error_messages = {"invalid": "Podaj miesiąc w formacie RRRR-MM."}
    def to_internal_value(self, data):
        if isinstance(data, date):
            return dates.first_of_month(data)
        match = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", str(data).strip())
        if not match:
            self.fail("invalid")
        try:
            return date(int(match[1]), int(match[2]), int(match[3] or 1)).replace(day=1)
        except ValueError:
            self.fail("invalid")
    def to_representation(self, value):
        return value.strftime("%Y-%m")

extend_schema_field({"type": "string", "pattern": r"^\d{4}-\d{2}$", "example": "2026-11"})(MonthField)


class AmountGrField(serializers.IntegerField):
    def __init__(self, **kwargs):
        kwargs.setdefault("min_value", 1)
        kwargs.setdefault("max_value", 10**12)
        kwargs.setdefault("help_text", "Kwota w groszach (liczba całkowita > 0), np. 12345 = 123,45 zł")
        kwargs.setdefault(
            "error_messages",
            {"min_value": "Kwota musi być większa od zera.", "invalid": "Kwota musi być liczbą całkowitą w groszach."},
        )
        super().__init__(**kwargs)


class RefSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()

class RegisterSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[\w.@+-]{3,150}$", error_messages={
        "invalid": "Login może zawierać litery, cyfry i znaki @/./+/-/_ (3–150 znaków)."})
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8, style={"input_type": "password"})
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    display_name = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")

class ProfileSerializer(serializers.ModelSerializer):
    default_household = serializers.PrimaryKeyRelatedField(
        queryset=Household.objects.filter(is_active=True), allow_null=True, required=False
    )
    class Meta:
        model = UserProfile
        fields = ["display_name", "language", "default_household"]
    def validate_default_household(self, household):
        user = self.context["request"].user
        if household and not HouseholdMember.objects.filter(
            household=household, user=user, status="active", is_active=True
        ).exists():
            raise serializers.ValidationError("Nie jesteś członkiem tego gospodarstwa.")
        return household
    def validate_language(self, value):
        if value not in {"pl", "en"}:
            raise serializers.ValidationError("Obsługiwane języki: pl, en.")
        return value

class MeSerializer(serializers.ModelSerializer):
    profile = ProfileSerializer()
    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "profile", "date_joined", "last_login"]
        read_only_fields = ["id", "username", "date_joined", "last_login"]
    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("Adres e-mail jest już zarejestrowany.")
        return value.lower()
    def update(self, instance, validated_data):
        profile_data = validated_data.pop("profile", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        if profile_data:
            profile = instance.profile
            for key, value in profile_data.items():
                setattr(profile, key, value)
            profile.save()
        return instance

class UserBriefSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(source="profile.display_name", read_only=True)
    class Meta:
        model = User
        fields = ["id", "username", "display_name"]

class HouseholdSerializer(serializers.ModelSerializer):
    my_role = serializers.SerializerMethodField()
    members_count = serializers.SerializerMethodField()
    with_default_categories = serializers.BooleanField(write_only=True, required=False, default=True)
    class Meta:
        model = Household
        fields = ["id", "name", "currency_code", "my_role", "members_count", "created_at", "updated_at",
                  "with_default_categories"]
        read_only_fields = ["id", "created_at", "updated_at"]
    def validate_currency_code(self, value):
        value = value.upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise serializers.ValidationError("Kod waluty musi składać się z 3 liter (ISO 4217), np. PLN.")
        return value
    def validate_name(self, value):
        if not value.strip():
            raise serializers.ValidationError("Nazwa nie może być pusta.")
        return value.strip()
    def get_my_role(self, obj) -> str | None:
        user = self.context["request"].user
        m = obj.memberships.filter(user=user, is_active=True, status="active").first()
        return m.role if m else None
    def get_members_count(self, obj) -> int:
        return obj.memberships.filter(is_active=True, status="active").count()

class MemberSerializer(serializers.ModelSerializer):
    user = UserBriefSerializer(read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    invited_by = serializers.CharField(source="invited_by.username", read_only=True, default=None)
    class Meta:
        model = HouseholdMember
        fields = ["id", "user", "email", "role", "status", "invited_by", "joined_at", "created_at"]
        read_only_fields = fields

class InviteSerializer(serializers.Serializer):
    identifier = serializers.CharField(max_length=254, help_text="Login lub adres e-mail zapraszanego użytkownika")

class RoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=HouseholdMember.Role.choices)

class InvitationSerializer(serializers.ModelSerializer):
    household = RefSerializer(read_only=True)
    invited_by = serializers.CharField(source="invited_by.username", read_only=True, default=None)
    class Meta:
        model = HouseholdMember
        fields = ["id", "household", "invited_by", "created_at"]

class AccountSerializer(serializers.ModelSerializer):
    balance = serializers.SerializerMethodField(help_text="Saldo w złotych (tylko do odczytu)")
    class Meta:
        model = Account
        fields = ["id", "name", "account_type", "initial_balance_gr", "balance_gr", "balance", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "balance_gr", "is_active", "created_at", "updated_at"]
        extra_kwargs = {"initial_balance_gr": {"min_value": -(10**12), "max_value": 10**12}}
        validators = []
    def get_balance(self, obj) -> str:
        return format_gr(obj.balance_gr)
    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nazwa nie może być pusta.")
        qs = Account.objects.filter(household_id=self.context["household_id"], name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Konto o tej nazwie już istnieje w gospodarstwie.")
        return value

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "category_type", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]
        validators = []
    def validate(self, attrs):
        name = attrs.get("name", getattr(self.instance, "name", "")).strip()
        ctype = attrs.get("category_type", getattr(self.instance, "category_type", None))
        if not name:
            raise serializers.ValidationError({"name": "Nazwa nie może być pusta."})
        qs = Category.objects.filter(household_id=self.context["household_id"], name__iexact=name, category_type=ctype)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
            if ctype != self.instance.category_type and (
                self.instance.transactions.exists()
                or self.instance.recurring_rules.exists()
                or self.instance.monthly_limits.exists()
            ):
                raise serializers.ValidationError(
                    {"category_type": "Nie można zmienić typu kategorii, która ma transakcje, reguły lub limity."}
                )
        if qs.exists():
            raise serializers.ValidationError({"name": "Kategoria o tej nazwie i typie już istnieje."})
        attrs["name"] = name
        return attrs

class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]
        validators = []
    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nazwa nie może być pusta.")
        qs = Tag.objects.filter(household_id=self.context["household_id"], name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Tag o tej nazwie już istnieje.")
        return value

class TransactionSerializer(serializers.ModelSerializer):
    amount = serializers.SerializerMethodField()
    account = RefSerializer(read_only=True)
    target_account = RefSerializer(read_only=True, allow_null=True)
    category = RefSerializer(read_only=True, allow_null=True)
    tags = RefSerializer(many=True, read_only=True)
    created_by = UserBriefSerializer(read_only=True)
    class Meta:
        model = Transaction
        fields = ["id", "tx_type", "amount_gr", "amount", "tx_date", "description", "account", "target_account", "category", "tags", "created_by", "recurring_rule", "is_active", "created_at", "updated_at"]
        read_only_fields = fields
    def get_amount(self, obj) -> str:
        return format_gr(obj.amount_gr)

class _TagIdsMixin(serializers.Serializer):
    tag_ids = HouseholdScopedPKField(queryset=Tag.objects.all(), many=True, required=False, source="tags")

class TransactionCreateSerializer(_TagIdsMixin):
    tx_type = serializers.ChoiceField(choices=[("income", "przychód"), ("expense", "wydatek")])
    amount_gr = AmountGrField()
    tx_date = serializers.DateField()
    category = HouseholdScopedPKField(queryset=Category.objects.all())
    account = HouseholdScopedPKField(queryset=Account.objects.all())
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

class TransferSerializer(_TagIdsMixin):
    account = HouseholdScopedPKField(queryset=Account.objects.all(), help_text="Konto źródłowe")
    target_account = HouseholdScopedPKField(queryset=Account.objects.all(), help_text="Konto docelowe")
    amount_gr = AmountGrField()
    tx_date = serializers.DateField()
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    def validate(self, attrs):
        if attrs["account"].pk == attrs["target_account"].pk:
            raise serializers.ValidationError({"target_account": "Konto źródłowe i docelowe muszą być różne."})
        return attrs

class TransactionUpdateSerializer(_TagIdsMixin):
    tx_type = serializers.CharField(required=False, help_text="Nie można zmienić – pole tylko do kontroli")
    amount_gr = AmountGrField(required=False)
    tx_date = serializers.DateField(required=False)
    category = HouseholdScopedPKField(queryset=Category.objects.all(), required=False, allow_null=True)
    account = HouseholdScopedPKField(queryset=Account.objects.all(), required=False)
    target_account = HouseholdScopedPKField(queryset=Account.objects.all(), required=False, allow_null=True)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)

class BudgetWarningSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["warning", "exceeded"])
    message = serializers.CharField()
    category_id = serializers.IntegerField()
    category_name = serializers.CharField()
    month = serializers.CharField()
    limit_gr = serializers.IntegerField()
    spent_gr = serializers.IntegerField()
    remaining_gr = serializers.IntegerField()
    usage_pct = serializers.FloatField()
    warning_pct = serializers.IntegerField()

class BalanceSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    name = serializers.CharField()
    balance_gr = serializers.IntegerField()


class TransactionResultSerializer(serializers.Serializer):
    transaction = TransactionSerializer()
    balances = BalanceSerializer(many=True)
    budget_warning = BudgetWarningSerializer(allow_null=True)

class MonthlyLimitSerializer(serializers.ModelSerializer):
    category = HouseholdScopedPKField(queryset=Category.objects.all())
    category_name = serializers.CharField(source="category.name", read_only=True)
    month = MonthField()
    limit_gr = AmountGrField()
    warning_pct = serializers.IntegerField(min_value=1, max_value=100, required=False, default=80)
    class Meta:
        model = MonthlyLimit
        fields = ["id", "category", "category_name", "month", "limit_gr", "warning_pct", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]
        validators = []
    def validate_category(self, category):
        if category.category_type != Category.Type.EXPENSE:
            raise serializers.ValidationError("Limit można ustawić tylko dla kategorii wydatków.")
        return category

class MonthlyLimitUpdateSerializer(serializers.Serializer):
    limit_gr = AmountGrField(required=False)
    warning_pct = serializers.IntegerField(min_value=1, max_value=100, required=False)

class RecurringRuleSerializer(serializers.ModelSerializer):
    account = HouseholdScopedPKField(queryset=Account.objects.all())
    category = HouseholdScopedPKField(queryset=Category.objects.all())
    account_name = serializers.CharField(source="account.name", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    amount_gr = AmountGrField()
    day_of_month = serializers.IntegerField(min_value=1, max_value=31, required=False, allow_null=True)
    generated_count = serializers.SerializerMethodField()

    class Meta:
        model = RecurringRule
        fields = ["id", "account", "account_name", "category", "category_name", "tx_type", "amount_gr","description", "frequency", "day_of_month", "start_date", "end_date", "next_run_date", "status", "is_active", "generated_count", "created_at", "updated_at"]
        read_only_fields = ["id", "tx_type", "next_run_date", "status", "is_active", "created_at", "updated_at"]
    def get_generated_count(self, obj) -> int:
        return obj.transactions.filter(is_active=True).count()
    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        frequency, day, start, end = get("frequency"), get("day_of_month"), get("start_date"), get("end_date")
        errors = {}
        if frequency in ("monthly", "yearly") and day is None:
            errors["day_of_month"] = "Dzień miesiąca jest wymagany dla reguły miesięcznej i rocznej."
        if end is not None and start is not None and end < start:
            errors["end_date"] = "Data końca nie może być wcześniejsza niż data początku."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

class GenerationResultSerializer(serializers.Serializer):
    rules_processed = serializers.IntegerField()
    created = serializers.IntegerField()
    skipped = serializers.IntegerField()
    rules_finished = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.DictField())

class SavingsGoalSerializer(serializers.ModelSerializer):
    target_gr = AmountGrField()
    saved_gr = serializers.IntegerField(read_only=True, default=0)
    missing_gr = serializers.SerializerMethodField()
    progress_pct = serializers.SerializerMethodField()

    class Meta:
        model = SavingsGoal
        fields = ["id", "name", "target_gr", "deadline", "status", "achieved_at", "saved_gr", "missing_gr","progress_pct", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "status", "achieved_at", "is_active", "created_at", "updated_at"]
    def validate_name(self, value):
        if not value.strip():
            raise serializers.ValidationError("Nazwa nie może być pusta.")
        return value.strip()
    def _saved(self, obj):
        return getattr(obj, "saved_gr", None) or 0
    def get_missing_gr(self, obj) -> int:
        return max(obj.target_gr - self._saved(obj), 0)
    def get_progress_pct(self, obj) -> float:
        return round(min(100.0 * self._saved(obj) / obj.target_gr, 100.0), 2)

class GoalContributionSerializer(serializers.ModelSerializer):
    amount_gr = AmountGrField()
    user = UserBriefSerializer(read_only=True)
    class Meta:
        model = GoalContribution
        fields = ["id", "amount_gr", "contributed_on", "note", "user", "is_active", "created_at"]
        read_only_fields = ["id", "user", "is_active", "created_at"]

class ContributionResultSerializer(serializers.Serializer):
    contribution = GoalContributionSerializer()
    goal = SavingsGoalSerializer()
    
class PeriodQuerySerializer(serializers.Serializer):
    date_from = serializers.DateField(help_text="Początek okresu (włącznie)")
    date_to = serializers.DateField(help_text="Koniec okresu (wyłącznie) – przedział półotwarty")
    user = serializers.IntegerField(required=False, help_text="Filtr: członek gospodarstwa (created_by)")
    account = serializers.IntegerField(required=False, help_text="Filtr: konto")
    def validate(self, attrs):
        if attrs["date_to"] <= attrs["date_from"]:
            raise serializers.ValidationError({"date_to": "Koniec okresu musi być późniejszy niż początek."})
        if (attrs["date_to"] - attrs["date_from"]).days > 3660:
            raise serializers.ValidationError({"date_to": "Okres raportu nie może przekraczać 10 lat."})
        return attrs

class CategoryReportQuerySerializer(PeriodQuerySerializer):
    tx_type = serializers.ChoiceField(choices=["expense", "income"], default="expense", required=False)

class MonthQuerySerializer(serializers.Serializer):
    month = MonthField(help_text="Miesiąc RRRR-MM")
    user = serializers.IntegerField(required=False)
    account = serializers.IntegerField(required=False)

class TrendQuerySerializer(serializers.Serializer):
    month_from = MonthField()
    month_to = MonthField()
    tx_type = serializers.ChoiceField(choices=["expense", "income"], default="expense", required=False)
    user = serializers.IntegerField(required=False)
    account = serializers.IntegerField(required=False)
    def validate(self, attrs):
        if attrs["month_to"] < attrs["month_from"]:
            raise serializers.ValidationError({"month_to": "Miesiąc końcowy nie może być wcześniejszy niż początkowy."})
        if (attrs["month_to"].year - attrs["month_from"].year) * 12 + attrs["month_to"].month - attrs["month_from"].month > 120:
            raise serializers.ValidationError({"month_to": "Zakres nie może przekraczać 120 miesięcy."})
        return attrs

class ExportQuerySerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    tag = serializers.IntegerField(required=False)
    tx_type = serializers.ChoiceField(choices=["income", "expense", "transfer"], required=False)
    user = serializers.IntegerField(required=False)
    account = serializers.IntegerField(required=False)
    format = serializers.ChoiceField(choices=["csv", "json"], default="csv", required=False)
    def validate(self, attrs):
        if attrs["date_to"] <= attrs["date_from"]:
            raise serializers.ValidationError({"date_to": "Koniec okresu musi być późniejszy niż początek."})
        return attrs
