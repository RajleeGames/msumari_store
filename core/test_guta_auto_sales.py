from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch
from .guta_services import start_trip, load_stock, close_trip


class AutoSalesTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username='auto-owner', password='test')
        self.product = Product.objects.create(name='Azam Juice', category=Category.objects.create(name='Drinks'), base_unit='PCS')
        self.unit = ProductUnit.objects.create(product=self.product, name='Carton', symbol='CTN', conversion_to_base=1, selling_price=25000, guta_selling_price=27000)
        self.batch = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=10, quantity_remaining_base=10, unit_cost_base=20000, created_by=self.admin)
        self.trip = start_trip('GUTA AUTO', 'Driver', 0, '', self.admin)
        self.load = load_stock(self.trip.pk, self.unit.pk, 3)

    def close(self, amount='', cash=54000, price_reason=''):
        return close_trip(self.trip.pk, {self.load.pk: dict(sold=2, returned=1, amount=amount, reason='', price_reason=price_reason)}, cash, 0, 0, cash, '', self.admin)

    def legacy(self):
        self.load.selling_price_snapshot = None
        self.load.save(update_fields=['selling_price_snapshot'])

    def test_blank_amount_uses_snapshot_even_after_price_change(self):
        self.unit.guta_selling_price = 29000
        self.unit.save()
        closed = self.close()
        self.assertEqual(closed.revenue, 54000)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 8)

    def test_legacy_open_load_uses_matching_price(self):
        self.legacy()
        self.client.force_login(self.admin)
        response = self.client.get(reverse('guta_detail', args=[self.trip.pk]))
        self.assertContains(response, 'data-saved-price="27000"')
        self.assertContains(response, 'Current unit price')
        self.load.refresh_from_db()
        self.assertIsNone(self.load.selling_price_snapshot)
        closed = self.close()
        self.load.refresh_from_db()
        self.assertEqual(self.load.selling_price_snapshot, 27000)
        self.assertEqual(closed.revenue, 54000)

    def test_no_matching_unit_requires_manual_amount(self):
        self.legacy()
        self.unit.is_active = False
        self.unit.save()
        with self.assertRaises(ValidationError):
            self.close()
        self.assertEqual(self.close(amount='54000').revenue, 54000)
        self.load.refresh_from_db()
        self.assertIsNone(self.load.selling_price_snapshot)

    def test_override_still_requires_reason(self):
        with self.assertRaises(ValidationError):
            self.close(amount='52000', cash=52000)
        self.assertEqual(self.close(amount='52000', cash=52000, price_reason='Actual receipts').revenue, 52000)
