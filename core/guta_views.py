import csv
from datetime import date
from decimal import Decimal, ROUND_DOWN
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from functools import wraps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .decorators import admin_required
from .templatetags.guta_numbers import compact
from .models import Product, ProductUnit, StockBatch, Sale, Expense, SaleItem
from . import cost_review
from .guta_models import GutaTrip, GutaLoad, GutaExpense
from .guta_services import (start_trip, load_stock, add_expense, remove_expense, close_trip, correct_buying_price, can_correct, total, trip_totals, reconciliation_price, remove_load, number)


def _error(request, exc):
    if isinstance(exc, ValidationError):
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.error(request, 'Unable to save. The record may have changed or the database is busy. Reload and try again.')


def _dates(request):
    today = timezone.localdate()
    def parse(value, fallback):
        try:
            return date.fromisoformat(value)
        except (ValueError, TypeError):
            return fallback
    start = parse(request.GET.get('start'), today.replace(day=1))
    end = parse(request.GET.get('end'), today)
    return min(start,end), max(start,end)


def _filtered(request):
    start, end = _dates(request)
    vehicle = request.GET.get('vehicle','').strip()
    qs = GutaTrip.objects.filter(trip_date__range=(start,end))
    if vehicle:
        qs = qs.filter(vehicle=vehicle)
    return start,end,vehicle,qs


def _is_admin(user):
    return user.is_superuser or getattr(getattr(user, 'profile', None), 'role', '') == 'admin'


def guta_staff_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (_is_admin(request.user) or getattr(getattr(request.user, 'profile', None), 'role', '') == 'cashier'):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


@guta_staff_required
def guta_home(request):
    if request.method == 'POST':
        try:
            selected_vehicle = request.POST.get('vehicle', '')
            if selected_vehicle == '__new__':
                selected_vehicle = request.POST.get('new_vehicle', '')
            trip = start_trip(selected_vehicle, request.POST.get('driver'), request.POST.get('opening_float','0'), request.POST.get('notes'), request.user)
            messages.success(request, 'Guta trip opened. Add the stock being loaded.')
            return redirect('guta_detail', pk=trip.pk)
        except (ValidationError, IntegrityError, OperationalError) as exc:
            _error(request, exc)
    start,end,vehicle,qs = _filtered(request)
    closed = qs.filter(closed_at__isnull=False)
    is_admin = _is_admin(request.user)
    shop = Sale.objects.filter(status='completed', sold_at__date__range=(start,end))
    shop_revenue = total(shop,'grand_total')
    shop_net = total(shop,'profit_total') - total(Expense.objects.filter(expense_date__range=(start,end)),'amount')
    sums = trip_totals(closed)
    today = timezone.localdate()
    # Reuse existing vehicle names and their most recent driver; no duplicate registry or migration.
    registered = {}
    for previous in GutaTrip.objects.order_by('-opened_at', '-pk').values('vehicle', 'driver'):
        registered.setdefault(previous['vehicle'], previous['driver'])
    busy = set(GutaTrip.objects.filter(closed_at__isnull=True).values_list('vehicle', flat=True))
    vehicle_choices = [{'name': name, 'driver': registered[name], 'busy': name in busy} for name in sorted(registered)]
    available_vehicles = [v for v in vehicle_choices if not v['busy']]
    default_vehicle = available_vehicles[0]['name'] if len(available_vehicles) == 1 else ''
    default_driver = available_vehicles[0]['driver'] if len(available_vehicles) == 1 else ''
    return render(request,'guta_home.html',dict(vehicle_choices=vehicle_choices,default_vehicle=default_vehicle,default_driver=default_driver,is_admin=is_admin,start=start.isoformat(),end=end.isoformat(),today=today.isoformat(),month_start=today.replace(day=1).isoformat(),vehicle=vehicle,vehicles=GutaTrip.objects.order_by('vehicle').values_list('vehicle',flat=True).distinct(),open_trips=GutaTrip.objects.filter(closed_at__isnull=True),trips=qs.select_related('opened_by','closed_by'),totals=sums,shop_revenue=shop_revenue,shop_net=shop_net,combined_revenue=shop_revenue+sums['revenue'],combined_net=shop_net+sums['net']))


@guta_staff_required
def guta_detail(request, pk):
    trip = get_object_or_404(GutaTrip,pk=pk)
    if request.method == 'POST':
        try:
            action = request.POST.get('action')
            if action == 'close' and 'remove_load_id' in request.POST:
                load_id = int(request.POST.get('remove_load_id'))
                # The same form carries unsaved reconciliation entries. Do not discard a row with sales entered.
                if any(number(request.POST.get(f'{key}_{load_id}') or '0', places) for key, places in (('sold', 3), ('amount', 2))):
                    raise ValidationError('This row has sales entered. Reconcile it instead of removing it.')
                remove_load(pk, load_id, request.POST.get('remove_reason'), request.user)
                messages.success(request, 'Load removed and all reserved goods restored to shop stock.')
                trip.refresh_from_db()
                return _trip_page(request, trip, request.POST)
            elif action == 'load':
                load = load_stock(pk, request.POST.get('unit'), request.POST.get('quantity'))
                messages.success(request, f'{compact(load.quantity, 3)} {load.unit_label} of {load.product.name} transferred to Guta. Unsold goods return to shop stock when the trip is closed.')
            elif action == 'expense':
                add_expense(pk,request.POST.get('description'),request.POST.get('amount'),request.user)
                messages.success(request,'Guta expense recorded.')
            elif action == 'remove_expense':
                expense = get_object_or_404(trip.expenses, pk=request.POST.get('expense_id'))
                if not (_is_admin(request.user) or expense.recorded_by_id == request.user.pk):
                    raise PermissionDenied
                remove_expense(pk,expense.pk)
                messages.success(request,'Expense removed before closing.')
            elif action == 'close':
                rows = {l.pk: {k:request.POST.get(f'{k}_{l.pk}') for k in ('sold','returned','amount','reason','price_reason')} for l in trip.loads.all()}
                close_trip(pk, rows, request.POST.get('cash'),request.POST.get('mobile'),request.POST.get('bank'),request.POST.get('counted'),request.POST.get('variance_reason'),request.user)
                messages.success(request,'Trip closed. Returned stock restored and daily sales recorded.')
            else:
                raise ValidationError('Unknown action.')
        except (ValidationError,IntegrityError,OperationalError,ProductUnit.DoesNotExist,Product.DoesNotExist,GutaExpense.DoesNotExist,ValueError,TypeError) as exc:
            _error(request,exc)
            if request.POST.get('action') == 'close':
                # Keep the reconciliation inputs when validation fails.
                trip.refresh_from_db()
                return _trip_page(request,trip,request.POST)
        return redirect('guta_detail',pk=pk)
    return _trip_page(request,trip)


def _trip_page(request,trip,posted=None):
    loads=list(trip.loads.select_related('product'))
    for l in loads:
        l.reconciliation_price = reconciliation_price(l) if not trip.closed_at else l.selling_price_snapshot
        l.input_sold = posted.get(f'sold_{l.pk}','0') if posted is not None else ''
        l.input_returned = posted.get(f'returned_{l.pk}','0') if posted is not None else ''
        l.input_amount = posted.get(f'amount_{l.pk}','') if posted is not None else ''
        l.input_reason = posted.get(f'reason_{l.pk}','') if posted is not None else ''
        l.input_price_reason = posted.get(f'price_reason_{l.pk}','') if posted is not None else ''
    units=ProductUnit.objects.filter(is_active=True,product__is_active=True).select_related('product').annotate(shop_available=Sum('product__batches__quantity_remaining_base')).order_by('product__name','conversion_to_base')
    for unit in units:
        unit.shop_available = unit.shop_available or Decimal('0')
        unit.max_load = (unit.shop_available / unit.conversion_to_base).quantize(Decimal('0.001'), rounding=ROUND_DOWN) if unit.conversion_to_base > 0 else Decimal('0')
    return render(request,'guta_detail.html',dict(is_admin=_is_admin(request.user),trip=trip,loads=loads,units=units,expenses=trip.expenses.select_related('recorded_by'),expense_total=total(trip.expenses,'amount'),posted=posted or {},removed_loads=trip.pricing_audits.filter(kind='guta_load_removed').select_related('changed_by') if _is_admin(request.user) else []))


def _safe_cell(value):
    if isinstance(value, Decimal):
        return compact(value, 6, grouped=False)
    if isinstance(value,str) and value.startswith(('=','+','-','@','\t','\r')):
        return "'"+value
    return value


@admin_required
def guta_export(request):
    _,_,_,qs = _filtered(request)
    response=HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition']='attachment; filename="guta-report.csv"'
    response.write('\ufeff')
    writer=csv.writer(response)
    writer.writerow(['Trip','Date','Vehicle','Driver','Status','Revenue','Cash sales','Mobile sales','Bank sales','COGS','Stock loss cost','Expenses','Net profit','Opening float','Expected cash','Cash received','Cash difference','Variance reason'])
    for t in qs:
        writer.writerow([_safe_cell(v) for v in [t.reference,t.trip_date.isoformat(),t.vehicle,t.driver,'Closed' if t.closed_at else 'Open',t.revenue,t.cash_sales,t.mobile_sales,t.bank_sales,t.cogs,t.loss_cost,t.expenses_total,t.net_profit,t.opening_float,t.expected_cash,t.counted_cash,t.cash_difference,t.variance_reason]])
    return response


@admin_required
def stock_detail(request, pk):
    product=get_object_or_404(Product.objects.select_related('category'),pk=pk)
    batches=list(product.batches.select_related('purchase_item__unit','purchase_item__purchase','created_by').prefetch_related('sale_allocations','guta_allocations').order_by('-received_at','-id'))
    for batch in batches:
        batch.can_edit_cost=can_correct(batch)
        batch.remaining_value=batch.quantity_remaining_base*batch.unit_cost_base
        batch.used_quantity=batch.quantity_received_base-batch.quantity_remaining_base
        batch.buying_price=batch.purchase_item.cost_per_unit if batch.purchase_item_id else batch.unit_cost_base
        batch.buying_unit=batch.purchase_item.unit.symbol if batch.purchase_item_id else product.base_unit
    qty=sum((b.quantity_remaining_base for b in batches),Decimal('0'))
    value=sum((b.remaining_value for b in batches),Decimal('0'))
    on_guta=total(GutaLoad.objects.filter(product=product,trip__closed_at__isnull=True),'base_quantity')
    for u in (units := list(product.selling_units.all())):
        u.estimated_cost = (value/qty if qty else (batches[0].unit_cost_base if batches else Decimal('0'))) * u.conversion_to_base
        u.estimated_margin = u.selling_price - u.estimated_cost
    loss_items=SaleItem.objects.filter(product=product, sale__status='completed', profit_before_sale_discount__lt=0).select_related('sale','unit').prefetch_related('allocations__batch').order_by('-sale__sold_at')[:30]
    return render(request,'guta_stock_detail.html',dict(loss_items=loss_items,product=product,batches=batches,units=units,current_qty=qty,current_value=value,average_buying_cost=value/qty if qty else 0,on_guta=on_guta,corrections=product.batches.filter(buying_price_corrections__isnull=False).distinct(),history=GutaLoad.objects.filter(product=product).select_related('trip').order_by('-id')[:50]))


@admin_required
def stock_batch_cost_edit(request, pk):
    batch=get_object_or_404(StockBatch.objects.select_related('product','purchase_item__unit'),pk=pk)
    current_cost=batch.purchase_item.cost_per_unit if batch.purchase_item_id else batch.unit_cost_base
    cost_unit=batch.purchase_item.unit.symbol if batch.purchase_item_id else batch.product.base_unit
    plan=None
    raw=request.POST.get('cost_per_unit','') if request.method=='POST' else current_cost
    reason=request.POST.get('reason','')
    if request.method=='POST':
        try:
            if request.POST.get('action')=='apply':
                if request.POST.get('confirm')!='yes':
                    raise ValidationError('Confirm that the historical cost and profit changes are correct.')
                cost_review.apply_correction(pk,raw,reason,request.POST.get('digest'),request.user)
                messages.success(request,'Buying price corrected. Affected FIFO costs and profits were recalculated. Stock quantities, sales amounts and cash are unchanged.')
                return redirect('stock_detail',pk=batch.product_id)
            if not reason.strip() or len(reason.strip())>240:
                raise ValidationError('Enter the reason for correction (maximum 240 characters).')
            plan=cost_review.preview(batch,raw,request.user)
        except (ValidationError,IntegrityError,OperationalError) as exc:
            _error(request,exc)
    return render(request,'guta_stock_cost_edit.html',dict(batch=batch,product=batch.product,current_cost=current_cost,cost_unit=cost_unit,raw=raw,reason=reason,plan=plan))

@admin_required
def cost_review_list(request):
    status=request.GET.get('status','completed')
    if status not in ('completed','voided','all'):
        status='completed'
    q=request.GET.get('q','').strip()[:120]
    from django.db.models import Q
    items=SaleItem.objects.filter(profit_before_sale_discount__lt=0).select_related('sale','product','unit').prefetch_related('allocations__batch').order_by('-sale__sold_at','-pk')
    if status!='all':
        items=items.filter(sale__status=status)
    if q:
        items=items.filter(Q(product__name__icontains=q)|Q(sale__receipt_no__icontains=q))
    return render(request,'cost_review_list.html',{'items':items[:100],'q':q,'status':status})
