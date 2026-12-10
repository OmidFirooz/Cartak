"""کلاینت حساب‌پی (HesabPay Payment Gateway).
مستندات: https://docs.hesab.com  — ساخت نشست پرداخت: POST /api/v1/payment/create-session  با هدر
Authorization: API-KEY <کلید>. تأیید اعلان (webhook): POST /api/v1/hesab/webhooks/verify-signature.
حالت mock برای آزمایش محلی است و هیچ پولی جابه‌جا نمی‌کند."""
import hashlib
import hmac
import logging
import uuid
import re
from decimal import Decimal, InvalidOperation
from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

log = logging.getLogger('shop')


class GatewayError(Exception):
    pass


def _headers():
    return {'Authorization': 'API-KEY ' + settings.HESAB_API_KEY, 'Content-Type': 'application/json'}


def mock_signature(user_id, transaction_id):
    return 'mock-' + hmac.new(settings.SECRET_KEY.encode(), ('%s|%s' % (user_id, transaction_id)).encode(), hashlib.sha256).hexdigest()


def create_session(order, success_url, failure_url):
    """برمی‌گرداند: dict(session_id, url, expires_at)."""
    if settings.HESAB_MODE == 'mock':
        return {'session_id': 'mock-' + uuid.uuid4().hex[:12],
                'url': '%s/mock-pay/%s/' % (settings.SITE_URL, order.code),
                'expires_at': timezone.now() + timedelta(minutes=settings.ORDER_TTL_MINUTES)}
    if not settings.HESAB_MERCHANT_ACCOUNT:
        raise GatewayError('Online payment is not available. Please contact support.')
    body = {
        'user_id': order.code,
        'items': [{'id': str(order.package_id), 'name': (order.package.name + ' · ' + order.isp.name)[:500], 'price': float(order.price_afn)}],
        'redirect_success_url': success_url,
        'redirect_failure_url': failure_url,
    }
    try:
        r = requests.post(settings.HESAB_BASE + '/api/v1/payment/create-session', json=body, headers=_headers(), timeout=15)
    except requests.RequestException as e:
        log.error('hesab create-session network error: %s', e)
        raise GatewayError('ارتباط با درگاه برقرار نشد.')
    if r.status_code != 200:
        log.error('hesab create-session HTTP %s', r.status_code)
        raise GatewayError('درگاه پرداخت درخواست را نپذیرفت (%s).' % r.status_code)
    try:
        j = r.json()
    except ValueError as exc:
        raise GatewayError('پاسخ درگاه نامعتبر بود.') from exc
    if (not isinstance(j, dict) or j.get('success') is not True
            or not isinstance(j.get('url'), str) or not j['url'].startswith('https://')
            or not j.get('session_id')):
        log.error('hesab create-session invalid response')
        raise GatewayError('پاسخ درگاه نامعتبر بود.')
    return {'session_id': str(j.get('session_id', '')), 'url': j['url'],
            'expires_at': timezone.now() + timedelta(minutes=settings.ORDER_TTL_MINUTES)}


def check_received_payment(transaction_id, expected_amount):
    """Confirm transaction, receiver and amount; staff must bind it to the order in the portal."""
    merchant = settings.HESAB_MERCHANT_ACCOUNT
    if not merchant:
        raise GatewayError('Set the HesabPay receiving merchant account before confirming payments.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}', transaction_id):
        raise GatewayError('Enter the transaction ID shown in HesabPay.')
    try:
        response = requests.get(
            settings.HESAB_BASE + '/api/v1/hesab/get/transaction-detail/' + transaction_id,
            headers=_headers(), timeout=15, allow_redirects=False,
        )
        payload = response.json() if response.status_code == 200 else None
        data = payload.get('data') if isinstance(payload, dict) and payload.get('success') is True else None
        if (
            not isinstance(data, dict) or str(data.get('hesab_transaction_id')) != transaction_id
            or str(data.get('to_account_number')) != merchant
            or isinstance(data.get('status'), bool) or data.get('status') not in (1, '1')
            or Decimal(str(data.get('amount'))) != Decimal(expected_amount)
        ):
            raise GatewayError('HesabPay did not confirm this transaction, receiving merchant, and amount.')
        return str(data.get('from_account_number') or '')
    except (requests.RequestException, InvalidOperation, TypeError, ValueError) as exc:
        raise GatewayError('HesabPay transaction could not be checked. No card was delivered.') from exc


def verify_webhook(payload):
    """True اگر حساب‌پی تأیید کند اعلان واقعی است. خطای شبکه → GatewayError (تا حساب‌پی دوباره بفرستد)."""
    sig, ts = payload.get('signature'), payload.get('timestamp')
    if not sig or not ts:
        return False
    if settings.HESAB_MODE == 'mock':
        return hmac.compare_digest(str(sig), mock_signature(payload.get('user_id', ''), payload.get('transaction_id', '')))
    try:
        r = requests.post(settings.HESAB_BASE + '/api/v1/hesab/webhooks/verify-signature',
                          json={'signature': sig, 'timestamp': ts}, headers=_headers(), timeout=15)
    except requests.RequestException as e:
        log.error('hesab verify network error: %s', e)
        raise GatewayError('verify network')
    if r.status_code >= 500:
        raise GatewayError('verify 5xx')
    try:
        body = r.json()
        return r.status_code == 200 and isinstance(body, dict) and body.get('success') is True
    except ValueError:
        return False
