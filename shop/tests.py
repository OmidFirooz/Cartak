import json
from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import hesab, services
from .models import Card, ISP, Order, Package, PaymentEvent, SiteConfig
from .services import ShopError


def mk_cards(pkg, isp, n, start=1000, price=40, cost=35):
    created = []
    for i in range(n):
        c = Card(
            package=pkg, isp=isp, price_afn=price, cost_afn=cost,
            username=str(start + i), serial_number='SR%d' % (70000 + i),
        )
        c.password = str(20000 + i)
        c.save()
        created.append(c)
    return created


def signed(order, tx='TX1', amount=None, **extra):
    p = {
        'success': True, 'status_code': 10, 'transaction_id': tx, 'user_id': order.code,
        'amount': order.price_afn if amount is None else amount,
        'timestamp': '1', 'sender_account': '0700000001',
    }
    p['signature'] = hesab.mock_signature(order.code, tx)
    p.update(extra)
    return p


def post_hook(client, payload):
    return client.post('/webhooks/hesabpay/', json.dumps(payload), content_type='application/json')


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.isp = ISP.objects.create(name='AWKH BD')
        self.pkg = Package.objects.create(name='۱ گیگابایت', name_en='1 GB', data_gb=1)
        self.c = Client()

    def order(self, card=None, phone='0791234567', ip='1.1.1.1'):
        if card is None:
            card = Card.objects.filter(package=self.pkg, isp=self.isp, status=Card.AVAILABLE).first()
        offer_id = card.id if card else 999999
        return services.create_order(offer_id, phone, ip, lambda o: 'http://x/s', lambda o: 'http://x/f')


class PhoneAndImport(Base):
    def test_phone(self):
        for raw in ['0791234567', '+93791234567', '0093791234567', '93791234567', '791234567', '۰۷۹۱۲۳۴۵۶۷']:
            self.assertEqual(services.normalize_phone(raw), '0791234567', raw)
        for bad in ['123', '0891234567', '', None, '07912345678']:
            self.assertIsNone(services.normalize_phone(bad), bad)

    def test_import_parse_and_dedupe_with_serial(self):
        txt = '۱۲۳۴۵ ۶۷۸۹۰ ۷۰۲۵۹\n23456,11111\n34567\t22222\t70261\nincomplete\n12345 99999 70262\n\n45678;33333;70263'
        pv = services.preview_import(txt)
        self.assertEqual([len(pv['fresh']), len(pv['dup_paste']), len(pv['invalid'])], [4, 1, 1])
        n, _ = services.import_cards(self.pkg, txt, 'دسته', self.isp, 100, 80)
        self.assertEqual(n, 4)
        self.assertEqual(Card.objects.get(username='12345').serial_number, '70259')
        self.assertEqual(services.preview_import('12345 1111 70999')['dup_db'], ['12345'])
        with self.assertRaises(ShopError):
            services.import_cards(self.pkg, '12345 1111 70999', 'x', self.isp, 100, 80)

    def test_password_encrypted_at_rest(self):
        mk_cards(self.pkg, self.isp, 1)
        c = Card.objects.get()
        self.assertNotIn('20000', c.password_enc)
        self.assertEqual(c.password, '20000')


class OrderFlow(Base):
    def test_full_paid_flow_and_idempotency(self):
        cards = mk_cards(self.pkg, self.isp, 3)
        o = self.order(cards[0])
        self.assertEqual(o.status, 'pending')
        self.assertEqual(Card.objects.filter(status='reserved').count(), 1)
        self.assertEqual(self.pkg.available_count(), 2)
        r = post_hook(self.c, signed(o))
        self.assertEqual(r.status_code, 200)
        o.refresh_from_db()
        self.assertEqual((o.status, o.transaction_id), ('paid', 'TX1'))
        card = o.card
        self.assertEqual(card.status, 'sold')
        r = post_hook(self.c, signed(o))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Card.objects.filter(status='sold').count(), 1)
        self.assertEqual(o.cards.count(), 1)
        page = self.c.get('/o/%s/' % o.code).content.decode()
        self.assertIn(card.username, page)
        self.assertIn(card.password, page)
        self.assertIn(card.support_serial, page)
        self.assertIn('id="cardReceipt"', page)

    def test_card_not_shown_before_payment(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        o = self.order(cards[0])
        page = self.c.get('/o/%s/' % o.code).content.decode()
        self.assertNotIn('20000', page)
        self.assertNotIn('SR70000', page)

    def test_bad_signature_rejected(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        o = self.order(cards[0])
        p = signed(o)
        p['signature'] = 'forged'
        self.assertEqual(post_hook(self.c, p).status_code, 400)
        o.refresh_from_db()
        self.assertEqual(o.status, 'pending')
        self.assertFalse(PaymentEvent.objects.get().verified)

    def test_amount_mismatch_goes_to_attention(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        o = self.order(cards[0])
        post_hook(self.c, signed(o, amount=10))
        o.refresh_from_db()
        self.assertEqual(o.status, 'attention')
        self.assertEqual(o.card.status, 'reserved')
        self.assertNotIn('20000', self.c.get('/o/%s/' % o.code).content.decode())

    def test_failure_event_does_not_close_order(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        o = self.order(cards[0])
        p = signed(o)
        p['success'] = False
        self.assertEqual(post_hook(self.c, p).status_code, 200)
        o.refresh_from_db()
        self.assertEqual(o.status, 'pending')

    def test_unknown_order_and_garbage(self):
        o = type('O', (), {'code': 'nope', 'price_afn': 40})()
        self.assertEqual(post_hook(self.c, signed(o)).status_code, 200)
        self.assertEqual(self.c.post('/webhooks/hesabpay/', 'not json', content_type='application/json').status_code, 400)
        self.assertEqual(self.c.get('/webhooks/hesabpay/').status_code, 405)

    def test_duplicate_transaction_other_order_not_double_used(self):
        cards = mk_cards(self.pkg, self.isp, 2)
        a = self.order(cards[0], phone='0791111111')
        b = self.order(cards[0], phone='0792222222', ip='2.2.2.2')
        post_hook(self.c, signed(a, tx='SAME'))
        post_hook(self.c, signed(b, tx='SAME'))
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.status, b.status), ('paid', 'pending'))

    def test_out_of_stock(self):
        with self.assertRaises(ShopError):
            self.order(None)
        self.assertEqual(Order.objects.filter(status='pending').count(), 0)

    def test_two_buyers_never_share_a_card(self):
        cards = mk_cards(self.pkg, self.isp, 2)
        a = self.order(cards[0], phone='0791111111')
        b = self.order(cards[0], phone='0792222222', ip='2.2.2.2')
        self.assertNotEqual(a.card.pk, b.card.pk)
        with self.assertRaises(ShopError):
            self.order(cards[0], phone='0793333333', ip='3.3.3.3')

    def test_expiry_releases_card_and_late_payment_still_delivered(self):
        cards = mk_cards(self.pkg, self.isp, 2)
        o = self.order(cards[0])
        Order.objects.filter(pk=o.pk).update(expires_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(services.expire_stale_orders(), 1)
        o.refresh_from_db()
        self.assertEqual(o.status, 'expired')
        self.assertEqual(self.pkg.available_count(), 2)
        post_hook(self.c, signed(o, tx='LATE'))
        o.refresh_from_db()
        self.assertEqual(o.status, 'paid')
        self.assertEqual(o.card.status, 'sold')

    def test_paid_but_no_card_flags_attention(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        o = self.order(cards[0])
        Order.objects.filter(pk=o.pk).update(expires_at=timezone.now() - timedelta(minutes=30))
        services.expire_stale_orders()
        Card.objects.all().update(status='sold')
        post_hook(self.c, signed(o, tx='NOCARD'))
        o.refresh_from_db()
        self.assertEqual(o.status, 'attention')

    def test_limits_per_phone_and_ip(self):
        cards = mk_cards(self.pkg, self.isp, 10)
        self.order(cards[0], phone='0791234567')
        self.order(cards[0], phone='0791234567')
        with self.assertRaises(ShopError):
            self.order(cards[0], phone='0791234567')
        for i in range(4):
            self.order(cards[0], phone='079555000%d' % i, ip='9.9.9.9')
        with self.assertRaises(ShopError):
            self.order(cards[0], phone='0795550009', ip='9.9.9.9')

    def test_honeypot_and_bad_phone_via_http(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        r = self.c.post('/order/', {'offer': cards[0].id, 'phone': '0791234567', 'website': 'spam.com'})
        self.assertEqual(r.status_code, 204)
        self.assertEqual(Order.objects.count(), 0)
        r = self.c.post('/order/', {'offer': cards[0].id, 'phone': '12'})
        self.assertContains(r, 'شمارهٔ موبایل')

    def test_replace_card(self):
        cards = mk_cards(self.pkg, self.isp, 2)
        o = self.order(cards[0])
        post_hook(self.c, signed(o))
        o.refresh_from_db()
        old = o.card
        new = services.replace_card(o)
        old.refresh_from_db()
        self.assertEqual(old.status, 'bad')
        self.assertNotEqual(new.pk, old.pk)
        self.assertEqual(o.card.pk, new.pk)

    def test_session_failure_releases_card(self):
        cards = mk_cards(self.pkg, self.isp, 1)
        orig = hesab.create_session
        hesab.create_session = lambda *a, **k: (_ for _ in ()).throw(hesab.GatewayError('down'))
        try:
            with self.assertRaises(ShopError):
                self.order(cards[0])
        finally:
            hesab.create_session = orig
        self.assertEqual(self.pkg.available_count(), 1)


class MockBrowserFlow(Base):
    def test_mock_checkout_end_to_end(self):
        cards = mk_cards(self.pkg, self.isp, 2)
        r = self.c.post('/order/', {'offer': cards[0].id, 'phone': '0791234567'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/mock-pay/', r['Location'])
        o = Order.objects.get()
        r = self.c.post(r['Location'].replace('http://localhost:8000', ''), {'act': 'pay'})
        self.assertEqual(r.status_code, 302)
        page = self.c.get(r['Location']).content.decode()
        self.assertIn('پرداخت تأیید شد', page)
        self.assertEqual(self.c.get('/o/%s/status.json' % o.code).json()['status'], 'paid')

    @override_settings(HESAB_MODE='live')
    def test_mock_page_disabled_outside_mock(self):
        o = Order.objects.create(package=self.pkg, isp=self.isp, phone='0791234567', price_afn=40, cost_afn=35, expires_at=timezone.now())
        self.assertEqual(self.c.get('/mock-pay/%s/' % o.code).status_code, 404)


@override_settings(HESAB_MODE='live', HESAB_BASE='https://api.hesab.com',
                   HESAB_API_KEY='test-key', HESAB_MERCHANT_ACCOUNT='merchant-fixture', SITE_URL='https://cartak.example')
class HostedCheckout(Base):
    @patch('shop.hesab.requests.post')
    def test_gateway_checkout_then_notification(self, post):
        checkout = 'https://checkout.example/payment?data=sample'
        session = Mock(status_code=200)
        session.json.return_value = {'success': True, 'session_id': 'test-session', 'url': checkout}
        verified = Mock(status_code=200)
        verified.json.return_value = {'success': True}
        post.side_effect = [session, verified, verified]
        card = mk_cards(self.pkg, self.isp, 1)[0]
        response = self.c.post('/order/', {'offer': card.pk, 'phone': '0791234567'})
        self.assertEqual(response['Location'], checkout)
        order = Order.objects.get()
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'https://api.hesab.com/api/v1/payment/create-session')
        self.assertEqual(kwargs['json']['user_id'], order.code)
        self.assertEqual(kwargs['headers']['Authorization'], 'API-KEY test-key')
        retry = self.c.post('/o/%s/retry/' % order.code)
        self.assertEqual(retry['Location'], checkout)
        self.assertEqual(post.call_count, 1)
        event = signed(order)
        event['signature'] = 'provider-test-value'
        challenge = dict(event, type='webhook.validation', test=True)
        self.assertEqual(post_hook(self.c, challenge).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.PENDING)
        self.assertEqual(post_hook(self.c, event).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.PENDING)
        card.refresh_from_db()
        self.assertEqual(card.status, Card.RESERVED)
        self.assertNotContains(self.c.get('/o/%s/' % order.code), card.password)
        self.assertTrue(order.events.filter(outcome='needs-reconciliation').exists())
        operator = get_user_model().objects.create_user('notifications-reviewer', is_staff=True)
        self.c.force_login(operator)
        queue = self.c.get('/manage/orders/?s=reconcile')
        self.assertContains(queue, 'Needs reconciliation')
        self.assertEqual(list(queue.context['orders']), [order])
        self.assertEqual(post.call_args.args[0], 'https://api.hesab.com/api/v1/hesab/webhooks/verify-signature')

    @patch('shop.hesab.requests.get')
    def test_staff_reconciliation_requires_portal_match_and_checked_payment(self, get):
        card = mk_cards(self.pkg, self.isp, 1)[0]
        order = Order.objects.create(package=self.pkg, isp=self.isp, phone='0791234567',
                                     price_afn=40, cost_afn=35, expires_at=timezone.now())
        admin = get_user_model().objects.create_user('reviewer', is_staff=True)
        self.c.force_login(admin)
        from django.urls import reverse
        url = reverse('manage_order', kwargs={'pk': order.pk})
        body = {'act': 'confirm', 'tx': 'TX-RECONCILE'}
        self.assertEqual(self.c.post(url, body).status_code, 302)
        self.assertFalse(get.called)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.PENDING)

        response = Mock(status_code=200)
        response.json.return_value = {'success': True, 'data': {'hesab_transaction_id': 'TX-RECONCILE',
            'to_account_number': 'different-merchant', 'amount': 40, 'status': 1}}
        get.return_value = response
        body['portal_verified'] = '1'
        self.assertEqual(self.c.post(url, body).status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.PENDING)
        self.assertNotContains(self.c.get('/o/%s/' % order.code), card.password)

        response.json.return_value['data']['to_account_number'] = 'merchant-fixture'
        self.assertEqual(self.c.post(url, body).status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.PAID)
        self.assertEqual(order.card.pk, card.pk)
        self.assertContains(self.c.get('/o/%s/' % order.code), card.password)


class ManageArea(Base):
    def setUp(self):
        super().setUp()
        U = get_user_model()
        self.staff = U.objects.create_user('owner', password='Str0ng-Pass-123', is_staff=True)
        self.user = U.objects.create_user('buyer', password='Str0ng-Pass-123')

    def test_requires_staff(self):
        for url in ['/manage/', '/manage/orders/', '/manage/stock/', '/manage/import/', '/manage/isps/', '/manage/settings/']:
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn('/manage/login/', r['Location'])
        self.c.login(username='buyer', password='Str0ng-Pass-123')
        self.assertEqual(self.c.get('/manage/').status_code, 302)

    def test_dashboard_numbers_and_import_and_manual_confirm_and_settings(self):
        self.c.login(username='owner', password='Str0ng-Pass-123')
        r = self.c.post('/manage/import/', {
            'isp': self.isp.id, 'label': 't', 'received_date': '2026-12-08',
            'quantity_%s' % self.pkg.pk: 2, 'cost_%s' % self.pkg.pk: 35,
            'price_%s' % self.pkg.pk: 40,
            'text_%s' % self.pkg.pk: '1001 2001 70101\n1002 2002 70102',
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.pkg.available_count(), 2)
        o = self.order()
        self.c.post('/manage/orders/%d/' % o.pk, {'act': 'confirm', 'tx': 'MANUAL1'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'paid')
        d = self.c.get('/manage/')
        self.assertEqual(d.context['today']['profit'], 5)
        self.assertEqual(d.context['owed'], 70)
        self.c.post('/manage/isps/%d/' % self.isp.pk, {'amount': '20', 'method': 'Cash'})
        self.assertEqual(self.c.get('/manage/').context['owed'], 50)
        self.c.post('/manage/settings/', {
            'action': 'operations', 'gateway_fee_percent': '2.5', 'low_stock': '5', 'whatsapp': '0793708179',
        })
        cfg = SiteConfig.get()
        self.assertEqual(float(cfg.gateway_fee_percent), 2.5)
        self.assertEqual(cfg.low_stock, 5)

    def test_fee_percent_reduces_profit(self):
        cfg = SiteConfig.get()
        cfg.gateway_fee_percent = 5
        cfg.save()
        mk_cards(self.pkg, self.isp, 1)
        o = self.order()
        post_hook(self.c, signed(o))
        self.c.login(username='owner', password='Str0ng-Pass-123')
        self.assertEqual(self.c.get('/manage/').context['today']['profit'], 40 - 35 - 2)

    def test_login_throttle(self):
        for _ in range(6):
            self.c.post('/manage/login/', {'username': 'owner', 'password': 'wrong'})
        self.assertEqual(self.c.post('/manage/login/', {'username': 'owner', 'password': 'Str0ng-Pass-123'}).status_code, 429)
