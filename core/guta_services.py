"""Guta consignment stock and cash reconciliation. All amounts are TZS."""
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from .models import Product, ProductUnit, StockBatch
from .guta_models import GutaTrip, GutaLoad, GutaAllocation, GutaExpense, BuyingPriceCorrection, PricingAudit
from .services import money
from .templatetags.guta_numbers import compact

ZERO = Decimal('0')


def number(value, places=2, digits=14, positive=False):
    try:
        d = Decimal(str(value).strip().replace(',', ''))
        if not d.is_finite() or d < 0 or (positive and d == 0):
            raise ValueError
        if d >= Decimal(10) ** (digits - places) or d != d.quantize(Decimal(1).scaleb(-places)):
            raise ValueError
        return d
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f'Enter a valid {"positive" if positive else "non-negative"} number (maximum {places} decimal places).')


def label(value, size, required=True):
    s = str(value or '').strip()
    if (required and not s) or len(s) > size:
        raise ValidationError(f'Enter a valid description (maximum {size} characters).')
    return s


def total(qs, field):
    return qs.aggregate(v=Sum(field))['v'] or ZERO


def locked_trip(pk):
    trip = GutaTrip.objects.select_for_update().get(pk=pk)
    if trip.closed_at is not None:
        raise ValidationError('This Guta trip is already closed. Its history is locked.')
    return trip


@transaction.atomic
def start_trip(vehicle, driver, opening_float, notes, user):
    vehicle = label(vehicle, 80).upper()
    if GutaTrip.objects.filter(vehicle=vehicle, closed_at__isnull=True).exists():
        raise ValidationError('This vehicle already has an open trip. Close that trip first.')
    return GutaTrip.objects.create(vehicle=vehicle, driver=label(driver,120), opening_float=number(opening_float), notes=label(notes,240,False), opened_by=user)


@transaction.atomic
def load_stock(trip_id, unit_id, quantity):
    trip = locked_trip(trip_id)
    product_id = ProductUnit.objects.values_list("product_id", flat=True).get(pk=unit_id)
    product = Product.objects.select_for_update().get(pk=product_id, is_active=True)
    unit = ProductUnit.objects.select_for_update().get(pk=unit_id, product=product, is_active=True)
    qty = number(quantity, 3, positive=True)
    base_qty = number(qty * unit.conversion_to_base, 3, positive=True)
    batches = list(StockBatch.objects.select_for_update().filter(product=product, quantity_remaining_base__gt=0).order_by('received_at','id'))
    available = sum((b.quantity_remaining_base for b in batches), ZERO)
    if available < base_qty:
        raise ValidationError(f'Insufficient stock: {product.name}. Available in shop: {compact(available, 3)} {product.base_unit}. Requested: {compact(base_qty, 3)} {product.base_unit}. Reduce the quantity or receive stock first.')
    load = GutaLoad.objects.create(trip=trip, product=product, unit_label=unit.symbol, conversion=unit.conversion_to_base, quantity=qty, base_quantity=base_qty, selling_price_snapshot=unit.effective_guta_price)
    remaining = base_qty
    for batch in batches:
        if remaining == 0:
            break
        take = min(remaining, batch.quantity_remaining_base)
        # Guarded update avoids overwriting concurrent changes.
        if StockBatch.objects.filter(pk=batch.pk, quantity_remaining_base__gte=take).update(quantity_remaining_base=F('quantity_remaining_base')-take) != 1:
            raise ValidationError('Stock changed. Reload and try again.')
        GutaAllocation.objects.create(load=load, batch=batch, quantity_base=take, unit_cost_base=batch.unit_cost_base)
        remaining -= take
    return load


@transaction.atomic
def add_expense(trip_id, description, amount, user):
    trip = locked_trip(trip_id)
    return GutaExpense.objects.create(trip=trip, description=label(description,180), amount=number(amount,positive=True), recorded_by=user)


@transaction.atomic
def remove_expense(trip_id, expense_id):
    trip = locked_trip(trip_id)
    trip.expenses.get(pk=expense_id).delete()


@transaction.atomic
def remove_load(trip_id, load_id, reason, user):
    """Cancel an erroneous open load, restore exact FIFO reservations and audit it."""
    if not (user.is_authenticated and (user.is_superuser or getattr(getattr(user, 'profile', None), 'role', '') in ('admin', 'cashier'))):
        raise PermissionDenied
    reason = label(reason, 240)
    trip = locked_trip(trip_id)
    try:
        load = trip.loads.select_for_update().get(pk=load_id)
    except GutaLoad.DoesNotExist:
        raise ValidationError('This load is no longer available in this trip. Reload and try again.')
    Product.objects.select_for_update().get(pk=load.product_id)
    allocations = list(load.allocations.select_for_update().order_by('id'))
    if any((load.sold_quantity, load.returned_quantity, load.missing_quantity, load.sales_amount, load.cost_total, load.loss_cost)) or any(a.sold_base or a.returned_base or a.missing_base for a in allocations):
        raise ValidationError('This load already has recorded activity. Reconcile it instead.')
    if not allocations or any(a.quantity_base <= 0 for a in allocations) or sum((a.quantity_base for a in allocations), ZERO) != load.base_quantity:
        raise ValidationError('The reserved stock does not match this load. Contact the administrator.')
    batches = {b.pk: b for b in StockBatch.objects.select_for_update().filter(pk__in={a.batch_id for a in allocations}).order_by('pk')}
    restored = {}
    for a in allocations:
        batch = batches.get(a.batch_id)
        if batch is None or batch.product_id != load.product_id:
            raise ValidationError('The original stock batch is invalid. Contact the administrator.')
        restored[a.batch_id] = restored.get(a.batch_id, ZERO) + a.quantity_base
    for batch_id, quantity in restored.items():
        batch = batches[batch_id]
        number(batch.quantity_remaining_base + quantity, 3)
        if StockBatch.objects.filter(pk=batch_id).update(quantity_remaining_base=F('quantity_remaining_base')+quantity) != 1:
            raise ValidationError('Stock changed. Reload and try again.')
    PricingAudit.objects.create(kind='guta_load_removed', product_id=load.product_id, trip=trip, changed_by=user, reason=reason,
        old_values={'load_id': load.pk, 'product': load.product.name, 'unit': load.unit_label, 'quantity': str(load.quantity), 'base_quantity': str(load.base_quantity), 'conversion': str(load.conversion), 'selling_price': None if load.selling_price_snapshot is None else str(load.selling_price_snapshot), 'allocations': [{'batch_id': a.batch_id, 'quantity_base': str(a.quantity_base), 'unit_cost_base': str(a.unit_cost_base)} for a in allocations]},
        new_values={'status': 'removed', 'restored_base': str(load.base_quantity)})
    load.allocations.all().delete()
    load.delete()
    return trip


def reconciliation_price(load):
    """Old open loads may predate price snapshots. Never guess a different unit."""
    if load.selling_price_snapshot is not None:
        return load.selling_price_snapshot
    if load.trip.closed_at is not None:
        return None
    matches = list(ProductUnit.objects.filter(
        product_id=load.product_id, is_active=True,
        symbol__iexact=load.unit_label, conversion_to_base=load.conversion,
    ).order_by('pk')[:2])
    return matches[0].effective_guta_price if len(matches) == 1 else None


@transaction.atomic
def close_trip(trip_id, rows, cash, mobile, bank, counted, reason, user):
    trip = locked_trip(trip_id)
    loads = list(trip.loads.select_related('product').order_by('id'))
    if set(rows) != {load.pk for load in loads}:
        raise ValidationError('Enter sold and returned quantities for every load.')
    revenue = cogs = loss = ZERO
    # Lock products in a stable order before restoring their batches.
    list(Product.objects.select_for_update().filter(pk__in={l.product_id for l in loads}).order_by('pk'))
    for load in loads:
        row = rows[load.pk]
        sold = number(row['sold'],3)
        returned = number(row['returned'],3)
        if sold + returned > load.quantity:
            raise ValidationError(f'{load.product.name}: sold plus returned cannot exceed loaded quantity.')
        missing = load.quantity - sold - returned
        missing_reason = label(row.get('reason'),240,required=missing > 0)
        price = reconciliation_price(load)
        suggested = money(sold * price) if price is not None else None
        raw_amount = row.get('amount')
        if raw_amount is None or str(raw_amount).strip() == '':
            if suggested is None and sold:
                raise ValidationError(f'{load.product.name}: no matching price is available. Enter the actual sales amount.')
            amount = number(suggested if suggested is not None else ZERO)
        else:
            amount = number(raw_amount)
        # Freeze the resolved legacy price only when the trip closes successfully.
        if load.selling_price_snapshot is None and price is not None:
            load.selling_price_snapshot = price
        if suggested is not None and amount != suggested and not str(row.get('price_reason') or '').strip():
            raise ValidationError(f'{load.product.name}: enter a reason for the difference from the saved Guta selling price.')
        load.price_override_reason = label(row.get('price_reason'), 240, required=False)
        if not sold and amount:
            raise ValidationError(f'{load.product.name}: cannot record sales money without sold stock.')
        if sold and not amount:
            raise ValidationError(f'{load.product.name}: enter its actual sales amount.')
        sold_base = number(sold * load.conversion,3)
        returned_base = number(returned * load.conversion,3)
        missing_base = number(missing * load.conversion,3)
        left_sold, left_missing, left_returned = sold_base, missing_base, returned_base
        raw_cost = raw_loss = ZERO
        # Sold stock consumes oldest reserved stock, followed by documented losses;
        # unsold stock is restored to its original FIFO batch, not a new batch.
        for allocation in load.allocations.select_for_update().order_by('id'):
            sold_part = min(left_sold, allocation.quantity_base)
            left_sold -= sold_part
            loss_part = min(left_missing, allocation.quantity_base - sold_part)
            left_missing -= loss_part
            back = allocation.quantity_base - sold_part - loss_part
            left_returned -= back
            if back:
                StockBatch.objects.filter(pk=allocation.batch_id).update(quantity_remaining_base=F('quantity_remaining_base')+back)
            allocation.sold_base = sold_part
            allocation.returned_base = back
            allocation.missing_base = loss_part
            allocation.save(update_fields=['sold_base','returned_base','missing_base'])
            raw_cost += sold_part * allocation.unit_cost_base
            raw_loss += loss_part * allocation.unit_cost_base
        if left_sold or left_missing or left_returned:
            raise ValidationError('Stock allocations do not reconcile. Contact the administrator.')
        load.sold_quantity, load.returned_quantity, load.missing_quantity = sold, returned, missing
        load.sales_amount, load.cost_total, load.loss_cost = amount, money(raw_cost), money(raw_loss)
        load.missing_reason = missing_reason
        load.save(update_fields=['sold_quantity','returned_quantity','missing_quantity','sales_amount','cost_total','loss_cost','missing_reason','price_override_reason','selling_price_snapshot'])
        revenue += amount
        cogs += load.cost_total
        loss += load.loss_cost
    cash, mobile, bank, counted = (number(v) for v in (cash,mobile,bank,counted))
    if cash + mobile + bank != revenue:
        raise ValidationError('Cash + mobile money + bank must equal total product sales.')
    expenses = total(trip.expenses, 'amount')
    expected = trip.opening_float + cash - expenses
    if expected < 0:
        raise ValidationError('Cash expenses exceed the opening float and cash sales. Check amounts.')
    difference = counted - expected
    reason = label(reason,240,required=difference != 0)
    # Validate totals against storage precision before committing.
    for amount in (revenue,cogs,loss,expenses,expected,abs(difference)):
        number(amount)
    trip.cash_sales, trip.mobile_sales, trip.bank_sales = cash, mobile, bank
    trip.revenue, trip.cogs, trip.loss_cost, trip.expenses_total = revenue,cogs,loss,expenses
    trip.expected_cash, trip.counted_cash, trip.cash_difference = expected,counted,difference
    trip.variance_reason, trip.closed_by, trip.closed_at = reason,user,timezone.now()
    trip.save()
    return trip


def can_correct(batch):
    return (batch.quantity_remaining_base == batch.quantity_received_base and not batch.sale_allocations.exists() and not batch.guta_allocations.exists())


@transaction.atomic
def correct_buying_price(batch_id, raw_price, reason, user):
    batch = StockBatch.objects.select_for_update().get(pk=batch_id)
    if not can_correct(batch):
        raise ValidationError('This FIFO batch has stock usage or Guta history. Its historical buying price is locked.')
    reason = label(reason,240)
    old = batch.unit_cost_base
    if batch.purchase_item_id:
        item = batch.purchase_item
        price = number(raw_price)
        total_cost = number(money(item.quantity * price))
        new_cost = (total_cost/item.base_quantity).quantize(Decimal('0.000001')) if item.base_quantity else ZERO
        number(new_cost,6,18)
        item.cost_per_unit, item.total_cost, item.unit_cost_base = price,total_cost,new_cost
        item.save(update_fields=['cost_per_unit','total_cost','unit_cost_base'])
    else:
        new_cost = number(raw_price,6,18)
    batch.unit_cost_base = new_cost
    batch.save(update_fields=['unit_cost_base'])
    BuyingPriceCorrection.objects.create(batch=batch, old_cost_base=old, new_cost_base=new_cost, reason=reason, changed_by=user)
    return batch


def trip_totals(qs):
    sums = {f: total(qs, f) for f in ('revenue','cogs','loss_cost','expenses_total','cash_sales','mobile_sales','bank_sales','counted_cash','cash_difference')}
    sums['net'] = sums['revenue'] - sums['cogs'] - sums['loss_cost'] - sums['expenses_total']
    return sums
