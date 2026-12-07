from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView
from budget.docs_views import BudgetRedocView, BudgetSwaggerView

urlpatterns = [
    path("", RedirectView.as_view(url="/api/docs/", permanent=False)),
    path("admin/", admin.site.urls),
    path("api/", include("budget.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", BudgetSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", BudgetRedocView.as_view(url_name="schema"), name="redoc"),
]
