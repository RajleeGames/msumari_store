from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [("core", "0010_alter_expense_category"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name='GutaTrip',
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ('vehicle', models.CharField(max_length=80)),
                ('driver', models.CharField(max_length=120)),
                ('trip_date', models.DateField(default=timezone.localdate, db_index=True)),
                ('opened_by', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_trips_opened')),
                ('opened_at', models.DateTimeField(auto_now_add=True)),
                ('closed_by', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_trips_closed', null=True, blank=True)),
                ('closed_at', models.DateTimeField(null=True, blank=True)),
                ('opening_float', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('cash_sales', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('mobile_sales', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('bank_sales', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('revenue', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('cogs', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('loss_cost', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('expenses_total', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('expected_cash', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('counted_cash', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('cash_difference', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('notes', models.CharField(max_length=240, blank=True)),
                ('variance_reason', models.CharField(max_length=240, blank=True)),
            ],
            options={'ordering': ['-trip_date', '-id']},
        ),
        migrations.AddConstraint(model_name='gutatrip', constraint=models.UniqueConstraint(fields=["vehicle"], condition=models.Q(closed_at__isnull=True), name="guta_one_open_vehicle")),
        migrations.CreateModel(
            name='GutaLoad',
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ('trip', models.ForeignKey('core.GutaTrip', on_delete=models.PROTECT, related_name='loads')),
                ('product', models.ForeignKey('core.Product', on_delete=models.PROTECT, related_name='guta_loads')),
                ('unit_label', models.CharField(max_length=60)),
                ('conversion', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('quantity', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('base_quantity', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('sold_quantity', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('returned_quantity', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('missing_quantity', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('sales_amount', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('cost_total', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('loss_cost', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('missing_reason', models.CharField(max_length=240, blank=True)),
                ('loaded_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['id']},
        ),
        migrations.CreateModel(
            name='GutaAllocation',
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ('load', models.ForeignKey('core.GutaLoad', on_delete=models.PROTECT, related_name='allocations')),
                ('batch', models.ForeignKey('core.StockBatch', on_delete=models.PROTECT, related_name='guta_allocations')),
                ('quantity_base', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('sold_base', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('returned_base', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('missing_base', models.DecimalField(max_digits=14, decimal_places=3, default=0)),
                ('unit_cost_base', models.DecimalField(max_digits=18, decimal_places=6, default=0)),
            ],
            options={'ordering': ['id']},
        ),
        migrations.CreateModel(
            name='GutaExpense',
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ('trip', models.ForeignKey('core.GutaTrip', on_delete=models.PROTECT, related_name='expenses')),
                ('description', models.CharField(max_length=180)),
                ('amount', models.DecimalField(max_digits=14, decimal_places=2, default=0)),
                ('recorded_by', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_expenses_recorded')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['id']},
        ),
        migrations.CreateModel(
            name='BuyingPriceCorrection',
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ('batch', models.ForeignKey('core.StockBatch', on_delete=models.PROTECT, related_name='buying_price_corrections')),
                ('old_cost_base', models.DecimalField(max_digits=18, decimal_places=6, default=0)),
                ('new_cost_base', models.DecimalField(max_digits=18, decimal_places=6, default=0)),
                ('reason', models.CharField(max_length=240)),
                ('changed_by', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='buying_price_corrections')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['-created_at', '-id']},
        ),
    ]
