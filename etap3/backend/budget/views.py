import csv
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import queries, serializers as S, services
from .exceptions import NotFound
from .models import (Account, Category, GoalContribution, Household, HouseholdMember, MonthlyLimit, RecurringRule,
                     SavingsGoal, Tag, Transaction)

HID = OpenApiParameter("household_id", int, OpenApiParameter.PATH, description="Identyfikator gospodarstwa")


# ---------- auth ----------
@extend_schema(tags=["auth"], summary="Rejestracja nowego użytkownika", request=S.RegisterSerializer)
class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        ser = S.RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = ser.save()
        return Response({"id": user.id, "username": user.username, "email": user.email}, status=201)


@extend_schema_view(
    get=extend_schema(tags=["auth"], summary="Dane zalogowanego użytkownika i profil (user_profile, relacja 1:1)"),
    patch=extend_schema(tags=["auth"], summary="Zmiana danych i ustawień profilu"))
class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = S.MeSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user


# ---------- bazowe klasy zakresu gospodarstwa ----------
class HouseholdScoped:
    """Rozwiązuje gospodarstwo z URL i sprawdza aktywne członkostwo (404 dla obcych – WNF.03)."""
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.membership = services.get_membership(request.user, kwargs["household_id"])
        self.household = self.membership.household

    def get_serializer_context(self):
        ctx = super().get_serializer_context() if hasattr(super(), "get_serializer_context") else {}
        ctx["household"] = getattr(self, "household", None)
        return ctx


@extend_schema(parameters=[HID])
class ScopedViewSet(HouseholdScoped, viewsets.ModelViewSet):
    """CRUD z usunięciem logicznym i przywracaniem. `scope` – ścieżka ORM do household_id."""
    scope = "household_id"
    tag = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.model.objects.none()
        qs = self.queryset.model.objects.filter(**{self.scope: self.household.id})
        if self.request.query_params.get("include_inactive") != "true" and self.action != "restore":
            qs = qs.filter(is_active=True)
        return qs.order_by("id")

    def perform_create(self, ser):
        ser.save(household=self.household)

    def perform_destroy(self, obj):
        obj.is_active = False
        obj.save(update_fields=["is_active", "updated_at"])

    @action(detail=True, methods=["post"])
    def restore(self, request, *a, **kw):
        obj = self.get_object()
        obj.is_active = True
        obj.save(update_fields=["is_active", "updated_at"])
        return Response(self.get_serializer(obj).data)


@extend_schema_view(list=extend_schema(tags=["households"], summary="Gospodarstwa, w których jestem aktywnym członkiem"),
                    create=extend_schema(tags=["households"], summary="Utworzenie gospodarstwa (twórca zostaje administratorem)"))
class HouseholdViewSet(viewsets.ModelViewSet):
    serializer_class = S.HouseholdSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return Household.objects.filter(is_active=True, members__user=self.request.user, members__status="active",
                                        members__is_active=True).distinct().order_by("id")

    def perform_create(self, ser):
        ser.instance = services.create_household(user=self.request.user, name=ser.validated_data["name"])

    def perform_update(self, ser):
        services.get_membership(self.request.user, ser.instance.id, admin=True)
        ser.save()

    def perform_destroy(self, obj):
        services.get_membership(self.request.user, obj.id, admin=True)
        obj.is_active = False
        obj.save(update_fields=["is_active", "updated_at"])


# ---------- T5 ----------
@extend_schema(tags=["households"], parameters=[HID])
class MemberViewSet(HouseholdScoped, viewsets.GenericViewSet):
    serializer_class = S.MemberSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return HouseholdMember.objects.none()
        return HouseholdMember.objects.filter(household=self.household, is_active=True).select_related("user", "household")

    @extend_schema(summary="Członkowie i zaproszenia gospodarstwa")
    def list(self, request, *a, **kw):
        return Response(S.MemberSerializer(self.get_queryset(), many=True).data)

    @extend_schema(summary="T5: zaproszenie członka (administrator)", request=S.InviteSerializer, responses={201: S.MemberSerializer})
    def create(self, request, *a, **kw):
        ser = S.InviteSerializer(data=request.data); ser.is_valid(raise_exception=True)
        m = services.invite_member(user=request.user, household_id=self.household.id, **ser.validated_data)
        return Response(S.MemberSerializer(m).data, status=201)

    @extend_schema(summary="T5: zmiana roli członka", request=S.RoleSerializer, responses=S.MemberSerializer)
    def partial_update(self, request, *a, **kw):
        ser = S.RoleSerializer(data=request.data); ser.is_valid(raise_exception=True)
        m = services.change_member_role(user=request.user, household_id=self.household.id, member=self.get_object(),
                                        role=ser.validated_data["role"])
        return Response(S.MemberSerializer(m).data)

    @extend_schema(summary="T5: usunięcie członka / opuszczenie gospodarstwa")
    def destroy(self, request, *a, **kw):
        services.remove_member(user=request.user, household_id=self.household.id, member=self.get_object())
        return Response(status=204)


@extend_schema_view(list=extend_schema(tags=["households"], summary="Moje zaproszenia"))
class InvitationViewSet(viewsets.GenericViewSet):
    serializer_class = S.MemberSerializer

    def get_queryset(self):
        return HouseholdMember.objects.filter(user=self.request.user, status="invited", is_active=True,
                                              household__is_active=True).select_related("household", "user")

    def list(self, request):
        return Response(S.MemberSerializer(self.get_queryset(), many=True).data)

    @extend_schema(tags=["households"], summary="T5: przyjęcie zaproszenia", request=None)
    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        m = services.accept_invitation(user=request.user, member=get_object_or_404(HouseholdMember, pk=pk))
        return Response(S.MemberSerializer(m).data)

    @extend_schema(tags=["households"], summary="Odrzucenie zaproszenia", request=None)
    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        services.decline_invitation(user=request.user, member=get_object_or_404(HouseholdMember, pk=pk))
        return Response(status=204)


# ---------- słowniki ----------
@extend_schema(tags=["dictionaries"])
class AccountViewSet(ScopedViewSet):
    queryset, serializer_class = Account.objects.all(), S.AccountSerializer

    @extend_schema(tags=["reports"], summary="Q7: kontrola sald (widok v_account_balance_check)")
    @action(detail=False, methods=["get"], url_path="balance-check")
    def balance_check(self, request, *a, **kw):
        return Response(queries.q7_balance_check(self.household.id))


@extend_schema(tags=["dictionaries"])
class CategoryViewSet(ScopedViewSet):
    queryset, serializer_class = Category.objects.all(), S.CategorySerializer


@extend_schema(tags=["dictionaries"])
class TagViewSet(ScopedViewSet):
    queryset, serializer_class = Tag.objects.all(), S.TagSerializer


# ---------- transakcje ----------
def _tx_qs(household):
    return (Transaction.objects.filter(account__household=household)
            .select_related("account", "target_account", "category", "created_by", "created_by__profile")
            .prefetch_related("tags"))


def _result(tx, warning, bal, status_code=200):
    tx = _tx_qs(tx.account.household).get(pk=tx.pk)
    return Response({"transaction": S.TransactionSerializer(tx).data, "balances": bal, "budget_warning": warning},
                    status=status_code)


@extend_schema(tags=["transactions"], parameters=[HID])
class TransactionViewSet(HouseholdScoped, viewsets.GenericViewSet):
    serializer_class = S.TransactionSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Transaction.objects.none()
        return _tx_qs(self.household)

    @extend_schema(summary="Lista transakcji z filtrami, wyszukiwaniem i sortowaniem", parameters=[
        OpenApiParameter("date_from", str), OpenApiParameter("date_to", str), OpenApiParameter("tx_type", str),
        OpenApiParameter("account", int), OpenApiParameter("category", int), OpenApiParameter("tag", int),
        OpenApiParameter("user", int), OpenApiParameter("search", str), OpenApiParameter("ordering", str, description="tx_date, amount_gr (prefiks - = malejąco)"),
        OpenApiParameter("include_deleted", bool)])
    def list(self, request, *a, **kw):
        p = request.query_params
        qs = self.get_queryset()
        if p.get("include_deleted") != "true":
            qs = qs.filter(is_active=True)
        for key, lookup in (("date_from", "tx_date__gte"), ("date_to", "tx_date__lte"), ("tx_type", "tx_type"),
                            ("account", "account_id"), ("category", "category_id"), ("tag", "tags__id"),
                            ("user", "created_by_id")):
            if p.get(key):
                qs = qs.filter(**{lookup: p[key]})
        if p.get("search"):
            qs = qs.filter(description__icontains=p["search"])
        ordering = p.get("ordering", "-tx_date")
        if ordering.lstrip("-") not in ("tx_date", "amount_gr", "id"):
            ordering = "-tx_date"
        page = self.paginate_queryset(qs.distinct().order_by(ordering, "-id"))
        return self.get_paginated_response(S.TransactionSerializer(page, many=True).data)

    @extend_schema(summary="Szczegóły transakcji")
    def retrieve(self, request, pk=None, **kw):
        return Response(S.TransactionSerializer(get_object_or_404(self.get_queryset(), pk=pk)).data)

    @extend_schema(summary="T1: rejestracja przychodu lub wydatku (z korektą salda i ostrzeżeniem o limicie)",
                   request=S.TxWriteSerializer, responses={201: S.TxResultSerializer})
    def create(self, request, *a, **kw):
        ser = S.TxWriteSerializer(data=request.data, context=self.get_serializer_context())
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        tx, warning, bal = services.add_transaction(
            user=request.user, account=d["account"], category=d["category"], tx_type=d["tx_type"],
            amount_gr=d["amount_gr"], tx_date=d["tx_date"], description=d["description"], tags=d["tag_ids"])
        return _result(tx, warning, bal, 201)

    @extend_schema(summary="T2: edycja transakcji (zmiana typu odrzucana)", request=S.TxUpdateSerializer,
                   responses=S.TxResultSerializer)
    def partial_update(self, request, pk=None, **kw):
        tx = get_object_or_404(self.get_queryset(), pk=pk)
        ser = S.TxUpdateSerializer(data=request.data, context=self.get_serializer_context())
        ser.is_valid(raise_exception=True)
        ch = dict(ser.validated_data)
        if "tag_ids" in ch:
            ch["tags"] = ch.pop("tag_ids")
        tx, warning, bal = services.update_transaction(user=request.user, tx=tx, **ch)
        return _result(tx, warning, bal)

    @extend_schema(summary="T3: usunięcie logiczne (z cofnięciem wpływu na saldo)")
    def destroy(self, request, pk=None, **kw):
        tx = get_object_or_404(self.get_queryset(), pk=pk)
        bal = services.delete_transaction(user=request.user, tx=tx)
        return Response({"balances": bal})

    @extend_schema(summary="T3: przywrócenie usuniętej transakcji", request=None)
    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None, **kw):
        tx = get_object_or_404(self.get_queryset(), pk=pk)
        bal = services.restore_transaction(user=request.user, tx=tx)
        return _result(tx, None, bal)

    @extend_schema(summary="T4: przelew między kontami", request=S.TransferSerializer, responses={201: S.TxResultSerializer})
    @action(detail=False, methods=["post"])
    def transfer(self, request, *a, **kw):
        ser = S.TransferSerializer(data=request.data, context=self.get_serializer_context())
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        tx, bal = services.transfer_between_accounts(
            user=request.user, source=d["account"], target=d["target_account"], amount_gr=d["amount_gr"],
            tx_date=d["tx_date"], description=d["description"], tags=d["tag_ids"])
        return _result(tx, None, bal, 201)

    @extend_schema(summary="Q6: eksport transakcji z tagami (CSV lub JSON)", parameters=[
        OpenApiParameter("date_from", str, required=True), OpenApiParameter("date_to", str, required=True),
        OpenApiParameter("tag", int), OpenApiParameter("format", str, enum=["csv", "json"])])
    @action(detail=False, methods=["get"])
    def export(self, request, *a, **kw):
        ser = S.ExportSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        rows = queries.q6_export(self.household.id, d["date_from"], d["date_to"], d["tag"])
        if d["format"] == "json":
            return Response(rows)
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="transakcje.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp, delimiter=";")
        cols = ["id", "tx_date", "tx_type", "amount_gr", "account", "target_account", "category", "created_by",
                "description", "tags"]
        w.writerow(cols)
        for r in rows:
            w.writerow([("'" + str(r[c]) if isinstance(r[c], str) and r[c][:1] in "=+-@" else r[c]) if r[c] is not None else "" for c in cols])
        return resp


# ---------- limity, reguły, cele ----------
@extend_schema(tags=["limits"], parameters=[HID])
class LimitViewSet(ScopedViewSet):
    queryset, serializer_class = MonthlyLimit.objects.all(), S.LimitSerializer
    scope = "category__household_id"
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    @extend_schema(summary="T6: ustawienie limitu miesięcznego (upsert po kategorii i miesiącu)")
    def create(self, request, *a, **kw):
        ser = self.get_serializer(data=request.data); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        obj, created = services.set_monthly_limit(user=request.user, category=d["category"], month=d["month"],
                                                  limit_gr=d["limit_gr"], warning_pct=d.get("warning_pct", 80))
        return Response(self.get_serializer(obj).data, status=201 if created else 200)

    def perform_update(self, ser):
        d = ser.validated_data
        obj = ser.instance
        services.set_monthly_limit(user=self.request.user, category=obj.category, month=obj.month,
                                   limit_gr=d.get("limit_gr", obj.limit_gr), warning_pct=d.get("warning_pct", obj.warning_pct))
        ser.instance.refresh_from_db()

    @extend_schema(summary="Q7: wykorzystanie limitów w miesiącu (widok v_budget_usage)",
                   parameters=[OpenApiParameter("month", str, description="YYYY-MM lub YYYY-MM-DD")])
    @action(detail=False, methods=["get"])
    def usage(self, request, *a, **kw):
        ser = S.MonthSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        from . import dates
        return Response(queries.q7_budget_usage(self.household.id, dates.month_start(ser.validated_data["month"])))


@extend_schema(tags=["recurring"], parameters=[HID])
class RuleViewSet(ScopedViewSet):
    queryset, serializer_class = RecurringRule.objects.all(), S.RuleSerializer
    scope = "account__household_id"

    def create(self, request, *a, **kw):
        ser = self.get_serializer(data=request.data); ser.is_valid(raise_exception=True)
        rule = services.create_rule(user=request.user, **ser.validated_data)
        return Response(self.get_serializer(rule).data, status=201)

    @extend_schema(summary="Wstrzymanie reguły", request=None)
    @action(detail=True, methods=["post"])
    def pause(self, request, *a, **kw):
        r = self.get_object(); r.status = "paused"; r.save()
        return Response(self.get_serializer(r).data)

    @extend_schema(summary="Wznowienie reguły (zaległe terminy zostaną nadrobione przez T7)", request=None)
    @action(detail=True, methods=["post"])
    def resume(self, request, *a, **kw):
        r = self.get_object()
        if r.status == "ended":
            from .exceptions import Conflict
            raise Conflict("Reguła zakończyła się (end_date).")
        r.status = "active"; r.save()
        return Response(self.get_serializer(r).data)

    @extend_schema(summary="T7: generowanie zaległych transakcji cyklicznych (idempotentne)", request=None,
                   responses=S.GenerateResultSerializer)
    @action(detail=False, methods=["post"])
    def generate(self, request, *a, **kw):
        return Response(services.generate_recurring_transactions(household_id=self.household.id))


@extend_schema(tags=["goals"], parameters=[HID])
class GoalViewSet(ScopedViewSet):
    queryset, serializer_class = SavingsGoal.objects.all(), S.GoalSerializer

    @extend_schema(summary="Anulowanie celu", request=None)
    @action(detail=True, methods=["post"])
    def cancel(self, request, *a, **kw):
        return Response(self.get_serializer(services.cancel_goal(user=request.user, goal=self.get_object())).data)

    @extend_schema(summary="Q7: postęp celów (widok v_goal_progress)")
    @action(detail=False, methods=["get"])
    def progress(self, request, *a, **kw):
        return Response(queries.q7_goal_progress(self.household.id))

    @extend_schema(summary="T8: lista / dodanie wpłaty na cel", request=S.ContributionSerializer,
                   responses=S.ContributionSerializer)
    @action(detail=True, methods=["get", "post"], url_path="contributions")
    def contributions(self, request, *a, **kw):
        goal = self.get_object()
        if request.method == "GET":
            qs = goal.contributions.filter(is_active=True).order_by("contributed_on", "id")
            return Response(S.ContributionSerializer(qs, many=True).data)
        ser = S.ContributionSerializer(data=request.data); ser.is_valid(raise_exception=True)
        c, goal, saved = services.add_goal_contribution(user=request.user, goal=goal,
                                                        amount_gr=ser.validated_data["amount_gr"],
                                                        contributed_on=ser.validated_data["contributed_on"])
        return Response({"contribution": S.ContributionSerializer(c).data, "goal": S.GoalSerializer(goal).data,
                         "saved_gr": saved}, status=201)

    @extend_schema(summary="T8: usunięcie wpłaty (z przeliczeniem statusu celu)")
    @action(detail=True, methods=["delete"], url_path=r"contributions/(?P<cid>\d+)")
    def delete_contribution(self, request, cid=None, *a, **kw):
        goal = self.get_object()
        c = get_object_or_404(GoalContribution, pk=cid, goal=goal, is_active=True)
        goal, saved = services.delete_goal_contribution(user=request.user, contribution=c)
        return Response({"goal": S.GoalSerializer(goal).data, "saved_gr": saved})


# ---------- raporty ----------
@extend_schema(tags=["reports"], parameters=[HID])
class ReportView(HouseholdScoped, APIView):
    serializer_class = None


@extend_schema(summary="Q1: wydatki (lub przychody) wg kategorii", parameters=[
    OpenApiParameter("date_from", str, required=True), OpenApiParameter("date_to", str, required=True),
    OpenApiParameter("tx_type", str, enum=["expense", "income"]), OpenApiParameter("user", int),
    OpenApiParameter("account", int)])
class ExpensesByCategoryView(ReportView):
    def get(self, request, household_id):
        ser = S.ExpensesReportSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        return Response(queries.q1_by_category(self.household.id, d["date_from"], d["date_to"], d["tx_type"],
                                               d["user"], d["account"]))


@extend_schema(summary="Q2: kategorie powyżej progu ostrzeżenia lub po przekroczeniu limitu",
               parameters=[OpenApiParameter("month", str, required=True)])
class BudgetAlertsView(ReportView):
    def get(self, request, household_id):
        from . import dates
        ser = S.MonthSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        return Response(queries.q2_budget_alerts(self.household.id, dates.month_start(ser.validated_data["month"])))


@extend_schema(summary="Q3: bilans okresu (przychody, wydatki, saldo; bez przelewów)", parameters=[
    OpenApiParameter("date_from", str, required=True), OpenApiParameter("date_to", str, required=True)])
class BalanceView(ReportView):
    def get(self, request, household_id):
        ser = S.PeriodSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        return Response(queries.q3_balance(self.household.id, d["date_from"], d["date_to"]))


@extend_schema(summary="Q4: wydatki wg osoby z udziałem procentowym", parameters=[
    OpenApiParameter("date_from", str, required=True), OpenApiParameter("date_to", str, required=True)])
class ExpensesByUserView(ReportView):
    def get(self, request, household_id):
        ser = S.PeriodSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        return Response(queries.q4_by_user(self.household.id, d["date_from"], d["date_to"]))


@extend_schema(summary="Q5: trend miesięczny wydatków (CTE rekurencyjne + LAG)", parameters=[
    OpenApiParameter("month_from", str, required=True), OpenApiParameter("month_to", str, required=True)])
class MonthlyTrendView(ReportView):
    def get(self, request, household_id):
        ser = S.MonthRangeSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        d = ser.validated_data
        return Response(queries.q5_monthly_trend(self.household.id, d["month_from"], d["month_to"]))


@extend_schema(summary="UC.10: raport miesięczny (Q3 + Q1 + limity + Q2)",
               parameters=[OpenApiParameter("month", str, required=True)])
class MonthlyReportView(ReportView):
    def get(self, request, household_id):
        from . import dates
        ser = S.MonthSerializer(data=request.query_params); ser.is_valid(raise_exception=True)
        return Response(queries.monthly_report(self.household.id, dates.month_start(ser.validated_data["month"])))
