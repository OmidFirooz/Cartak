"""Versioned native Cartak API."""
import json
import logging
import re
from dataclasses import dataclass
from typing import Protocol

from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables

log = logging.getLogger(__name__)
TOKEN = re.compile(r"[A-Za-z0-9_-]{16,128}")
IDEMPOTENCY = re.compile(r"[A-Za-z0-9_-]{32,64}")
PHONE = re.compile(r"\+937[0-9]{8}")
LANGUAGES = frozenset(("en", "fa", "ps"))
STATUSES = frozenset(("pending", "paid", "attention", "expired", "cancelled"))
MAX_REQUEST = 4096


@dataclass(frozen=True)
class Offer:
    id: str
    title: str
    provider: str
    afn_minor: int


@dataclass(frozen=True)
class Order:
    token: str
    status: str
    checkout_available: bool = False


class Service(Protocol):
    def catalog(self, *, language: str) -> list[Offer]: ...
    def reserve(self, *, offer_id: str, phone: str, expected_afn_minor: int,
                idempotency_key: str, language: str, ip: str | None) -> Order: ...
    def status(self, *, token: str) -> Order: ...


class ApiFailure(Exception):
    def __init__(self, status):
        if status not in {400, 404, 409, 422, 429, 503}:
            raise ValueError("Unsupported error status")
        self.status = status


def reply(data, status=200):
    result = JsonResponse(data, status=status)
    result["Cache-Control"] = "no-store"
    result["Referrer-Policy"] = "no-referrer"
    result["X-Content-Type-Options"] = "nosniff"
    return result


def error(status):
    return reply({"error": {
        400: "bad_request", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
        409: "offer_changed", 415: "unsupported_media_type", 422: "invalid",
        429: "rate_limited", 503: "unavailable",
    }[status]}, status)


def service():
    if not settings.CARTAK_MOBILE_ENABLED:
        raise ApiFailure(503)
    from .mobile_service import CartakService
    return CartakService()


def execute(callback):
    try:
        return callback()
    except ApiFailure as exc:
        return error(exc.status)
    except Exception:
        # Exceptions can contain request/provider information; don't emit their text.
        log.error("Cartak mobile service failed")
        return error(503)


def body(request):
    length = request.META.get("CONTENT_LENGTH")
    if length is None or not length.isdecimal() or len(length) > 6 or int(length) > MAX_REQUEST:
        raise ApiFailure(400)
    try:
        obj = json.loads(request.read(MAX_REQUEST + 1))
    except (UnicodeError, json.JSONDecodeError):
        raise ApiFailure(400) from None
    if not isinstance(obj, dict):
        raise ApiFailure(400)
    return obj


def native_json(request, callback):
    if request.method != "POST":
        return error(405)
    # Native public API does not use any session or browser cookies. Do not add CORS.
    if request.headers.get("Cookie") or request.headers.get("Origin"):
        return error(403)
    if request.content_type != "application/json":
        return error(415)
    return execute(lambda: callback(body(request)))


def catalog(request):
    if request.method != "GET":
        return error(405)
    lang = request.GET.get("lang", "en")
    if lang not in LANGUAGES:
        return error(400)

    def run():
        offers = service().catalog(language=lang)
        if not isinstance(offers, list) or len(offers) > 250:
            raise ApiFailure(503)
        rows = []
        ids = set()
        for item in offers:
            if not (isinstance(item, Offer) and isinstance(item.id, str) and 0 < len(item.id) <= 100
                    and isinstance(item.title, str) and 0 < len(item.title) <= 120
                    and isinstance(item.provider, str) and len(item.provider) <= 100
                    and type(item.afn_minor) is int and 0 <= item.afn_minor <= 100_000_000
                    and item.id not in ids):
                raise ApiFailure(503)
            ids.add(item.id)
            rows.append({"id": item.id, "title": item.title, "provider": item.provider,
                         "afn_minor": item.afn_minor})
        return reply({"offers": rows})
    return execute(run)


def order_data(order, required_token=None):
    if not (isinstance(order, Order) and isinstance(order.token, str) and TOKEN.fullmatch(order.token)
            and (required_token is None or required_token == order.token)
            and order.status in STATUSES):
        raise ApiFailure(503)
    receipt = f"/o/{order.token}/"
    return {"token": order.token, "status": order.status, "receipt_path": receipt,
            "checkout_path": f"/api/mobile/v1/checkout/{order.token}/" if order.checkout_available and order.status == "pending" else None}


@csrf_exempt
@sensitive_variables()
def reserve(request):
    def run(data):
        key = request.headers.get("Idempotency-Key", "")
        offer_id = data.get("offer_id")
        phone = data.get("phone")
        expected = data.get("afn_minor")
        lang = data.get("lang")
        if not (IDEMPOTENCY.fullmatch(key) and isinstance(offer_id, str) and 0 < len(offer_id) <= 100
                and isinstance(phone, str) and PHONE.fullmatch(phone)
                and type(expected) is int and 0 <= expected <= 100_000_000
                and isinstance(lang, str) and lang in LANGUAGES):
            raise ApiFailure(422)
        result = service().reserve(offer_id=offer_id, phone=phone, expected_afn_minor=expected,
                                   idempotency_key=key, language=lang, ip=request.META.get("REMOTE_ADDR"))
        return reply(order_data(result), 201)
    return native_json(request, run)


@csrf_exempt
@sensitive_variables()
def status(request):
    def run(data):
        token = data.get("token")
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise ApiFailure(404)
        return reply(order_data(service().status(token=token), required_token=token))
    return native_json(request, run)


@sensitive_variables()
def checkout(request, token):
    if request.method != "GET":
        return error(405)
    if not TOKEN.fullmatch(token):
        return error(404)

    def run():
        url = service().checkout(token=token)
        result = HttpResponseRedirect(url)
        result["Cache-Control"] = "no-store"
        result["Referrer-Policy"] = "no-referrer"
        return result

    return execute(run)


urlpatterns = [
    path("checkout/<str:token>/", checkout, name="cartak_mobile_checkout"),
    path("catalog/", catalog, name="cartak_mobile_catalog"),
    path("orders/", reserve, name="cartak_mobile_orders"),
    path("orders/status/", status, name="cartak_mobile_status"),
]
