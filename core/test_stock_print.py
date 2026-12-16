from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch, Stocktake, StocktakeLine
from .guta_services import start_trip, load_stock


class StockPrintTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='count-owner', password='test')
        self.cashier = User.objects.create_user(username='count-cashier', password='test')
        self.cashier.profile.role = 'cashier'
        self.cashier.profile.save()
        self.category = Category.objects.create(name='Drinks')
        self.product = Product.objects.create(name='Water', category=self.category, base_unit='PCS')
        self.unit = ProductUnit.objects.create(product=self.product, name='Carton', symbol='CTN', conversion_to_base=2, selling_price=1000)
        self.batch = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=10, quantity_remaining_base=10, unit_cost_base=500, created_by=self.admin)
        self.trip = start_trip('COUNT', 'Driver', 0, '', self.admin)
        self.load = load_stock(self.trip.pk, self.unit.pk, 2)
        self.stocktake = Stocktake.objects.create(created_by=self.admin)
        StocktakeLine.objects.create(stocktake=self.stocktake, product=self.product, system_qty_base=9)

    def test_shop_stock_excludes_loaded_goods_and_includes_zero_stock(self):
        Product.objects.create(name='Empty juice', category=self.category, base_unit='PCS')
        self.client.force_login(self.admin)
        response = self.client.get(reverse('stock_count_print'))
        self.assertEqual(response.status_code, 200)
        rows = {r['name']: r['expected'] for r in response.context['rows']}
        self.assertEqual(rows, {'Water':'6', 'Empty juice':'0'})
        self.assertContains(response, 'Hide system quantities')
        self.assertNotContains(response, 'Buying cost')
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 6)

    def test_stocktake_uses_snapshot(self):
        self.client.force_login(self.cashier)
        response = self.client.get(reverse('stocktake_count_print', args=[self.stocktake.pk]))
        self.assertEqual(response.context['rows'][0]['expected'], '9')
        self.assertContains(response, 'Physical')

    def test_guta_cashier_sheet_and_read_only(self):
        self.client.force_login(self.cashier)
        url = reverse('guta_count_print', args=[self.trip.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['rows'][0]['expected'], '2')
        self.assertContains(response, 'Returned')
        self.assertContains(response, 'Missing')
        self.assertEqual(self.client.post(url).status_code, 405)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 6)
        self.assertEqual(self.trip.loads.count(), 1)

    def test_permissions(self):
        url = reverse('stock_count_print')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('guta_count_print', args=[self.trip.pk])).status_code, 302)
