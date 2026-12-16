"""Read-only product and category filtering for Stock Control."""
from django.db.models import Q


def stock_filters(request, products):
    query = request.GET.get('q', '').strip()[:120]
    category = request.GET.get('category', '').strip()[:120]
    if query:
        products = products.filter(Q(name__icontains=query) | Q(category__name__icontains=query))
    if category:
        products = products.filter(category__name=category)
    return products, query, category
