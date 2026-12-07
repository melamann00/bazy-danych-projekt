from __future__ import annotations
import csv
from datetime import date
import django_filters
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from . import queries, services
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
)
from .serializers import (
    AccountSerializer,
    CategoryReportQuerySerializer,
    CategorySerializer,
    ContributionResultSerializer,
    ExportQuerySerializer,
    GenerationResultSerializer,
    GoalContributionSerializer,
    HouseholdSerializer,
    InvitationSerializer,
    InviteSerializer,
    MeSerializer,
    MemberSerializer,
    MonthlyLimitSerializer,
    MonthlyLimitUpdateSerializer,
    MonthQuerySerializer,
    PeriodQuerySerializer,
    RecurringRuleSerializer,
    RegisterSerializer,
    RoleSerializer,
    SavingsGoalSerializer,
    TagSerializer,
    TransactionCreateSerializer,
    TransactionResultSerializer,
    TransactionSerializer,
    TransactionUpdateSerializer,
    TransferSerializer,
    TrendQuerySerializer,
    format_gr,
)

ERROR_RESPONSES = {
    400: OpenApiResponse(description="Błąd walidacji – {error: {code, message, fields}}"),
    401: OpenApiResponse(description="Brak lub nieważny token JWT"),
    403: OpenApiResponse(description="Brak uprawnień (np. wymagana rola administratora)"),
    404: OpenApiResponse(description="Zasób nie istnieje lub nie należy do Twojego gospodarstwa"),
}

HOUSEHOLD_PARAM = OpenApiParameter(
    "household_id", OpenApiTypes.INT, OpenApiParameter.PATH,
    description="Identyfikator gospodarstwa (1 = „Wspólne mieszkanie” z `seed_demo`)",
    examples=[OpenApiExample("Gospodarstwo demo", value=1)],
)

_TODAY = date.today().isoformat()
_MONTH = _TODAY[:7]
def ex(name, value, description=""):
    return OpenApiExample(name, value=value, description=description, request_only=True)

EX_EXPENSE = ex("Wydatek (Jedzenie, Konto wspólne)", {
    "tx_type": "expense", "amount_gr": 4599, "tx_date": _TODAY, "category": 1, "account": 2,
    "description": "Zakupy spożywcze", "tag_ids": [1]})
EX_INCOME = ex("Przychód (Wynagrodzenie)", {
    "tx_type": "income", "amount_gr": 250000, "tx_date": _TODAY, "category": 8, "account": 2,
    "description": "Premia"})
EX_INVALID = ex("Błędne dane → 400", {"tx_type": "expense", "amount_gr": -5, "category": 8, "account": 2},
                "Kwota ujemna, brak daty, kategoria przychodu – zobacz format błędu")

@extend_schema(tags=["auth"])
class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    @extend_schema(request=RegisterSerializer, responses={201: MeSerializer, 400: ERROR_RESPONSES[400]},examples=[ex("Nowy użytkownik", {"username": "ola", "email": "ola@example.com","password": "Bezpieczne-Haslo-1", "first_name": "Ola"})],summary="Rejestracja nowego użytkownika")
    def post(self, request):
        data = RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.register_user(**data.validated_data)
        return Response(MeSerializer(user, context={"request": request}).data, status=status.HTTP_201_CREATED)

@extend_schema(tags=["auth"])
class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer
    http_method_names = ["get", "patch", "options", "head"]
    def get_object(self):
        return self.request.user
    @extend_schema(summary="Dane zalogowanego użytkownika i profil (user_profile, relacja 1:1)")
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)
    @extend_schema(summary="Zmiana danych i ustawień profilu")
    def patch(self, request, *args, **kwargs):
        return super().patch(request, *args, **kwargs)

class HouseholdScopedMixin:
    membership: HouseholdMember
    @property
    def household_id(self) -> int:
        if getattr(self, "swagger_fake_view", False):
            return 0
        return int(self.kwargs["household_id"])
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.membership = services.assert_member(request.user, self.household_id)
    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["household_id"] = self.household_id
        return context
    def include_inactive(self) -> bool:
        return self.request.query_params.get("include_inactive", "").lower() in {"1", "true", "yes"}

INCLUDE_INACTIVE_PARAM = OpenApiParameter("include_inactive", OpenApiTypes.BOOL,description="Uwzględnij rekordy usunięte logicznie (is_active = 0)")

@extend_schema_view(
    list=extend_schema(summary="Gospodarstwa, w których jestem aktywnym członkiem"),
    create=extend_schema(summary="Utworzenie gospodarstwa (twórca zostaje administratorem)",examples=[ex("Nowe gospodarstwo", {"name": "Działka", "currency_code": "PLN"})]),
    retrieve=extend_schema(summary="Szczegóły gospodarstwa"),
    partial_update=extend_schema(summary="Zmiana nazwy / waluty (administrator)"),
    destroy=extend_schema(summary="Dezaktywacja gospodarstwa (administrator, usunięcie logiczne)"),
)
@extend_schema(tags=["households"])
class HouseholdViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = HouseholdSerializer
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Household.objects.none()
        return Household.objects.filter(
            is_active=True,
            memberships__user=self.request.user,
            memberships__status=HouseholdMember.Status.ACTIVE,
            memberships__is_active=True,
        ).order_by("name")

    def perform_create(self, serializer):
        data = serializer.validated_data
        serializer.instance = services.create_household(user=self.request.user, name=data["name"], currency_code=data.get("currency_code", "PLN"),with_default_categories=data.get("with_default_categories", True),)
    def perform_update(self, serializer):
        services.assert_admin(self.request.user, serializer.instance.pk)
        serializer.validated_data.pop("with_default_categories", None)
        serializer.save()
    def perform_destroy(self, instance):
        services.assert_admin(self.request.user, instance.pk)
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])

@extend_schema_view(
    list=extend_schema(summary="Członkowie i zaproszenia gospodarstwa"),
    create=extend_schema(summary="T5: zaproszenie użytkownika (login lub e-mail) – tylko administrator",request=InviteSerializer, examples=[ex("Po loginie", {"identifier": "ewa"}),ex("Po e-mailu", {"identifier": "ewa.zielinska@example.com"})], responses={201: MemberSerializer, **ERROR_RESPONSES}),
    partial_update=extend_schema(summary="Zmiana roli członka – tylko administrator", request=RoleSerializer,responses={200: MemberSerializer, **ERROR_RESPONSES}),
    destroy=extend_schema(summary="T5: usunięcie członka (administrator) lub opuszczenie gospodarstwa",responses={204: None, **ERROR_RESPONSES}),
)
@extend_schema(tags=["households"], parameters=[HOUSEHOLD_PARAM])
class MemberViewSet(HouseholdScopedMixin, mixins.ListModelMixin, mixins.CreateModelMixin,mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = MemberSerializer
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    pagination_class = None
    def get_queryset(self):
        return HouseholdMember.objects.filter(household_id=self.household_id, is_active=True).select_related(
            "user__profile", "invited_by").order_by("-role", "user__username")
    def create(self, request, *args, **kwargs):
        data = InviteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        membership = services.invite_member(admin=request.user, household_id=self.household_id,identifier=data.validated_data["identifier"])
        return Response(MemberSerializer(membership).data, status=status.HTTP_201_CREATED)
    def partial_update(self, request, *args, **kwargs):
        data = RoleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        membership = services.change_member_role(admin=request.user, household_id=self.household_id,membership_id=int(kwargs["pk"]), role=data.validated_data["role"])
        return Response(MemberSerializer(membership).data)
    def destroy(self, request, *args, **kwargs):
        services.remove_member(actor=request.user, household_id=self.household_id, membership_id=int(kwargs["pk"]))
        return Response(status=status.HTTP_204_NO_CONTENT)

@extend_schema(tags=["households"])
class InvitationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = InvitationSerializer
    pagination_class = None
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return HouseholdMember.objects.none()
        return HouseholdMember.objects.filter(
            user=self.request.user, status=HouseholdMember.Status.INVITED, is_active=True, household__is_active=True
        ).select_related("household", "invited_by")
    @extend_schema(summary="Moje oczekujące zaproszenia")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)
    @extend_schema(summary="T5: akceptacja zaproszenia", request=None, responses={200: MemberSerializer, **ERROR_RESPONSES})
    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        membership = services.accept_invitation(user=request.user, membership_id=int(pk))
        return Response(MemberSerializer(membership).data)
    @extend_schema(summary="Odrzucenie zaproszenia", request=None, responses={204: None, **ERROR_RESPONSES})
    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        services.decline_invitation(user=request.user, membership_id=int(pk))
        return Response(status=status.HTTP_204_NO_CONTENT)

class SoftDeleteMixin:
    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
    @extend_schema(summary="Przywrócenie rekordu usuniętego logicznie", request=None)
    @action(detail=True, methods=["post"])
    def restore(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.is_active = True
        instance.save(update_fields=["is_active", "updated_at"])
        return Response(self.get_serializer(instance).data)

@extend_schema_view(
    list=extend_schema(summary="Konta gospodarstwa", parameters=[INCLUDE_INACTIVE_PARAM]),
    create=extend_schema(summary="Dodanie konta (saldo = saldo początkowe)",examples=[ex("Konto oszczędnościowe", {"name": "Skarbonka", "account_type": "savings","initial_balance_gr": 50000})]),
    partial_update=extend_schema(summary="Edycja konta (zmiana salda początkowego koryguje saldo)"),
    update=extend_schema(summary="Edycja konta"),
    destroy=extend_schema(summary="Dezaktywacja konta (usunięcie logiczne)"),
)
@extend_schema(tags=["accounts"], parameters=[HOUSEHOLD_PARAM])
class AccountViewSet(HouseholdScopedMixin, SoftDeleteMixin, viewsets.ModelViewSet):
    serializer_class = AccountSerializer
    filterset_fields = ["account_type"]
    ordering_fields = ["name", "balance_gr", "created_at"]
    def get_queryset(self):
        qs = Account.objects.filter(household_id=self.household_id)
        if self.action == "list" and not self.include_inactive():
            qs = qs.filter(is_active=True)
        return qs.order_by("name")
    def perform_create(self, serializer):
        serializer.instance = services.create_account(user=self.request.user, household_id=self.household_id,**serializer.validated_data)
    def perform_update(self, serializer):
        serializer.instance = services.update_account(user=self.request.user, account=serializer.instance,**serializer.validated_data)

    @extend_schema(
        summary="Q7: kontrola spójności sald (widok v_account_balance_check, WF.10)",
        responses=inline_serializer("BalanceCheck", many=True, fields={
            "account_id": serializers.IntegerField(), "name": serializers.CharField(),
            "stored_balance_gr": serializers.IntegerField(), "computed_balance_gr": serializers.IntegerField(),
            "difference_gr": serializers.IntegerField(), "is_consistent": serializers.BooleanField()}),
    )
    @action(detail=False, methods=["get"], url_path="balance-check", pagination_class=None)
    def balance_check(self, request, household_id=None):
        return Response(queries.balance_check(self.household_id))

@extend_schema_view(
    list=extend_schema(summary="Kategorie gospodarstwa", parameters=[INCLUDE_INACTIVE_PARAM]),
    destroy=extend_schema(summary="Dezaktywacja kategorii (usunięcie logiczne)"),
)
@extend_schema(tags=["categories"], parameters=[HOUSEHOLD_PARAM])
class CategoryViewSet(HouseholdScopedMixin, SoftDeleteMixin, viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    filterset_fields = ["category_type"]
    search_fields = ["name"]
    pagination_class = None
    def get_queryset(self):
        qs = Category.objects.filter(household_id=self.household_id)
        if self.action == "list" and not self.include_inactive():
            qs = qs.filter(is_active=True)
        return qs.order_by("category_type", "name")
    def perform_create(self, serializer):
        serializer.save(household_id=self.household_id)

@extend_schema_view(
    list=extend_schema(summary="Tagi gospodarstwa", parameters=[INCLUDE_INACTIVE_PARAM]),
    destroy=extend_schema(summary="Dezaktywacja tagu (usunięcie logiczne)"),
)
@extend_schema(tags=["tags"], parameters=[HOUSEHOLD_PARAM])
class TagViewSet(HouseholdScopedMixin, SoftDeleteMixin, viewsets.ModelViewSet):
    serializer_class = TagSerializer
    search_fields = ["name"]
    pagination_class = None
    def get_queryset(self):
        qs = Tag.objects.filter(household_id=self.household_id)
        if self.action == "list" and not self.include_inactive():
            qs = qs.filter(is_active=True)
        return qs.order_by("name")
    def perform_create(self, serializer):
        serializer.save(household_id=self.household_id)

class TransactionFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name="tx_date", lookup_expr="gte", label="Data od (włącznie)")
    date_to = django_filters.DateFilter(field_name="tx_date", lookup_expr="lt", label="Data do (wyłącznie)")
    account = django_filters.NumberFilter(method="filter_account", label="Konto (także jako docelowe przelewu)")
    category = django_filters.NumberFilter(field_name="category_id")
    tag = django_filters.NumberFilter(field_name="tags__id", label="Tag (WF.25)")
    created_by = django_filters.NumberFilter(field_name="created_by_id")
    recurring_rule = django_filters.NumberFilter(field_name="recurring_rule_id")
    min_amount_gr = django_filters.NumberFilter(field_name="amount_gr", lookup_expr="gte")
    max_amount_gr = django_filters.NumberFilter(field_name="amount_gr", lookup_expr="lte")
    tx_type = django_filters.ChoiceFilter(choices=Transaction.Type.choices)
    class Meta:
        model = Transaction
        fields = []
    def filter_account(self, queryset, name, value):
        return queryset.filter(Q(account_id=value) | Q(target_account_id=value))

def _balances(*accounts_ids):
    rows = Account.objects.filter(pk__in=[a for a in accounts_ids if a]).values("id", "name", "balance_gr")
    return [{"account_id": r["id"], "name": r["name"], "balance_gr": r["balance_gr"]} for r in rows]

def _tx_result(tx, warning, extra_account_ids=()):
    tx = Transaction.objects.select_related("account", "target_account", "category", "created_by__profile").prefetch_related("tags").get(pk=tx.pk)
    return {
        "transaction": TransactionSerializer(tx).data,
        "balances": _balances(tx.account_id, tx.target_account_id, *extra_account_ids),
        "budget_warning": warning,
    }

@extend_schema_view(
    list=extend_schema(summary="Lista transakcji z filtrami (okres, typ, konto, kategoria, tag, autor)",parameters=[OpenApiParameter("include_deleted", OpenApiTypes.BOOL,description="Uwzględnij transakcje usunięte logicznie")]),
    retrieve=extend_schema(summary="Szczegóły transakcji"),
    create=extend_schema(summary="T1: rejestracja przychodu lub wydatku (z korektą salda i ostrzeżeniem o limicie)",request=TransactionCreateSerializer, examples=[EX_EXPENSE, EX_INCOME, EX_INVALID],responses={201: TransactionResultSerializer, **ERROR_RESPONSES}),
    partial_update=extend_schema(summary="T2: edycja transakcji (cofnięcie starego wpływu, zastosowanie nowego)",request=TransactionUpdateSerializer,examples=[ex("Zmiana kwoty i konta", {"amount_gr": 5999, "account": 3}),ex("Zmiana typu → 400", {"tx_type": "income"})],responses={200: TransactionResultSerializer, **ERROR_RESPONSES}),
    destroy=extend_schema(summary="T3: usunięcie logiczne transakcji i cofnięcie wpływu na saldo",responses={200: TransactionResultSerializer, **ERROR_RESPONSES}),
)
@extend_schema(tags=["transactions"], parameters=[HOUSEHOLD_PARAM])
class TransactionViewSet(HouseholdScopedMixin, viewsets.ModelViewSet):
    serializer_class = TransactionSerializer
    filterset_class = TransactionFilter
    search_fields = ["description"]
    ordering_fields = ["tx_date", "amount_gr", "created_at"]
    ordering = ["-tx_date", "-id"]
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    def get_queryset(self):
        qs = Transaction.objects.filter(account__household_id=self.household_id).select_related(
            "account", "target_account", "category", "created_by__profile").prefetch_related("tags")
        if self.action == "list" and self.request.query_params.get("include_deleted", "").lower() not in {"1", "true"}:
            qs = qs.filter(is_active=True)
        return qs.distinct()
    def create(self, request, *args, **kwargs):
        data = TransactionCreateSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        v = data.validated_data
        tx, warning = services.add_transaction(
            user=request.user, account=v["account"], category=v["category"], tx_type=v["tx_type"],
            amount_gr=v["amount_gr"], tx_date=v["tx_date"], description=v.get("description", ""),
            tags=v.get("tags", []),
        )
        return Response(_tx_result(tx, warning), status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        tx = self.get_object()
        old_accounts = (tx.account_id, tx.target_account_id)
        data = TransactionUpdateSerializer(data=request.data, context=self.get_serializer_context(), partial=True)
        data.is_valid(raise_exception=True)
        tx, warning = services.update_transaction(user=request.user, tx=tx, **data.validated_data)
        return Response(_tx_result(tx, warning, old_accounts))
    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)
    def destroy(self, request, *args, **kwargs):
        tx = services.delete_transaction(user=request.user, tx=self.get_object())
        return Response(_tx_result(tx, None))

    @extend_schema(summary="T4: przelew między własnymi kontami", request=TransferSerializer,examples=[ex("Konto wspólne → Oszczędności", {"account": 2, "target_account": 4, "amount_gr": 30000,"tx_date": _TODAY, "description": "Odkładanie"}),ex("To samo konto → 400", {"account": 2, "target_account": 2, "amount_gr": 100,"tx_date": _TODAY})],responses={201: TransactionResultSerializer, **ERROR_RESPONSES})
    @action(detail=False, methods=["post"])
    def transfer(self, request, household_id=None):
        data = TransferSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        v = data.validated_data
        tx = services.transfer_between_accounts(
            user=request.user, source=v["account"], target=v["target_account"], amount_gr=v["amount_gr"],
            tx_date=v["tx_date"], description=v.get("description", ""), tags=v.get("tags", []),
        )
        return Response(_tx_result(tx, None), status=status.HTTP_201_CREATED)
    @extend_schema(summary="Przywrócenie transakcji usuniętej logicznie (ponowne zastosowanie wpływu)",request=None, responses={200: TransactionResultSerializer, **ERROR_RESPONSES})
    @action(detail=True, methods=["post"])
    def restore(self, request, household_id=None, pk=None):
        tx = services.restore_transaction(user=request.user, tx=self.get_object())
        return Response(_tx_result(tx, services.budget_warning(tx.category, tx.tx_date)))

    @extend_schema(
        summary="Q6: eksport transakcji z tagami do CSV (WF.26)",
        parameters=[ExportQuerySerializer],
        responses={(200, "text/csv"): OpenApiTypes.STR},
    )
    @action(detail=False, methods=["get"], pagination_class=None, filter_backends=[])
    def export(self, request, household_id=None):
        params = ExportQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        p = params.validated_data
        rows = queries.transactions_with_tags(
            self.household_id, p["date_from"], p["date_to"], tag_id=p.get("tag"), tx_type=p.get("tx_type"),
            user_id=p.get("user"), account_id=p.get("account"),
        )
        if p.get("format") == "json":
            return Response(rows)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        filename = f"transakcje_{p['date_from']}_{p['date_to']}.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.write("﻿")
        writer = csv.writer(response, delimiter=";")
        writer.writerow(["id", "data", "typ", "kwota", "konto", "konto_docelowe", "kategoria", "autor", "opis", "tagi"])
        for r in rows:
            writer.writerow([r["id"], r["tx_date"], r["tx_type"], format_gr(r["amount_gr"]).replace(".", ","),r["account_name"], r["target_account_name"] or "", r["category_name"] or "",r["created_by"], r["description"], r["tags"]])
        return response

@extend_schema_view(
    list=extend_schema(summary="Limity miesięczne",parameters=[OpenApiParameter("month", OpenApiTypes.STR, description="Miesiąc RRRR-MM")]),
    create=extend_schema(summary="T6: ustawienie limitu (upsert dla pary kategoria–miesiąc)",examples=[ex("Limit Rozrywka w bieżącym miesiącu", {"category": 5, "month": _MONTH,"limit_gr": 30000, "warning_pct": 70}),ex("Kategoria przychodu → 400", {"category": 8, "month": _MONTH, "limit_gr": 1000})],responses={201: MonthlyLimitSerializer, 200: MonthlyLimitSerializer, **ERROR_RESPONSES}),
    partial_update=extend_schema(summary="T6: zmiana kwoty / progu limitu", request=MonthlyLimitUpdateSerializer,examples=[ex("Nowa kwota i próg", {"limit_gr": 40000, "warning_pct": 80})]),
    destroy=extend_schema(summary="Usunięcie logiczne limitu"),
)
@extend_schema(tags=["limits"], parameters=[HOUSEHOLD_PARAM])
class MonthlyLimitViewSet(HouseholdScopedMixin, viewsets.ModelViewSet):
    serializer_class = MonthlyLimitSerializer
    filterset_fields = ["category"]
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    def get_queryset(self):
        qs = MonthlyLimit.objects.filter(category__household_id=self.household_id, is_active=True).select_related("category")
        month = self.request.query_params.get("month")
        if self.action == "list" and month:
            from .serializers import MonthField
            qs = qs.filter(month=MonthField().run_validation(month))
        return qs.order_by("-month", "category__name")

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        limit, created = services.set_monthly_limit(user=request.user, category=v["category"], month=v["month"],limit_gr=v["limit_gr"], warning_pct=v.get("warning_pct", 80))
        return Response(self.get_serializer(limit).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    def partial_update(self, request, *args, **kwargs):
        limit = self.get_object()
        data = MonthlyLimitUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        limit, _ = services.set_monthly_limit(user=request.user, category=limit.category, month=limit.month,limit_gr=v.get("limit_gr", limit.limit_gr),warning_pct=v.get("warning_pct", limit.warning_pct))
        return Response(self.get_serializer(limit).data)

    def perform_destroy(self, instance):
        services.deactivate_monthly_limit(user=self.request.user, limit=instance)

    @extend_schema(
        summary="Q7: wykorzystanie limitów w miesiącu (widok v_budget_usage)",
        parameters=[OpenApiParameter("month", OpenApiTypes.STR, required=True, description="Miesiąc RRRR-MM")],
        responses=inline_serializer("BudgetUsage", many=True, fields={
            "limit_id": serializers.IntegerField(), "category_id": serializers.IntegerField(),
            "category_name": serializers.CharField(), "month": serializers.DateField(),
            "limit_gr": serializers.IntegerField(), "warning_pct": serializers.IntegerField(),
            "spent_gr": serializers.IntegerField(), "remaining_gr": serializers.IntegerField(),
            "usage_pct": serializers.FloatField(), "status": serializers.ChoiceField(choices=["ok", "warning", "exceeded"])}),
    )
    @action(detail=False, methods=["get"], pagination_class=None, filter_backends=[])
    def usage(self, request, household_id=None):
        params = MonthQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(queries.budget_usage(self.household_id, params.validated_data["month"]))

@extend_schema_view(
    list=extend_schema(summary="Reguły cykliczne", parameters=[INCLUDE_INACTIVE_PARAM]),
    create=extend_schema(summary="Utworzenie reguły (typ wynika z kategorii, wyliczany jest pierwszy termin)",examples=[ex("Abonament co miesiąc 31. dnia", {"account": 2, "category": 6, "amount_gr": 2999, "frequency": "monthly", "day_of_month": 31,"start_date": _TODAY, "description": "Serwis streamingowy"}),ex("Co tydzień", {"account": 3, "category": 3, "amount_gr": 1500, "frequency": "weekly","start_date": _TODAY, "description": "Bilet tygodniowy"})]),
    partial_update=extend_schema(summary="Edycja reguły (zmiana harmonogramu przelicza next_run_date)"),
    destroy=extend_schema(summary="Dezaktywacja reguły"),
)
@extend_schema(tags=["recurring"], parameters=[HOUSEHOLD_PARAM])
class RecurringRuleViewSet(HouseholdScopedMixin, viewsets.ModelViewSet):
    serializer_class = RecurringRuleSerializer
    filterset_fields = ["status", "frequency", "account", "category"]
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    def get_queryset(self):
        qs = RecurringRule.objects.filter(account__household_id=self.household_id).select_related("account", "category")
        if self.action == "list" and not self.include_inactive():
            qs = qs.filter(is_active=True)
        return qs.order_by("next_run_date", "id")
    def perform_create(self, serializer):
        serializer.instance = services.create_recurring_rule(user=self.request.user, **serializer.validated_data)
    def perform_update(self, serializer):
        serializer.instance = services.update_recurring_rule(user=self.request.user, rule=serializer.instance,**serializer.validated_data)
    def perform_destroy(self, instance):
        services.deactivate_rule(user=self.request.user, rule=instance)
    @extend_schema(summary="Wstrzymanie reguły", request=None, responses={200: RecurringRuleSerializer})
    @action(detail=True, methods=["post"])
    def pause(self, request, household_id=None, pk=None):
        rule = services.set_rule_status(user=request.user, rule=self.get_object(), status=RecurringRule.Status.PAUSED)
        return Response(self.get_serializer(rule).data)
    @extend_schema(summary="Wznowienie reguły (zaległe terminy zostaną nadrobione przez T7)", request=None,responses={200: RecurringRuleSerializer})
    @action(detail=True, methods=["post"])
    def resume(self, request, household_id=None, pk=None):
        rule = services.set_rule_status(user=request.user, rule=self.get_object(), status=RecurringRule.Status.ACTIVE)
        return Response(self.get_serializer(rule).data)
    @extend_schema(summary="T7: generowanie zaległych transakcji cyklicznych gospodarstwa (idempotentne)",request=None, responses={200: GenerationResultSerializer})
    @action(detail=False, methods=["post"])
    def generate(self, request, household_id=None):
        result = services.generate_recurring_transactions(household_id=self.household_id)
        return Response(result.as_dict())

@extend_schema_view(
    list=extend_schema(summary="Cele oszczędnościowe z postępem",parameters=[OpenApiParameter("status", OpenApiTypes.STR, enum=["in_progress", "achieved", "cancelled"])]),
    create=extend_schema(summary="Utworzenie celu oszczędnościowego",examples=[ex("Rower", {"name": "Rower", "target_gr": 150000, "deadline": "2027-05-01"})]),
    partial_update=extend_schema(summary="Edycja celu (zmiana kwoty docelowej przelicza status)"),
    destroy=extend_schema(summary="Usunięcie logiczne celu"),
)
@extend_schema(tags=["goals"], parameters=[HOUSEHOLD_PARAM])
class SavingsGoalViewSet(HouseholdScopedMixin, viewsets.ModelViewSet):
    serializer_class = SavingsGoalSerializer
    filterset_fields = ["status"]
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    def get_queryset(self):
        return (
            SavingsGoal.objects.filter(household_id=self.household_id, is_active=True)
            .annotate(saved_gr=Coalesce(Sum("contributions__amount_gr", filter=Q(contributions__is_active=True)), 0))
            .order_by("deadline", "id")
        )
    def _reload(self, goal):
        return self.get_queryset().get(pk=goal.pk)
    def perform_create(self, serializer):
        goal = services.create_goal(user=self.request.user, household_id=self.household_id, **serializer.validated_data)
        serializer.instance = self._reload(goal)
    def perform_update(self, serializer):
        goal = services.update_goal(user=self.request.user, goal=serializer.instance, **serializer.validated_data)
        serializer.instance = self._reload(goal)
    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
    @extend_schema(summary="Anulowanie celu", request=None, responses={200: SavingsGoalSerializer, **ERROR_RESPONSES})
    @action(detail=True, methods=["post"])
    def cancel(self, request, household_id=None, pk=None):
        goal = services.cancel_goal(user=request.user, goal=self.get_object())
        return Response(self.get_serializer(self._reload(goal)).data)
    @extend_schema(methods=["get"], summary="Wpłaty na cel", responses={200: GoalContributionSerializer(many=True)})
    @extend_schema(methods=["post"], summary="T8: wpłata na cel (osiągnięcie kwoty → status „achieved”)",
                   examples=[ex("Wpłata (cel 1: Wakacje)", {"amount_gr": 50000, "contributed_on": _TODAY,"note": "Miesięczna wpłata"})],
                   parameters=[OpenApiParameter("id", OpenApiTypes.INT, OpenApiParameter.PATH,description="Identyfikator celu (1 = „Wakacje w Chorwacji” z seed_demo)",examples=[OpenApiExample("Cel demo", value=1)])],
                   request=GoalContributionSerializer, responses={201: ContributionResultSerializer, **ERROR_RESPONSES})
    @action(detail=True, methods=["get", "post"], pagination_class=None, filter_backends=[])
    def contributions(self, request, household_id=None, pk=None):
        goal = self.get_object()
        if request.method == "GET":
            qs = goal.contributions.filter(is_active=True).select_related("user__profile")
            return Response(GoalContributionSerializer(qs, many=True).data)
        data = GoalContributionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        contribution, goal = services.add_goal_contribution(user=request.user, goal=goal, **data.validated_data)
        return Response({
            "contribution": GoalContributionSerializer(contribution).data,
            "goal": self.get_serializer(self._reload(goal)).data,
        }, status=status.HTTP_201_CREATED)
    @extend_schema(summary="Usunięcie logiczne wpłaty (status celu jest przeliczany)", request=None,
                   parameters=[OpenApiParameter("contribution_id", OpenApiTypes.INT, OpenApiParameter.PATH)],
                   responses={200: SavingsGoalSerializer, **ERROR_RESPONSES})
    @action(detail=True, methods=["delete"], url_path=r"contributions/(?P<contribution_id>\d+)")
    def delete_contribution(self, request, household_id=None, pk=None, contribution_id=None):
        goal = self.get_object()
        contribution = get_object_or_404(GoalContribution, pk=contribution_id, goal=goal, is_active=True)
        goal = services.delete_goal_contribution(user=request.user, contribution=contribution)
        return Response(self.get_serializer(self._reload(goal)).data)
    @extend_schema(
        summary="Q7: postęp celów (widok v_goal_progress)",
        responses=inline_serializer("GoalProgress", many=True, fields={
            "goal_id": serializers.IntegerField(), "name": serializers.CharField(),
            "target_gr": serializers.IntegerField(), "deadline": serializers.DateField(),
            "status": serializers.CharField(), "saved_gr": serializers.IntegerField(),
            "missing_gr": serializers.IntegerField(), "progress_pct": serializers.FloatField()}),
    )
    @action(detail=False, methods=["get"], pagination_class=None, filter_backends=[])
    def progress(self, request, household_id=None):
        return Response(queries.goal_progress(self.household_id))

class ReportView(HouseholdScopedMixin, APIView):
    query_serializer = None
    def params(self, request):
        s = self.query_serializer(data=request.query_params)
        s.is_valid(raise_exception=True)
        return s.validated_data

ROW = serializers.DictField()
@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, CategoryReportQuerySerializer],
               summary="Q1: wydatki (lub przychody) wg kategorii w okresie",
               responses=inline_serializer("CategoryTotals", many=True, fields={
                   "category_id": serializers.IntegerField(), "category_name": serializers.CharField(),
                   "tx_count": serializers.IntegerField(), "total_gr": serializers.IntegerField(),
                   "avg_gr": serializers.IntegerField(), "share_pct": serializers.FloatField()}))
class ExpensesByCategoryView(ReportView):
    query_serializer = CategoryReportQuerySerializer
    def get(self, request, household_id):
        p = self.params(request)
        return Response(queries.expenses_by_category(
            self.household_id, p["date_from"], p["date_to"], tx_type=p.get("tx_type", "expense"),
            user_id=p.get("user"), account_id=p.get("account")))

@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, OpenApiParameter("month", OpenApiTypes.STR, required=True)],
               summary="Q2: kategorie w strefie ostrzeżenia lub po przekroczeniu limitu (GROUP BY + HAVING)",
               responses=inline_serializer("BudgetAlerts", many=True, fields={
                   "category_id": serializers.IntegerField(), "category_name": serializers.CharField(),
                   "limit_id": serializers.IntegerField(), "limit_gr": serializers.IntegerField(),
                   "warning_pct": serializers.IntegerField(), "spent_gr": serializers.IntegerField(),
                   "remaining_gr": serializers.IntegerField(), "usage_pct": serializers.FloatField(),
                   "status": serializers.CharField()}))
class BudgetAlertsView(ReportView):
    query_serializer = MonthQuerySerializer
    def get(self, request, household_id):
        return Response(queries.budget_alerts(self.household_id, self.params(request)["month"]))

@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, PeriodQuerySerializer],
               summary="Q3: bilans okresu – przychody, wydatki, saldo (bez przelewów)",
               responses=inline_serializer("PeriodBalance", fields={
                   "income_gr": serializers.IntegerField(), "expense_gr": serializers.IntegerField(),
                   "balance_gr": serializers.IntegerField(), "tx_count": serializers.IntegerField()}))
class BalanceReportView(ReportView):
    query_serializer = PeriodQuerySerializer
    def get(self, request, household_id):
        p = self.params(request)
        return Response(queries.period_balance(self.household_id, p["date_from"], p["date_to"],user_id=p.get("user"), account_id=p.get("account")))

@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, PeriodQuerySerializer],
               summary="Q4: wydatki wg osoby z udziałem procentowym (SUM() OVER ())",
               responses=inline_serializer("UserTotals", many=True, fields={
                   "user_id": serializers.IntegerField(), "username": serializers.CharField(),
                   "display_name": serializers.CharField(), "tx_count": serializers.IntegerField(),
                   "total_gr": serializers.IntegerField(), "share_pct": serializers.FloatField()}))
class ExpensesByUserView(ReportView):
    query_serializer = PeriodQuerySerializer
    def get(self, request, household_id):
        p = self.params(request)
        return Response(queries.expenses_by_user(self.household_id, p["date_from"], p["date_to"],account_id=p.get("account")))

@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, TrendQuerySerializer],
               summary="Q5: trend miesięczny (rekurencyjne CTE + LAG)",
               responses=inline_serializer("MonthlyTrend", many=True, fields={
                   "month": serializers.CharField(), "total_gr": serializers.IntegerField(),
                   "tx_count": serializers.IntegerField(), "prev_total_gr": serializers.IntegerField(allow_null=True),
                   "diff_gr": serializers.IntegerField(allow_null=True), "change_pct": serializers.FloatField(allow_null=True)}))
class MonthlyTrendView(ReportView):
    query_serializer = TrendQuerySerializer
    def get(self, request, household_id):
        p = self.params(request)
        return Response(queries.monthly_trend(self.household_id, p["month_from"], p["month_to"],tx_type=p.get("tx_type", "expense"), user_id=p.get("user"),account_id=p.get("account")))

@extend_schema(tags=["reports"], parameters=[HOUSEHOLD_PARAM, MonthQuerySerializer],summary="UC.10: raport miesięczny – bilans, wydatki i przychody wg kategorii z limitami, alerty",responses={200: OpenApiTypes.OBJECT})
class MonthlyReportView(ReportView):
    query_serializer = MonthQuerySerializer
    def get(self, request, household_id):
        p = self.params(request)
        return Response(queries.monthly_report(self.household_id, p["month"], user_id=p.get("user"),account_id=p.get("account")))
