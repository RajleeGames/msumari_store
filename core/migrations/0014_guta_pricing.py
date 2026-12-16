from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.core.validators
from decimal import Decimal

class Migration(migrations.Migration):
    dependencies=[('core','0013_shopsettings_login_background'),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.AddField(model_name='productunit',name='guta_selling_price',field=models.DecimalField(max_digits=14,decimal_places=2,blank=True,null=True,validators=[django.core.validators.MinValueValidator(Decimal('0'))])),
        migrations.AddField(model_name='gutaload',name='selling_price_snapshot',field=models.DecimalField(max_digits=14,decimal_places=2,null=True,blank=True)),
        migrations.AddField(model_name='gutaload',name='price_override_reason',field=models.CharField(max_length=240,blank=True)),
        migrations.CreateModel(name='PricingAudit',fields=[
            ('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),
            ('kind',models.CharField(max_length=30)),('old_values',models.JSONField(default=dict)),('new_values',models.JSONField(default=dict)),('reason',models.CharField(max_length=240)),('created_at',models.DateTimeField(auto_now_add=True)),
            ('product',models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,related_name='pricing_audits',to='core.product')),
            ('trip',models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,related_name='pricing_audits',to='core.gutatrip')),
            ('changed_by',models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name='pricing_audits',to=settings.AUTH_USER_MODEL)),
        ],options={'ordering':['-created_at','-id']}),
    ]
