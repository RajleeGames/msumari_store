"""Audited base-unit label correction; never silently rescale inventory."""
from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction, OperationalError
from django.shortcuts import get_object_or_404, redirect, render
from .decorators import admin_required
from .models import Product, StocktakeLine
from .guta_models import PricingAudit
from .pricing import ensure_admin, check_token, audit

SALT = 'msumari-base-unit-v12'


def has_history(product):
    return (product.batches.exists() or product.saleitem_set.exists() or
            product.purchaseitem_set.exists() or product.adjustments.exists() or
            product.guta_loads.exists() or product.stocktake_lines.exists())


def state(product):
    return dict(id=product.pk, base_unit=product.base_unit,
                history=has_history(product),
                units=[dict(id=u.pk, name=u.name, symbol=u.symbol,
                            conversion=str(u.conversion_to_base), active=u.is_active)
                       for u in product.selling_units.order_by('pk')])


def token(product):
    return signing.dumps(state(product), salt=SALT)


class BaseUnitForm(forms.Form):
    base_unit = forms.ChoiceField(choices=Product.BASE_UNIT_CHOICES,
                                  widget=forms.Select(attrs={'class': 'form-control'}),
                                  label='Correct base unit')
    reason = forms.CharField(max_length=240, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    same_quantity = forms.BooleanField(required=False, label='Existing recorded quantities, conversions and costs already represent the new unit. This is a label correction only, not a physical conversion.')
    confirm = forms.BooleanField(label='I have checked the unit and understand that recorded quantities, costs and selling prices will not be recalculated.')
    token = forms.CharField(widget=forms.HiddenInput)


@transaction.atomic
def correct_base_unit(pk, values, user):
    ensure_admin(user)
    product = Product.objects.select_for_update().get(pk=pk)
    before = state(product)
    check_token(values['token'], before, SALT)
    new = values.get('base_unit')
    if new not in dict(Product.BASE_UNIT_CHOICES):
        raise ValidationError('Choose a valid base unit.')
    if new == product.base_unit:
        raise ValidationError('Choose a different base unit.')
    reason = str(values.get('reason') or '').strip()
    if not reason or len(reason) > 240 or not values.get('confirm'):
        raise ValidationError('Enter a reason and confirm the correction.')
    if product.guta_loads.filter(trip__closed_at__isnull=True).exists():
        raise ValidationError('Close all open Guta trips containing this product first.')
    if StocktakeLine.objects.filter(product=product, stocktake__status='draft').exists():
        raise ValidationError('Post or cancel the draft stocktake for this product first.')
    if (before['history'] or before['units']) and not values.get('same_quantity'):
        raise ValidationError('A physical conversion is not a label correction. Existing units and stock must be reviewed and reconciled before changing their meaning.')
    qty = str(product.stock_qty)
    old = product.base_unit
    product.base_unit = new
    product.save(update_fields=['base_unit'])
    audit(user, 'base_unit_correction', reason,
          dict(base_unit=old, stock_qty=qty, units=before['units'], history=before['history']),
          dict(base_unit=new, stock_qty=qty, units=before['units'], mode='label_only'), product=product)
    return product


@admin_required
def base_unit_edit(request, pk):
    product = get_object_or_404(Product.objects.select_related('category'), pk=pk)
    form = BaseUnitForm(request.POST if request.method == 'POST' else None,
                        initial=dict(base_unit=product.base_unit, token=token(product)))
    if request.method == 'POST' and form.is_valid():
        try:
            changed = correct_base_unit(pk, form.cleaned_data, request.user)
            messages.success(request, 'Base unit corrected. Recorded quantities, prices and costs are unchanged. Review selling units next.')
            return redirect('product_edit', pk=changed.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
        except OperationalError:
            form.add_error(None, 'Stock changed or the database is busy. Reload and try again.')
    return render(request, 'base_unit_correction.html', dict(product=product, form=form,
        has_history=has_history(product), units=product.selling_units.order_by('name'),
        audits=PricingAudit.objects.filter(product=product, kind='base_unit_correction').select_related('changed_by')[:30]))
