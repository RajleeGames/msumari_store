from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core import signing
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch
from .guta_models import PricingAudit
from .services import create_sale
from .guta_services import start_trip, load_stock, close_trip
from .pricing import update_unit, unit_token, set_guta_price, trip_snapshot, amendment_plan, apply_amendment, snapshot, decimal_text

class PricingTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.admin=User.objects.create_superuser(username='owner11',password='test')
        self.cashier=User.objects.create_user(username='cashier11',password='test')
        self.product=Product.objects.create(name='Azam Juice',category=Category.objects.create(name='Drinks'),base_unit='PCS')
        self.unit=ProductUnit.objects.create(product=self.product,name='Piece',symbol='PC',conversion_to_base=1,selling_price=25000,is_default=True)
        self.batch=StockBatch.objects.create(product=self.product,source='OPENING',quantity_received_base=100,quantity_remaining_base=100,unit_cost_base=1000,created_by=self.admin)
    def trip(self): return start_trip('GUTA 01','Driver',0,'',self.admin)
    def test_fallback_and_snapshot(self):
        self.assertEqual(self.unit.effective_guta_price,25000)
        set_guta_price(self.unit.pk,'27000','Transport',self.admin,unit_token(self.unit)); self.unit.refresh_from_db()
        trip=self.trip();load=load_stock(trip.pk,self.unit.pk,2)
        self.assertEqual(load.selling_price_snapshot,27000)
        set_guta_price(self.unit.pk,'29000','New price',self.admin,unit_token(self.unit))
        load.refresh_from_db();self.assertEqual(load.selling_price_snapshot,27000)
        closed=close_trip(trip.pk,{load.pk:dict(sold=1,returned=1,amount=27000,reason='')},27000,0,0,27000,'',self.cashier)
        self.assertEqual(closed.revenue,27000);self.assertEqual(closed.cogs,1000)
    def test_used_unit_can_be_corrected_without_rewriting_stock(self):
        sale=create_sale(cart=[dict(product_id=self.product.pk,unit_id=self.unit.pk,quantity=1)],payment_method='cash',customer_name='',sale_discount=0,cashier=self.admin)
        self.unit.refresh_from_db();self.batch.refresh_from_db();before=self.batch.quantity_remaining_base
        values=dict(name='Carton',symbol='CTN',conversion_to_base=24,selling_price=25000,guta_selling_price=27000,is_default=True,is_active=True,reason='Wrong original unit',confirm=True,token=unit_token(self.unit))
        corrected,replaced=update_unit(self.unit.pk,values,self.admin)
        self.assertTrue(replaced);self.assertNotEqual(corrected.pk,self.unit.pk)
        self.unit.refresh_from_db();self.batch.refresh_from_db();item=sale.items.get()
        self.assertFalse(self.unit.is_active);self.assertEqual(self.unit.symbol,'PC');self.assertEqual(item.base_quantity,1);self.assertEqual(item.unit_id,self.unit.pk);self.assertEqual(self.batch.quantity_remaining_base,before)
        load=load_stock(self.trip().pk,corrected.pk,1);self.assertEqual(load.base_quantity,24);self.assertEqual(load.selling_price_snapshot,27000)
        self.assertTrue(PricingAudit.objects.filter(kind='unit_replacement').exists())
    def test_price_override_and_amendment(self):
        trip=self.trip();load=load_stock(trip.pk,self.unit.pk,2)
        row=dict(sold=1,returned=1,amount=27000,reason='')
        with self.assertRaises(ValidationError): close_trip(trip.pk,{load.pk:row},27000,0,0,27000,'',self.cashier)
        row['price_reason']='Outside price';trip=close_trip(trip.pk,{load.pk:row},27000,0,0,27000,'',self.cashier)
        self.batch.refresh_from_db();qty=self.batch.quantity_remaining_base
        before=trip_snapshot(trip);data={f'amount_{load.pk}':'26000','cash':'26000','mobile':'0','bank':'0','counted':'26000','variance_reason':'','reason':'Corrected receipt','confirm':'yes','token':signing.dumps(before,salt='msumari-guta-amend-v11')}
        plan=amendment_plan(trip,data);data['preview_token']=signing.dumps(dict(before=before,plan=plan,reason=data['reason']),salt='msumari-guta-plan-v11')
        with self.assertRaises(PermissionDenied): apply_amendment(trip.pk,data,self.cashier)
        trip=apply_amendment(trip.pk,data,self.admin);self.batch.refresh_from_db()
        self.assertEqual(trip.revenue,26000);self.assertEqual(trip.cash_difference,0);self.assertEqual(self.batch.quantity_remaining_base,qty);self.assertEqual(trip.cogs,1000)
    def test_cashier_cannot_change_price(self):
        with self.assertRaises(PermissionDenied): set_guta_price(self.unit.pk,'27000','Delivery',self.cashier,unit_token(self.unit))
        self.client.force_login(self.cashier);response=self.client.get(reverse('guta_pricing'))
        self.assertNotEqual(response.status_code,200)
        response=self.client.get(reverse('unit_update',args=[self.unit.pk]));self.assertNotEqual(response.status_code,200)
    def test_admin_page_and_load_price(self):
        self.client.force_login(self.admin);self.unit.guta_selling_price=Decimal('27000');self.unit.save()
        self.assertContains(self.client.get(reverse('guta_pricing')),'27,000')
        self.assertContains(self.client.get(reverse('guta_detail',args=[self.trip().pk])),'data-price="27000"')
        self.assertContains(self.client.get(reverse('unit_update',args=[self.unit.pk])),'Guta selling price')

    def test_snapshot_exact_numeric_roundtrip(self):
        before=snapshot(self.unit)
        self.unit.refresh_from_db()
        self.assertEqual(before,snapshot(self.unit))
        for a,b in [('27000','27000.00'),('1','1.000'),('-5','-5.00'),('0','-0.000'),('0.125','0.1250'),('1E+3','1000')]:
            self.assertEqual(decimal_text(a),decimal_text(b))
        self.assertNotEqual(decimal_text('1.01'),decimal_text('1.02'))

    def test_real_stale_unit_token_is_rejected(self):
        review=unit_token(self.unit)
        ProductUnit.objects.filter(pk=self.unit.pk).update(selling_price=Decimal('25000.01'))
        with self.assertRaisesMessage(ValidationError,'The record changed'):
            set_guta_price(self.unit.pk,'27000','Transport',self.admin,review)
        self.unit.refresh_from_db()
        self.assertIsNone(self.unit.guta_selling_price)
        self.assertFalse(PricingAudit.objects.filter(kind='guta_price').exists())

    def test_changed_amendment_preview_and_stale_trip_are_rejected(self):
        trip=self.trip(); load=load_stock(trip.pk,self.unit.pk,2)
        trip=close_trip(trip.pk,{load.pk:dict(sold=1,returned=1,amount=25000,reason='')},25000,0,0,25000,'',self.cashier)
        before=trip_snapshot(trip); trip.refresh_from_db()
        self.assertEqual(before,trip_snapshot(trip))
        data={f'amount_{load.pk}':'26000','cash':'26000','mobile':'0','bank':'0','counted':'26000','variance_reason':'','reason':'Corrected receipt','confirm':'yes','token':signing.dumps(before,salt='msumari-guta-amend-v11')}
        plan=amendment_plan(trip,data)
        data['preview_token']=signing.dumps(dict(before=before,plan=plan,reason=data['reason']),salt='msumari-guta-plan-v11')
        changed=dict(data); changed.update({f'amount_{load.pk}':'26100','cash':'26100','counted':'26100'})
        with self.assertRaisesMessage(ValidationError,'Confirm the exact reviewed changes'):
            apply_amendment(trip.pk,changed,self.admin)
        type(trip).objects.filter(pk=trip.pk).update(variance_reason='Changed after preview')
        with self.assertRaisesMessage(ValidationError,'The record changed'):
            apply_amendment(trip.pk,data,self.admin)
        trip.refresh_from_db(); self.assertEqual(trip.revenue,25000)
        self.assertFalse(PricingAudit.objects.filter(kind='trip_sales').exists())
