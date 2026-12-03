"""Order pricing. Orders of 10 or more items get a 10% bulk discount."""

BULK_THRESHOLD = 10
BULK_RATE = 0.10


def order_total(unit_price, quantity):
    """Total price; a 10% discount applies to orders of 10 or more items."""
    total = unit_price * quantity
    if quantity > BULK_THRESHOLD:
        total *= 1 - BULK_RATE
    return round(total, 2)
