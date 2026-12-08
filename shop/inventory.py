from decimal import Decimal
from datetime import date
import csv
import io

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from .models import Batch, Card, ISP, Order, Package, SiteConfig
from .services import preview_import
from .views import staff_required


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ['label', 'received_date', 'note']
        widgets = {'received_date': forms.DateInput(attrs={'type': 'date'})}


class CardForm(forms.ModelForm):
    password = forms.CharField(widget=forms.TextInput, max_length=100)

    class Meta:
        model = Card
        fields = ['username', 'serial_number', 'package', 'isp', 'price_afn', 'cost_afn']

    def clean(self):
        data = super().clean()
        price, cost = data.get('price_afn'), data.get('cost_afn')
        fee = SiteConfig.get().gateway_fee_percent
        if price is not None and cost is not None and price - cost - round(Decimal(price) * fee / 100) <= 0:
            raise forms.ValidationError('Selling price must exceed purchase cost and gateway fee.')
        return data


@staff_required
@never_cache
def cards(request):
    qs = Card.objects.select_related('isp', 'package', 'batch', 'order').all()
    for key in ('isp', 'package', 'batch'):
        value = request.GET.get(key, '')
        if value.isdigit():
            qs = qs.filter(**{key + '_id': value})
    for key, lookup in [('from', 'order__paid_at__date__gte'), ('to', 'order__paid_at__date__lte')]:
        value = request.GET.get(key)
        if value:
            try:
                qs = qs.filter(**{lookup: date.fromisoformat(value)})
            except ValueError:
                messages.error(request, 'Enter dates in YYYY-MM-DD format.')
    status = request.GET.get('status', '')
    if status in dict(Card.STATUS):
        qs = qs.filter(status=status)
    totals = qs.aggregate(count=Count('id'), cost=Sum('cost_afn'))
    sales = qs.filter(status=Card.SOLD).aggregate(
        sold=Count('id'), revenue=Sum('order__price_afn'), sold_cost=Sum('cost_afn'),
        customers=Count('order__phone', distinct=True))
    return render(request, 'shop/manage/cards.html', {
        'page': Paginator(qs.order_by('-id'), 100).get_page(request.GET.get('page')),
        'totals': totals, 'sales': sales, 'statuses': Card.STATUS,
        'isps': ISP.objects.all(), 'packages': Package.objects.all(), 'batches': Batch.objects.all(),
    })


@staff_required
@never_cache
def card_edit(request, pk):
    with transaction.atomic():
        card = get_object_or_404(Card.objects.select_for_update(), pk=pk)
        editable = card.status == Card.AVAILABLE and card.order_id is None
        form = CardForm(request.POST or None, instance=card, initial={'password': card.password})
        if request.method == 'POST':
            if not editable:
                messages.error(request, 'This card has reservation or sale history. Its record is retained.')
            elif request.POST.get('action') == 'delete':
                card.delete()
                return redirect('manage_stock')
            elif form.is_valid():
                card = form.save(commit=False)
                card.password = form.cleaned_data['password']
                card.save()
                messages.success(request, 'Card updated.')
                return redirect('manage_stock')
    return render(request, 'shop/manage/card_edit.html', {'card': card, 'form': form, 'editable': editable})


@staff_required
def batches(request):
    qs = Batch.objects.annotate(count=Count('cards'), cost=Sum('cards__cost_afn')).order_by('-received_date', '-id')
    return render(request, 'shop/manage/batches.html', {'batches': qs})


@staff_required
@never_cache
def batch_edit(request, pk=None):
    batch = get_object_or_404(Batch, pk=pk) if pk else None
    form = BatchForm(request.POST or None, instance=batch)
    packages = list(Package.objects.all())
    fee = SiteConfig.get().gateway_fee_percent
    rows = [{'package': p, 'quantity': request.POST.get('quantity_' + str(p.pk), ''),
             'cost': request.POST.get('cost_' + str(p.pk), ''),
             'price': request.POST.get('price_' + str(p.pk), ''),
             'text': request.POST.get('text_' + str(p.pk), '')} for p in packages]
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                if batch:
                    batch = Batch.objects.select_for_update().get(pk=batch.pk)
                if request.POST.get('action') == 'delete' and batch:
                    locked = list(batch.cards.select_for_update())
                    if any(c.status != Card.AVAILABLE or c.order_id for c in locked):
                        raise ValueError('A batch with sales, reservations or damaged cards is retained for accounting.')
                    batch.cards.all().delete()
                    batch.delete()
                    return redirect('manage_batches')
                isp = ISP.objects.get(pk=request.POST.get('isp'), is_active=True) if not batch else None
                pending = []
                seen = set()
                for row in rows:
                    text = row['text'].strip()
                    upload = request.FILES.get('csv_' + str(row['package'].pk))
                    if upload and not batch:
                        if upload.size > 180000:
                            raise ValueError('CSV must be at most 180 KB.')
                        try:
                            reader = csv.DictReader(io.StringIO(upload.read().decode('utf-8-sig')))
                            text = '\n'.join(' '.join([r['username'], r['password'], r['serial_number']]) for r in reader)
                        except (KeyError, UnicodeError, csv.Error, TypeError):
                            raise ValueError('CSV needs username,password,serial_number columns.')
                        row['text'] = text
                        if not row['quantity'].strip():
                            row['quantity'] = str(sum(bool(line.strip()) for line in text.splitlines()))
                    if batch:
                        raw_price = row['price'].strip()
                        if raw_price:
                            price = int(raw_price)
                            available = list(batch.cards.select_for_update().filter(
                                package=row['package'], status=Card.AVAILABLE, order__isnull=True))
                            if any(price - c.cost_afn - round(Decimal(price) * fee / 100) <= 0 for c in available):
                                raise ValueError('Selling price must cover each available card cost and fee.')
                            if price < 1 or price > 2147483647:
                                raise ValueError('Enter a valid selling price.')
                            batch.cards.filter(pk__in=[c.pk for c in available]).update(price_afn=price)
                    elif text or row['quantity'] or row['cost'] or row['price']:
                        pv = preview_import(text)
                        count, cost, price = int(row['quantity']), int(row['cost']), int(row['price'])
                        if count < 1 or len(pv['fresh']) != count or pv['invalid'] or pv['dup_db'] or pv['dup_paste']:
                            raise ValueError('Each package quantity must match its valid, unique card lines.')
                        if min(cost, price) < 0 or max(cost, price) > 2147483647 or price - cost - round(Decimal(price) * fee / 100) <= 0:
                            raise ValueError('Selling price must exceed purchase cost and gateway fee.')
                        for username, password, serial in pv['fresh']:
                            if username in seen:
                                raise ValueError('A username appears in more than one package.')
                            seen.add(username)
                            pending.append((row['package'], username, password, serial, cost, price))
                if not batch and not pending:
                    raise ValueError('Add at least one package and its card details.')
                saved = form.save()
                for package, username, password, serial, cost, price in pending:
                    c = Card(batch=saved, isp=isp, package=package, username=username,
                             serial_number=serial, cost_afn=cost, price_afn=price)
                    c.password = password
                    c.save()
                messages.success(request, 'Batch saved. Available card prices are updated.')
                return redirect('manage_batch_edit', pk=saved.pk)
        except (ValueError, ISP.DoesNotExist, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else 'Select an active ISP and unique card usernames.')
    details = batch.cards.values('isp__name', 'package__name_en', 'package__name', 'cost_afn', 'price_afn', 'status').annotate(count=Count('id')) if batch else []
    return render(request, 'shop/manage/batch_edit.html', {
        'batch': batch, 'form': form, 'rows': rows, 'isps': ISP.objects.filter(is_active=True),
        'details': details, 'fee': fee,
    })
