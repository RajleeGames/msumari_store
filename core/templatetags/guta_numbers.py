"""Display decimal amounts without redundant zeros; preserve numeric precision."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from django import template
register = template.Library()


def compact(value, places=2, grouped=True):
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "0"
        with localcontext() as ctx:
            ctx.prec = max(32, len(number.as_tuple().digits) + places + 2, number.adjusted() + places + 3)
            number = number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if not number:
            number = abs(number)
        result = format(number, ",f" if grouped else "f")
        return result.rstrip("0").rstrip(".") if "." in result else result
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return "0"


@register.filter
def guta_money(value):
    return compact(value, 2)


@register.filter
def guta_cost(value):
    return compact(value, 6)


@register.filter
def guta_qty(value):
    return compact(value, 3)


@register.filter
def guta_input(value):
    return compact(value, 6, grouped=False)
