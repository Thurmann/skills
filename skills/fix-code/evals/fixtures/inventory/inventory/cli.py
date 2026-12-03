"""Command line interface for the inventory tools."""
import argparse

from inventory.report import summary
from inventory.storage import load_items


def build_parser():
    parser = argparse.ArgumentParser(prog='inventory')
    commands = parser.add_subparsers(dest='command', required=True)
    summary_parser = commands.add_parser('summary', help='print item and unit totals')
    summary_parser.add_argument('csv')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == 'summary':
        print(summary(load_items(args.csv)))
    return 0
