"""Admin-only physical shop stock correction, with FIFO and signed stale checks."""
import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction, OperationalError
from django.db.models import Sum, Q, F, Prefetch
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST
from django.utils import timezone
from .decorators import admin_required
from .models import Product, ProductUnit, StockBatch, StockAdjustment

ZERO = Decimal('0')
SALT = 'msumari-quick-stock-v126'


def fmt(value):
    return format(Decimal(value).normalize(), 'f') if value else '0'


def number(raw, places=3, digits=14):
    try:
        d = Decimal(str(raw).strip())
        if not d.is_finite() or d < 0 or d >= Decimal(10) ** (digits - places):
            raise ValueError
        if d != d.quantize(Decimal(1).scaleb(-places)):
            raise ValueError
        return d
    except (ValueError, TypeError, InvalidOperation):
        raise ValidationError(f'Enter a non-negative number with at most {places} decimal places.')


def options(product, units):
    return [{'id': 'base', 'label': product.base_unit, 'factor': '1'}] + [
        {'id': str(u.pk), 'label': f'{u.name} ({u.symbol})', 'factor': fmt(u.conversion_to_base)}
        for u in units if u.is_active and not (u.conversion_to_base == 1 and u.symbol.upper() == product.base_unit.upper())
    ]


def state(product, batches, units):
    current = sum((b.quantity_remaining_base for b in batches), ZERO)
    active = [b for b in batches if b.quantity_remaining_base > 0]
    cost = None
    if current > 0:
        cost = (sum((b.quantity_remaining_base * b.unit_cost_base for b in active), ZERO) / current).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)
    elif batches:
        cost = batches[-1].unit_cost_base
    # Zero or missing cost requires an explicit verified cost for an increase.
    if cost is not None and cost <= 0:
        cost = None
    choices = options(product, units)
    snapshot = [product.pk, product.base_unit, product.is_active, choices,
                [[b.pk, fmt(b.quantity_remaining_base), fmt(b.unit_cost_base)] for b in batches]]
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'current': fmt(current), 'cost': fmt(cost) if cost is not None else '',
            'units': choices, 'digest': digest, 'token': signing.Signer(salt=SALT).sign(digest)}


def batch_query():
    return StockBatch.objects.order_by('received_at', 'pk')


def unit_query():
    return ProductUnit.objects.filter(is_active=True).order_by('conversion_to_base', 'pk')


@admin_required
@require_GET
def quick_stock(request):
    # Same inclusion and ordering as the V12.4 shop count printout.
    products = (Product.objects.select_related('category')
                .annotate(on_hand=Coalesce(Sum('batches__quantity_remaining_base'), ZERO))
                .filter(Q(is_active=True) | ~Q(on_hand=0))
                .order_by('category__name', 'name', 'pk')
                .prefetch_related(Prefetch('batches', queryset=batch_query(), to_attr='count_batches'),
                                  Prefetch('selling_units', queryset=unit_query(), to_attr='count_units')))
    rows = [{'product': p, **state(p, p.count_batches, p.count_units)} for p in products]
    response = render(request, 'quick_stock.html', {'rows': rows, 'counted_at': timezone.localtime()})
    response['Cache-Control'] = 'private, no-store'
    return response


@transaction.atomic
def correct_stock(product_id, payload, user):
    product = Product.objects.select_for_update().get(pk=product_id)
    batches = list(batch_query().select_for_update().filter(product=product))
    units = list(unit_query().select_for_update().filter(product=product))
    before = state(product, batches, units)
    try:
        digest = signing.Signer(salt=SALT).unsign(str(payload.get('token', '')))
    except signing.BadSignature:
        raise ValidationError('Invalid or expired stock snapshot. Refresh this page before correcting.')
    if digest != before['digest']:
        raise ValidationError('Stock, cost or units changed. Save other rows, then refresh and recount this product.')
    counts = payload.get('counts')
    factors = {u['id']: Decimal(u['factor']) for u in before['units']}
    if not isinstance(counts, dict) or not counts or not set(counts).issubset(factors):
        raise ValidationError('Enter a physical count in at least one valid unit. Zero is allowed.')
    target = number(sum((number(v) * factors[k] for k, v in counts.items()), ZERO))
    current = Decimal(before['current'])
    delta = target - current
    reason = str(payload.get('reason') or 'Physical stock count').strip()[:100] or 'Physical stock count'
    audit_reason = f'Quick count {fmt(current)} -> {fmt(target)} {product.base_unit}: {reason}'[:180]
    if delta < 0:
        remaining = -delta
        for b in batches:
            take = min(remaining, b.quantity_remaining_base)
            if take <= 0:
                continue
            if StockBatch.objects.filter(pk=b.pk, quantity_remaining_base=b.quantity_remaining_base).update(quantity_remaining_base=F('quantity_remaining_base')-take) != 1:
                raise ValidationError('Stock changed during correction. Recount this product.')
            remaining -= take
            if not remaining:
                break
        if remaining:
            raise ValidationError('Stock changed during correction. Recount this product.')
        StockAdjustment.objects.create(product=product, adjustment_type='decrease', quantity_base=-delta, reason=audit_reason, created_by=user)
    elif delta > 0:
        cost = Decimal(before['cost']) if before['cost'] else number(payload.get('cost'), places=6, digits=18)
        StockBatch.objects.create(product=product, source='OPENING', reference='Adjustment: Quick physical count',
                                  quantity_received_base=delta, quantity_remaining_base=delta, unit_cost_base=cost, created_by=user)
        StockAdjustment.objects.create(product=product, adjustment_type='increase', quantity_base=delta, reason=audit_reason, created_by=user)
    after = state(product, list(batch_query().filter(product=product)), units)
    if Decimal(after['current']) != target:
        raise ValidationError('Stock changed during correction. Recount this product.')
    return {'current': after['current'], 'token': after['token'], 'cost': after['cost'], 'changed': bool(delta)}


@admin_required
@require_POST
def quick_stock_save(request, pk):
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, UnicodeError):
        return JsonResponse({'error': 'Invalid request.'}, status=400)
    try:
        return JsonResponse(correct_stock(pk, data, request.user))
    except Product.DoesNotExist:
        return JsonResponse({'error': 'Product no longer exists.'}, status=404)
    except ValidationError as exc:
        return JsonResponse({'error': ' '.join(exc.messages)}, status=400)
    except OperationalError:
        return JsonResponse({'error': 'Database busy. Check current stock before retrying.'}, status=409)
