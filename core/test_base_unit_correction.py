from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch
from .guta_models import PricingAudit
from .services import create_sale
from .guta_services import start_trip, load_stock
from .base_unit_correction import correct_base_unit, token


class BaseUnitCorrectionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='base_owner', password='test')
        self.cashier = User.objects.create_user(username='base_cashier', password='test')
        self.product = Product.objects.create(name='Azam Juice', category=Category.objects.create(name='Drinks'), base_unit='PCS')
        self.unit = ProductUnit.objects.create(product=self.product, name='Carton', symbol='CTN', conversion_to_base=1, selling_price=25000, is_default=True)
        self.batch = StockBatch.objects.create(product=self.product, source='OPENING', quantity_received_base=10, quantity_remaining_base=10, unit_cost_base=21000, created_by=self.admin)

    def values(self, **kwargs):
        return dict(dict(base_unit='CARTON', reason='Original numbers were cartons', same_quantity=True, confirm=True, token=token(self.product)), **kwargs)

    def test_used_product_relabel_keeps_stock_and_profit(self):
        sale = create_sale(cart=[dict(product_id=self.product.pk, unit_id=self.unit.pk, quantity=2)], payment_method='cash', customer_name='', sale_discount=0, cashier=self.admin)
        before = (sale.grand_total, sale.cogs_total, sale.profit_total)
        correct_base_unit(self.product.pk, self.values(), self.admin)
        self.product.refresh_from_db(); self.batch.refresh_from_db(); self.unit.refresh_from_db(); sale.refresh_from_db()
        self.assertEqual(self.product.base_unit, 'CARTON')
        self.assertEqual(self.batch.quantity_remaining_base, 8)
        self.assertEqual(self.batch.unit_cost_base, 21000)
        self.assertEqual(self.unit.conversion_to_base, 1)
        self.assertEqual((sale.grand_total, sale.cogs_total, sale.profit_total), before)
        self.assertEqual(sale.items.get().base_quantity, 2)
        self.assertTrue(PricingAudit.objects.filter(kind='base_unit_correction', product=self.product).exists())

    def test_no_unconfirmed_conversion(self):
        with self.assertRaises(ValidationError):
            correct_base_unit(self.product.pk, self.values(same_quantity=False), self.admin)
        self.product.refresh_from_db(); self.assertEqual(self.product.base_unit, 'PCS')

    def test_open_guta_blocks_correction(self):
        trip = start_trip('GUTA TEST12','Driver',0,'',self.admin)
        load_stock(trip.pk,self.unit.pk,1)
        with self.assertRaises(ValidationError):
            correct_base_unit(self.product.pk,self.values(),self.admin)

    def test_cashier_denied(self):
        with self.assertRaises(PermissionDenied):
            correct_base_unit(self.product.pk,self.values(),self.cashier)
        self.client.force_login(self.cashier)
        self.assertNotEqual(self.client.get(reverse('base_unit_edit',args=[self.product.pk])).status_code,200)

    def test_page_and_stale_token(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('base_unit_edit',args=[self.product.pk])),'Correct base unit')
        values=self.values(); self.unit.symbol='BOX'; self.unit.save(update_fields=['symbol'])
        with self.assertRaises(ValidationError): correct_base_unit(self.product.pk,values,self.admin)
