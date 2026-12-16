"""Admin-controlled unit replacement, distribution prices and audited trip amendments."""
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, IntegrityError, OperationalError
from django.db.models import Q
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.core import signing
from .decorators import admin_required
from .models import Product, ProductUnit
from .guta_models import GutaTrip, GutaLoad, PricingAudit
from .guta_services import number, label, total
from .services import money


def ensure_admin(user):
    if not (user.is_authenticated and (user.is_superuser or getattr(getattr(user, 'profile', None), 'role', '') == 'admin')):
        raise PermissionDenied


def decimal_text(value):
    """Exact canonical decimal text for signed review snapshots (no rounding)."""
    value = Decimal(str(value))
    if not value.is_finite():
        raise ValidationError('Invalid numeric value in review snapshot.')
    if value == 0:
        return '0'
    result = format(value, 'f')
    return result.rstrip('0').rstrip('.') if '.' in result else result


def snapshot(unit):
    return dict(id=unit.pk, name=unit.name, symbol=unit.symbol, conversion=decimal_text(unit.conversion_to_base), shop_price=decimal_text(unit.selling_price), guta_price=None if unit.guta_selling_price is None else decimal_text(unit.guta_selling_price), active=unit.is_active, default=unit.is_default)


def optional_price(raw):
    return None if raw is None or str(raw).strip() == '' else number(raw)


def audit(user, kind, reason, before, after, **kwargs):
    PricingAudit.objects.create(kind=kind, changed_by=user, reason=reason, old_values=before, new_values=after, **kwargs)


class UnitCorrectionForm(forms.Form):
    name = forms.CharField(max_length=60)
    symbol = forms.CharField(max_length=20)
    conversion_to_base = forms.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal('0.001'))
    selling_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0)
    guta_selling_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    is_default = forms.BooleanField(required=False)
    is_active = forms.BooleanField(required=False)
    reason = forms.CharField(max_length=240)
    confirm = forms.BooleanField(label='I understand that previous quantities and costs will not change.')
    token = forms.CharField(widget=forms.HiddenInput)

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget,(forms.CheckboxInput,forms.HiddenInput)):
                field.widget.attrs['class']='form-control'
        self.fields['guta_selling_price'].widget.attrs['placeholder']='Same as shop if empty'


def unit_token(unit):
    return signing.dumps(snapshot(unit), salt='msumari-unit-v11')


def check_token(token, current, salt):
    try:
        previous=signing.loads(token,salt=salt,max_age=7200)
    except signing.BadSignature:
        raise ValidationError('Review expired or invalid. Reload and try again.')
    if previous != current:
        raise ValidationError('The record changed since you opened it. Reload and review again.')


def history(unit):
    # Older Guta loads have no unit FK; conservatively match the product's saved symbol/conversion.
    return unit.saleitem_set.exists() or unit.purchaseitem_set.exists() or GutaLoad.objects.filter(product_id=unit.product_id,unit_label=unit.symbol,conversion=unit.conversion_to_base).exists()


def normalize_default(product, unit):
    if unit.is_active and unit.is_default:
        product.selling_units.exclude(pk=unit.pk).update(is_default=False)
    elif not product.selling_units.filter(is_active=True,is_default=True).exists():
        first=product.selling_units.filter(is_active=True).order_by('conversion_to_base','pk').first()
        if first: ProductUnit.objects.filter(pk=first.pk).update(is_default=True)


@transaction.atomic
def update_unit(pk, values, user):
    ensure_admin(user)
    product_id=ProductUnit.objects.values_list('product_id',flat=True).get(pk=pk)
    product=Product.objects.select_for_update().get(pk=product_id)
    unit=ProductUnit.objects.select_for_update().get(pk=pk)
    before=snapshot(unit)
    check_token(values['token'],before,'msumari-unit-v11')
    reason=label(values['reason'],240)
    if not values.get('confirm'): raise ValidationError('Confirm the correction first.')
    name=label(values['name'],60); symbol=label(values['symbol'],20)
    conversion=number(values['conversion_to_base'],3,positive=True)
    shop=number(values['selling_price']); guta=optional_price(values.get('guta_selling_price'))
    active=bool(values.get('is_active')); default=bool(values.get('is_default')) and active
    if product.selling_units.exclude(pk=pk).filter(name__iexact=name).exists():
        raise ValidationError('Another selling unit already has that name. Edit that unit or choose a distinct name.')
    structural=(name!=unit.name or symbol!=unit.symbol or conversion!=unit.conversion_to_base)
    replaced=structural and history(unit)
    if replaced:
        # Preserve historical FK and symbol; only rename archived record if necessary for unique name.
        if name.casefold()==unit.name.casefold():
            suffix=f' [old #{unit.pk}]'
            archived=unit.name[:60-len(suffix)]+suffix
            if product.selling_units.exclude(pk=pk).filter(name__iexact=archived).exists():
                raise ValidationError('An archived name already exists. Choose a distinct corrected unit name.')
            unit.name=archived
        unit.is_active=False;unit.is_default=False
        unit.save(update_fields=['name','is_active','is_default'])
        unit=ProductUnit(product=product)
    unit.name=name;unit.symbol=symbol;unit.conversion_to_base=conversion;unit.selling_price=shop;unit.guta_selling_price=guta;unit.is_active=active;unit.is_default=default
    unit.full_clean();unit.save();normalize_default(product,unit);unit.refresh_from_db()
    audit(user,'unit_replacement' if replaced else 'unit_edit',reason,before,snapshot(unit),product=product)
    return unit,replaced


@admin_required
def unit_edit(request,pk):
    unit=get_object_or_404(ProductUnit.objects.select_related('product'),pk=pk)
    initial=dict(name=unit.name,symbol=unit.symbol,conversion_to_base=unit.conversion_to_base,selling_price=unit.selling_price,guta_selling_price=unit.guta_selling_price,is_active=unit.is_active,is_default=unit.is_default,token=unit_token(unit))
    form=UnitCorrectionForm(request.POST if request.method=='POST' else None,initial=initial)
    if request.method=='POST' and form.is_valid():
        try:
            changed,replaced=update_unit(pk,form.cleaned_data,request.user)
            messages.success(request,'Corrected unit created and previous unit archived. Historical stock movements unchanged.' if replaced else 'Selling unit updated.')
            return redirect('product_edit',pk=changed.product_id)
        except ValidationError as exc: form.add_error(None,exc)
        except (IntegrityError,OperationalError): form.add_error(None,'Could not save. Reload and try again.')
    return render(request,'unit_correction.html',dict(unit=unit,form=form,has_history=history(unit),audits=unit.product.pricing_audits.order_by('-pk')[:20]))


@admin_required
@require_POST
@transaction.atomic
def archive_unit(request,pk):
    unit=get_object_or_404(ProductUnit,pk=pk)
    product=Product.objects.select_for_update().get(pk=unit.product_id)
    unit=ProductUnit.objects.select_for_update().get(pk=pk)
    before=snapshot(unit)
    unit.is_active=False;unit.is_default=False;unit.save(update_fields=['is_active','is_default']);normalize_default(product,unit)
    audit(request.user,'unit_archive','Archived selling unit',before,snapshot(unit),product=product)
    messages.success(request,'Unit archived; historical records preserved.')
    return redirect('product_edit',pk=product.pk)


@transaction.atomic
def set_guta_price(pk, raw, reason, user, token):
    ensure_admin(user)
    product_id=ProductUnit.objects.values_list('product_id',flat=True).get(pk=pk)
    product=Product.objects.select_for_update().get(pk=product_id)
    unit=ProductUnit.objects.select_for_update().get(pk=pk,is_active=True,product__is_active=True)
    before=snapshot(unit);check_token(token,before,'msumari-unit-v11')
    value=optional_price(raw)
    if value==unit.guta_selling_price: return unit
    unit.guta_selling_price=value;unit.save(update_fields=['guta_selling_price'])
    audit(user,'guta_price',label(reason,240),before,snapshot(unit),product=product)
    return unit


@admin_required
def guta_pricing(request):
    q=request.GET.get('q','').strip()[:120]; mode=request.GET.get('mode','all')
    if mode not in ('all','custom','shop'): mode='all'
    if request.method=='POST':
        try:
            set_guta_price(request.POST.get('unit'),request.POST.get('price'),request.POST.get('reason'),request.user,request.POST.get('token',''))
            messages.success(request,'Guta price saved. Existing loads retain their saved prices.')
        except ValidationError as exc: messages.error(request,' '.join(exc.messages))
        except (ProductUnit.DoesNotExist,Product.DoesNotExist,IntegrityError,OperationalError,ValueError): messages.error(request,'Could not save the selected price. Reload and try again.')
        return redirect(request.get_full_path())
    qs=ProductUnit.objects.filter(is_active=True,product__is_active=True).select_related('product','product__category').order_by('product__name','conversion_to_base','pk')
    if q: qs=qs.filter(Q(product__name__icontains=q)|Q(name__icontains=q)|Q(symbol__icontains=q)|Q(product__category__name__icontains=q))
    if mode!='all': qs=qs.filter(guta_selling_price__isnull=mode=='shop')
    page=Paginator(qs,25).get_page(request.GET.get('page'))
    for unit in page.object_list: unit.edit_token=unit_token(unit)
    return render(request,'guta_pricing.html',dict(page=page,q=q,mode=mode))


def trip_snapshot(trip):
    return dict(id=trip.pk,closed_at=trip.closed_at.isoformat() if trip.closed_at else None,lines={str(l.pk):decimal_text(l.sales_amount) for l in trip.loads.order_by('pk')},cash=decimal_text(trip.cash_sales),mobile=decimal_text(trip.mobile_sales),bank=decimal_text(trip.bank_sales),counted=decimal_text(trip.counted_cash),revenue=decimal_text(trip.revenue),expenses=decimal_text(trip.expenses_total),opening=decimal_text(trip.opening_float),cogs=decimal_text(trip.cogs),loss=decimal_text(trip.loss_cost),expected=decimal_text(trip.expected_cash),difference=decimal_text(trip.cash_difference),variance_reason=trip.variance_reason)


def amendment_plan(trip, data):
    if not trip.closed_at: raise ValidationError('Close the trip before amending sales.')
    amounts={}
    for load in trip.loads.all():
        amount=number(data.get(f'amount_{load.pk}'))
        if bool(load.sold_quantity)!=bool(amount): raise ValidationError(f'{load.product.name}: sales amount must match whether stock was sold.')
        amounts[str(load.pk)]=decimal_text(amount)
    revenue=number(sum((Decimal(v) for v in amounts.values()),Decimal('0')))
    cash,mobile,bank,counted=(number(data.get(k)) for k in ('cash','mobile','bank','counted'))
    if cash+mobile+bank!=revenue: raise ValidationError('Cash, mobile and bank must equal product sales.')
    expected=trip.opening_float+cash-trip.expenses_total
    if expected<0: raise ValidationError('Expenses exceed available cash.')
    number(expected);difference=counted-expected;number(abs(difference))
    variance=label(data.get('variance_reason'),240,required=difference!=0)
    return dict(lines=amounts,revenue=decimal_text(revenue),cash=decimal_text(cash),mobile=decimal_text(mobile),bank=decimal_text(bank),counted=decimal_text(counted),expected=decimal_text(expected),difference=decimal_text(difference),variance_reason=variance,net=decimal_text(revenue-trip.cogs-trip.loss_cost-trip.expenses_total))


@transaction.atomic
def apply_amendment(pk,data,user):
    ensure_admin(user)
    trip=GutaTrip.objects.select_for_update().get(pk=pk)
    before=trip_snapshot(trip)
    check_token(data.get('token',''),before,'msumari-guta-amend-v11')
    plan=amendment_plan(trip,data)
    try: reviewed=signing.loads(data.get('preview_token',''),salt='msumari-guta-plan-v11',max_age=1800)
    except signing.BadSignature: raise ValidationError('Preview the changes first.')
    reason=label(data.get('reason'),240)
    if reviewed!=dict(before=before,plan=plan,reason=reason) or data.get('confirm')!='yes': raise ValidationError('Confirm the exact reviewed changes first.')
    for load in trip.loads.select_for_update():
        amount=Decimal(plan['lines'][str(load.pk)])
        if amount!=load.sales_amount:
            load.sales_amount=amount;load.price_override_reason=reason;load.save(update_fields=['sales_amount','price_override_reason'])
    for field,key in [('revenue','revenue'),('cash_sales','cash'),('mobile_sales','mobile'),('bank_sales','bank'),('counted_cash','counted'),('expected_cash','expected'),('cash_difference','difference')]: setattr(trip,field,Decimal(plan[key]))
    trip.variance_reason=plan['variance_reason'];trip.save(update_fields=['revenue','cash_sales','mobile_sales','bank_sales','counted_cash','expected_cash','cash_difference','variance_reason'])
    audit(user,'trip_sales',reason,before,trip_snapshot(trip),trip=trip)
    return trip


@admin_required
def guta_amend(request,pk):
    trip=get_object_or_404(GutaTrip,pk=pk,closed_at__isnull=False)
    before=trip_snapshot(trip); token=signing.dumps(before,salt='msumari-guta-amend-v11')
    posted=request.POST if request.method=='POST' else None
    rows=list(trip.loads.select_related('product'))
    for load in rows: load.edit_amount=posted.get(f'amount_{load.pk}','') if posted is not None else load.sales_amount
    values={k:posted.get(k,'') if posted is not None else before[k] for k in ('cash','mobile','bank','counted','variance_reason')}
    reason=posted.get('reason','') if posted is not None else ''
    plan=None;preview_token=''
    if posted is not None:
        try:
            if posted.get('action')=='apply':
                apply_amendment(pk,posted,request.user);messages.success(request,'Sales amended. Stock movements and buying costs unchanged.');return redirect('guta_detail',pk=pk)
            check_token(posted.get('token',''),before,'msumari-guta-amend-v11')
            reason=label(reason,240);plan=amendment_plan(trip,posted)
            preview_token=signing.dumps(dict(before=before,plan=plan,reason=reason),salt='msumari-guta-plan-v11')
        except ValidationError as exc: messages.error(request,' '.join(exc.messages))
        except (IntegrityError,OperationalError): messages.error(request,'Could not save. Reload and review again.')
    return render(request,'guta_amend.html',dict(trip=trip,rows=rows,values=values,reason=reason,plan=plan,token=token,preview_token=preview_token,audits=trip.pricing_audits.all()[:25]))
