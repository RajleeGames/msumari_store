"""Shop and Guta expense views; trip expenses are never duplicated."""
from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from .guta_models import GutaTrip, GutaExpense
from .guta_services import add_expense
from .guta_views import guta_staff_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from .forms import ExpenseForm
from .models import Expense
from .templatetags.guta_numbers import compact


def _sum(qs):
    return qs.aggregate(total=Sum('amount'))['total'] or Decimal('0')


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _period(start, end, today):
    fmt = lambda value: value.strftime('%d %b %Y')
    if start and end:
        label = fmt(start) if start == end else f'{fmt(start)} – {fmt(end)}'
    elif start: label = f'From {fmt(start)}'
    elif end: label = f'Until {fmt(end)}'
    else: label = 'All dates'
    quick = 'today' if start == end == today else 'month' if start == today.replace(day=1) and end == today else 'all' if not start and not end else ''
    return {'period_label': label, 'quick': quick}


def _form(instance=None, data=None):
    form = ExpenseForm(data, instance=instance)
    form.fields['category'].widget.attrs['data-native-select'] = '1'
    form.fields['expense_date'].widget.format = '%Y-%m-%d'
    if data is None:
        form.initial['expense_date'] = instance.expense_date if instance else timezone.localdate()
        if instance:
            form.initial['amount'] = compact(instance.amount, 2, grouped=False)
    return form


@login_required
def expenses(request):
    if request.GET.get('source') == 'guta':
        return guta_expenses(request)
    today = timezone.localdate()
    form = _form(data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.created_by = request.user
        obj.save()
        messages.success(request, 'Expense saved.')
        return redirect('expenses')
    all_expenses = Expense.objects.all()
    qs = all_expenses.select_related('created_by').order_by('-expense_date', '-id')
    start, end = _date(request.GET.get('start')), _date(request.GET.get('end'))
    if start and end and start > end:
        start, end = end, start
    category = request.GET.get('category', '')
    categories = Expense._meta.get_field('category').choices
    if category not in dict(categories):
        category = ''
    search = request.GET.get('q', '').strip()[:180]
    if start: qs = qs.filter(expense_date__gte=start)
    if end: qs = qs.filter(expense_date__lte=end)
    if category: qs = qs.filter(category=category)
    if search: qs = qs.filter(Q(description__icontains=search) | Q(created_by__username__icontains=search))
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    filters = request.GET.copy()
    filters.pop('page', None)
    return render(request, 'expenses.html', {
        'form': form, 'expenses': page.object_list, 'page_obj': page,
        'today': today.isoformat(), 'month_start': today.replace(day=1).isoformat(),
        'today_total': _sum(all_expenses.filter(expense_date=today)),
        'month_total': _sum(all_expenses.filter(expense_date__range=(today.replace(day=1), today))),
        'filtered_total': _sum(qs), 'categories': categories, 'category': category,
        'start': start.isoformat() if start else '', 'end': end.isoformat() if end else '',
        'q': search, 'query': filters.urlencode(), **_period(start,end,today),
    })


@login_required
def expense_edit(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    form = _form(instance=expense, data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Expense updated.')
        return redirect('expenses')
    return render(request, 'expense_form.html', {'form': form, 'expense': expense})


@guta_staff_required
def guta_expenses(request):
    """Read and create trip expenses in the same expense area; never duplicate shop records."""
    today = timezone.localdate()
    posted = request.POST if request.method == 'POST' else {}
    if request.method == 'POST':
        try:
            trip_id = int(request.POST.get('trip', ''))
            add_expense(trip_id, request.POST.get('description'), request.POST.get('amount'), request.user)
        except (ValueError, TypeError, GutaTrip.DoesNotExist, ValidationError, IntegrityError, OperationalError) as exc:
            messages.error(request, ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Unable to save. Choose an open trip and enter a valid expense.')
        else:
            messages.success(request, 'Guta expense recorded on the selected trip.')
            return redirect(reverse('expenses') + '?source=guta')
    all_expenses = GutaExpense.objects.all()
    qs = all_expenses.select_related('trip', 'recorded_by').order_by('-created_at', '-id')
    start, end = _date(request.GET.get('start')), _date(request.GET.get('end'))
    if start and end and start > end:
        start, end = end, start
    vehicle = request.GET.get('vehicle', '').strip()[:80]
    search = request.GET.get('q', '').strip()[:180]
    if start: qs = qs.filter(trip__trip_date__gte=start)
    if end: qs = qs.filter(trip__trip_date__lte=end)
    if vehicle: qs = qs.filter(trip__vehicle=vehicle)
    if search: qs = qs.filter(Q(description__icontains=search) | Q(recorded_by__username__icontains=search) | Q(trip__driver__icontains=search))
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    filters = request.GET.copy()
    filters['source'] = 'guta'
    filters.pop('page', None)
    return render(request, 'guta_expenses.html', {
        'expenses': page.object_list, 'page_obj': page, 'posted': posted,
        'open_trips': GutaTrip.objects.filter(closed_at__isnull=True),
        'vehicles': GutaTrip.objects.order_by('vehicle').values_list('vehicle', flat=True).distinct(),
        'vehicle': vehicle, 'today': today.isoformat(), 'month_start': today.replace(day=1).isoformat(),
        'today_total': _sum(all_expenses.filter(trip__trip_date=today)),
        'month_total': _sum(all_expenses.filter(trip__trip_date__range=(today.replace(day=1), today))),
        'filtered_total': _sum(qs), 'start': start.isoformat() if start else '', 'end': end.isoformat() if end else '',
        'q': search, 'query': filters.urlencode(), **_period(start,end,today), 'source': 'guta',
    })
