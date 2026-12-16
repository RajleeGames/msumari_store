from io import BytesIO
from tempfile import TemporaryDirectory
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from .models import ShopSettings
from .forms import ShopSettingsForm


class LoginBackgroundTests(TestCase):
    def photo(self):
        buffer = BytesIO()
        Image.new("RGB", (32, 24), "teal").save(buffer, format="PNG")
        return SimpleUploadedFile("store.png", buffer.getvalue(), content_type="image/png")

    def data(self):
        return {"name": "Msumari JR Store", "phone": "", "address": "", "receipt_footer": "Thanks", "currency": "TZS", "low_stock_default": "5"}

    def test_upload_display_remove(self):
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            shop = ShopSettings.get_solo()
            form = ShopSettingsForm(self.data(), {"login_background": self.photo()}, instance=shop)
            self.assertTrue(form.is_valid(), form.errors)
            shop = form.save()
            self.assertContains(self.client.get(reverse("login")), shop.login_background.url)
            form = ShopSettingsForm({**self.data(), "login_background-clear": "on"}, instance=shop)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertFalse(form.save().login_background)

    def test_invalid_image(self):
        bad = SimpleUploadedFile("bad.png", b"not an image", content_type="image/png")
        form = ShopSettingsForm(self.data(), {"login_background": bad}, instance=ShopSettings.get_solo())
        self.assertFalse(form.is_valid())
        self.assertIn("login_background", form.errors)

    def test_admin_route(self):
        self.assertEqual(reverse("admin:index"), "/admin/")
        self.assertEqual(self.client.get("/django-admin/").status_code, 302)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
