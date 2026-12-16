from django.conf import settings
from django.db import models
from django.utils import timezone

class GutaTrip(models.Model):
    vehicle = models.CharField(max_length=80)
    driver = models.CharField(max_length=120)
    trip_date = models.DateField(default=timezone.localdate, db_index=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_trips_opened')
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_trips_closed', null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    opening_float = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cash_sales = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    mobile_sales = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    bank_sales = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    revenue = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cogs = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    loss_cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    expenses_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    expected_cash = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    counted_cash = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cash_difference = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.CharField(max_length=240, blank=True)
    variance_reason = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ['-trip_date', '-id']
        constraints = [models.UniqueConstraint(fields=["vehicle"], condition=models.Q(closed_at__isnull=True), name="guta_one_open_vehicle")]

    @property
    def net_profit(self):
        return self.revenue - self.cogs - self.loss_cost - self.expenses_total

    @property
    def reference(self):
        return f"GUTA-{self.pk:05d}"

    def __str__(self):
        return f"{self.reference} / {self.vehicle}"


class GutaLoad(models.Model):
    trip = models.ForeignKey('core.GutaTrip', on_delete=models.PROTECT, related_name='loads')
    product = models.ForeignKey('core.Product', on_delete=models.PROTECT, related_name='guta_loads')
    unit_label = models.CharField(max_length=60)
    conversion = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    base_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    sold_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    returned_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    missing_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    selling_price_snapshot = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    price_override_reason = models.CharField(max_length=240, blank=True)
    sales_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cost_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    loss_cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    missing_reason = models.CharField(max_length=240, blank=True)
    loaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']


class GutaAllocation(models.Model):
    load = models.ForeignKey('core.GutaLoad', on_delete=models.PROTECT, related_name='allocations')
    batch = models.ForeignKey('core.StockBatch', on_delete=models.PROTECT, related_name='guta_allocations')
    quantity_base = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    sold_base = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    returned_base = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    missing_base = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    unit_cost_base = models.DecimalField(max_digits=18, decimal_places=6, default=0)

    class Meta:
        ordering = ['id']


class GutaExpense(models.Model):
    trip = models.ForeignKey('core.GutaTrip', on_delete=models.PROTECT, related_name='expenses')
    description = models.CharField(max_length=180)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='guta_expenses_recorded')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']


class BuyingPriceCorrection(models.Model):
    batch = models.ForeignKey('core.StockBatch', on_delete=models.PROTECT, related_name='buying_price_corrections')
    impact = models.JSONField(default=dict, blank=True)
    old_cost_base = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    new_cost_base = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    reason = models.CharField(max_length=240)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='buying_price_corrections')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']




class PricingAudit(models.Model):
    kind = models.CharField(max_length=30)
    product = models.ForeignKey('core.Product', on_delete=models.PROTECT, null=True, blank=True, related_name='pricing_audits')
    trip = models.ForeignKey('core.GutaTrip', on_delete=models.PROTECT, null=True, blank=True, related_name='pricing_audits')
    old_values = models.JSONField(default=dict)
    new_values = models.JSONField(default=dict)
    reason = models.CharField(max_length=240)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='pricing_audits')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
