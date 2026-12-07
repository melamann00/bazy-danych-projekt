import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger("budget")

class ServiceError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "business_rule_violation"

    def __init__(self, message, *, field=None, code=None, status_code=None):
        super().__init__(message)
        self.message = message
        self.field = field
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code

class ServicePermissionError(ServiceError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"

class ServiceNotFound(ServiceError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"

class ServiceConflict(ServiceError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"

_DB_MESSAGES = {
    "tx_household_mismatch": "Konto, konto docelowe i kategoria muszą należeć do tego samego gospodarstwa.",
    "tx_category_type_mismatch": "Typ kategorii musi być zgodny z typem transakcji.",
    "tx_type_immutable": "Nie można zmienić typu istniejącej transakcji.",
    "rule_household_mismatch": "Konto i kategoria reguły muszą należeć do tego samego gospodarstwa.",
    "rule_category_type_mismatch": "Typ kategorii musi być zgodny z typem reguły.",
    "limit_requires_expense_category": "Limit można ustawić tylko dla kategorii wydatków.",
    "tag_household_mismatch": "Tag musi należeć do gospodarstwa transakcji.",
    "uq_account_household_name": "Konto o tej nazwie już istnieje w gospodarstwie.",
    "uq_category_household_name_type": "Kategoria o tej nazwie i typie już istnieje.",
    "uq_tag_household_name": "Tag o tej nazwie już istnieje.",
    "uq_limit_category_month": "Limit dla tej kategorii i miesiąca już istnieje.",
    "uq_member_household_user": "Użytkownik jest już członkiem gospodarstwa.",
    "uq_tx_rule_date": "Transakcja dla tej reguły i daty już istnieje.",
    "UNIQUE constraint failed: account.household_id, account.name": "Konto o tej nazwie już istnieje w gospodarstwie.",
    "UNIQUE constraint failed: category.household_id, category.name, category.category_type": "Kategoria o tej nazwie i typie już istnieje.",
    "UNIQUE constraint failed: tag.household_id, tag.name": "Tag o tej nazwie już istnieje.",
    "UNIQUE constraint failed: monthly_limit.category_id, monthly_limit.month": "Limit dla tej kategorii i miesiąca już istnieje.",
    "UNIQUE constraint failed: fin_transaction.recurring_rule_id, fin_transaction.tx_date": "Transakcja dla tej reguły i daty już istnieje.",
    "FOREIGN KEY constraint failed": "Rekord jest powiązany z innymi danymi i nie może zostać usunięty.",
}

def translate_integrity_error(exc: Exception) -> str:
    text = str(exc)
    for key, message in _DB_MESSAGES.items():
        if key in text:
            return message
    if "CHECK constraint failed" in text:
        return f"Dane naruszają ograniczenie bazy danych ({text.split(':', 1)[-1].strip()})."
    return "Operacja narusza spójność danych."

def _error(code, message, http_status, fields=None):
    body = {"error": {"code": code, "message": message}}
    if fields:
        body["error"]["fields"] = fields
    return Response(body, status=http_status)

def _flatten_message(detail):
    if isinstance(detail, dict):
        for value in detail.values():
            return _flatten_message(value)
    if isinstance(detail, list) and detail:
        return _flatten_message(detail[0])
    return str(detail)

def api_exception_handler(exc, context):
    if isinstance(exc, ServiceError):
        fields = {exc.field: [exc.message]} if exc.field else None
        return _error(exc.code, exc.message, exc.status_code, fields)

    if isinstance(exc, IntegrityError):
        return _error("integrity_error", translate_integrity_error(exc), status.HTTP_400_BAD_REQUEST)

    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "message_dict"):
            fields = {k: list(v) for k, v in exc.message_dict.items()}
        else:
            fields = {"non_field_errors": list(exc.messages)}
        return _error("validation_error", _flatten_message(fields), status.HTTP_400_BAD_REQUEST, fields)

    if isinstance(exc, Http404):
        exc = exceptions.NotFound("Nie znaleziono zasobu.")
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Nieobsłużony wyjątek w API", exc_info=exc)
        return _error("server_error", "Wewnętrzny błąd serwera. Operacja została wycofana.", 500)

    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail
        fields = detail if isinstance(detail, dict) else {"non_field_errors": detail}
        return _error("validation_error", _flatten_message(fields), response.status_code, fields)

    code = getattr(exc, "default_code", "error")
    message = _flatten_message(response.data.get("detail", response.data)) if isinstance(response.data, dict) else str(response.data)
    return _error(code, message, response.status_code)
