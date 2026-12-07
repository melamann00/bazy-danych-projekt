import logging
import threading
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("budget")

class RecurringCatchUpMiddleware:
    _lock = threading.Lock()
    _last_run_date = None
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        if getattr(settings, "RECURRING_CATCH_UP_ON_REQUEST", False):
            self._maybe_run()
        return self.get_response(request)

    @classmethod
    def _maybe_run(cls):
        today = timezone.localdate()
        if cls._last_run_date == today:
            return
        with cls._lock:
            if cls._last_run_date == today:
                return
            cls._last_run_date = today
            try:
                from .services import generate_recurring_transactions
                result = generate_recurring_transactions(today=today)
                if result.created:
                    logger.info("Nadrobiono %s transakcji cyklicznych", result.created)
            except Exception:
                logger.exception("Błąd nadrabiania transakcji cyklicznych")
                