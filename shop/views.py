import json
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.db.models import Count, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import hesab, services
from .models import Batch, Card, Order, Package, PaymentEvent, ProviderPayment, SiteConfig
from .services import ShopError

log = logging.getLogger('shop')
staff_required = user_passes_test(lambda u: u.is_active and u.is_staff, login_url='/manage/login/')


def client_ip(request):
    # پشت Caddy/Nginx: X-Forwarded-For را فقط پروکسی خودمان می‌گذارد.
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    return (xff.split(',')[-1].strip() if xff else request.META.get('REMOTE_ADDR')) or None


# ═════════════ بخش عمومی (خریدار) ═════════════
def home(request, error='', form=None):
    services.expire_stale_orders()
    pk = Package.objects.filter(is_active=True)
    counts = dict(Card.objects.filter(status=Card.AVAILABLE).values_list('package_id').annotate(n=Count('id')))
    packages = [{'p': p, 'left': counts.get(p.id, 0)} for p in pk]
    return render(request, 'shop/home.html', {'packages': packages, 'error': error, 'form': form or {}})


@require_POST
def order_create(request):
    form = {'package': request.POST.get('package', ''), 'phone': request.POST.get('phone', '')}
    if request.POST.get('website'):                       # honeypot: انسان این فیلد را نمی‌بیند
        return HttpResponse(status=204)
    try:
        order = services.create_order(
            form['package'], form['phone'], client_ip(request),
            lambda o: '%s/o/%s/?result=success' % (settings.SITE_URL, o.code),
            lambda o: '%s/o/%s/?result=failed' % (settings.SITE_URL, o.code))
    except ShopError as e:
        return home(request, error=str(e), form=form)
    return redirect(order.pay_url)


def order_detail(request, code):
    order = get_object_or_404(Order.objects.select_related('package'), code=code)
    card = order.card if order.status == Order.PAID else None
    return render(request, 'shop/order.html', {'order': order, 'card': card, 'result': request.GET.get('result', ''),
                                               'remaining': max(0, int((order.expires_at - timezone.now()).total_seconds()))})


def order_status(request, code):
    order = get_object_or_404(Order, code=code)
    return JsonResponse({'status': order.status}, headers={'Cache-Control': 'no-store'})


@require_POST
def order_retry(request, code):
    order = get_object_or_404(Order, code=code)
    try:
        services.retry_payment(order, '%s/o/%s/?result=success' % (settings.SITE_URL, order.code),
                               '%s/o/%s/?result=failed' % (settings.SITE_URL, order.code))
    except ShopError as e:
        messages.error(request, str(e))
        return redirect('order', code=code)
    return redirect(order.pay_url)


@csrf_exempt
@require_POST
def webhook(request):
    raw = request.body[:20000].decode('utf-8', 'replace')
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError
    except ValueError:
        return JsonResponse({'ok': False}, status=400)
    status, outcome = services.handle_webhook(payload, raw)
    log.info('hesab webhook user_id=%s -> %s', payload.get('user_id'), outcome)
    return JsonResponse({'ok': status == 200, 'outcome': outcome}, status=status)


def mock_pay(request, code):
    """صفحهٔ پرداخت ساختگی؛ فقط وقتی HESAB_MODE=mock باشد."""
    if settings.HESAB_MODE != 'mock':
        raise Http404
    order = get_object_or_404(Order, code=code)
    if request.method == 'POST':
        if request.POST.get('act') == 'pay':
            tx = 'MOCK%012d' % (order.pk * 7919)
            payload = {'success': True, 'status_code': 10, 'sender_account': '0700000000', 'transaction_id': tx,
                       'user_id': order.code, 'amount': order.price_afn, 'timestamp': str(int(timezone.now().timestamp())),
                       'signature': hesab.mock_signature(order.code, tx)}
            services.handle_webhook(payload, json.dumps(payload))
            return redirect('/o/%s/?result=success' % order.code)
        return redirect('/o/%s/?result=failed' % order.code)
    return render(request, 'shop/mock_pay.html', {'order': order})


def health(request):
    return HttpResponse('ok')


# ═════════════ پنل مدیریت ═════════════
class ManageLogin(LoginView):
    template_name = 'shop/manage/login.html'
    redirect_authenticated_user = True

    def dispatch(self, request, *a, **k):
        if cache.get('loginfail:' + (client_ip(request) or '?'), 0) >= 6:
            return HttpResponse('تلاش‌های ناموفق زیاد بود. ۱۵ دقیقه بعد دوباره امتحان کنید.', status=429)
        return super().dispatch(request, *a, **k)

    def form_invalid(self, form):
        key = 'loginfail:' + (client_ip(self.request) or '?')
        cache.set(key, cache.get(key, 0) + 1, 900)
        return super().form_invalid(form)

    def form_valid(self, form):
        if not form.get_user().is_staff:
            form.add_error(None, 'این حساب اجازهٔ ورود به پنل را ندارد.')
            return self.form_invalid(form)
        cache.delete('loginfail:' + (client_ip(self.request) or '?'))
        return super().form_valid(form)


def _period(days):
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    qs = Order.objects.filter(status=Order.PAID, paid_at__gte=start)
    a = qs.aggregate(n=Count('id'), rev=Sum('price_afn'), cost=Sum('cost_afn'))
    n, rev, cost = a['n'] or 0, a['rev'] or 0, a['cost'] or 0
    fee = (Decimal(rev) * SiteConfig.get().gateway_fee_percent / 100).quantize(Decimal('1'))
    return {'n': n, 'rev': rev, 'cost': cost, 'fee': int(fee), 'profit': rev - cost - int(fee)}


@staff_required
def dashboard(request):
    services.expire_stale_orders()
    cfg = SiteConfig.get()
    counts = dict(Card.objects.filter(status=Card.AVAILABLE).values_list('package_id').annotate(n=Count('id')))
    stock = [{'p': p, 'left': counts.get(p.id, 0), 'low': counts.get(p.id, 0) <= cfg.low_stock} for p in Package.objects.filter(is_active=True)]
    owed_total = Order.objects.filter(status=Order.PAID).aggregate(s=Sum('cost_afn'))['s'] or 0
    paid_to = ProviderPayment.objects.aggregate(s=Sum('amount_afn'))['s'] or 0
    ctx = {'today': _period(1), 'week': _period(7), 'month': _period(30), 'stock': stock,
           'attention': Order.objects.filter(status=Order.ATTENTION).count(),
           'pending': Order.objects.filter(status=Order.PENDING, expires_at__gt=timezone.now()).count(),
           'owed': owed_total - paid_to, 'owed_total': owed_total, 'paid_to': paid_to,
           'recent': Order.objects.filter(status=Order.PAID).select_related('package')[:8],
           'mock': settings.HESAB_MODE == 'mock', 'mode': settings.HESAB_MODE}
    return render(request, 'shop/manage/dashboard.html', ctx)


@staff_required
def orders(request):
    st = request.GET.get('s', '')
    q = request.GET.get('q', '').strip()
    qs = Order.objects.select_related('package')
    if st in dict(Order.STATUS):
        qs = qs.filter(status=st)
    if q:
        qs = qs.filter(phone__contains=services.digits(q)) if services.digits(q).isdigit() else qs.none()
    return render(request, 'shop/manage/orders.html', {'orders': qs[:150], 's': st, 'q': q, 'statuses': Order.STATUS})


@staff_required
def order_manage(request, pk):
    order = get_object_or_404(Order.objects.select_related('package'), pk=pk)
    if request.method == 'POST':
        act = request.POST.get('act')
        try:
            if act == 'confirm':
                tx = request.POST.get('tx', '').strip()
                if len(tx) < 4:
                    raise ShopError('شمارهٔ تراکنش حساب‌پی را وارد کنید (از داشبورد حساب‌پی).')
                if not services.complete_order(order, tx, manual=True):
                    raise ShopError('این سفارش قبلاً بسته شده است.')
                messages.success(request, 'سفارش تأیید و کارت تحویل داده شد.')
            elif act == 'replace':
                services.replace_card(order)
                messages.success(request, 'کارت جایگزین داده شد. خریدار در همان لینک کارت تازه را می‌بیند.')
            elif act == 'release' and order.status in (Order.PENDING, Order.ATTENTION):
                services.release_cards(order)
                Order.objects.filter(pk=order.pk).update(status=Order.EXPIRED)
                messages.success(request, 'سفارش بسته و کارت آزاد شد.')
        except ShopError as e:
            messages.error(request, str(e))
        return redirect('manage_order', pk=pk)
    order.refresh_from_db()
    return render(request, 'shop/manage/order.html', {'order': order, 'card': order.card, 'events': order.events.all()[:10]})


@staff_required
def stock(request):
    cfg = SiteConfig.get()
    counts = {}
    for pid, st, n in Card.objects.values_list('package_id', 'status').annotate(n=Count('id')):
        counts.setdefault(pid, {})[st] = n
    rows = [{'p': p, 'c': counts.get(p.id, {})} for p in Package.objects.all()]
    return render(request, 'shop/manage/stock.html', {'rows': rows, 'low': cfg.low_stock, 'batches': Batch.objects.annotate(n=Count('cards'))[:15]})


@staff_required
def import_cards(request):
    packages = Package.objects.all()
    ctx = {'packages': packages, 'text': '', 'pkg': ''}
    if request.method == 'POST':
        text, pkg_id, label = request.POST.get('text', ''), request.POST.get('package', ''), request.POST.get('label', '').strip()
        ctx.update(text=text, pkg=pkg_id, label=label)
        try:
            package = packages.get(pk=pkg_id)
        except (Package.DoesNotExist, ValueError):
            package = None
            messages.error(request, 'بسته را انتخاب کنید.')
        if package:
            if request.POST.get('act') == 'import':
                try:
                    n, pv = services.import_cards(package, text, label or 'ورود %s' % timezone.localdate())
                    messages.success(request, '%d کارت به «%s» اضافه شد.' % (n, package.name))
                    return redirect('manage_stock')
                except ShopError as e:
                    messages.error(request, str(e))
            ctx['pv'] = services.preview_import(text)
    return render(request, 'shop/manage/import.html', ctx)


@staff_required
def provider_payments(request):
    if request.method == 'POST':
        try:
            amount = int(services.digits(request.POST.get('amount', '')))
            if amount < 1:
                raise ValueError
        except ValueError:
            messages.error(request, 'مبلغ درست نیست.')
        else:
            ProviderPayment.objects.create(amount_afn=amount, method=request.POST.get('method', 'نقدی')[:30], note=request.POST.get('note', '')[:200])
            messages.success(request, 'پرداخت ثبت شد.')
        return redirect('manage_payments')
    owed_total = Order.objects.filter(status=Order.PAID).aggregate(s=Sum('cost_afn'))['s'] or 0
    paid_to = ProviderPayment.objects.aggregate(s=Sum('amount_afn'))['s'] or 0
    return render(request, 'shop/manage/payments.html', {'rows': ProviderPayment.objects.all()[:50], 'owed_total': owed_total,
                                                         'paid_to': paid_to, 'owed': owed_total - paid_to})
