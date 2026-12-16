from django.db import migrations, models
import core.login_image


class Migration(migrations.Migration):
    dependencies = [("core", "0012_buyingpricecorrection_impact")]
    operations = [migrations.AddField(
        model_name="shopsettings", name="login_background",
        field=models.ImageField(blank=True, null=True, upload_to="branding/login/", validators=[core.login_image.validate_login_background]),
    )]
