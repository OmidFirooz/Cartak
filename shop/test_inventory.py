from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Batch, Card, ISP, Package


@override_settings(HESAB_MODE='mock')
class InventoryManagement(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user('inventory-owner', is_staff=True))
        self.isp = ISP.objects.create(name='Provider A')
        self.package = Package.objects.create(name='1 GB', name_en='1 GB', data_gb=1)

    def add_batch(self):
        return self.client.post(reverse('manage_import'), {
            'label': 'Delivery A', 'received_date': '2026-12-08', 'note': 'Market purchase',
            'isp': self.isp.pk, 'quantity_%s' % self.package.pk: '2',
            'cost_%s' % self.package.pk: '5', 'price_%s' % self.package.pk: '10',
            'text_%s' % self.package.pk: 'USER1 PASS1 SERIAL1\nUSER2 PASS2 SERIAL2',
        })

    def test_batch_create_edit_and_manual_sale(self):
        self.assertEqual(self.add_batch().status_code, 302)
        batch = Batch.objects.get()
        self.assertEqual(batch.cards.count(), 2)
        card = batch.cards.first()
        self.assertEqual(card.password, 'PASS1')
        self.assertContains(self.client.get(reverse('manage_batches')), 'Delivery A')
        self.assertContains(self.client.get(reverse('manage_stock'), {'isp': self.isp.pk}), 'USER1')
        self.assertContains(self.client.get(reverse('manage_manual_sales'), {'package': self.package.pk}), 'USER1')
        self.assertContains(self.client.get(reverse('manage_manual_sale', args=[card.pk])), 'PASS1')
        response = self.client.post(reverse('manage_manual_sale', args=[card.pk]), {
            'phone': '0791234567', 'method': 'FMFB bank transfer',
            'amount': '10', 'confirmed_payment': 'on',
        })
        self.assertEqual(response.status_code, 302)
        card.refresh_from_db()
        self.assertEqual(card.status, Card.SOLD)
        self.client.post(reverse('manage_batch_edit', args=[batch.pk]), {
            'label': batch.label, 'received_date': '2026-12-08',
            'price_%s' % self.package.pk: '12',
        })
        card.refresh_from_db()
        self.assertEqual(card.price_afn, 10)
        self.assertEqual(batch.cards.get(status=Card.AVAILABLE).price_afn, 12)
        self.client.post(reverse('manage_batch_edit', args=[batch.pk]), {
            'action': 'delete', 'label': batch.label, 'received_date': '2026-12-08',
        })
        self.assertTrue(Batch.objects.filter(pk=batch.pk).exists())

    def test_bad_batch_is_atomic(self):
        self.client.post(reverse('manage_import'), {
            'label': 'Invalid', 'received_date': '2026-12-08', 'isp': self.isp.pk,
            'quantity_%s' % self.package.pk: '3', 'cost_%s' % self.package.pk: '5',
            'price_%s' % self.package.pk: '10', 'text_%s' % self.package.pk: 'USER1 PASS1 SERIAL1',
        })
        self.assertFalse(Batch.objects.exists())
        self.assertFalse(Card.objects.exists())

    def test_card_crud_and_provider_delete(self):
        self.add_batch()
        card = Card.objects.first()
        url = reverse('manage_card_edit', args=[card.pk])
        self.assertContains(self.client.get(url), card.username)
        response = self.client.post(url, {
            'username': card.username, 'password': 'NEWPASS', 'serial_number': card.serial_number,
            'isp': self.isp.pk, 'package': self.package.pk, 'price_afn': 15, 'cost_afn': 5,
        })
        self.assertEqual(response.status_code, 302)
        card.refresh_from_db()
        self.assertEqual(card.password, 'NEWPASS')
        self.client.post(url, {'action': 'delete'})
        self.assertFalse(Card.objects.filter(pk=card.pk).exists())
        self.client.post(reverse('manage_isps'), {'action': 'delete', 'isp_id': self.isp.pk})
        self.assertTrue(ISP.objects.filter(pk=self.isp.pk).exists())

    def test_staff_access_required(self):
        self.client.logout()
        for name in ['manage_batches', 'manage_import', 'manage_stock', 'manage_manual_sales']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)

    def test_bulk_selection_protects_sold_cards_and_support_lookup(self):
        self.add_batch()
        first, second = Card.objects.order_by('pk')
        stock = reverse('manage_stock')
        self.client.post(stock, {'selected': [first.pk], 'action': 'disable'})
        first.refresh_from_db()
        self.assertEqual(first.status, Card.DISABLED)
        self.assertEqual(self.package.available_count(), 1)
        self.assertNotContains(self.client.get(reverse('manage_manual_sales')), first.username)
        self.assertContains(self.client.get(stock, {'q': first.support_serial}), first.username)
        self.assertNotContains(self.client.get(stock, {'q': first.support_serial}), second.username)
        self.client.post(stock, {'selected': [first.pk], 'action': 'enable'})
        Card.objects.filter(pk=second.pk).update(status=Card.SOLD)
        self.client.post(stock, {'selected': [first.pk, second.pk], 'action': 'delete'})
        self.assertEqual(Card.objects.count(), 2)
        self.client.post(stock, {'selected': [first.pk], 'action': 'delete'})
        self.assertEqual(Card.objects.count(), 1)

    def test_csv_without_serial_and_configurable_fmfb(self):
        key = self.package.pk
        self.client.post(reverse('manage_import'), {
            'label': 'CSV', 'received_date': '2026-12-09', 'isp': self.isp.pk,
            f'cost_{key}': '5', f'price_{key}': '10',
            f'csv_{key}': SimpleUploadedFile('cards.csv', b'username,password\n000123,000456\n000234,000567'),
        })
        a, b = Card.objects.order_by('pk')
        self.assertEqual(a.password, '000456')
        self.assertNotEqual(a.support_serial, b.support_serial)
        self.client.post(reverse('manage_settings'), {'action': 'operations', 'fmfb_min_afn': '5'})
        self.assertContains(self.client.get('/'), 'data-fmfb-min="5"')
        self.assertNotContains(self.client.get('/'), 'id="btnMomo"')
        self.client.post(reverse('manage_settings'), {'action': 'operations', 'offer_momo': 'on'})
        self.assertContains(self.client.get('/'), 'id="btnMomo"')

    def test_bulk_visibility_for_providers_and_packages(self):
        for route, record in [('manage_isps', self.isp), ('manage_settings', self.package)]:
            for action in ('disable', 'enable'):
                self.client.post(reverse(route), {'action': action, 'selected': [record.pk]})
                record.refresh_from_db()
                self.assertEqual(record.is_active, action == 'enable')
