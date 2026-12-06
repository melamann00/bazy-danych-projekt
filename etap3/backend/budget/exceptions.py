import logging
import re
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import exception_handler

log = logging.getLogger(__name__)
class ServiceError(Exception):
    status_code = 400
    code = "business_rule_violation"
    def __init__(self, message, field=None, code=None):
        super().__init__(message)
        self.message, self.field = message, field
        if code:
            self.code = code

class BusinessRuleViolation(ServiceError):
    status_code, code = 400, "business_rule_violation"

class Conflict(ServiceError):
    status_code, code = 409, "conflict"

class Forbidden(ServiceError):
    status_code, code = 403, "forbidden"

class NotFound(ServiceError):
    status_code, code = 404, "not_found"

DB_MESSAGES = {
    "tx_household_mismatch": (400, "account", "Konto, konto docelowe i kategoria muszą należeć do jednego gospodarstwa."),
    "tx_category_type_mismatch": (400, "category", "Typ kategorii nie zgadza się z typem transakcji."),
    "tx_type_immutable": (400, "tx_type", "Typu istniejącej transakcji nie można zmienić."),
    "tag_household_mismatch": (400, "tag_ids", "Tag pochodzi z innego gospodarstwa."),
    "rule_inconsistent": (400, "category", "Konto i kategoria reguły muszą być z jednego gospodarstwa i mieć zgodny typ."),
    "limit_not_expense_category": (400, "category", "Limit można ustawić tylko dla kategorii wydatków."),
    "ck_tx_transfer_shape": (400, "target_account", "Nieprawidłowa postać transakcji (przelew wymaga innego konta docelowego i nie ma kategorii)."),
    "ck_tx_amount": (400, "amount_gr", "Kwota musi być większa od zera."),
    "ck_limit_first_day": (400, "month", "Miesiąc limitu musi być pierwszym dniem miesiąca."),
    "ck_limit_warning_pct": (400, "warning_pct", "Próg ostrzeżenia musi mieścić się w zakresie 1–100."),
    "ck_rule_day_required": (400, "day_of_month", "Reguła miesięczna i roczna wymaga dnia miesiąca."),
    "ck_rule_end_after_start": (400, "end_date", "Data końca nie może być wcześniejsza niż początku."),
    "uq_tx_rule_date": (409, None, "Transakcja z tej reguły na ten dzień już istnieje."),
    "uq_limit_category_month": (409, "category", "Limit dla tej kategorii i miesiąca już istnieje."),
    "uq_account_household_name": (400, "name", "Konto o takiej nazwie już istnieje."),
    "uq_category_household_name": (400, "name", "Kategoria o takiej nazwie już istnieje."),
    "uq_tag_household_name": (400, "name", "Tag o takiej nazwie już istnieje."),
    "uq_member_household_user": (409, None, "Użytkownik jest już powiązany z tym gospodarstwem."),
    "app_user.email": (400, "email", "Użytkownik z takim adresem e-mail już istnieje."),
    "app_user.username": (400, "username", "Ta nazwa użytkownika jest zajęta."),
}

def _body(code, message, fields=None):
    return {"error": {"code": code, "message": message, "fields": fields or {}}}

def _flatten(detail):
    if isinstance(detail, dict):
        return {k: (v if isinstance(v, list) and all(isinstance(i, str) for i in v) else _flatten(v) if isinstance(v, dict) else [str(i) for i in v] if isinstance(v, list) else [str(v)]) for k, v in detail.items()}
    return {"non_field_errors": [str(i) for i in (detail if isinstance(detail, list) else [detail])]}

def _first_message(fields):
    for msgs in fields.values():
        if isinstance(msgs, list) and msgs:
            return str(msgs[0])
    return "Błąd walidacji."

def api_exception_handler(exc, context):
    if isinstance(exc, ServiceError):
        fields = {exc.field: [exc.message]} if exc.field else {}
        return Response(_body(exc.code, exc.message, fields), status=exc.status_code)
    if isinstance(exc, IntegrityError):
        text = str(exc)
        for key, (status, field, msg) in DB_MESSAGES.items():
            if key in text:
                return Response(_body("integrity_error", msg, {field: [msg]} if field else {}), status=status)
        log.exception("Nieobsłużony IntegrityError: %s", text)
        return Response(_body("integrity_error", "Operacja narusza spójność danych."), status=409)
    if isinstance(exc, DjangoValidationError):
        exc = drf.ValidationError(detail=exc.message_dict if hasattr(exc, "error_dict") else exc.messages)
    if isinstance(exc, Http404):
        return Response(_body("not_found", "Nie znaleziono zasobu."), status=404)
    response = exception_handler(exc, context)
    if response is None:
        log.exception("Nieobsłużony wyjątek", exc_info=exc)
        return Response(_body("server_error", "Wystąpił błąd serwera. Zmiany zostały wycofane."), status=500)
    if isinstance(exc, drf.ValidationError):
        fields = _flatten(exc.detail)
        response.data = _body("validation_error", _first_message(fields), fields)
    else:
        codes = {401: "authentication_failed", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
                 429: "throttled"}
        message = str(getattr(exc, "detail", "Błąd żądania."))
        response.data = _body(codes.get(response.status_code, "error"), message)
    return response
