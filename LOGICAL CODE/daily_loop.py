from datetime import date, timedelta
import pandas as pd

from helpers import on_hand_kg, incoming_kg, free_space_kg, headroom_kg
from block1 import reorder_point
from block2 import order_quantity
from block3 import factory_request
from block4 import fefo_issue, write_off_expired
from block5 import space_check
from block6 import new_bins, use_reuse
from spike_allocation import load_demand_history, calculate_limits, check_warehouse_capacity
from state_builder import make_warehouses, make_products
from forecast_bridge import build_forecasts
from supply_profile import build_supply_profiles
from model_output_v2 import get_delay_predictions


def run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
    """
    factory_need_kg : {part_id: kg the factory wants today}
    forecasts       : {part_id: {...}} from forecast_bridge (demand + delay models)
    """
    warehouse_by_id = {warehouse["warehouse_id"]: warehouse for warehouse in warehouses}
    log = []

    for product in products:
        part_id = product["part_id"]
        forecast = forecasts[part_id]

        dead = write_off_expired(product["batches"], today)
        if dead:
            log.append(f"{part_id}: wrote off expired {dead}")

        used_by_grade, need_kg = use_reuse(
            factory_need_kg.get(part_id, 0), bins[part_id]
        )
        if used_by_grade:
            log.append(f"{part_id}: reuse {used_by_grade}")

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

        reorder_point_kg, safety_stock_kg = reorder_point(
            forecast["daily_demand_kg"],
            forecast["demand_std_kg"],
            forecast["lead_time_days"],
            forecast["lead_time_std_days"],
        )
        position_kg = on_hand_kg(product) + incoming_kg(product)
        order_kg, note = order_quantity(
            position_kg,
            forecast["daily_demand_kg"],
            forecast["lead_time_days"],
            safety_stock_kg,
            reorder_point_kg,
            moq_kg=product["moq_kg"],
            pack_kg=product["pack_kg"],
            free_space_kg=free_space_kg(
                warehouse_by_id[product["warehouse_id"]], products
            ),
            shelf_life_days=product["shelf_life_days"],
            total_limit_kg=product["total_limit_kg"],
            headroom_kg=headroom_kg(
                warehouse_by_id[product["warehouse_id"]], products
            ),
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
            product["arrivals"].append(
                {
                    "qty_kg": order_kg,
                    "arrival_date": today
                    + timedelta(days=round(forecast["arrival_lead_days"])),
                }
            )

    for warehouse in warehouses:
        for day, over_kg in space_check(warehouse, products, today):
            log.append(
                f"SPACE: {warehouse['warehouse_id']} overflows by "
                f"{over_kg:.0f} kg on {day}"
            )
    return log


if __name__ == "__main__":
    today = date(2026, 12, 21)

    df = load_demand_history()
    limits = calculate_limits(df)
    print(check_warehouse_capacity(limits).round(1).to_string(index=False), "\n")

    supply_profiles = build_supply_profiles(pd.read_csv("data_v2.csv"))
    warehouses = make_warehouses(limits)
    products = make_products(limits, supply_profiles)

    # Demo stock only; replace with actual stock data before operational use.
    for product in products:
        product["batches"].append(
            {
                "batch_id": product["part_id"] + "-B1",
                "qty_kg": round(product["X_kg"] * 0.9),
                "expiry": today + timedelta(days=60),
            }
        )
    bins = {product["part_id"]: new_bins() for product in products}

    # Stand-in demand forecasts; the demand model has not been supplied.
    predictions_df = pd.DataFrame(
        {
            "part_id": limits["part_id"],
            "predicted_weekly_demand_kg": limits["X_kg"]
            * [1.0, 1.4, 1.0, 1.0, 1.0, 1.0],
            "predicted_spike_flag": [0, 1, 0, 0, 0, 0],
        }
    )
    forecasts = build_forecasts(
        today,
        products,
        limits,
        predictions_df,
        supply_profiles,
        get_delay_predictions,
        supplier_tier="Primary",
    )
    for part_id, forecast in forecasts.items():
        print(
            f"{part_id}: lead {forecast['lead_time_days']:.2f} d "
            f"(arrival {forecast['arrival_lead_days']:.2f} d), "
            f"sigma {forecast['lead_time_std_days']:.2f} d"
        )
    print()

    factory_need_kg = {
        product["part_id"]: product["daily_demand_kg"] for product in products
    }
    for line in run_day(
        today, warehouses, products, bins, factory_need_kg, forecasts
    ):
        print(line)
