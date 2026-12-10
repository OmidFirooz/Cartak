from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Card, ISP, Order, Package


@override_settings(CARTAK_MOBILE_ENABLED=True, SITE_URL="https://testserver", HESAB_MODE="mock")
class MobileApiTests(TestCase):
    def setUp(self):
        package = Package.objects.create(name="دری", name_en="5 GB", name_ps="پښتو", data_gb=5)
        isp = ISP.objects.create(name="Test ISP")
        self.card = Card.objects.create(
            package=package, isp=isp, price_afn=150, cost_afn=100, username="synthetic-card",
        )
        self.payload = {"offer_id": f"{package.pk}:{isp.pk}:150", "afn_minor": 15000,
                        "lang": "en", "phone": "+93791234567"}
        self.key = "A" * 32

    def reserve(self, data=None, key=None):
        return self.client.post(reverse("cartak_mobile_orders"), data or self.payload,
                                content_type="application/json", HTTP_IDEMPOTENCY_KEY=key or self.key)

    def test_catalog_has_real_stock_price_and_only_public_fields(self):
        for lang, name in (("en", "5 GB"), ("fa", "دری"), ("ps", "پښتو")):
            response = self.client.get(reverse("cartak_mobile_catalog"), {"lang": lang})
            self.assertEqual(response.json(), {"offers": [
                {"id": self.payload["offer_id"], "title": name, "provider": "Test ISP", "afn_minor": 15000},
            ]})
            self.assertEqual(response["Cache-Control"], "no-store")
        self.card.isp.is_active = False
        self.card.isp.save()
        self.assertEqual(self.client.get(reverse("cartak_mobile_catalog")).json(), {"offers": []})

    def test_rejects_unprofitable_stock_and_client_price_change(self):
        self.card.cost_afn = 150
        self.card.save()
        self.assertEqual(self.client.get(reverse("cartak_mobile_catalog")).json(), {"offers": []})
        self.assertEqual(self.reserve(self.payload | {"afn_minor": 100}).status_code, 409)
        self.assertEqual(self.reserve().status_code, 409)
        self.assertFalse(Order.objects.exists())

    def test_reserve_retry_browser_checkout_mock_payment_and_status(self):
        response = self.reserve()
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        self.card.refresh_from_db()
        self.assertEqual(self.card.order_id, order.pk)
        self.assertEqual(self.card.status, Card.RESERVED)
        self.assertEqual(order.phone, "0791234567")
        self.assertEqual(response.json()["token"], order.code)
        self.assertEqual(self.reserve().json(), response.json())
        self.assertEqual(self.reserve(self.payload | {"phone": "+93771234567"}).status_code, 409)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(self.reserve(key="B" * 32).status_code, 409)
        checkout = self.client.get(response.json()["checkout_path"])
        self.assertEqual(checkout.status_code, 302)
        self.assertEqual(checkout["Location"], order.pay_url)
        self.assertEqual(checkout["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.client.post(reverse("mock_pay", args=[order.code]), {"act": "pay"}).status_code, 302)
        status = self.client.post(reverse("cartak_mobile_status"), {"token": order.code}, content_type="application/json")
        self.assertEqual(status.json(), {"token": order.code, "status": "paid",
                                        "receipt_path": f"/o/{order.code}/", "checkout_path": None})
        self.assertNotContains(status, "synthetic-card")
        self.card.refresh_from_db()
        self.assertEqual(self.card.status, Card.SOLD)

    def test_disabled_and_cross_origin_fail_closed(self):
        with override_settings(CARTAK_MOBILE_ENABLED=False):
            self.assertEqual(self.client.get(reverse("cartak_mobile_catalog")).status_code, 503)
        result = self.client.post(reverse("cartak_mobile_orders"), self.payload,
                                  content_type="application/json", HTTP_ORIGIN="https://other.example",
                                  HTTP_IDEMPOTENCY_KEY=self.key)
        self.assertEqual(result.status_code, 403)
        self.assertEqual(self.client.post(reverse("cartak_mobile_status"), {"token": "A" * 32},
                                          content_type="application/json").status_code, 404)
        self.assertFalse(Order.objects.exists())

    def test_pending_payment_redirect_cannot_leave_configured_hosts(self):
        self.assertEqual(self.reserve().status_code, 201)
        order = Order.objects.get()
        order.pay_url = "https://gateway.example.evil.test/order"
        order.save(update_fields=["pay_url"])
        url = reverse("cartak_mobile_checkout", args=[order.code])
        with override_settings(HESAB_MODE="live", CARTAK_MOBILE_CHECKOUT_HOSTS=("gateway.example",)):
            self.assertEqual(self.client.get(url).status_code, 404)
            order.pay_url = "https://gateway.example/order"
            order.save(update_fields=["pay_url"])
            self.assertEqual(self.client.get(url)["Location"], order.pay_url)

    def test_gateway_failure_releases_stock_and_same_key_does_not_create_second_order(self):
        from .hesab import GatewayError
        with patch("shop.hesab.create_session", side_effect=GatewayError("test failure")) as payment:
            self.assertEqual(self.reserve().json()["status"], "cancelled")
            self.assertEqual(self.reserve().json()["status"], "cancelled")
        self.assertEqual(payment.call_count, 1)
        self.card.refresh_from_db()
        self.assertEqual(self.card.status, Card.AVAILABLE)
