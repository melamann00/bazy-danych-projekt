from django.urls import include, path, re_path
from rest_framework.routers import SimpleRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views as v

H = r"households/(?P<household_id>\d+)/"
router = SimpleRouter()
router.register("households", v.HouseholdViewSet, basename="household")
router.register("invitations", v.InvitationViewSet, basename="invitation")
for prefix, view, name in [
    ("members", v.MemberViewSet, "member"), ("accounts", v.AccountViewSet, "account"),
    ("categories", v.CategoryViewSet, "category"), ("tags", v.TagViewSet, "tag"),
    ("transactions", v.TransactionViewSet, "transaction"), ("limits", v.LimitViewSet, "limit"),
    ("recurring-rules", v.RuleViewSet, "rule"), ("goals", v.GoalViewSet, "goal"),
]:
    router.register(H + prefix, view, basename=name)

reports = [
    ("expenses-by-category", v.ExpensesByCategoryView), ("budget-alerts", v.BudgetAlertsView),
    ("balance", v.BalanceView), ("expenses-by-user", v.ExpensesByUserView),
    ("monthly-trend", v.MonthlyTrendView), ("monthly", v.MonthlyReportView),
]
urlpatterns = [
    path("auth/register/", v.RegisterView.as_view()),
    path("auth/token/", TokenObtainPairView.as_view()),
    path("auth/token/refresh/", TokenRefreshView.as_view()),
    path("auth/me/", v.MeView.as_view()),
    *[re_path(rf"^{H}reports/{p}/$", view.as_view()) for p, view in reports],
    path("", include(router.urls)),
]
