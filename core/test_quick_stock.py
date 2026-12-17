import json
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch, StockAdjustment
from .guta_services import start_trip, load_stock


class QuickStockTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username='quick-owner', password='test')
        self.cashier = get_user_model().objects.create_user(username='quick-cashier', password='test')
        self.cashier.profile.role = 'cashier'
        self.cashier.profile.save()
        self.category = Category.objects.create(name='Drinks')
        self.product = Product.objects.create(name='Water', category=self.category, base_unit='PCS')
        self.unit = ProductUnit.objects.create(product=self.product, name='Carton', symbol='CTN', conversion_to_base=12, selling_price=10000)
        self.batch = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=36, quantity_remaining_base=36, unit_cost_base=500, created_by=self.admin)
        self.client.force_login(self.admin)

    def rows(self):
        return self.client.get(reverse('quick_stock')).context['rows']

    def token(self, product=None):
        return next(r['token'] for r in self.rows() if r['product'].pk == (product or self.product).pk)

    def save(self, counts, token=None, product=None, **extra):
        product = product or self.product
        data = {'token': token or self.token(product), 'counts': counts, **extra}
        return self.client.post(reverse('quick_stock_save', args=[product.pk]), json.dumps(data), content_type='application/json')

    def test_print_order_and_zero_products(self):
        other = Product.objects.create(name='Azam', category=self.category, base_unit='PCS')
        self.assertEqual([r['product'].pk for r in self.rows()], [other.pk, self.product.pk])
        printed = self.client.get(reverse('stock_count_print')).context['rows']
        self.assertEqual([r['product'].name for r in self.rows()], [r['name'] for r in printed])

    def test_mixed_units_and_fifo(self):
        response = self.save({str(self.unit.pk): '2', 'base': '3'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['current'], '27')
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 27)
        self.assertEqual(self.batch.unit_cost_base, 500)
        self.assertEqual(StockAdjustment.objects.get(product=self.product).quantity_base, 9)

    def test_explicit_zero_not_blank(self):
        token = self.token()
        self.assertEqual(self.save({}, token).status_code, 400)
        self.assertEqual(self.product.stock_qty, 36)
        self.assertEqual(self.save({'base': '0'}, token).status_code, 200)
        self.assertEqual(self.product.stock_qty, 0)

    def test_increase_uses_existing_cost_and_audit(self):
        response = self.save({'base': '40'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.product.stock_qty, 40)
        added = StockBatch.objects.exclude(pk=self.batch.pk).get(product=self.product)
        self.assertEqual(added.unit_cost_base, 500)
        self.assertEqual(added.quantity_remaining_base, 4)

    def test_missing_cost_requires_explicit_value(self):
        p = Product.objects.create(name='New', category=self.category, base_unit='PCS')
        token = self.token(p)
        self.assertEqual(self.save({'base':'2'}, token, p).status_code, 400)
        self.assertEqual(self.save({'base':'2'}, token, p, cost='600').status_code, 200)
        self.assertEqual(p.stock_qty, 2)

    def test_stale_and_invalid_inputs(self):
        token = self.token()
        self.assertEqual(self.save({'base':'-1'}, token).status_code, 400)
        self.assertEqual(self.save({'base':'0.0001'}, token).status_code, 400)
        self.assertEqual(self.save({'999999':'1'}, token).status_code, 400)
        StockBatch.objects.filter(pk=self.batch.pk).update(quantity_remaining_base=35)
        self.assertEqual(self.save({'base':'24'}, token).status_code, 400)
        self.assertEqual(self.product.stock_qty, 35)
        self.assertFalse(StockAdjustment.objects.exists())

    def test_guta_reserved_stock_untouched(self):
        trip = start_trip('QUICK', 'Driver', 0, '', self.admin)
        load = load_stock(trip.pk, self.unit.pk, 1)
        self.assertEqual(self.product.stock_qty, 24)
        self.assertEqual(self.save({'base':'20'}).status_code, 200)
        self.assertEqual(self.product.stock_qty, 20)
        load.refresh_from_db()
        self.assertEqual(load.base_quantity, 12)
        self.assertEqual(load.allocations.get().quantity_base, 12)

    def test_cashier_and_anonymous_denied(self):
        token = self.token()
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse('quick_stock')).status_code, 302)
        self.assertEqual(self.save({'base':'0'}, token).status_code, 302)
        self.client.logout()
        self.assertEqual(self.save({'base':'0'}, token).status_code, 302)
        self.assertEqual(self.product.stock_qty, 36)
