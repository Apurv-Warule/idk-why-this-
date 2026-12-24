# Smart Inventory Management System

This repository contains a Python logic prototype for six products stored across three dedicated warehouses.

## Project layout

All application code, datasets and the supplier-delay model are kept together in `inventory_system/`. Tests and project setup files stay at the repository root.

```text
idk-why-this-/
├── inventory_system/                 # All application logic and its resources
│   ├── __init__.py
│   ├── daily_inventory_loop.py       # Main entry point: connects the system
│   ├── reorder_point.py              # Block 1: when to reorder
│   ├── order_quantity.py             # Block 2: how much to order
│   ├── factory_issue.py              # Block 3: request from assigned warehouse
│   ├── expiry_management.py          # Block 4: expiry write-off and FEFO
│   ├── warehouse_projection.py       # Block 5: space and shortage projections
│   ├── reusable_material.py          # Block 6: grade 1–3 leftover reuse
│   ├── inventory_helpers.py          # Shared stock and capacity calculations
│   ├── receiving.py                  # Actual physical receipt of purchase orders
│   ├── demand_allocation.py          # X/Y demand allocation
│   ├── inventory_state_builder.py    # Builds warehouse/product dictionaries
│   ├── supplier_profile.py           # Historical supplier profiles and P10/P90
│   ├── forecast_builder.py           # Combines demand and delay forecasts
│   ├── demand_forecast.py            # Demand model adapter and baseline fallback
│   ├── supplier_delay_prediction.py  # Saved supplier-delay model adapter
│   ├── product_id_mapping.py         # Maps demand IDs to supplier-history IDs
│   ├── weekly_product_demand.csv     # Six-product weekly demand history
│   ├── supplier_shipment_history.csv # Supplier/shipment history
│   └── supplier_delay_model.joblib   # Saved supplier-delay model
├── tests/
│   └── test_inventory_core.py
├── .github/workflows/inventory-tests.yml
├── requirements.txt
└── README.md
```

## What each block does

| Block | File | Responsibility |
|---|---|---|
| 1 | `reorder_point.py` | Calculates when stock position reaches the reorder threshold. |
| 2 | `order_quantity.py` | Calculates order size, subject to MOQ, pack size, allocation, space and shelf life. |
| 3 | `factory_issue.py` | Checks how much the product's one assigned warehouse can issue. |
| 4 | `expiry_management.py` | Writes off expired stock and issues batches by FEFO. |
| 5 | `warehouse_projection.py` | Projects shared warehouse occupancy with P10 and product availability with P90. |
| 6 | `reusable_material.py` | Tracks leftovers by grade; reuses grade 1 then grade 2. |

The product-to-warehouse assignment is fixed: a product's order and factory issue belong to that one warehouse. Warehouses do not combine stock to fulfil one product's request.

## Install dependencies

From the repository root:

```bash
python -m pip install -r requirements.txt
```

The saved supplier-delay model was serialized with scikit-learn 1.9.1. Keep that exact version when loading the artifact.

## Run the tests

From the repository root:

```bash
python -m unittest discover -s tests -v
```

## Run the daily prototype

From the repository root:

```bash
python -m inventory_system.daily_inventory_loop
```

The daily loop currently uses demo stock quantities. Replace these with real batch-level inventory before operational use.

## Data and model behaviour

- `weekly_product_demand.csv` is the master source for six product IDs, their one-warehouse assignments and warehouse capacities.
- `supplier_shipment_history.csv` is the supplier shipment history used to create supplier profiles. The three additional products borrow matching material-family values through `product_id_mapping.py`; they do not have independent shipment histories in this file.
- The shipment and demand datasets are synthetic/simulated. Treat outputs as prototype results, not validated real supplier performance.
- The demand loader excludes the current incomplete week and future weeks from X/Y calculations. Pass an explicit `as_of` date to `load_demand_history` for a reproducible backtest.
- `demand_spike_model.joblib` is not included. Until that trained artifact is supplied, `demand_forecast.py` uses baseline X and does not predict spikes.
- The saved supplier-delay model returns one central `predicted_delay_days` estimate. `delay_p10` and `delay_p90` are empirical percentiles of signed historical `delay_days`, grouped by selected supplier and tier. They are not separate outputs of the saved point-prediction model and are not delivery guarantees.

## Important inventory and receiving rules

1. Every open inbound order reserves its full quantity against warehouse capacity.
2. When an actual delivery is recorded, receiving moves it from `arrivals` into `batches`; it is then available to FEFO and no longer counted as inbound.
3. A received batch must have an expiry date. The demo currently marks its order-date-based expiry as estimated; replace it with the supplier-confirmed batch expiry on receipt.
4. Block 5 uses the date derived from `delay_p10` for warehouse occupancy and the date derived from `delay_p90` for stock availability. An actual receipt date overrides both.
5. The signed delay values remain fractional and may be negative. Only the derived total arrival lead is clamped to zero. P10 calendar dates are floored and P90 calendar dates are ceiled for the daily simulation.
6. X and Y are weekly planning allocations. They are not live on-hand quantities and are not a substitute for the reorder-point safety-stock calculation.
