from decimal import Decimal, InvalidOperation

MAX_PRICE = Decimal("99999999.99")


def parse_price(raw):
    """A price in whole cents within range, or None."""
    try:
        price = Decimal(raw)
    except (InvalidOperation, TypeError):
        return None
    if not price.is_finite() or not Decimal("0.01") <= price <= MAX_PRICE:
        return None
    if price != price.quantize(Decimal("0.01")):
        return None
    return price
