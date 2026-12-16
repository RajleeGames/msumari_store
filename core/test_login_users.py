from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from core.models import ShopSettings


class LoginUsersTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.root = User.objects.create_superuser(username='system_root_test', password='test-password-123')
        self.admin = User.objects.create_user(username='normal_admin_test', password='test-password-123')
        self.admin.profile.role = 'admin'
        self.admin.profile.save()
        self.cashier = User.objects.create_user(username='normal_cashier_test', password='test-password-123')

    def test_login_uses_settings_logo(self):
        shop = ShopSettings.get_solo()
        shop.name = 'Msumari JR Store'
        shop.logo = 'branding/example.png'
        shop.save()
        response = self.client.get(reverse('login'))
        self.assertContains(response, shop.logo.url)
        self.assertContains(response, '0780 850 748')
        self.assertContains(response, 'WorldLink Security Systems')
        self.assertNotContains(response, 'Remember me')

    def test_normal_user_list_and_protected_system_account(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('users'))
        self.assertContains(response, self.cashier.username)
        self.assertNotContains(response, self.root.username)
        self.assertEqual(self.client.get(reverse('user_edit', args=[self.root.pk])).status_code, 404)
        for route in ('user_toggle', 'user_delete'):
            self.assertEqual(self.client.post(reverse(route, args=[self.root.pk])).status_code, 404)
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active and self.root.is_superuser)
