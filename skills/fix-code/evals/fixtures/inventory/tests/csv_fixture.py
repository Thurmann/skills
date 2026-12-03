"""Write small CSV files for tests."""
import os


def write_items(folder, rows):
    path = os.path.join(folder, 'items.csv')
    with open(path, 'w') as handle:
        handle.write('name,quantity\n')
        for name, quantity in rows:
            handle.write(name + ',' + str(quantity) + '\n')
    return path
