"""Read-only A4 count sheets; no inventory or trip mutations."""
from decimal import Decimal
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, Q
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_safe
from .decorators import admin_required
from .guta_views import guta_staff_required
from .models import Product, Stocktake
from .guta_models import GutaTrip


def quantity(value):
    if value is None:
        return ''
    return format(value, 'f').rstrip('0').rstrip('.') if '.' in format(value, 'f') else format(value, 'f')


def shop_row(product, amount):
    return {'name': product.name, 'category': product.category.name,
            'unit': product.base_unit, 'expected': quantity(amount)}


def sheet(request, title, reference, note, rows, **extra):
    response = render(request, 'stock_count_print.html', {
        'sheet_title': title, 'reference': reference, 'sheet_note': note,
        'rows': rows, 'printed_at': timezone.localtime(), **extra,
    })
    response['Cache-Control'] = 'private, no-store'
    return response


@admin_required
@require_safe
def stock_count_print(request):
    products = (Product.objects.select_related('category')
                .annotate(on_hand=Coalesce(Sum('batches__quantity_remaining_base'), Decimal('0')))
                .filter(Q(is_active=True) | ~Q(on_hand=0))
                .order_by('category__name', 'name', 'pk'))
    rows = [shop_row(p, p.on_hand) for p in products]
    return sheet(request, 'Shop stock count', 'Current inventory',
                 'Count goods physically in the shop only. Stock reserved for open Guta trips is excluded. Enter counts in the base unit shown.', rows)


@login_required
@require_safe
def stocktake_count_print(request, pk):
    stocktake = get_object_or_404(Stocktake, pk=pk)
    lines = stocktake.lines.select_related('product__category').order_by('product__category__name', 'product__name', 'pk')
    rows = [shop_row(line.product, line.system_qty_base) for line in lines]
    return sheet(request, 'Stocktake count sheet', stocktake.reference,
                 'System quantities are from this stocktake snapshot, not live inventory. Count in the base unit shown. Enter the verified counts in the system separately.', rows,
                 count_date=stocktake.count_date, detail=stocktake.get_status_display())


@guta_staff_required
@require_safe
def guta_count_print(request, pk):
    trip = get_object_or_404(GutaTrip, pk=pk)
    rows = [{'name': load.product.name, 'category': 'Load #{}'.format(i),
             'unit': load.unit_label, 'expected': quantity(load.quantity),
             'conversion': quantity(load.conversion), 'base_unit': load.product.base_unit}
            for i, load in enumerate(trip.loads.select_related('product').order_by('pk'), 1)]
    return sheet(request, 'Guta goods reconciliation', trip.reference,
                 'Count each load separately using its listed selling unit. Loaded quantities are recorded loads, not a live vehicle count. Complete sold, returned and missing quantities by hand.', rows,
                 count_date=trip.trip_date, detail=f'{trip.vehicle} / {trip.driver}', guta=True, closed=bool(trip.closed_at))
