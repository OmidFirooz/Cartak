"""Use the same production inventory, reservation and reconciliation as the website."""
from base64 import urlsafe_b64encode
from decimal import Decimal
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Min
from django.utils import timezone
from django.utils.crypto import salted_hmac

from . import services
from .mobile_api import ApiFailure, Offer, Order as MobileOrder
from .models import Card, Order, SiteConfig

OFFER_ID = re.compile(r"([1-9][0-9]{0,17}):([1-9][0-9]{0,17}):([1-9][0-9]{0,6})")


def _sellable():
    return Card.objects.filter(status=Card.AVAILABLE, package__is_active=True, isp__is_active=True)


def _net(price, fee_percent):
    fee = int((Decimal(price) * fee_percent / 100).quantize(Decimal("1")))
    return price - fee


def _allowed_url(order, pay_url):
    try:
        url = urlsplit(pay_url)
        if chr(92) in pay_url or any(c.isspace() for c in pay_url) or url.username or url.password or url.fragment:
            return False
        if settings.HESAB_MODE == "mock":
            expected = settings.SITE_URL.rstrip("/") + f"/mock-pay/{order.code}/"
            return pay_url == expected
        return url.scheme == "https" and url.port in (None, 443) and url.hostname in settings.CARTAK_MOBILE_CHECKOUT_HOSTS
    except (TypeError, ValueError):
        return False


def _browser_url(order):
    if (order.status != Order.PENDING or not order.pay_url or order.expires_at <= timezone.now()
            or not order.cards.filter(status=Card.RESERVED).exists()):
        return None
    return order.pay_url if _allowed_url(order, order.pay_url) else None


def _response(row):
    state = "cancelled" if row.status == Order.FAILED else row.status
    return MobileOrder(token=row.code, status=state, checkout_available=bool(_browser_url(row)))


class CartakService:
    def catalog(self, *, language):
        services.expire_stale_orders()
        fee = SiteConfig.get().gateway_fee_percent
        grouped = (_sellable().filter(price_afn__gte=1, price_afn__lte=1_000_000)
            .values("package_id", "isp_id", "price_afn", "isp__name", "package__name",
                    "package__name_en", "package__name_ps", "package__sort_order", "package__data_gb")
            .annotate(lowest_cost=Min("cost_afn"))
            .order_by("package__sort_order", "package__data_gb", "price_afn", "isp__name", "package_id", "isp_id"))
        result = []
        for row in grouped.iterator(chunk_size=250):
            price = row["price_afn"]
            if _net(price, fee) <= row["lowest_cost"]:
                continue
            title = row.get("package__name_" + language) or row["package__name"]
            result.append(Offer(f'{row["package_id"]}:{row["isp_id"]}:{price}', title, row["isp__name"], price * 100))
            if len(result) == 250:
                break
        return result

    def reserve(self, *, offer_id, phone, expected_afn_minor, idempotency_key, language, ip):
        match = OFFER_ID.fullmatch(offer_id)
        if not match:
            raise ApiFailure(422)
        package, isp, price = map(int, match.groups())
        local_phone = services.normalize_phone(phone)
        if not local_phone:
            raise ApiFailure(422)
        if price > 1_000_000 or expected_afn_minor != price * 100:
            raise ApiFailure(409)
        if settings.HESAB_MODE != "mock" and (
            not settings.CARTAK_MOBILE_CHECKOUT_HOSTS or not settings.HESAB_MERCHANT_ACCOUNT
        ):
            raise ApiFailure(503)

        # The unique order code makes a replay idempotent without a second database.
        # A client cannot select a receipt code; only Django knows the HMAC secret.
        digest = salted_hmac("cartak.mobile.order.v1", idempotency_key, algorithm="sha256").digest()
        code = urlsafe_b64encode(digest[:24]).decode("ascii")

        def replay(row):
            if (row.package_id, row.isp_id, row.price_afn, row.phone) != (package, isp, price, local_phone):
                raise ApiFailure(409)
            if row.status == Order.PENDING and not row.pay_url:
                raise ApiFailure(503)
            return _response(row)

        prior = Order.objects.filter(code=code).first()
        if prior:
            return replay(prior)

        services.expire_stale_orders()
        fee = SiteConfig.get().gateway_fee_percent
        candidate = (_sellable().filter(package_id=package, isp_id=isp, price_afn=price,
                                        cost_afn__lt=_net(price, fee))
                     .order_by("cost_afn", "pk").values_list("pk", flat=True).first())
        if candidate is None:
            prior = Order.objects.filter(code=code).first()
            if prior:
                return replay(prior)
            raise ApiFailure(409)
        site = settings.SITE_URL.rstrip("/")
        try:
            row = services.create_order(candidate, local_phone, ip,
                lambda o: f"{site}/o/{o.code}/?result=success",
                lambda o: f"{site}/o/{o.code}/?result=failed",
                expected_price_afn=price, server_order_code=code, payment_url_allowed=_allowed_url)
        except (IntegrityError, services.ShopError) as exc:
            prior = Order.objects.filter(code=code).first()
            if prior:
                return replay(prior)
            if isinstance(exc, services.MobileOfferChanged):
                raise ApiFailure(409) from None
            if isinstance(exc, services.ShopError):
                raise ApiFailure(429) from None
            raise
        return _response(row)

    def status(self, *, token):
        row = Order.objects.filter(code=token).first()
        if row is None:
            raise ApiFailure(404)
        return _response(row)

    def checkout(self, *, token):
        row = Order.objects.filter(code=token).first()
        url = _browser_url(row) if row else None
        if not url:
            raise ApiFailure(404)
        return url
