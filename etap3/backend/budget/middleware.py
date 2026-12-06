"""Nadrabianie transakcji cyklicznych (T7) przy pierwszym żądaniu danego dnia."""
import logging

from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)
_last_run = None


class RecurringCatchUpMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        global _last_run
        today = timezone.localdate()
        if getattr(settings, "RECURRING_CATCHUP", True) and _last_run != today:
            _last_run = today
            try:
                from .services import generate_recurring_transactions
                res = generate_recurring_transactions(today=today)
                if res["created"] or res["errors"]:
                    log.info("T7 przy starcie: %s", res)
            except Exception:  # np. brak migracji – nie blokuj żądania
                log.exception("Nadrabianie T7 nie powiodło się")
        return self.get_response(request)
