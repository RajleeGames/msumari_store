from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, ProductUnit, StockBatch, Sale
from .services import create_sale, StockError
from .guta_models import GutaTrip, BuyingPriceCorrection
from .guta_services import start_trip, load_stock, add_expense, close_trip, correct_buying_price

class GutaTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_superuser(username='owner',password='test-password')
        self.product=Product.objects.create(name='Water',category=Category.objects.create(name='Drinks'),base_unit='PCS')
        self.unit=ProductUnit.objects.create(product=self.product,name='Piece',symbol='PCS',conversion_to_base=1,selling_price=1500)
        self.batch=StockBatch.objects.create(product=self.product,source='OPENING',quantity_received_base=100,quantity_remaining_base=100,unit_cost_base=1000,created_by=self.user)
        self.trip=start_trip('GUTA 01','Driver',0,'',self.user)

    def test_reserve_and_close(self):
        load=load_stock(self.trip.pk,self.unit.pk,40)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base,60)
        with self.assertRaises(StockError):
            create_sale(cart=[{'product_id':self.product.pk,'unit_id':self.unit.pk,'quantity':61}],payment_method='cash',customer_name='',sale_discount=0,cashier=self.user)
        add_expense(self.trip.pk,'Fuel',5000,self.user)
        trip=close_trip(self.trip.pk,{load.pk:{'sold':'30','returned':'10','amount':'45000','reason':''}},45000,0,0,40000,'',self.user)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base,70)
        self.assertEqual(trip.net_profit,10000)
        self.assertEqual(trip.cash_difference,0)
        self.assertEqual(Sale.objects.count(),0)
        with self.assertRaises(ValidationError):
            close_trip(trip.pk,{},0,0,0,0,'',self.user)

    def test_bad_close_rolls_back(self):
        load=load_stock(self.trip.pk,self.unit.pk,40)
        with self.assertRaises(ValidationError):
            close_trip(self.trip.pk,{load.pk:{'sold':30,'returned':10,'amount':45000,'reason':''}},1,0,0,0,'',self.user)
        self.batch.refresh_from_db();load.refresh_from_db();self.trip.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base,60)
        self.assertEqual(load.sold_quantity,0)
        self.assertIsNone(self.trip.closed_at)

    def test_cost_correction_history(self):
        correct_buying_price(self.batch.pk,1200,'Wrong invoice',self.user)
        self.assertEqual(BuyingPriceCorrection.objects.get().old_cost_base,1000)
        load=load_stock(self.trip.pk,self.unit.pk,10)
        close_trip(self.trip.pk,{load.pk:{'sold':0,'returned':10,'amount':0,'reason':''}},0,0,0,0,'',self.user)
        with self.assertRaises(ValidationError):
            correct_buying_price(self.batch.pk,1300,'Change',self.user)

    def test_shortages(self):
        load=load_stock(self.trip.pk,self.unit.pk,20)
        trip=close_trip(self.trip.pk,{load.pk:{'sold':10,'returned':8,'amount':15000,'reason':'Broken goods'}},15000,0,0,14000,'Cash shortage',self.user)
        self.assertEqual(trip.loss_cost,2000)
        self.assertEqual(trip.cash_difference,-1000)
        self.assertEqual(trip.net_profit,3000)

    def test_duplicate_and_insufficient(self):
        with self.assertRaises(ValidationError):
            start_trip('guta 01','Other',0,'',self.user)
        with self.assertRaises(ValidationError):
            load_stock(self.trip.pk,self.unit.pk,101)
        self.assertEqual(self.trip.loads.count(),0)

    def test_role_permissions(self):
        self.client.force_login(self.user)
        for name,args in [('guta_home',[]),('guta_detail',[self.trip.pk]),('stock_detail',[self.product.pk]),('stock_batch_cost_edit',[self.batch.pk]),('guta_export',[])]:
            self.assertEqual(self.client.get(reverse(name,args=args)).status_code,200)
        cashier=get_user_model().objects.create_user(username='cashier',password='test')
        self.client.force_login(cashier)
        cashier.profile.role = 'cashier'
        cashier.profile.save()
        home = self.client.get(reverse('guta_home'))
        self.assertEqual(home.status_code,200)
        self.assertNotContains(home,'Guta net profit')
        self.assertNotContains(home,'Business comparison')
        self.assertNotContains(home,'Export CSV')
        self.assertContains(home,'Guta Sales')
        for name,args in [('stock_detail',[self.product.pk]),('stock_batch_cost_edit',[self.batch.pk]),('guta_export',[])]:
            self.assertEqual(self.client.get(reverse(name,args=args)).status_code,302)
        self.assertEqual(self.client.post(reverse('stock_batch_cost_edit',args=[self.batch.pk]),{'cost_per_unit':2000,'reason':'Forbidden'}).status_code,302)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.unit_cost_base,1000)
        self.client.post(reverse('guta_home'),{'vehicle':'GUTA 02','driver':'Driver 2','opening_float':0})
        trip = GutaTrip.objects.get(vehicle='GUTA 02')
        self.assertEqual(trip.opened_by,cashier)
        url = reverse('guta_detail',args=[trip.pk])
        self.client.post(url,{'action':'load','unit':self.unit.pk,'quantity':10})
        load = trip.loads.get()
        self.client.post(url,{'action':'expense','description':'Fuel','amount':500})
        self.assertEqual(trip.expenses.get().recorded_by,cashier)
        foreign = add_expense(trip.pk,'Loading',100,self.user)
        self.assertEqual(self.client.post(url,{'action':'remove_expense','expense_id':foreign.pk}).status_code,403)
        self.client.post(url,{'action':'close',f'sold_{load.pk}':8,f'returned_{load.pk}':2,f'amount_{load.pk}':12000,f'reason_{load.pk}':'','cash':12000,'mobile':0,'bank':0,'counted':11400,'variance_reason':''})
        trip.refresh_from_db()
        self.assertEqual(trip.closed_by,cashier)
        self.assertEqual(trip.revenue,12000)
        detail = self.client.get(url)
        self.assertEqual(detail.status_code,200)
        self.assertNotContains(detail,'Net profit')
        self.assertNotContains(detail,'FIFO cost')
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code,302)

    def test_clean_numeric_display(self):
        from .templatetags.guta_numbers import guta_money, guta_cost, guta_qty, guta_input
        from decimal import Decimal
        for value, expected in [('80000.00','80,000'), ('20000.50','20,000.5'), ('0.00','0'), ('-1200.00','-1,200')]:
            self.assertEqual(guta_money(Decimal(value)), expected)
        self.assertEqual(guta_cost(Decimal('20000.000000')), '20,000')
        self.assertEqual(guta_cost(Decimal('0.123456')), '0.123456')
        self.assertEqual(guta_qty(Decimal('1.500')), '1.5')
        self.assertEqual(guta_input(Decimal('20000.000000')), '20000')
        self.client.force_login(self.user)
        response = self.client.get(reverse('stock_detail', args=[self.product.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '1,000')
        self.assertNotContains(response, '1,000.000000')

    def test_exact_stock_limit_and_conversion(self):
        self.batch.quantity_remaining_base = Decimal('1')
        self.batch.save(update_fields=['quantity_remaining_base'])
        self.client.force_login(self.user)
        url = reverse('guta_detail', args=[self.trip.pk])
        self.assertContains(self.client.get(url), 'data-max="1"')
        response = self.client.post(url, {'action':'load','unit':self.unit.pk,'quantity':'2'}, follow=True)
        self.assertContains(response, 'Insufficient stock')
        self.assertEqual(self.trip.loads.count(), 0)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 1)
        carton = ProductUnit.objects.create(product=self.product,name='Carton',symbol='CTN',conversion_to_base=12,selling_price=18000)
        with self.assertRaises(ValidationError):
            load_stock(self.trip.pk, carton.pk, '1')
        load_stock(self.trip.pk, self.unit.pk, '1')
        with self.assertRaises(ValidationError):
            load_stock(self.trip.pk, self.unit.pk, '1')
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 0)
        self.assertEqual(self.trip.loads.count(), 1)

    def test_reuse_registered_vehicle(self):
        self.client.force_login(self.user)
        home = reverse('guta_home')
        response = self.client.get(home)
        self.assertContains(response, 'GUTA 01 — open trip')
        close_trip(self.trip.pk, {}, 0, 0, 0, 0, '', self.user)
        response = self.client.get(home)
        self.assertEqual(response.context['default_vehicle'], 'GUTA 01')
        self.assertEqual(response.context['default_driver'], 'Driver')
        self.client.post(home, {'vehicle':'GUTA 01','driver':'New driver','opening_float':'0'})
        self.assertEqual(GutaTrip.objects.filter(vehicle='GUTA 01').count(), 2)
        self.client.post(home, {'vehicle':'__new__','new_vehicle':'GUTA 02','driver':'Second driver','opening_float':'0'})
        self.assertTrue(GutaTrip.objects.filter(vehicle='GUTA 02').exists())
