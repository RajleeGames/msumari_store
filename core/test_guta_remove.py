from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch
from .guta_models import PricingAudit
from .guta_services import start_trip, load_stock, close_trip, remove_load


class RemoveLoadTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='remove-owner', password='test')
        self.cashier = User.objects.create_user(username='remove-cashier', password='test')
        self.cashier.profile.role = 'cashier'; self.cashier.profile.save()
        self.product = Product.objects.create(name='Water', category=Category.objects.create(name='Drinks'), base_unit='PCS')
        self.unit = ProductUnit.objects.create(product=self.product, name='Piece', symbol='PCS', conversion_to_base=1, selling_price=1000)
        self.a = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=3, quantity_remaining_base=3, unit_cost_base=500, created_by=self.admin)
        self.b = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=10, quantity_remaining_base=10, unit_cost_base=600, created_by=self.admin)
        self.trip = start_trip('REMOVE', 'Driver', 0, '', self.admin)
        self.load = load_stock(self.trip.pk, self.unit.pk, 5)
        self.url = reverse('guta_detail', args=[self.trip.pk])

    def stock(self):
        self.a.refresh_from_db(); self.b.refresh_from_db()
        return self.a.quantity_remaining_base, self.b.quantity_remaining_base

    def test_cashier_restores_exact_batches_and_audits(self):
        self.assertEqual(self.stock(), (0, 8))
        self.client.force_login(self.cashier)
        self.assertContains(self.client.get(self.url), 'data-remove-load')
        response = self.client.post(self.url, dict(action='close', remove_load_id=self.load.pk, remove_reason='Wrong product'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stock(), (3, 10))
        self.assertFalse(self.trip.loads.exists())
        log = PricingAudit.objects.get(kind='guta_load_removed', trip=self.trip)
        self.assertEqual(log.changed_by, self.cashier)
        self.assertEqual(len(log.old_values['allocations']), 2)
        with self.assertRaises(ValidationError):
            remove_load(self.trip.pk, self.load.pk, 'Repeat', self.cashier)
        self.assertEqual(self.stock(), (3, 10))

    def test_admin_can_remove(self):
        remove_load(self.trip.pk, self.load.pk, 'Wrong load', self.admin)
        self.assertEqual(self.stock(), (3, 10))

    def test_blank_reason_and_wrong_trip_rejected(self):
        with self.assertRaises(ValidationError):
            remove_load(self.trip.pk, self.load.pk, '', self.cashier)
        other = start_trip('OTHER', 'Driver', 0, '', self.admin)
        with self.assertRaises(ValidationError):
            remove_load(other.pk, self.load.pk, 'Wrong trip', self.cashier)
        self.assertEqual(self.stock(), (0, 8))

    def test_closed_trip_locked(self):
        close_trip(self.trip.pk, {self.load.pk: dict(sold=5, returned=0, amount=5000, reason='')}, 5000, 0, 0, 5000, '', self.admin)
        with self.assertRaises(ValidationError):
            remove_load(self.trip.pk, self.load.pk, 'Closed', self.cashier)
        self.client.force_login(self.cashier)
        self.assertNotContains(self.client.get(self.url), 'data-remove-load')
        self.assertEqual(self.stock(), (0, 8))

    def test_sales_draft_blocks_removal_and_preserves_other_draft(self):
        other = load_stock(self.trip.pk, self.unit.pk, 2)
        self.client.force_login(self.cashier)
        data = {'action':'close', 'remove_load_id':self.load.pk, 'remove_reason':'Wrong load', f'sold_{self.load.pk}':'1', f'sold_{other.pk}':'1', f'returned_{other.pk}':'1', f'amount_{other.pk}':'1000'}
        self.assertContains(self.client.post(self.url,data), 'This row has sales entered')
        self.assertEqual(self.trip.loads.count(), 2)
        data[f'sold_{self.load.pk}'] = '0'
        response = self.client.post(self.url,data)
        self.assertEqual(response.context['loads'][0].input_sold, '1')
        self.assertEqual(self.trip.loads.count(), 1)
        self.assertEqual(self.stock(), (3, 8))

    def test_unauthenticated_cannot_remove(self):
        from django.contrib.auth.models import AnonymousUser
        with self.assertRaises(PermissionDenied):
            remove_load(self.trip.pk, self.load.pk, 'Wrong load', AnonymousUser())
        self.assertEqual(self.stock(), (0, 8))
