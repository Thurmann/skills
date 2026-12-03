"""Text reports over inventory items."""


def summary(items):
    units = sum(item.quantity for item in items)
    return str(len(items)) + ' items, ' + str(units) + ' units'
