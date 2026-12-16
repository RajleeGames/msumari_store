from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from .models import Product, ProductUnit, Category, StockBatch, Sale
from .services import create_sale, void_sale, add_purchase
from .guta_models import BuyingPriceCorrection
from .guta_services import start_trip, load_stock, close_trip
from .cost_review import preview, apply_correction

class CostReviewTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username='costadmin',password='test')
        self.product=Product.objects.create(name='Nails',category=Category.objects.create(name='Hardware'),base_unit='KG')
        self.unit=ProductUnit.objects.create(product=self.product,name='Kilo',symbol='KG',conversion_to_base=1,selling_price=2500)
        self.batch=StockBatch.objects.create(product=self.product,source='OPENING',quantity_received_base=100,quantity_remaining_base=100,unit_cost_base=56000,created_by=self.admin)
    def sale(self,qty=1):
        return create_sale(cart=[dict(product_id=self.product.pk,unit_id=self.unit.pk,quantity=qty)],payment_method='cash',customer_name='',sale_discount=0,cashier=self.admin)
    def test_historical_restatement_including_voided_and_guta(self):
        s=self.sale();v=self.sale();void_sale(sale=v,user=self.admin,reason='Mistake')
        trip=start_trip('GUTA A','Driver',0,'',self.admin);l=load_stock(trip.pk,self.unit.pk,2)
        close_trip(trip.pk,{l.pk:dict(sold=1,returned=0,amount=2500,reason='Damaged')},2500,0,0,2500,'',self.admin)
        self.batch.refresh_from_db();qty=self.batch.quantity_remaining_base
        plan=preview(self.batch,'2000',self.admin)
        self.assertEqual(Sale.objects.get(pk=s.pk).profit_total,-53500)
        self.assertEqual(len(plan['sale_rows']),2)
        apply_correction(self.batch.pk,'2000','Verified supplier invoice',plan['digest'],self.admin)
        s.refresh_from_db();v.refresh_from_db();trip.refresh_from_db();self.batch.refresh_from_db()
        self.assertEqual(s.profit_total,500);self.assertEqual(v.status,'voided');self.assertEqual(v.profit_total,500)
        self.assertEqual(trip.cogs,2000);self.assertEqual(trip.loss_cost,2000);self.assertEqual(trip.counted_cash,2500)
        self.assertEqual(self.batch.quantity_remaining_base,qty);self.assertEqual(s.grand_total,2500)
        self.assertEqual(len(BuyingPriceCorrection.objects.get().impact['sales']),2)
    def test_stale_preview_and_cashier(self):
        plan=preview(self.batch,'2000',self.admin);self.sale()
        with self.assertRaises(ValidationError): apply_correction(self.batch.pk,'2000','Verified',plan['digest'],self.admin)
        cashier=get_user_model().objects.create_user(username='costcashier',password='test')
        with self.assertRaises(PermissionDenied): preview(self.batch,'2000',cashier)
        self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse('cost_review_list')).status_code,302)
        self.assertEqual(self.client.post(reverse('stock_batch_cost_edit',args=[self.batch.pk]),{'action':'apply','confirm':'yes','cost_per_unit':'2000','reason':'x','digest':plan['digest']}).status_code,302)
    def test_purchase_original_conversion(self):
        carton=ProductUnit.objects.create(product=self.product,name='Box',symbol='BOX',conversion_to_base=10,selling_price=25000)
        purchase=add_purchase(product=self.product,unit=carton,quantity=2,cost_per_unit=56000,supplier_name='',invoice_number='',notes='',user=self.admin)
        batch=purchase.items.get().batch
        carton.conversion_to_base=20;carton.save(update_fields=['conversion_to_base'])
        plan=preview(batch,'20000',self.admin)
        self.assertEqual(plan['cost'],Decimal('2000'))
        apply_correction(batch.pk,'20000','Verified',plan['digest'],self.admin)
        batch.refresh_from_db();self.assertEqual(batch.unit_cost_base,2000);self.assertEqual(batch.quantity_remaining_base,20)
    def test_review_page_preview(self):
        s=self.sale();self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('cost_review_list')),s.receipt_no)
        response=self.client.post(reverse('stock_batch_cost_edit',args=[self.batch.pk]),{'action':'preview','cost_per_unit':'2000','reason':'Verified'})
        self.assertContains(response,'Apply audited correction')
        self.assertEqual(BuyingPriceCorrection.objects.count(),0)
