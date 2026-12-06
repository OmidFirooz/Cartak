"""کلاینت حساب‌پی (HesabPay Payment Gateway).
مستندات: https://docs.hesab.com  — ساخت نشست پرداخت: POST /api/v1/payment/create-session  با هدر
Authorization: API-KEY <کلید>. تأیید اعلان (webhook): POST /api/v1/hesab/webhooks/verify-signature.
حالت mock برای آزمایش محلی است و هیچ پولی جابه‌جا نمی‌کند."""
import hashlib
import hmac
import logging
import uuid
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
        log.error('hesab create-session HTTP %s: %s', r.status_code, r.text[:300])
        raise GatewayError('درگاه پرداخت درخواست را نپذیرفت (%s).' % r.status_code)
    j = r.json()
    if not j.get('success') or not j.get('url'):
        log.error('hesab create-session bad body: %s', str(j)[:300])
        raise GatewayError('پاسخ درگاه نامعتبر بود.')
    return {'session_id': str(j.get('session_id', '')), 'url': j['url'],
            'expires_at': timezone.now() + timedelta(minutes=settings.ORDER_TTL_MINUTES)}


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
        return bool(r.status_code == 200 and r.json().get('success') is True)
    except ValueError:
        return False
