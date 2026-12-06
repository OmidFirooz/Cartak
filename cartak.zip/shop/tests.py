import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import hesab, services
from .models import Card, Order, Package, PaymentEvent, SiteConfig
from .services import ShopError


def mk_cards(pkg, n, start=1000):
    for i in range(n):
        c = Card(package=pkg, username=str(start + i)); c.password = str(20000 + i); c.save()


def signed(order, tx='TX1', amount=None, **extra):
    p = {'success': True, 'status_code': 10, 'transaction_id': tx, 'user_id': order.code,
         'amount': order.price_afn if amount is None else amount, 'timestamp': '1', 'sender_account': '0700000001'}
    p['signature'] = hesab.mock_signature(order.code, tx)
    p.update(extra)
    return p


def post_hook(client, payload):
    return client.post('/webhooks/hesabpay/', json.dumps(payload), content_type='application/json')


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.pkg = Package.objects.create(name='۱ گیگابایت', data_gb=1, price_afn=40, cost_afn=35)
        self.c = Client()

    def order(self, phone='0791234567', ip='1.1.1.1'):
        return services.create_order(self.pkg.id, phone, ip, lambda o: 'http://x/s', lambda o: 'http://x/f')


class PhoneAndImport(Base):
    def test_phone(self):
        for raw in ['0791234567', '+93791234567', '0093791234567', '93791234567', '791234567', '۰۷۹۱۲۳۴۵۶۷']:
            self.assertEqual(services.normalize_phone(raw), '0791234567', raw)
        for bad in ['123', '0891234567', '', None, '07912345678']:
            self.assertIsNone(services.normalize_phone(bad), bad)

    def test_import_parse_and_dedupe(self):
        txt = '۱۲۳۴۵ ۶۷۸۹۰\n23456,11111\n34567\t22222\nbad line here\n12345 99999\n\n45678;33333'
        pv = services.preview_import(txt)
        self.assertEqual([len(pv['fresh']), len(pv['dup_paste']), len(pv['invalid'])], [4, 1, 1])
        n, _ = services.import_cards(self.pkg, txt, 'دسته')
        self.assertEqual(n, 4)
        self.assertEqual(services.preview_import('12345 1111')['dup_db'], ['12345'])
        with self.assertRaises(ShopError):
            services.import_cards(self.pkg, '12345 1111', 'x')

    def test_password_encrypted_at_rest(self):
        mk_cards(self.pkg, 1)
        c = Card.objects.get()
        self.assertNotIn('20000', c.password_enc)
        self.assertEqual(c.password, '20000')


class OrderFlow(Base):
    def test_full_paid_flow_and_idempotency(self):
        mk_cards(self.pkg, 3)
        o = self.order()
        self.assertEqual(o.status, 'pending')
        self.assertEqual(Card.objects.filter(status='reserved').count(), 1)
        self.assertEqual(self.pkg.available_count(), 2)
        r = post_hook(self.c, signed(o)); self.assertEqual(r.status_code, 200)
        o.refresh_from_db(); self.assertEqual((o.status, o.transaction_id), ('paid', 'TX1'))
        card = o.card; self.assertEqual(card.status, 'sold')
        # webhook آمدن دوباره (retry) فقط 200 می‌دهد و کارت دوم نمی‌دهد
        r = post_hook(self.c, signed(o)); self.assertEqual(r.status_code, 200)
        self.assertEqual(Card.objects.filter(status='sold').count(), 1)
        self.assertEqual(o.cards.count(), 1)
        # صفحهٔ سفارش کارت را نشان می‌دهد
        page = self.c.get('/o/%s/' % o.code).content.decode()
        self.assertIn(card.username, page); self.assertIn(card.password, page)

    def test_card_not_shown_before_payment(self):
        mk_cards(self.pkg, 1); o = self.order()
        page = self.c.get('/o/%s/' % o.code).content.decode()
        self.assertNotIn('20000', page)

    def test_bad_signature_rejected(self):
        mk_cards(self.pkg, 1); o = self.order()
        p = signed(o); p['signature'] = 'forged'
        self.assertEqual(post_hook(self.c, p).status_code, 400)
        o.refresh_from_db(); self.assertEqual(o.status, 'pending')
        self.assertFalse(PaymentEvent.objects.get().verified)

    def test_amount_mismatch_goes_to_attention(self):
        mk_cards(self.pkg, 1); o = self.order()
        post_hook(self.c, signed(o, amount=10))
        o.refresh_from_db(); self.assertEqual(o.status, 'attention'); self.assertEqual(o.card.status, 'reserved')
        self.assertNotIn('20000', self.c.get('/o/%s/' % o.code).content.decode())

    def test_failure_event_does_not_close_order(self):
        mk_cards(self.pkg, 1); o = self.order()
        p = signed(o); p['success'] = False
        self.assertEqual(post_hook(self.c, p).status_code, 200)
        o.refresh_from_db(); self.assertEqual(o.status, 'pending')

    def test_unknown_order_and_garbage(self):
        o = type('O', (), {'code': 'nope', 'price_afn': 40})()
        self.assertEqual(post_hook(self.c, signed(o)).status_code, 200)
        self.assertEqual(self.c.post('/webhooks/hesabpay/', 'not json', content_type='application/json').status_code, 400)
        self.assertEqual(self.c.get('/webhooks/hesabpay/').status_code, 405)

    def test_duplicate_transaction_other_order_not_double_used(self):
        mk_cards(self.pkg, 2); a = self.order(phone='0791111111'); b = self.order(phone='0792222222', ip='2.2.2.2')
        post_hook(self.c, signed(a, tx='SAME'))
        post_hook(self.c, signed(b, tx='SAME'))
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((a.status, b.status), ('paid', 'pending'))

    def test_out_of_stock(self):
        with self.assertRaises(ShopError):
            self.order()
        self.assertEqual(Order.objects.filter(status='pending').count(), 0)

    def test_two_buyers_never_share_a_card(self):
        mk_cards(self.pkg, 2)
        a = self.order(phone='0791111111'); b = self.order(phone='0792222222', ip='2.2.2.2')
        self.assertNotEqual(a.card.pk, b.card.pk)
        with self.assertRaises(ShopError):
            self.order(phone='0793333333', ip='3.3.3.3')

    def test_expiry_releases_card_and_late_payment_still_delivered(self):
        mk_cards(self.pkg, 2); o = self.order()
        Order.objects.filter(pk=o.pk).update(expires_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(services.expire_stale_orders(), 1)
        o.refresh_from_db(); self.assertEqual(o.status, 'expired'); self.assertEqual(self.pkg.available_count(), 2)
        post_hook(self.c, signed(o, tx='LATE'))                       # پول واقعاً رسیده بود
        o.refresh_from_db(); self.assertEqual(o.status, 'paid'); self.assertEqual(o.card.status, 'sold')

    def test_paid_but_no_card_flags_attention(self):
        mk_cards(self.pkg, 1); o = self.order()
        Order.objects.filter(pk=o.pk).update(expires_at=timezone.now() - timedelta(minutes=30)); services.expire_stale_orders()
        Card.objects.all().update(status='sold')                      # کارت‌ها دیگر تمام شده‌اند
        post_hook(self.c, signed(o, tx='NOCARD'))
        o.refresh_from_db(); self.assertEqual(o.status, 'attention')

    def test_limits_per_phone_and_ip(self):
        mk_cards(self.pkg, 10)
        self.order(phone='0791234567'); self.order(phone='0791234567')
        with self.assertRaises(ShopError):
            self.order(phone='0791234567')
        for i in range(4):
            self.order(phone='079555000%d' % i, ip='9.9.9.9')
        with self.assertRaises(ShopError):
            self.order(phone='0795550009', ip='9.9.9.9')

    def test_honeypot_and_bad_phone_via_http(self):
        mk_cards(self.pkg, 1)
        r = self.c.post('/order/', {'package': self.pkg.id, 'phone': '0791234567', 'website': 'spam.com'})
        self.assertEqual(r.status_code, 204); self.assertEqual(Order.objects.count(), 0)
        r = self.c.post('/order/', {'package': self.pkg.id, 'phone': '12'})
        self.assertContains(r, 'شمارهٔ موبایل')

    def test_replace_card(self):
        mk_cards(self.pkg, 2); o = self.order(); post_hook(self.c, signed(o))
        o.refresh_from_db(); old = o.card
        new = services.replace_card(o)
        old.refresh_from_db(); self.assertEqual(old.status, 'bad'); self.assertNotEqual(new.pk, old.pk); self.assertEqual(o.card.pk, new.pk)

    def test_session_failure_releases_card(self):
        mk_cards(self.pkg, 1)
        orig = hesab.create_session
        hesab.create_session = lambda *a, **k: (_ for _ in ()).throw(hesab.GatewayError('down'))
        try:
            with self.assertRaises(ShopError):
                self.order()
        finally:
            hesab.create_session = orig
        self.assertEqual(self.pkg.available_count(), 1)


class MockBrowserFlow(Base):
    def test_mock_checkout_end_to_end(self):
        mk_cards(self.pkg, 2)
        r = self.c.post('/order/', {'package': self.pkg.id, 'phone': '0791234567'})
        self.assertEqual(r.status_code, 302); self.assertIn('/mock-pay/', r['Location'])
        o = Order.objects.get()
        r = self.c.post(r['Location'].replace('http://localhost:8000', ''), {'act': 'pay'})
        self.assertEqual(r.status_code, 302)
        page = self.c.get(r['Location']).content.decode()
        self.assertIn('پرداخت تأیید شد', page)
        self.assertEqual(self.c.get('/o/%s/status.json' % o.code).json()['status'], 'paid')

    @override_settings(HESAB_MODE='live')
    def test_mock_page_disabled_outside_mock(self):
        o = Order.objects.create(package=self.pkg, phone='0791234567', price_afn=40, cost_afn=35, expires_at=timezone.now())
        self.assertEqual(self.c.get('/mock-pay/%s/' % o.code).status_code, 404)


class ManageArea(Base):
    def setUp(self):
        super().setUp()
        U = get_user_model()
        self.staff = U.objects.create_user('owner', password='Str0ng-Pass-123', is_staff=True)
        self.user = U.objects.create_user('buyer', password='Str0ng-Pass-123')

    def test_requires_staff(self):
        for url in ['/manage/', '/manage/orders/', '/manage/stock/', '/manage/import/', '/manage/payments/']:
            r = self.c.get(url); self.assertEqual(r.status_code, 302, url); self.assertIn('/manage/login/', r['Location'])
        self.c.login(username='buyer', password='Str0ng-Pass-123')
        self.assertEqual(self.c.get('/manage/').status_code, 302)

    def test_dashboard_numbers_and_import_and_manual_confirm(self):
        self.c.login(username='owner', password='Str0ng-Pass-123')
        r = self.c.post('/manage/import/', {'package': self.pkg.id, 'text': '1001 2001\n1002 2002', 'label': 't', 'act': 'import'})
        self.assertEqual(r.status_code, 302); self.assertEqual(self.pkg.available_count(), 2)
        o = self.order()
        r = self.c.post('/manage/orders/%d/' % o.pk, {'act': 'confirm', 'tx': 'MANUAL1'})
        o.refresh_from_db(); self.assertEqual(o.status, 'paid')
        d = self.c.get('/manage/')
        self.assertEqual(d.context['today']['profit'], 5); self.assertEqual(d.context['owed'], 35)
        self.c.post('/manage/payments/', {'amount': '20', 'method': 'نقدی'})
        self.assertEqual(self.c.get('/manage/').context['owed'], 15)

    def test_fee_percent_reduces_profit(self):
        cfg = SiteConfig.get(); cfg.gateway_fee_percent = 5; cfg.save()
        mk_cards(self.pkg, 1); o = self.order(); post_hook(self.c, signed(o))
        self.c.login(username='owner', password='Str0ng-Pass-123')
        self.assertEqual(self.c.get('/manage/').context['today']['profit'], 40 - 35 - 2)

    def test_login_throttle(self):
        for _ in range(6):
            self.c.post('/manage/login/', {'username': 'owner', 'password': 'wrong'})
        self.assertEqual(self.c.post('/manage/login/', {'username': 'owner', 'password': 'Str0ng-Pass-123'}).status_code, 429)
