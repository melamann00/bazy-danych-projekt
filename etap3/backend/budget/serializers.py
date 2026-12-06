from datetime import date

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import dates
from .models import (Account, AppUser, Category, GoalContribution, Household, HouseholdMember, MonthlyLimit,
                     RecurringRule, SavingsGoal, Tag, Transaction, UserProfile)


class ScopedPK(serializers.PrimaryKeyRelatedField):
    """Obiekt musi należeć do gospodarstwa z kontekstu (scope = ścieżka ORM do household_id)."""
    default_error_messages = {"does_not_exist": "Obiekt nie istnieje w tym gospodarstwie.",
                              "incorrect_type": "Oczekiwano identyfikatora (liczby całkowitej)."}

    def __init__(self, scope="household_id", **kw):
        self.scope = scope
        super().__init__(**kw)

    def get_queryset(self):
        return super().get_queryset().filter(**{self.scope: self.context["household"].id})

    def use_pk_only_optimization(self):
        return False


def _month_field(value):
    if value.day != 1:
        raise serializers.ValidationError("Miesiąc musi być pierwszym dniem miesiąca (YYYY-MM-01).")
    return value


# ---------- auth ----------
class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    display_name = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate_username(self, v):
        if AppUser.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("Ta nazwa użytkownika jest zajęta.")
        return v

    def validate_email(self, v):
        if AppUser.objects.filter(email__iexact=v).exists():
            raise serializers.ValidationError("Użytkownik z takim adresem e-mail już istnieje.")
        return v

    def validate(self, attrs):
        try:
            validate_password(attrs["password"], AppUser(username=attrs["username"], email=attrs["email"]))
        except DjangoValidationError as e:
            raise serializers.ValidationError({"password": list(e.messages)})
        return attrs

    def create(self, data):
        user = AppUser.objects.create_user(username=data["username"], email=data["email"], password=data["password"])
        UserProfile.objects.create(user=user, display_name=data.get("display_name") or data["username"])
        return user


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = ["display_name", "currency"]


class MeSerializer(serializers.ModelSerializer):
    profile = ProfileSerializer(required=False)

    class Meta:
        model = AppUser
        fields = ["id", "username", "email", "first_name", "last_name", "profile"]
        read_only_fields = ["id", "username"]

    def validate_email(self, v):
        if AppUser.objects.filter(email__iexact=v).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("Użytkownik z takim adresem e-mail już istnieje.")
        return v

    def update(self, instance, validated):
        profile = validated.pop("profile", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        instance.save()
        if profile:
            p, _ = UserProfile.objects.get_or_create(user=instance)
            for k, v in profile.items():
                setattr(p, k, v)
            p.save()
        return instance


# ---------- gospodarstwa i członkowie ----------
class HouseholdSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = Household
        fields = ["id", "name", "created_at", "role"]
        read_only_fields = ["id", "created_at"]

    def get_role(self, obj):
        user = self.context["request"].user
        m = obj.members.filter(user=user, status="active", is_active=True).first()
        return m.role if m else None


class MemberSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    household_name = serializers.CharField(source="household.name", read_only=True)

    class Meta:
        model = HouseholdMember
        fields = ["id", "household", "household_name", "user", "username", "role", "status", "joined_at"]
        read_only_fields = fields


class InviteSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Nazwa użytkownika lub e-mail zapraszanej osoby")
    role = serializers.ChoiceField(choices=["admin", "member"], default="member")


class RoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=["admin", "member"])


# ---------- słowniki ----------
class _NamedUnique:
    model = None

    def validate_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("Nazwa nie może być pusta.")
        qs = self.Meta.model.objects.filter(household=self.context["household"], name__iexact=v)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Obiekt o takiej nazwie już istnieje.")
        return v


class AccountSerializer(_NamedUnique, serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ["id", "name", "account_type", "initial_balance_gr", "balance_gr", "is_active"]
        read_only_fields = ["id", "balance_gr", "is_active"]

    def update(self, instance, validated):
        if "initial_balance_gr" in validated:  # zmiana salda początkowego przesuwa saldo bieżące
            instance.balance_gr += validated["initial_balance_gr"] - instance.initial_balance_gr
        return super().update(instance, validated)

    def create(self, validated):
        validated["balance_gr"] = validated.get("initial_balance_gr", 0)
        return super().create(validated)


class CategorySerializer(_NamedUnique, serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "category_type", "is_active"]
        read_only_fields = ["id", "is_active"]

    def validate_category_type(self, v):
        if self.instance and v != self.instance.category_type and self.instance.transactions.exists():
            raise serializers.ValidationError("Nie można zmienić typu kategorii używanej w transakcjach.")
        return v


class TagSerializer(_NamedUnique, serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "is_active"]
        read_only_fields = ["id", "is_active"]


# ---------- transakcje ----------
class TxWriteSerializer(serializers.Serializer):
    tx_type = serializers.ChoiceField(choices=["income", "expense"])
    amount_gr = serializers.IntegerField(min_value=1, max_value=10**12)
    tx_date = serializers.DateField()
    account = ScopedPK(queryset=Account.objects.all())
    category = ScopedPK(queryset=Category.objects.all())
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    tag_ids = ScopedPK(queryset=Tag.objects.all(), many=True, required=False, default=list)


class TxUpdateSerializer(serializers.Serializer):
    amount_gr = serializers.IntegerField(min_value=1, max_value=10**12, required=False)
    tx_date = serializers.DateField(required=False)
    account = ScopedPK(queryset=Account.objects.all(), required=False)
    category = ScopedPK(queryset=Category.objects.all(), required=False)
    target_account = ScopedPK(queryset=Account.objects.all(), required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    tag_ids = ScopedPK(queryset=Tag.objects.all(), many=True, required=False)
    tx_type = serializers.ChoiceField(choices=["income", "expense", "transfer"], required=False)


class TransferSerializer(serializers.Serializer):
    account = ScopedPK(queryset=Account.objects.all())
    target_account = ScopedPK(queryset=Account.objects.all())
    amount_gr = serializers.IntegerField(min_value=1, max_value=10**12)
    tx_date = serializers.DateField()
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    tag_ids = ScopedPK(queryset=Tag.objects.all(), many=True, required=False, default=list)

    def validate(self, a):
        if a["account"].pk == a["target_account"].pk:
            raise serializers.ValidationError({"target_account": "Konto źródłowe i docelowe muszą być różne."})
        return a


class _Ref(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class TransactionSerializer(serializers.ModelSerializer):
    amount = serializers.SerializerMethodField()
    account = _Ref()
    target_account = _Ref(allow_null=True)
    category = _Ref(allow_null=True)
    tags = _Ref(many=True)
    created_by = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        fields = ["id", "tx_type", "amount_gr", "amount", "tx_date", "description", "account", "target_account",
                  "category", "tags", "created_by", "recurring_rule", "is_active", "created_at"]

    def get_amount(self, o):
        return f"{o.amount_gr // 100}.{o.amount_gr % 100:02d}"

    def get_created_by(self, o):
        p = getattr(o.created_by, "profile", None)
        return {"id": o.created_by_id, "username": o.created_by.username,
                "display_name": p.display_name if p else o.created_by.username}


class TxResultSerializer(serializers.Serializer):
    transaction = TransactionSerializer()
    balances = serializers.ListField(child=serializers.DictField())
    budget_warning = serializers.DictField(allow_null=True)


# ---------- limity, reguły, cele ----------
class LimitSerializer(serializers.ModelSerializer):
    category = ScopedPK(queryset=Category.objects.all())
    month = serializers.DateField(validators=[_month_field])
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = MonthlyLimit
        fields = ["id", "category", "category_name", "month", "limit_gr", "warning_pct", "is_active"]
        read_only_fields = ["id", "is_active"]
        extra_kwargs = {"limit_gr": {"min_value": 1}, "warning_pct": {"min_value": 1, "max_value": 100}}
        validators = []  # unikalność obsługuje upsert w serwisie (T6)


class RuleSerializer(serializers.ModelSerializer):
    account = ScopedPK(queryset=Account.objects.all())
    category = ScopedPK(queryset=Category.objects.all())

    class Meta:
        model = RecurringRule
        fields = ["id", "account", "category", "tx_type", "amount_gr", "description", "frequency", "day_of_month",
                  "start_date", "end_date", "next_run_date", "status", "is_active"]
        read_only_fields = ["id", "next_run_date", "status", "is_active"]
        extra_kwargs = {"amount_gr": {"min_value": 1}, "day_of_month": {"min_value": 1, "max_value": 31}}
        validators = []

    def validate(self, a):
        g = lambda k: a.get(k, getattr(self.instance, k, None))
        if g("tx_type") not in ("income", "expense"):
            raise serializers.ValidationError({"tx_type": "Typ musi być 'income' lub 'expense'."})
        if g("frequency") in ("monthly", "yearly") and not g("day_of_month"):
            raise serializers.ValidationError({"day_of_month": "Reguła miesięczna i roczna wymaga dnia miesiąca."})
        if g("end_date") and g("end_date") < g("start_date"):
            raise serializers.ValidationError({"end_date": "Data końca nie może być wcześniejsza niż początku."})
        return a


class GoalSerializer(serializers.ModelSerializer):
    class Meta:
        model = SavingsGoal
        fields = ["id", "name", "target_gr", "deadline", "status", "achieved_at", "is_active"]
        read_only_fields = ["id", "status", "achieved_at", "is_active"]
        extra_kwargs = {"target_gr": {"min_value": 1}}


class ContributionSerializer(serializers.ModelSerializer):
    class Meta:
        model = GoalContribution
        fields = ["id", "amount_gr", "contributed_on", "user", "is_active"]
        read_only_fields = ["id", "user", "is_active"]
        extra_kwargs = {"amount_gr": {"min_value": 1}}


# ---------- raporty ----------
class PeriodSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()

    def validate(self, a):
        if a["date_to"] < a["date_from"]:
            raise serializers.ValidationError({"date_to": "Data końcowa nie może być wcześniejsza niż początkowa."})
        if (a["date_to"] - a["date_from"]).days > 3660:
            raise serializers.ValidationError({"date_to": "Okres raportu nie może być dłuższy niż 10 lat."})
        return a


class ExpensesReportSerializer(PeriodSerializer):
    tx_type = serializers.ChoiceField(choices=["expense", "income"], default="expense")
    user = serializers.IntegerField(required=False, allow_null=True, default=None)
    account = serializers.IntegerField(required=False, allow_null=True, default=None)


class ExportSerializer(PeriodSerializer):
    tag = serializers.IntegerField(required=False, allow_null=True, default=None)
    format = serializers.ChoiceField(choices=["csv", "json"], default="csv")


class MonthSerializer(serializers.Serializer):
    month = serializers.DateField(input_formats=["%Y-%m-%d", "%Y-%m"])


class MonthRangeSerializer(serializers.Serializer):
    month_from = serializers.DateField(input_formats=["%Y-%m-%d", "%Y-%m"])
    month_to = serializers.DateField(input_formats=["%Y-%m-%d", "%Y-%m"])

    def validate(self, a):
        a = {k: dates.month_start(v) for k, v in a.items()}
        if a["month_to"] < a["month_from"]:
            raise serializers.ValidationError({"month_to": "Miesiąc końcowy nie może być wcześniejszy niż początkowy."})
        if (a["month_to"].year - a["month_from"].year) * 12 + a["month_to"].month - a["month_from"].month > 120:
            raise serializers.ValidationError({"month_to": "Okres raportu nie może być dłuższy niż 10 lat."})
        return a


class GenerateResultSerializer(serializers.Serializer):
    created = serializers.IntegerField()
    rules_processed = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.DictField())
