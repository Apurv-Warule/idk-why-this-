# Purpose: coordinate one daily inventory run: receive shipments, handle expiry, issue material to the factory, calculate replenishment orders, record inbound orders, and run delay_p10 capacity and delay_p90 availability projections.

from datetime import date, timedelta
import math
from pathlib import Path
import sys

import pandas as pd

# Keep imports reliable when launched as:
# python "inventory_system/daily_inventory.py"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(1, str(PROJECT_ROOT))

from inventory_helpers import on_hand_kg, incoming_kg, free_space_kg, headroom_kg
from reorder_point import reorder_point
from order_quantity import order_quantity
from factory_issue import factory_request
from fefo_inventory import fefo_issue, write_off_expired
from warehouse_projection import space_check, availability_check
from leftover_reuse import new_bins, use_reuse
from shipment_receiving import receive_due_arrivals
from demand_allocation import load_demand_history, calculate_limits, check_warehouse_capacity
from inventory_state import make_warehouses, make_products
from forecast_builder import build_forecasts
from supplier_profiles import build_supply_profiles
from supplier_delay_forecasting import get_delay_predictions
from demand_forecasting import get_demand_predictions


def run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
    """
    Run one inventory day.

    Inbound receipts are processed before production. A due receipt moves from
    arrivals into a dated FEFO batch, so it is no longer double-counted as inbound.
    """
    warehouse_by_id = {
        warehouse["warehouse_id"]: warehouse for warehouse in warehouses
    }
    log = []

    for product in products:
        part_id = product["part_id"]
        forecast = forecasts[part_id]

        # 0. Receive due orders before issuing material to the factory.
        received = receive_due_arrivals(product, today)
        for receipt in received:
            expiry_note = (
                " (expiry estimated; confirm supplier batch label)"
                if receipt["expiry_estimated"]
                else ""
            )
            log.append(
                f"{part_id}: received {receipt['qty_kg']:.0f} kg "
                f"as batch {receipt['batch_id']}{expiry_note}"
            )

        dead = write_off_expired(product["batches"], today)
        if dead:
            log.append(f"{part_id}: wrote off expired {dead}")

        # 6. Reuse eligible leftovers first.
        used_by_grade, need_kg = use_reuse(
            factory_need_kg.get(part_id, 0), bins[part_id]
        )
        if used_by_grade:
            log.append(f"{part_id}: reuse {used_by_grade}")

        # 3 + 4. Ask the product's one warehouse, then issue FEFO batches.
        given_kg, shortfall_kg = factory_request(need_kg, product)
        if given_kg:
            picks, still_missing_kg = fefo_issue(
                product["batches"], given_kg, today
            )
            log.append(
                f"{part_id}: {product['warehouse_id']} gives "
                f"{given_kg:.0f} kg {picks}"
            )
            if still_missing_kg:
                log.append(
                    f"{part_id}: FEFO batch shortfall {still_missing_kg:.0f} kg"
                )

        if shortfall_kg:
            log.append(
                f"{part_id}: SHORTFALL {shortfall_kg:.0f} kg -> urgent order"
            )

        # 1. Reorder point, then 2. Order quantity.
        reorder_point_kg, safety_stock_kg = reorder_point(
            forecast["daily_demand_kg"],
            forecast["demand_std_kg"],
            forecast["lead_time_days"],
            forecast["lead_time_std_days"],
        )
        position_kg = on_hand_kg(product) + incoming_kg(product)
        warehouse = warehouse_by_id[product["warehouse_id"]]
        order_kg, note = order_quantity(
            position_kg,
            forecast["daily_demand_kg"],
            forecast["lead_time_days"],
            safety_stock_kg,
            reorder_point_kg,
            moq_kg=product["moq_kg"],
            pack_kg=product["pack_kg"],
            free_space_kg=free_space_kg(warehouse, products),
            shelf_life_days=product["shelf_life_days"],
            total_limit_kg=product["total_limit_kg"],
            headroom_kg=headroom_kg(warehouse, products),
        )

        spike_tag = (
            " [spike expected: reserve Y_kg=%.0f]" % product["Y_kg"]
            if forecast["spike_expected"]
            else ""
        )
        log.append(
            f"{part_id}: position {position_kg:.0f}, reorder point "
            f"{reorder_point_kg}, order {order_kg} kg ({note}){spike_tag}"
        )

        if order_kg:
            # Keep all ETA calculations as fractional days. At the daily
            # simulation boundary, floor the date derived from delay_p10 and ceil the date
            # derived from delay_p90 to remain conservative.
            expected_lead = max(float(forecast["arrival_lead_days"]), 0.0)
            arrival_lead_p10_days = float(forecast["arrival_lead_p10_days"])
            arrival_lead_p90_days = float(forecast["arrival_lead_p90_days"])

            expected_arrival_date = today + timedelta(days=round(expected_lead))
            delay_p10_arrival_date = today + timedelta(days=math.floor(arrival_lead_p10_days))
            delay_p90_arrival_date = today + timedelta(days=math.ceil(arrival_lead_p90_days))

            # Simulation fallback only: manufacturing date is unavailable at PO time.
            # Start shelf life on order date (more conservative than starting it on arrival).
            # Replace this estimated expiry with supplier-confirmed expiry on receipt.
            estimated_expiry = today + timedelta(days=product["shelf_life_days"])
            batch_id = f"{part_id}-PO-{today:%Y%m%d}"
            product["arrivals"].append(
                {
                    "batch_id": batch_id,
                    "qty_kg": order_kg,
                    "arrival_date": expected_arrival_date,
                    "expected_arrival_date": expected_arrival_date,
                    "delay_p10_arrival_date": delay_p10_arrival_date,
                    "delay_p90_arrival_date": delay_p90_arrival_date,
                    "actual_arrival_date": None,
                    "receipt_status": "in_transit",
                    "expiry": estimated_expiry,
                    "expiry_estimated": True,
                }
            )

    # 5. delay_p10 checks the lower-delay occupancy scenario.
    # delay_p90 checks stock availability under the higher-delay scenario.
    for warehouse in warehouses:
        for day, over_kg in space_check(warehouse, products, today):
            log.append(
                f"SPACE (delay_p10): {warehouse['warehouse_id']} overflows by "
                f"{over_kg:.0f} kg on {day}"
            )
        for day, part_id, short_kg in availability_check(
            warehouse, products, today
        ):
            log.append(
                f"AVAILABILITY (delay_p90): {part_id} short by "
                f"{short_kg:.0f} kg on {day}"
            )
    return log


def build_upcoming_demand_inputs(today, limits):
    """Create one prediction row for each of the six master products."""
    week_start = today - timedelta(days=today.weekday()) + timedelta(days=7)
    upcoming = limits[
        [
            "stream_id",
            "warehouse_id",
            "warehouse_cap_kg",
            "part_id",
            "part_name",
            "X_kg",
        ]
    ].copy()
    upcoming = upcoming.rename(columns={"X_kg": "weekly_baseline_kg"})
    upcoming["week_start"] = week_start.isoformat()
    return upcoming


def main():
    today = date.today()

    # Demand CSV is the master for the six products and their three warehouses.
    demand_history = load_demand_history(path=PROJECT_ROOT / "inventory_system" / "weekly_demand_history.csv", as_of=today)
    limits = calculate_limits(demand_history)
    print("=== X/Y allocation by warehouse (kg) ===")
    print(check_warehouse_capacity(limits).round(1).to_string(index=False), "\n")

    # Use the trained demand model if demand_model_v1.joblib exists.
    # If it is absent, the adapter explicitly falls back to weekly baseline X.
    upcoming_inputs = build_upcoming_demand_inputs(today, limits)
    demand_predictions = get_demand_predictions(upcoming_inputs)
    methods = sorted(demand_predictions["forecast_method"].unique())
    print("Demand forecast method:", ", ".join(methods))
    if methods == ["baseline_fallback_missing_demand_model"]:
        print(
            "WARNING: demand_model_v1.joblib is missing. "
            "Demand forecasts use baseline X and do not predict spikes.\n"
        )

    delay_csv = PROJECT_ROOT / "inventory_system" / "shipment_history.csv"
    if not delay_csv.exists():
        raise FileNotFoundError(f"Supplier delay history not found: {delay_csv}")
    supply_profiles = build_supply_profiles(pd.read_csv(delay_csv))

    warehouses = make_warehouses(limits)
    products = make_products(limits, supply_profiles)

    # Demo stock only; replace with real batch-level stock before operational use.
    for product in products:
        product["batches"].append(
            {
                "batch_id": product["part_id"] + "-DEMO-B1",
                "qty_kg": round(product["X_kg"] * 0.9),
                "expiry": today + timedelta(days=60),
                "expiry_estimated": True,
            }
        )
    bins = {product["part_id"]: new_bins() for product in products}

    forecasts = build_forecasts(
        today,
        products,
        limits,
        demand_predictions,
        supply_profiles,
        get_delay_predictions,
        supplier_tier="Primary",
    )
    for part_id, forecast in forecasts.items():
        print(
            f"{part_id}: point ETA {forecast['arrival_lead_days']:.2f} d | "
            f"delay_p10={forecast['delay_p10']:+.2f} d "
            f"-> arrival lead {forecast['arrival_lead_p10_days']:.2f} d | "
            f"delay_p90={forecast['delay_p90']:+.2f} d "
            f"-> arrival lead {forecast['arrival_lead_p90_days']:.2f} d"
        )
    print()

    factory_need_kg = {
        product["part_id"]: product["daily_demand_kg"] for product in products
    }
    for line in run_day(
        today, warehouses, products, bins, factory_need_kg, forecasts
    ):
        print(line)


if __name__ == "__main__":
    main()
