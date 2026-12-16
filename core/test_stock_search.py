from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .models import Category, Product, StockBatch


class StockSearchTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username='stock-search-admin', password='test')
        self.cashier = get_user_model().objects.create_user(username='stock-search-cashier', password='test')
        self.drinks = Category.objects.create(name='Drinks')
        self.other = Category.objects.create(name='Supplies')
        self.water = Product.objects.create(name='Kilimanjaro Water', category=self.drinks, base_unit='CARTON')
        self.juice = Product.objects.create(name='Azam Juice', category=self.drinks, base_unit='PCS')
        self.box = Product.objects.create(name='Empty Box', category=self.other, base_unit='PCS')
        self.batch = StockBatch.objects.create(product=self.water, source='OPENING', quantity_received_base=7, quantity_remaining_base=7, unit_cost_base=100, created_by=self.admin)
        self.client.force_login(self.admin)
        self.url = reverse('stock')

    def names(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return {p.name for p in response.context['products']}

    def test_name_case_insensitive(self):
        self.assertEqual(self.names(q='  KILIMANJARO  '), {'Kilimanjaro Water'})

    def test_category_and_combined_search(self):
        self.assertEqual(self.names(q='drinks'), {'Kilimanjaro Water', 'Azam Juice'})
        self.assertEqual(self.names(category='Drinks'), {'Kilimanjaro Water', 'Azam Juice'})
        self.assertEqual(self.names(q='azam', category='Drinks'), {'Azam Juice'})
        self.assertEqual(self.names(q='azam', category='Supplies'), set())

    def test_clear_empty_and_zero_stock(self):
        self.assertEqual(self.names(), {'Kilimanjaro Water', 'Azam Juice', 'Empty Box'})
        self.assertEqual(self.names(q='does not exist'), set())
        response = self.client.get(self.url, {'q':'azam'})
        self.assertContains(response, 'Print A4')
        self.assertEqual(response.context['stock_result_count'], 1)
        self.assertEqual(list(response.context['batches']), [])
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining_base, 7)

    def test_permissions_unchanged(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(self.url, {'q':'water'}).status_code, 302)
