# Purpose: supply factory demand from the single warehouse assigned to a product. It returns the quantity available to issue and the remaining shortfall.

from inventory_helpers import on_hand_kg


def factory_request(need_kg, product):
    """The factory asks the ONE warehouse that stores this product.
    Returns (units given, shortfall)."""
    available_kg = on_hand_kg(product)
    given_kg = min(available_kg, need_kg)
    return given_kg, need_kg - given_kg
