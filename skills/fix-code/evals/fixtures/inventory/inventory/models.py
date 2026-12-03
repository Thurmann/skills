"""Inventory data model."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    name: str
    quantity: int
