import csv
import io
import json
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import hesab, services
from .models import Batch, Card, ISP, Order, Package, PaymentEvent, ProviderPayment, SiteConfig
from .services import ShopError

log = logging.getLogger('shop')
staff_required = user_passes_test(lambda u: u.is_active and u.is_staff, login_url='/manage/login/')


def service_worker(request):
    response = HttpResponse(render_to_string('shop/service-worker.js'),
                            content_type='application/javascript; charset=utf-8')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


def client_ip(request):
    # پشت Caddy/Nginx: X-Forwarded-For را فقط پروکسی خودمان می‌گذارد.
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    return (xff.split(',')[-1].strip() if xff else request.META.get('REMOTE_ADDR')) or None


# ═════════════ بخش عمومی (خریدار) ═════════════
def home(request, error='', form=None):
    services.expire_stale_orders()
    gateway_fee = SiteConfig.get().gateway_fee_percent
    offers = list(Card.objects.filter(status=Card.AVAILABLE, package__is_active=True, isp__is_active=True)
                  .values('package_id', 'package__name', 'package__name_en', 'package__name_ps',
                          'package__data_gb', 'isp_id', 'isp__name', 'price_afn').annotate(left=Count('id'))
                  .order_by('package__sort_order', 'package__data_gb', 'price_afn', 'isp__name'))
    filtered_offers = []
    for offer in offers:
        fee = int((Decimal(offer['price_afn']) * gateway_fee / 100).quantize(Decimal('1')))
        if offer['price_afn'] - fee <= 0:
            continue
        card = Card.objects.filter(package_id=offer['package_id'], isp_id=offer['isp_id'], price_afn=offer['price_afn'],
                                   cost_afn__lt=offer['price_afn'] - fee, status=Card.AVAILABLE)
        offer['left'] = card.count()
        offer['first_card'] = card.order_by('cost_afn', 'id').values_list('id', flat=True).first()
        if offer['first_card']:
            filtered_offers.append(offer)
    offers = filtered_offers
    package_ids = {offer['package_id'] for offer in offers}
    packages_by_id = Package.objects.in_bulk(package_ids)
    for offer in offers:
        offer['pkg'] = packages_by_id[offer['package_id']]
    packages = Package.objects.filter(pk__in=package_ids, is_active=True)
    isps = sorted({(o['isp_id'], o['isp__name']) for o in offers}, key=lambda x: x[1].casefold())
    return render(request, 'shop/home.html', {'offers': offers, 'packages': packages, 'isps': isps,
                                               'error': error, 'form': form or {}})


@require_POST
def order_create(request):
    form = {'offer': request.POST.get('offer', ''), 'phone': request.POST.get('phone', '')}
    if request.POST.get('website'):                       # honeypot: انسان این فیلد را نمی‌بیند
        return HttpResponse(status=204)
    try:
        order = services.create_order(
            form['offer'], form['phone'], client_ip(request),
            lambda o: '%s/o/%s/?result=success' % (settings.SITE_URL, o.code),
            lambda o: '%s/o/%s/?result=failed' % (settings.SITE_URL, o.code))
    except ShopError as e:
        return home(request, error=str(e), form=form)
    return redirect(order.pay_url)


@never_cache
def order_detail(request, code):
    order = get_object_or_404(Order.objects.select_related('package', 'isp'), code=code)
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
    log.info('hesab webhook outcome=%s', outcome)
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

    avail_map = {
        (row['isp_id'], row['package_id']): row['n']
        for row in Card.objects.filter(status=Card.AVAILABLE).values('isp_id', 'package_id').annotate(n=Count('id'))
    }
    seen_pairs = set(
        Card.objects.filter(package__is_active=True, isp__is_active=True)
        .values_list('isp_id', 'isp__name', 'package_id', 'package__name', 'package__name_en', 'package__sort_order', 'package__data_gb')
        .distinct()
    )
    scale_max = max(cfg.low_stock * 3, 30)
    stock_rows = []
    for isp_id, isp_name, pkg_id, pkg_fa, pkg_en, sort_order, data_gb in seen_pairs:
        left = avail_map.get((isp_id, pkg_id), 0)
        stock_rows.append({
            'isp_name': isp_name,
            'pkg_name': pkg_en or pkg_fa,
            'left': left,
            'low': left <= cfg.low_stock,
            'pct': min(100, int(round(left * 100 / scale_max))),
            '_sort': (sort_order, data_gb, isp_name.casefold()),
        })
    stock_rows.sort(key=lambda x: x['_sort'])

    owed_total = Card.objects.aggregate(s=Sum('cost_afn'))['s'] or 0
    paid_to = ProviderPayment.objects.aggregate(s=Sum('amount_afn'))['s'] or 0
    database_engine = settings.DATABASES['default']['ENGINE']
    database_name = settings.DATABASES['default']['NAME']
    database_label = ('TiDB · %s' % database_name) if 'tidb' in database_engine else ('SQLite (local only)' if 'sqlite' in database_engine else 'External database')
    ctx = {'today': _period(1), 'week': _period(7), 'month': _period(30), 'stock': stock_rows,
           'attention': Order.objects.filter(status=Order.ATTENTION).count(),
           'pending': Order.objects.filter(status=Order.PENDING, expires_at__gt=timezone.now()).count(),
           'owed': owed_total - paid_to, 'owed_total': owed_total, 'paid_to': paid_to,
           'recent': Order.objects.filter(status=Order.PAID).select_related('package', 'isp')[:8],
           'mock': settings.HESAB_MODE == 'mock', 'mode': settings.HESAB_MODE,
           'database_label': database_label, 'database_is_ephemeral': 'sqlite' in database_engine}
    return render(request, 'shop/manage/dashboard.html', ctx)


@staff_required
def orders(request):
    st = request.GET.get('s', '')
    q = request.GET.get('q', '').strip()
    qs = Order.objects.select_related('package', 'isp').prefetch_related('cards')
    if st == 'reconcile':
        qs = qs.filter(paid_at__isnull=True, events__outcome='needs-reconciliation').distinct()
    elif st in dict(Order.STATUS):
        qs = qs.filter(status=st)
    if q:
        dq = services.digits(q)
        cond = (
            Q(transaction_id__icontains=q)
            | Q(code__icontains=q)
            | Q(cards__username__icontains=q)
            | Q(cards__serial_number__icontains=q)
        )
        card_id = Card.id_from_serial(dq)
        if card_id is not None:
            cond |= Q(cards__pk=card_id)
        if dq.isdigit():
            cond |= Q(phone__contains=dq)
            num = int(dq)
            if num > 1000:
                cond |= Q(pk=num - 1000)
        elif q.startswith('#') and q[1:].isdigit() and int(q[1:]) > 1000:
            cond |= Q(pk=int(q[1:]) - 1000)
        qs = qs.filter(cond).distinct()
    return render(request, 'shop/manage/orders.html', {
        'orders': qs[:150], 's': st, 'q': q, 'statuses': Order.STATUS,
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


@staff_required
def order_manage(request, pk):
    order = get_object_or_404(Order.objects.select_related('package', 'isp'), pk=pk)
    if request.method == 'POST':
        act = request.POST.get('act')
        try:
            if act == 'confirm':
                tx = request.POST.get('tx', '').strip()
                if len(tx) < 4:
                    raise ShopError('Enter the transaction ID shown in HesabPay.')
                sender = ''
                if settings.HESAB_MODE != 'mock':
                    if request.POST.get('portal_verified') != '1':
                        raise ShopError('Match this transaction to the exact order in the HesabPay portal first.')
                    if Order.objects.filter(transaction_id=tx).exclude(pk=order.pk).exists():
                        raise ShopError('This transaction is already linked to another order.')
                    try:
                        sender = hesab.check_received_payment(tx, order.price_afn)
                    except hesab.GatewayError as exc:
                        raise ShopError(str(exc)) from exc
                try:
                    if not services.complete_order(order, tx, sender, manual=True):
                        raise ShopError('This order has already been closed.')
                except IntegrityError as exc:
                    raise ShopError('This transaction is already linked to another order.') from exc
                order.refresh_from_db()
                if order.status == Order.PAID:
                    messages.success(request, 'Payment confirmed and card delivered.')
                else:
                    messages.warning(request, 'Payment confirmed, but no card is available. Add stock before replacing the card.')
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
    return render(request, 'shop/manage/order.html', {
        'order': order, 'card': order.card, 'events': order.events.all()[:10],
        'manual_sale': order.note.startswith('Manual payment;'),
        'needs_portal_reconciliation': settings.HESAB_MODE != 'mock',
        'order_link': '%s/o/%s/' % (settings.SITE_URL, order.code),
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


@staff_required
def stock(request):
    cfg = SiteConfig.get()
    isp_filter = request.GET.get('isp', '').strip()
    avail_filter = request.GET.get('f', '').strip()
    grouped = {}
    cards_qs = Card.objects.all()
    if isp_filter.isdigit():
        cards_qs = cards_qs.filter(isp_id=int(isp_filter))
    for pid, isp_id, price, cost, st, n in cards_qs.values_list('package_id', 'isp_id', 'price_afn', 'cost_afn', 'status').annotate(n=Count('id')):
        grouped.setdefault((pid, isp_id, price, cost), {})[st] = n
    packages_by_id = Package.objects.in_bulk({key[0] for key in grouped})
    isps_by_id = ISP.objects.in_bulk({key[1] for key in grouped})
    rows = []
    for (pid, isp_id, price, cost), counts in grouped.items():
        avail = counts.get(Card.AVAILABLE, 0)
        if avail_filter == 'in' and avail <= cfg.low_stock:
            continue
        if avail_filter == 'low' and not (0 < avail <= cfg.low_stock):
            continue
        if avail_filter == 'zero' and avail != 0:
            continue
        rows.append({'p': packages_by_id[pid], 'isp': isps_by_id[isp_id].name, 'price': price, 'cost': cost, 'c': counts})
    rows.sort(key=lambda r: (r['p'].sort_order, r['p'].data_gb, r['isp'].casefold(), r['price'], r['cost']))
    return render(request, 'shop/manage/stock.html', {
        'rows': rows, 'low': cfg.low_stock,
        'isps': ISP.objects.all(), 'isp_filter': isp_filter, 'avail_filter': avail_filter,
        'batches': Batch.objects.annotate(n=Count('cards'))[:15],
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


@staff_required
def import_cards(request):
    packages = Package.objects.all()
    isps = ISP.objects.filter(is_active=True)
    fee_pct = SiteConfig.get().gateway_fee_percent
    ctx = {'packages': packages, 'isps': isps, 'fee_pct': fee_pct,
           'text': '', 'pkg': '', 'isp': '', 'price': '', 'cost': '', 'label': '',
           'attention': Order.objects.filter(status=Order.ATTENTION).count()}
    if request.method == 'POST':
        text, pkg_id, label = request.POST.get('text', ''), request.POST.get('package', ''), request.POST.get('label', '').strip()
        csv_file = request.FILES.get('csv_file')
        if csv_file:
            try:
                if csv_file.size > 180_000:
                    raise ValueError('CSV file must be 180 KB or smaller.')
                reader = csv.DictReader(io.StringIO(csv_file.read().decode('utf-8-sig')))
                headers = {str(key or '').strip().lower(): key for key in (reader.fieldnames or [])}
                sr_key = headers.get('serial_number') or headers.get('sr_no') or headers.get('serial')
                if 'username' not in headers or 'password' not in headers or not sr_key:
                    raise ValueError('CSV needs a header row with username,password,serial_number columns.')
                lines = []
                for row in reader:
                    u = str(row.get(headers['username']) or '').strip()
                    p = str(row.get(headers['password']) or '').strip()
                    sr = str(row.get(sr_key) or '').strip()
                    if u or p or sr:
                        lines.append('%s %s %s' % (u, p, sr))
                text = '\n'.join(lines)
            except (UnicodeDecodeError, csv.Error, ValueError) as exc:
                messages.error(request, str(exc) or 'Could not read the CSV file. Save it as UTF-8 CSV and try again.')
                ctx.update(text=request.POST.get('text', ''), pkg=pkg_id, label=label,
                           isp=request.POST.get('isp', ''), price=request.POST.get('price_afn', ''),
                           cost=request.POST.get('cost_afn', ''))
                return render(request, 'shop/manage/import.html', ctx)
        isp_id, raw_price, raw_cost = request.POST.get('isp', '').strip(), request.POST.get('price_afn', ''), request.POST.get('cost_afn', '')
        ctx.update(text=text, pkg=pkg_id, label=label, isp=isp_id, price=raw_price, cost=raw_cost)
        if not text.strip():
            messages.error(request, 'Paste card details or upload a CSV file.')
            return render(request, 'shop/manage/import.html', ctx)
        try:
            package = packages.get(pk=pkg_id)
        except (Package.DoesNotExist, ValueError):
            package = None
            messages.error(request, 'Select a package.')
        if package:
            try:
                isp = isps.get(pk=isp_id, is_active=True)
                price, cost = int(services.digits(raw_price)), int(services.digits(raw_cost))
                fee = int((Decimal(price) * fee_pct / 100).quantize(Decimal('1')))
                if price < 1 or price > 2147483647 or cost < 0 or cost > 2147483647 or price - cost - fee <= 0:
                    raise ValueError
            except (ValueError, ISP.DoesNotExist):
                messages.error(request, 'Select an active ISP and enter valid prices. Customer price must exceed cost + HesabPay fee.')
                return render(request, 'shop/manage/import.html', ctx)
            if request.POST.get('act') == 'import':
                try:
                    n, pv = services.import_cards(package, text, label or 'Import %s' % timezone.localdate(), isp, price, cost)
                    messages.success(request, '%d cards added for %s · %s.' % (n, isp.name, package.name_en or package.name))
                    return redirect('manage_stock')
                except ShopError as e:
                    messages.error(request, str(e))
            ctx['pv'] = services.preview_import(text)
    return render(request, 'shop/manage/import.html', ctx)


@staff_required
def manual_sales(request):
    cards = Card.objects.filter(status=Card.AVAILABLE).select_related('package', 'isp', 'batch')
    for key in ('isp', 'package', 'batch'):
        value = request.GET.get(key, '')
        if value.isdigit():
            cards = cards.filter(**{key + '_id': value})
    return render(request, 'shop/manage/manual_sales.html', {
        'cards': cards.order_by('isp__name', 'package__data_gb', 'id'),
        'isps': ISP.objects.all(), 'packages': Package.objects.all(), 'batches': Batch.objects.all(),
    })


@staff_required
@never_cache
def manual_sale(request, card_id):
    card = get_object_or_404(Card.objects.select_related('package', 'isp'), pk=card_id, status=Card.AVAILABLE)
    methods = ('FMFB bank transfer', 'Azizi Bank', 'Pashtany Bank', 'AfPay', 'ATOMA Pay (MoMo)', 'Other bank')
    if request.method == 'POST':
        phone = services.normalize_phone(request.POST.get('phone', ''))
        method = request.POST.get('method', '')
        reference = request.POST.get('reference', '').strip()[:100]
        try:
            amount = int(services.digits(request.POST.get('amount', '')))
        except (TypeError, ValueError):
            amount = 0
        if not phone:
            messages.error(request, 'Enter a valid customer phone number.')
        elif method not in methods:
            messages.error(request, 'Select the bank or payment method.')
        elif request.POST.get('confirmed_payment') != 'on':
            messages.error(request, 'Confirm that you verified the transfer in your bank account or wallet.')
        elif amount != card.price_afn:
            messages.error(request, 'Amount received must match the card price. Confirm the transfer before recording this sale.')
        else:
            now = timezone.now()
            try:
                with transaction.atomic():
                    locked = Card.objects.select_for_update().select_related('package', 'isp').get(
                        pk=card.pk, status=Card.AVAILABLE)
                    if amount != locked.price_afn:
                        raise ShopError('The price changed. Reload this card and verify the received amount.')
                    order = Order.objects.create(
                        package=locked.package, isp=locked.isp, phone=phone,
                        price_afn=locked.price_afn, cost_afn=locked.cost_afn,
                        status=Order.PAID, sender_account=method[:30],
                        expires_at=now, paid_at=now,
                        note=('Manual payment; method: %s%s' % (
                            method, '; reference: ' + reference if reference else ''))[:300],
                        ip=client_ip(request) or None,
                    )
                    locked.status, locked.order, locked.sold_at = Card.SOLD, order, now
                    locked.save(update_fields=['status', 'order', 'sold_at'])
            except ShopError as exc:
                messages.error(request, str(exc))
                return redirect('manage_manual_sale', card_id=card.pk)
            except Card.DoesNotExist:
                messages.error(request, 'That card was just assigned to another sale. Choose an available card.')
                return redirect('manage_manual_sales')
            messages.success(request, 'Manual sale recorded. Confirmed card details are on the order page.')
            return redirect('manage_order', pk=order.pk)
    return render(request, 'shop/manage/manual_sale.html', {
        'card': card, 'methods': methods,
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


def update_availability(request, model):
    ids = request.POST.getlist('selected')
    if not ids or any(not pk.isascii() or not pk.isdigit() or len(pk) > 19 for pk in ids):
        messages.error(request, 'Select one or more entries on the list.')
        return
    active = request.POST['action'] == 'enable'
    count = model.objects.filter(pk__in=ids).update(is_active=active)
    messages.success(request, f'{count} {model.__name__} records updated.')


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
        action = request.POST.get('action')
        if action in ('enable', 'disable'):
            update_availability(request, Package)
            return redirect('manage_settings')
        if action == 'operations':
            cfg = SiteConfig.get()
            try:
                low_stock = int(services.digits(request.POST.get('low_stock', str(cfg.low_stock))))
                fmfb_min = int(services.digits(request.POST.get('fmfb_min_afn', str(cfg.fmfb_min_afn))))
                if not 0 <= fmfb_min <= 2147483647:
                    raise ValueError
                cfg.fmfb_min_afn = fmfb_min
                fee_pct = Decimal(services.digits(request.POST.get('gateway_fee_percent', str(cfg.gateway_fee_percent))))
                if low_stock < 0 or low_stock > 10000 or fee_pct < 0 or fee_pct >= 100:
                    raise ValueError
                cfg.low_stock = low_stock
                cfg.gateway_fee_percent = fee_pct
                cfg.whatsapp = request.POST.get('whatsapp', cfg.whatsapp).strip()[:20]
                cfg.offer_momo = request.POST.get('offer_momo') == 'on'
                cfg.save()
                messages.success(request, 'Operations & gateway fee settings saved.')
                return redirect('manage_settings')
            except (ValueError, InvalidOperation):
                messages.error(request, 'Check the FMFB minimum, low-stock threshold and gateway fee (0–99.99%).')
        elif action == 'site':
            cfg = SiteConfig.get()
            for field, limit in (('shop_name', 60), ('shop_name_en', 60), ('shop_name_ps', 60),
                                 ('support_text', 200), ('support_text_en', 200), ('support_text_ps', 200),
                                 ('notice', 200), ('notice_en', 200), ('notice_ps', 200)):
                setattr(cfg, field, request.POST.get(field, '').strip()[:limit])
            cfg.save()
            messages.success(request, 'Public site text saved.')
            return redirect('manage_settings')
        elif action == 'package':
            try:
                name = request.POST.get('name', '').strip()
                name_en = request.POST.get('name_en', '').strip()
                name_ps = request.POST.get('name_ps', '').strip()
                data_gb = Decimal(request.POST.get('data_gb', ''))
                sort_order = int(request.POST.get('sort_order', '0') or 0)
                if (not name or len(name) > 60 or len(name_en) > 60 or len(name_ps) > 60
                        or data_gb <= 0 or data_gb > Decimal('99999.9')
                        or sort_order < 0 or sort_order > 32767):
                    raise ValueError
                package = selected or Package()
                package.name, package.name_en, package.name_ps = name, name_en, name_ps
                package.data_gb = data_gb
                package.sort_order = sort_order
                package.is_active = request.POST.get('is_active') == 'on'
                package.save()
                messages.success(request, 'Package size saved. Set ISP and card prices when importing cards.')
                return redirect('manage_settings')
            except (ValueError, InvalidOperation):
                messages.error(request, 'Enter a name, positive data size, and a valid display order.')
        elif action == 'delete' and selected:
            if selected.cards.exists() or selected.orders.exists():
                selected.is_active = False
                selected.save(update_fields=['is_active'])
                messages.info(request, 'This package has card or order history, so it was deactivated instead of deleted.')
            else:
                selected.delete()
                messages.success(request, 'Package deleted.')
            return redirect('manage_settings')
    return render(request, 'shop/manage/settings.html', {
        'packages': packages, 'selected': selected,
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


@staff_required
def provider_payments(request):
    return redirect('manage_isps')


def _isp_summary(isp):
    stock_agg = isp.cards.aggregate(count=Count('id'), cost=Sum('cost_afn'))
    sales = isp.orders.filter(status=Order.PAID).aggregate(count=Count('id'), revenue=Sum('price_afn'), cost=Sum('cost_afn'))
    paid = isp.payments.aggregate(total=Sum('amount_afn'))['total'] or 0
    return {
        'stock_count': stock_agg['count'] or 0,
        'available': isp.cards.filter(status=Card.AVAILABLE).count(),
        'purchase_total': stock_agg['cost'] or 0,
        'sold_count': sales['count'] or 0,
        'customers': isp.orders.filter(status=Order.PAID).values('phone').distinct().count(),
        'sales_total': sales['revenue'] or 0,
        'sold_cost': sales['cost'] or 0,
        'paid_total': paid,
        'owed': (stock_agg['cost'] or 0) - paid,
    }


@staff_required
def manage_isps(request):
    if request.method == 'POST' and request.POST.get('action') in ('enable', 'disable'):
        update_availability(request, ISP)
        return redirect('manage_isps')
    selected = None
    values = None
    isp_id = request.GET.get('edit') or request.POST.get('isp_id')
    if isp_id:
        try:
            selected = ISP.objects.filter(pk=int(isp_id)).first()
        except (TypeError, ValueError):
            pass
    if request.method == 'POST' and request.POST.get('action') == 'delete' and selected:
        from django.db.models.deletion import ProtectedError
        try:
            selected.delete()
            messages.success(request, 'ISP deleted.')
        except ProtectedError:
            messages.error(request, 'This ISP has financial or inventory history. Deactivate it using Edit.')
        return redirect('manage_isps')
    if request.method == 'POST' and request.POST.get('action') == 'isp':
        name = request.POST.get('name', '').strip()
        contact_name = request.POST.get('contact_name', '').strip()
        phone = request.POST.get('phone', '').strip()
        notes = request.POST.get('notes', '').strip()
        values = {'name': name, 'contact_name': contact_name, 'phone': phone,
                  'notes': notes, 'is_active': request.POST.get('is_active') == 'on'}
        if not name or len(name) > 80 or len(contact_name) > 100 or len(phone) > 30 or len(notes) > 250:
            messages.error(request, 'Enter an ISP name and valid contact details.')
        elif ISP.objects.filter(name__iexact=name).exclude(pk=selected.pk if selected else None).exists():
            messages.error(request, 'An ISP with that name already exists.')
        else:
            isp = selected or ISP()
            isp.name, isp.contact_name, isp.phone, isp.notes = name, contact_name, phone, notes
            isp.is_active = request.POST.get('is_active') == 'on'
            isp.save()
            messages.success(request, 'ISP saved.')
            return redirect('manage_isps')
    rows = [{'isp': isp, **_isp_summary(isp)} for isp in ISP.objects.all()]
    return render(request, 'shop/manage/isps.html', {
        'rows': rows, 'selected': selected, 'values': values,
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })


@staff_required
def isp_detail(request, pk):
    isp = get_object_or_404(ISP, pk=pk)
    if request.method == 'POST':
        try:
            amount = int(services.digits(request.POST.get('amount', '')))
            if amount < 1 or amount > 2147483647:
                raise ValueError
        except ValueError:
            messages.error(request, 'Enter a valid payment amount.')
        else:
            ProviderPayment.objects.create(isp=isp, amount_afn=amount,
                                            method=request.POST.get('method', 'Cash')[:30],
                                            note=request.POST.get('note', '').strip()[:200])
            messages.success(request, 'Payment to %s recorded.' % isp.name)
        return redirect('manage_isp_detail', pk=pk)
    summary = _isp_summary(isp)
    package_sales = (isp.orders.filter(status=Order.PAID)
                     .values('package__name', 'package__name_en', 'package__name_ps', 'package__data_gb')
                     .annotate(count=Count('id'), revenue=Sum('price_afn'), cost=Sum('cost_afn'))
                     .order_by('package__data_gb'))
    return render(request, 'shop/manage/isp_detail.html', {
        'isp': isp, 'summary': summary, 'package_sales': package_sales,
        'payments': isp.payments.all()[:100],
        'attention': Order.objects.filter(status=Order.ATTENTION).count(),
    })
