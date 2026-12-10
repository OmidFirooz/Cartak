import json
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import hesab
from .models import Batch, Card, Order, Package, PaymentEvent, SiteConfig

log = logging.getLogger('shop')


class ShopError(Exception):
    """پیام این خطا مستقیم به کاربر نشان داده می‌شود."""


_FA = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


def digits(s):
    return str(s or '').translate(_FA)


def normalize_phone(raw):
    """شمارهٔ افغانی → 07XXXXXXXX (۱۰ رقم). در غیر این صورت None."""
    d = re.sub(r'\D', '', digits(raw))
    for pre in ('0093', '93'):
        if d.startswith(pre) and len(d) > 9:
            d = d[len(pre):]
            break
    if len(d) == 9:
        d = '0' + d
    return d if re.fullmatch(r'07\d{8}', d) else None


# ───────────────────────── رزرو و تحویل کارت ─────────────────────────
def reserve_card(order):
    """یک کارت موجود را برای سفارش رزرو می‌کند. هر UPDATE شرطی فقط یک بار موفق می‌شود، پس
    دو خریدار هم‌زمان هرگز یک کارت نمی‌گیرند."""
    fee = int((Decimal(order.price_afn) * SiteConfig.get().gateway_fee_percent / 100).quantize(Decimal('1')))
    candidates = Card.objects.filter(package_id=order.package_id, isp_id=order.isp_id, isp__is_active=True, price_afn=order.price_afn,
                                    cost_afn__lt=order.price_afn - fee, status=Card.AVAILABLE).order_by('cost_afn', 'id')
    for pk in candidates.values_list('pk', flat=True)[:20]:
        if Card.objects.filter(pk=pk, status=Card.AVAILABLE).update(status=Card.RESERVED, order=order):
            return Card.objects.get(pk=pk)
    return None


def release_cards(order):
    order.cards.filter(status=Card.RESERVED).update(status=Card.AVAILABLE, order=None)


def check_limits(ip, phone):
    """جلوگیری از خالی کردن موجودی با سفارش‌های رزروشدهٔ بی‌پرداخت."""
    now = timezone.now()
    if Order.objects.filter(status=Order.PENDING, expires_at__gt=now, phone=phone).count() >= 2:
        raise ShopError('شما دو سفارش در انتظار پرداخت دارید. ابتدا آن‌ها را کامل کنید یا چند دقیقه صبر کنید.')
    if ip and Order.objects.filter(status=Order.PENDING, expires_at__gt=now, ip=ip).count() >= 4:
        raise ShopError('تعداد سفارش‌های در انتظار از این اتصال زیاد است. چند دقیقه بعد دوباره تلاش کنید.')
    if ip:
        key = 'orders:' + ip
        n = cache.get(key, 0) + 1
        cache.set(key, n, 600)
        if n > 12:
            raise ShopError('درخواست‌های زیاد. چند دقیقه بعد دوباره تلاش کنید.')


class MobileOfferChanged(ShopError):
    pass


def create_order(offer_id, phone_raw, ip, success_url_fn, failure_url_fn, *,
                 expected_price_afn=None, server_order_code=None, payment_url_allowed=None):
    expire_stale_orders()
    phone = normalize_phone(phone_raw)
    if not phone:
        raise ShopError('شمارهٔ موبایل درست نیست. مثال: 0791234567')
    try:
        offer = Card.objects.select_related('package').get(pk=offer_id, package__is_active=True, isp__is_active=True)
        package = offer.package
    except (Card.DoesNotExist, ValueError, TypeError):
        raise ShopError('این بسته موجود نیست.')
    if expected_price_afn is not None and offer.price_afn != expected_price_afn:
        raise MobileOfferChanged()
    check_limits(ip, phone)
    now = timezone.now()
    order_identity = {"code": server_order_code} if server_order_code is not None else {}
    with transaction.atomic():
        order = Order.objects.create(package=package, isp=offer.isp, phone=phone,
                                     price_afn=offer.price_afn, cost_afn=offer.cost_afn,
                                     expires_at=now + timedelta(minutes=settings.ORDER_TTL_MINUTES),
                                     ip=ip or None, **order_identity)
        if not reserve_card(order):
            if expected_price_afn is not None:
                raise MobileOfferChanged()
            transaction.set_rollback(True)
            raise ShopError('موجودی «%s» تمام شد. بستهٔ دیگری انتخاب کنید یا بعداً بیایید.' % package.name)
        order.cost_afn = order.cards.get(status=Card.RESERVED).cost_afn
        order.save(update_fields=['cost_afn'])
    try:
        s = hesab.create_session(order, success_url_fn(order), failure_url_fn(order))
        if payment_url_allowed is not None and not payment_url_allowed(order, s['url']):
            raise hesab.GatewayError('Unapproved hosted checkout address.')
    except hesab.GatewayError as e:
        release_cards(order)
        order.status, order.note = Order.FAILED, 'خطای درگاه'
        order.save(update_fields=['status', 'note'])
        raise ShopError(str(e))
    order.session_id, order.pay_url, order.expires_at = s['session_id'], s['url'], s['expires_at']
    order.save(update_fields=['session_id', 'pay_url', 'expires_at'])
    return order


def retry_payment(order, success_url, failure_url):
    """همان سفارش (و همان کارت رزروشده) را دوباره به صفحهٔ پرداخت می‌فرستد."""
    if order.status != Order.PENDING or not order.cards.filter(status=Card.RESERVED).exists():
        raise ShopError('این سفارش دیگر قابل پرداخت نیست. سفارش تازه ثبت کنید.')
    if settings.HESAB_MODE != 'mock':
        # Never create a second live checkout for the same potentially paid order.
        if order.pay_url and order.expires_at > timezone.now():
            return order
        raise ShopError('This payment link has expired. If you already paid, contact support before paying again.')
    try:
        s = hesab.create_session(order, success_url, failure_url)
    except hesab.GatewayError as e:
        raise ShopError(str(e))
    order.session_id, order.pay_url, order.expires_at = s['session_id'], s['url'], s['expires_at']
    order.save(update_fields=['session_id', 'pay_url', 'expires_at'])
    return order


def expire_stale_orders():
    """سفارش‌های پرداخت‌نشدهٔ گذشته از مهلت را منقضی و کارتشان را آزاد می‌کند."""
    limit = timezone.now() - timedelta(minutes=settings.LATE_PAYMENT_GRACE_MINUTES)
    n = 0
    for o in Order.objects.filter(status=Order.PENDING, expires_at__lt=limit)[:200]:
        if Order.objects.filter(pk=o.pk, status=Order.PENDING).update(status=Order.EXPIRED):
            release_cards(o)
            n += 1
    return n


# ───────────────────────── تکمیل پرداخت ─────────────────────────
def complete_order(order, transaction_id, sender='', manual=False):
    """سفارش را پرداخت‌شده می‌کند و کارت را تحویل می‌دهد. چندبارنویسی‌شدنی (idempotent):
    فقط اولین فراخوانی تغییر می‌دهد. برمی‌گرداند: True اگر همین فراخوانی سفارش را بست."""
    tx = str(transaction_id or '')[:64] or None
    with transaction.atomic():
        won = Order.objects.filter(pk=order.pk, status__in=[Order.PENDING, Order.EXPIRED, Order.FAILED]).update(
            status=Order.PAID, transaction_id=tx, sender_account=str(sender or '')[:30], paid_at=timezone.now())
        if not won:
            return False
        order.refresh_from_db()
        card = order.cards.filter(status=Card.RESERVED).first()
        if card is None:                       # رزرو آزاد شده بود (پرداخت دیررسیده) → یک کارت دیگر
            card = reserve_card(order)
        if card is None:
            Order.objects.filter(pk=order.pk).update(status=Order.ATTENTION,
                                                     note='پول دریافت شد ولی کارتی موجود نبود. کارت اضافه کنید و سفارش را دستی تحویل دهید یا پول را برگردانید.')
            log.error('PAID BUT NO CARD order=%s', order.pk)
            return True
        Order.objects.filter(pk=order.pk).update(cost_afn=card.cost_afn)
        Card.objects.filter(pk=card.pk).update(status=Card.SOLD, sold_at=timezone.now(), order=order)
        return True


def replace_card(order):
    """کارت خراب را علامت می‌زند و کارت تازه می‌دهد (برای سفارش پرداخت‌شده)."""
    if order.status not in (Order.PAID, Order.ATTENTION) or not order.paid_at:
        raise ShopError('فقط سفارش پرداخت‌شده کارت جایگزین می‌گیرد.')
    with transaction.atomic():
        old = order.card
        new = reserve_card(order)
        if not new:
            raise ShopError('کارت موجود برای این بسته نیست.')
        if old:
            Card.objects.filter(pk=old.pk).update(status=Card.BAD)
        Card.objects.filter(pk=new.pk).update(status=Card.SOLD, sold_at=timezone.now())
        Order.objects.filter(pk=order.pk).update(cost_afn=F('cost_afn') + new.cost_afn)
        if order.status == Order.ATTENTION:
            Order.objects.filter(pk=order.pk).update(status=Order.PAID, note='')
    return new


def handle_webhook(payload, raw_text):
    """پردازش اعلان حساب‌پی. برمی‌گرداند (http_status, outcome)."""
    ev = PaymentEvent.objects.create(raw=raw_text[:8000], transaction_id=str(payload.get('transaction_id') or '')[:64])
    try:
        valid = hesab.verify_webhook(payload)
    except hesab.GatewayError:
        ev.outcome = 'verify-unreachable'; ev.save(update_fields=['outcome'])
        return 503, ev.outcome                 # حساب‌پی دوباره می‌فرستد
    if not valid:
        ev.outcome = 'bad-signature'; ev.save(update_fields=['outcome'])
        return 400, ev.outcome
    ev.verified = True
    if payload.get('type') == 'webhook.validation' or payload.get('test') is True:
        ev.outcome = 'validation'
        ev.save()
        return 200, ev.outcome
    order = Order.objects.filter(code=str(payload.get('user_id') or '')).first()
    ev.order = order
    if not order:
        ev.outcome = 'unknown-order'; ev.save()
        return 200, ev.outcome
    if payload.get('success') is not True:
        ev.outcome = 'failure-event-ignored'; ev.save()      # سفارش دست‌نخورده می‌ماند تا منقضی شود یا دوباره پرداخت شود
        return 200, ev.outcome
    if settings.HESAB_MODE != 'mock':
        # Signature verification does not prove the payload's transaction-to-order binding.
        # Keep the notification as a lead, not permission to change stock or reveal credentials.
        ev.outcome = 'needs-reconciliation'
        ev.save()
        return 200, ev.outcome
    try:
        amount = Decimal(str(payload.get('amount')))
    except (InvalidOperation, TypeError):
        amount = None
    if amount is None or not amount.is_finite() or amount != Decimal(order.price_afn):
        Order.objects.filter(pk=order.pk).exclude(status=Order.PAID).update(
            status=Order.ATTENTION, note='مبلغ پرداخت‌شده (%s) با قیمت سفارش (%s) یکی نیست.' % (payload.get('amount'), order.price_afn))
        ev.outcome = 'amount-mismatch'; ev.save()
        return 200, ev.outcome
    tx = str(payload.get('transaction_id') or '')
    if not tx.strip() or len(tx) > 64:
        ev.outcome = 'invalid-transaction'
        ev.save()
        return 400, ev.outcome
    if Order.objects.filter(transaction_id=tx).exclude(pk=order.pk).exists():
        ev.outcome = 'duplicate-transaction-other-order'; ev.save()
        return 200, ev.outcome
    try:
        done = complete_order(order, tx, payload.get('sender_account'))
    except IntegrityError:
        done = False
    ev.outcome = 'paid' if done else 'already-processed'
    ev.save()
    return 200, ev.outcome


# ───────────────────────── ورود دسته‌ای کارت ─────────────────────────
def parse_cards(text):
    """هر خط: نام‌کاربری، رمز و شماره سریال با فاصله/کاما/;/:/|/تب. → (valid, invalid_lines)."""
    valid, invalid = [], []
    for line in digits(text).splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p for p in re.split(r'[\s,;:|\t]+', line) if p]
        if (
            len(parts) in (2, 3)
            and re.fullmatch(r'[A-Za-z0-9._-]{3,40}', parts[0])
            and re.fullmatch(r'[A-Za-z0-9._-]{3,40}', parts[1])
            and (len(parts) == 2 or re.fullmatch(r'[A-Za-z0-9._-]{2,40}', parts[2]))
        ):
            valid.append((parts[0], parts[1], parts[2] if len(parts) == 3 else ''))
        else:
            invalid.append(line[:80])
    return valid, invalid


def preview_import(text):
    valid, invalid = parse_cards(text)
    seen, ok, dup_in_paste = set(), [], []
    for u, p, sr in valid:
        if u in seen:
            dup_in_paste.append(u)
        else:
            seen.add(u)
            ok.append((u, p, sr))
    existing = set(Card.objects.filter(username__in=[u for u, _, _ in ok]).values_list('username', flat=True))
    fresh = [(u, p, sr) for u, p, sr in ok if u not in existing]
    return {'fresh': fresh, 'dup_db': sorted(existing), 'dup_paste': dup_in_paste, 'invalid': invalid}


def import_cards(package, text, label, isp, price_afn, cost_afn):
    pv = preview_import(text)
    if not pv['fresh']:
        raise ShopError('No new cards to import.')
    with transaction.atomic():
        batch = Batch.objects.create(label=label or 'دسته')
        for u, p, sr in pv['fresh']:
            c = Card(package=package, batch=batch, username=u, serial_number=sr,
                     isp=isp, price_afn=price_afn, cost_afn=cost_afn)
            c.password = p
            c.save()
    return len(pv['fresh']), pv
