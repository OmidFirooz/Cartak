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
from django.utils.http import url_has_allowed_host_and_scheme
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


def set_language(request):
    if request.method == 'POST':
        language = request.POST.get('language', '')
        if language in ('fa', 'ps', 'en'):
            request.session['ui_lang'] = language
        target = request.POST.get('next', '/')
        if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
            target = '/'
        return redirect(target)
    return redirect('home')


# ═════════════ پنل مدیریت ═════════════
class ManageLogin(LoginView):
    template_name = 'shop/manage/login.html'
    redirect_authenticated_user = True

    def dispatch(self, request, *a, **k):
        if cache.get('loginfail:' + (client_ip(request) or '?'), 0) >= 6:
            return HttpResponse('Too many failed sign-in attempts. Try again in 15 minutes.', status=429)
        return super().dispatch(request, *a, **k)

    def form_invalid(self, form):
        key = 'loginfail:' + (client_ip(self.request) or '?')
        cache.set(key, cache.get(key, 0) + 1, 900)
        return super().form_invalid(form)

    def form_valid(self, form):
        if not form.get_user().is_staff:
            form.add_error(None, 'This account is not allowed to access the owner panel.')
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
                    raise ShopError('Enter the transaction ID shown in HesabPay.')
                if not services.complete_order(order, tx, manual=True):
                    raise ShopError('This order has already been closed.')
                messages.success(request, 'Payment confirmed and card delivered.')
            elif act == 'replace':
                services.replace_card(order)
                messages.success(request, 'Replacement card delivered on the same order link.')
            elif act == 'release' and order.status in (Order.PENDING, Order.ATTENTION):
                services.release_cards(order)
                Order.objects.filter(pk=order.pk).update(status=Order.EXPIRED)
                messages.success(request, 'Order closed and card released.')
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
            messages.error(request, 'Select a package.')
        if package:
            if request.POST.get('act') == 'import':
                try:
                    n, pv = services.import_cards(package, text, label or 'Import %s' % timezone.localdate())
                    messages.success(request, '%d cards added to %s.' % (n, package.name_en or package.name))
                    return redirect('manage_stock')
                except ShopError as e:
                    messages.error(request, str(e))
            ctx['pv'] = services.preview_import(text)
    return render(request, 'shop/manage/import.html', ctx)


@staff_required
def manage_settings(request):
    packages = Package.objects.all()
    selected = None
    package_id = request.GET.get('edit') or request.POST.get('package_id')
    if package_id:
        try:
            selected = packages.filter(pk=int(package_id)).first()
        except (TypeError, ValueError):
            selected = None
    if request.method == 'POST':
        from decimal import Decimal, InvalidOperation
        action = request.POST.get('action')
        if action == 'site':
            cfg = SiteConfig.get()
            for field, limit in (('shop_name', 60), ('shop_name_en', 60), ('shop_name_ps', 60),
                                 ('support_text', 200), ('support_text_en', 200), ('support_text_ps', 200),
                                 ('notice', 200), ('notice_en', 200), ('notice_ps', 200)):
                setattr(cfg, field, request.POST.get(field, '').strip()[:limit])
            cfg.whatsapp = request.POST.get('whatsapp', '').strip()[:20]
            cfg.save()
            messages.success(request, 'Public site text saved.')
            return redirect('manage_settings')
        if action == 'package':
            try:
                name = request.POST.get('name', '').strip()
                name_en = request.POST.get('name_en', '').strip()
                name_ps = request.POST.get('name_ps', '').strip()
                data_gb = Decimal(request.POST.get('data_gb', ''))
                price = int(request.POST.get('price_afn', ''))
                cost = int(request.POST.get('cost_afn', ''))
                sort_order = int(request.POST.get('sort_order', '0') or 0)
                if (not name or len(name) > 60 or len(name_en) > 60 or len(name_ps) > 60
                        or data_gb <= 0 or data_gb > Decimal('99999.9')
                        or price <= 0 or price > 2147483647 or cost < 0 or cost > 2147483647
                        or sort_order < 0 or sort_order > 32767):
                    raise ValueError
                package = selected or Package()
                package.name, package.name_en, package.name_ps = name, name_en, name_ps
                package.data_gb, package.price_afn, package.cost_afn = data_gb, price, cost
                package.sort_order = sort_order
                package.is_active = request.POST.get('is_active') == 'on'
                package.save()
                messages.success(request, 'Package saved. Its price applies to new orders; existing orders keep their original price.')
                return redirect('manage_settings')
            except (ValueError, InvalidOperation):
                messages.error(request, 'Enter a name, positive data size and sale price, and a non-negative cost and order.')
        elif action == 'delete' and selected:
            if selected.cards.exists() or selected.orders.exists():
                selected.is_active = False
                selected.save(update_fields=['is_active'])
                messages.info(request, 'This package has card or order history, so it was deactivated instead of deleted.')
            else:
                selected.delete()
                messages.success(request, 'Package deleted.')
            return redirect('manage_settings')
    return render(request, 'shop/manage/settings.html', {'packages': packages, 'selected': selected})


@staff_required
def provider_payments(request):
    if request.method == 'POST':
        try:
            amount = int(services.digits(request.POST.get('amount', '')))
            if amount < 1:
                raise ValueError
        except ValueError:
            messages.error(request, 'Enter a valid amount.')
        else:
            ProviderPayment.objects.create(amount_afn=amount, method=request.POST.get('method', 'Cash')[:30], note=request.POST.get('note', '')[:200])
            messages.success(request, 'Payment recorded.')
        return redirect('manage_payments')
    owed_total = Order.objects.filter(status=Order.PAID).aggregate(s=Sum('cost_afn'))['s'] or 0
    paid_to = ProviderPayment.objects.aggregate(s=Sum('amount_afn'))['s'] or 0
    return render(request, 'shop/manage/payments.html', {'rows': ProviderPayment.objects.all()[:50], 'owed_total': owed_total,
                                                         'paid_to': paid_to, 'owed': owed_total - paid_to})
