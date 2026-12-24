# Smart Inventory Management System — Logic Prototype

All application code, reference datasets and the supplier-delay model are grouped in one folder: `inventory_system/`. Python filenames describe their responsibility instead of using numbered block names.

## Project structure

```text
inventory_system/
  reorder_point.py
  order_quantity.py
  factory_issue.py
  fefo_inventory.py
  warehouse_projection.py
  leftover_reuse.py
  daily_inventory.py
  forecast_builder.py
  inventory_helpers.py
  product_id_mapping.py
  shipment_receiving.py
  demand_allocation.py
  inventory_state.py
  supplier_profiles.py
  demand_forecasting.py
  supplier_delay_forecasting.py
  shipment_history.csv
  weekly_demand_history.csv
  supplier_delay_model.joblib

tests/
  test_inventory_core.py

.github/workflows/
  inventory-tests.yml

README.md
requirements.txt
```

Every Python file begins with a short comment explaining its responsibility and main inputs/outputs.

## Module responsibilities

| File | What it does |
|---|---|
| `reorder_point.py` | Calculates reorder point and normal safety stock. |
| `order_quantity.py` | Calculates order quantity subject to MOQ, pack size, X+Y limit, warehouse space and shelf life. |
| `factory_issue.py` | Supplies factory demand from the product's one assigned warehouse. |
| `fefo_inventory.py` | Writes off expired batches, issues FEFO stock and checks near-expiry batches. |
| `warehouse_projection.py` | Projects shared capacity using the date derived from `delay_p10`, and stock availability using the date derived from `delay_p90`. |
| `leftover_reuse.py` | Tracks reusable production leftovers by grade. |
| `daily_inventory.py` | Runs the daily inventory process end to end. |
| `forecast_builder.py` | Combines demand and supplier-delay information into per-product forecasts. |
| `inventory_helpers.py` | Shared on-hand, inbound, free-space and headroom calculations. |
| `product_id_mapping.py` | Maps six demand-product IDs to three shipment-history product families. |
| `shipment_receiving.py` | Records physical arrivals and converts validated inbound orders into FEFO batches. |
| `demand_allocation.py` | Calculates weekly baseline X, spike allowance Y and warehouse-level allocation. |
| `inventory_state.py` | Builds warehouse and product state for the logic modules. |
| `supplier_profiles.py` | Builds supplier-tier profiles and signed empirical `delay_p10` / `delay_p90` values. |
| `demand_forecasting.py` | Produces weekly demand estimates; baseline X is used if the optional demand model is absent. |
| `supplier_delay_forecasting.py` | Loads and runs the saved central supplier-delay model. |

## Data and model files

- `weekly_demand_history.csv` is the master six-product demand dataset.
- `shipment_history.csv` is the supplier/shipment history dataset.
- `supplier_delay_model.joblib` is the saved supplier-delay model.
- `demand_forecaster.joblib` is optional and is not currently included. Without it, the demand adapter uses weekly baseline X and does not claim to predict spikes.

The shipment and demand datasets are synthetic/simulated. Treat model outputs as prototype estimates, not validated real supplier performance. Three of the six demand products borrow supply-profile family values because the shipment history contains only three product families.

## Install and run

Run these commands from the repository root:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python "inventory_system/daily_inventory.py"
```

The supplier-delay model was serialized with scikit-learn 1.9.1. Its adapter checks this exact version before loading the artifact.

GitHub Actions compiles the modules, runs the regression and delay-model integration tests, and runs the daily prototype on pushes and pull requests to `main`.

## Inventory and arrival behaviour

1. Each product belongs to exactly one warehouse. Warehouse capacity is shared by all products assigned to it.
2. `delay_p10` and `delay_p90` are signed fractional delay values. Negative `delay_p10` values represent earlier-than-expected delivery; positive values represent later delivery.
3. The calendar date derived from `delay_p10` is used for warehouse occupancy projection. The date derived from `delay_p90` is used for late-delivery stock-availability projection. Only the derived total arrival lead is clamped at zero; the delay percentile values themselves remain signed.
4. A predicted date does not prove that a shipment physically arrived. Record the actual truck arrival with `record_actual_arrival()`, then call `receive_due_arrivals()` to validate expiry and move material into on-hand FEFO batches.
5. The daily prototype starts with demo inventory, not live warehouse balances. Replace demo stock and estimated expiry with real batch-level inventory and supplier-confirmed expiry before operational use.
6. X and Y are weekly planning allocations. They are not live stock quantities or a replacement for the reorder-point safety-stock calculation.

## Delay percentile provenance

The saved delay model returns a central `predicted_delay_days` estimate. The current `delay_p10` and `delay_p90` values are empirical quantiles of signed `delay_days` in `shipment_history.csv`, grouped by selected supplier and tier. They are historical estimates, not separate outputs from the saved central-prediction model and not delivery guarantees.
