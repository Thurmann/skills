"""Load inventory items from CSV files with a `name,quantity` header."""
import csv

from inventory.models import Item


def load_items(path):
    with open(path, newline='') as handle:
        return [Item(row['name'], int(row['quantity'])) for row in csv.DictReader(handle)]
