from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from .models import Expense


class ExpenseLayoutTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='cashier', password='test')
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def create(self, desc, amount, category='fuel', day=None):
        return Expense.objects.create(description=desc, amount=Decimal(amount), category=category, expense_date=day or self.today, created_by=self.user)

    def test_filters_and_totals(self):
        self.create('Fuel today', '20000.00')
        self.create('Rent today', '30000.00', 'rent')
        self.create('Older fuel', '1000.00', day=self.today-timedelta(days=40))
        response = self.client.get(reverse('expenses'), {'category':'fuel','start':self.today.isoformat(),'end':self.today.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['filtered_total'], Decimal('20000'))
        self.assertEqual(response.context['today_total'], Decimal('50000'))
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertContains(response, 'Fuel today')
        self.assertNotContains(response, 'Rent today')
        self.assertNotContains(response, '20,000.00')

    def test_create_edit_and_pagination(self):
        url = reverse('expenses')
        response = self.client.post(url, {'category':'fuel','description':'New fuel','amount':'2000','expense_date':self.today.isoformat()})
        self.assertRedirects(response, url)
        obj = Expense.objects.get(description='New fuel')
        self.assertEqual(obj.created_by, self.user)
        edit_url = reverse('expense_edit', args=[obj.pk])
        response = self.client.get(edit_url)
        self.assertContains(response, 'value="2000"')
        self.assertRedirects(self.client.post(edit_url, {'category':'fuel','description':'Corrected fuel','amount':'2500','expense_date':self.today.isoformat()}), url)
        for i in range(26): self.create(f'Item {i}', '1')
        response = self.client.get(url)
        self.assertEqual(len(response.context['expenses']),25)
        self.assertEqual(response.context['page_obj'].paginator.count,27)

    def test_guta_expenses_use_same_trip_record(self):
        from .guta_models import GutaTrip, GutaExpense
        trip = GutaTrip.objects.create(vehicle='GUTA 01', driver='Juma', opened_by=self.user, trip_date=self.today)
        url = reverse('expenses') + '?source=guta'
        self.assertRedirects(self.client.post(url, {'trip':trip.pk,'description':'Guta fuel','amount':'2000'}), url)
        self.assertEqual(GutaExpense.objects.filter(trip=trip).count(), 1)
        self.assertFalse(Expense.objects.filter(description='Guta fuel').exists())
        self.assertContains(self.client.get(url), 'Guta fuel')
        self.assertNotContains(self.client.get(reverse('expenses')), 'Guta fuel')
        self.assertContains(self.client.get(reverse('guta_detail', args=[trip.pk])), 'Guta fuel')
        trip.closed_at = timezone.now()
        trip.closed_by = self.user
        trip.save()
        self.client.post(url, {'trip':trip.pk,'description':'Late fuel','amount':'1000'})
        self.assertEqual(GutaExpense.objects.filter(trip=trip).count(), 1)

    def test_guta_expense_filters_and_native_select(self):
        from .guta_models import GutaTrip, GutaExpense
        trip = GutaTrip.objects.create(vehicle='GUTA 01', driver='Juma', opened_by=self.user, trip_date=self.today)
        GutaExpense.objects.create(trip=trip,description='Trip petrol',amount=Decimal('3000'),recorded_by=self.user)
        result = self.client.get(reverse('expenses'), {'source':'guta','vehicle':'GUTA 01','start':self.today.isoformat()})
        self.assertEqual(result.context['filtered_total'], Decimal('3000'))
        self.assertContains(result, 'data-native-select="1"')
        self.assertContains(self.client.get(reverse('expenses')), 'data-native-select="1"')

    def test_guta_date_range_inclusive_and_vehicle_filter(self):
        from .guta_models import GutaTrip, GutaExpense
        start = self.today - timedelta(days=2)
        for plate, day, amount in [('GUTA 01', start, '1000'), ('GUTA 01', self.today, '2000'), ('GUTA 02', self.today, '5000'), ('GUTA 01', start-timedelta(days=1), '9000')]:
            trip = GutaTrip.objects.create(vehicle=plate, driver='Juma', opened_by=self.user, trip_date=day, closed_at=timezone.now(), closed_by=self.user)
            GutaExpense.objects.create(trip=trip, description='Trip fuel', amount=Decimal(amount), recorded_by=self.user)
        response = self.client.get(reverse('expenses'), {'source':'guta','vehicle':'GUTA 01','start':start.isoformat(),'end':self.today.isoformat()})
        self.assertEqual(response.context['filtered_total'], Decimal('3000'))
        self.assertEqual(response.context['page_obj'].paginator.count, 2)
        self.assertContains(response, '2 matching records')
        self.assertContains(response, 'Total: 3,000 TZS')
