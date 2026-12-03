"""Price formatting."""


def format_price(amount):
    """Format an amount as dollars, e.g. $1,234.50."""
    return '$' + format(amount, '.2f')
