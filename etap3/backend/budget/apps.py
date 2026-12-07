from django.apps import AppConfig

class BudgetConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"  # pyright: ignore[reportAssignmentType]
    name = "budget"
    verbose_name = "Budżet domowy"
    def ready(self):
        from . import signals  # noqa: F401
