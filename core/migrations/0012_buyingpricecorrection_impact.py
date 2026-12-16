from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0011_guta_operations')]
    operations = [migrations.AddField(model_name='buyingpricecorrection', name='impact', field=models.JSONField(blank=True, default=dict))]
