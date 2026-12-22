# Smart Inventory Management System — Logic Prototype

This repository contains the inventory logic for **six products stored across three dedicated warehouses**. The demand CSV is the master source for product IDs, product-to-warehouse assignments, and warehouse capacities.

## Current modules

- `LOGICAL CODE/spike_allocation.py`: loads the six-product demand history and calculates:
  - `X_kg`: mean weekly baseline demand per product.
  - `Y_kg`: 95th percentile of positive extra demand on weeks explicitly flagged as spikes.
  - `total_limit_kg = X_kg + Y_kg`.
  - Warehouse-level allocation, headroom, and utilisation.
- `block1.py` through `block6.py`: reorder point, order quantity, single-warehouse factory issue, FEFO, warehouse space projection, and reuse.
- `LOGICAL CODE/receiving.py`: moves physically received inbound orders into batch-level on-hand stock. New-style orders are not received until `actual_arrival_date` is recorded with `record_actual_arrival()`.
- `LOGICAL CODE/forecast_bridge.py`: combines demand and supplier-delay forecasts, preserving signed fractional `delay_p10` and `delay_p90` values.
- `LOGICAL CODE/supply_profile.py`: calculates empirical signed `delay_p10` and `delay_p90` values by selected supplier/tier from shipment history. They remain signed delay values; arrival lead values are derived by adding them to expected lead time.
- `demand_model_output_v1.py`: uses `demand_model_v1.joblib` when present. When it is absent, it explicitly falls back to weekly baseline X and does **not** claim to predict demand spikes.
- `model_output_v2.py`: loads the supplier-delay model `delay_model_v2.joblib`.

## Data files

- `weekly_chemical_demand_spikes.csv` is the master six-product demand dataset.
- `data_v2.csv` is the three-product supplier/shipment dataset used to initialise supply profiles. The three additional products in the demand dataset borrow their supply-profile family values through `LOGICAL CODE/id_alignment.py`; they do not have independent shipment histories in `data_v2.csv`.
- The shipment and demand datasets in this repository are synthetic/simulated. Treat model outputs as prototype results, not validated real supplier performance.

The demand loader excludes the current incomplete week and future weeks from historical X/Y calculations. Pass an explicit `as_of` date to `load_demand_history` for a reproducible backtest.

## Run the core regression tests

Install the pinned runtime dependencies, then run from the repository root:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

GitHub Actions runs the same test suite on pushes and pull requests to `main`.

## Run the daily prototype

The daily loop uses the same dependencies from `requirements.txt`:

```bash
python "LOGICAL CODE/daily_loop.py"
```

The delay model was serialized with scikit-learn 1.9.1. The adapter checks this exact version before loading the artifact.

The daily loop uses demo stock quantities. Replace these with real batch-level inventory before operational use.

## Important operational safeguards

1. Every open inbound order reserves its full quantity against warehouse capacity.
2. When an arrival is due, receiving moves it from `arrivals` into `batches`; it is then available to the factory and no longer counted as inbound.
3. A received batch must have an expiry date. The daily demo currently marks its order-date-based expiry as estimated; replace it with the supplier-confirmed batch expiry before real use.
4. Block 5 uses the date derived from `delay_p10` to stress-test shared warehouse capacity. It uses the date derived from `delay_p90` in a separate availability projection to check whether each product can cover demand until delivery. Actual receipt dates override both projected dates.
5. `delay_p10` and `delay_p90` remain signed fractional delay values in forecasts. When converted to calendar-day projections, `delay_p10` is floored for its calendar-date projection and `delay_p90` is ceiled for its calendar-date projection.
6. New inbound orders include `expected_arrival_date`, `delay_p10_arrival_date`, `delay_p90_arrival_date`, and `actual_arrival_date`. A predicted date is not proof that goods physically arrived; receiving waits for an actual date. Legacy demo/test arrivals without `actual_arrival_date` retain their old `arrival_date` behavior.
7. X and Y are weekly planning allocations, not live on-hand quantities and not a substitute for the reorder-point safety-stock calculation.

## Known model limitation

`demand_model_v1.joblib` is not currently included. Until that trained artifact is supplied, the demand adapter uses X as a baseline-only estimate and sets no predicted spike. The daily loop is therefore runnable in degraded baseline mode, but it is not a complete ML demand-forecasting system.


## Supplier delay scenarios

The committed point-delay model still returns one central `predicted_delay_days` value. The current `delay_p10` and `delay_p90` values are calculated empirically from signed `delay_days` in `data_v2.csv`, grouped by the selected supplier and tier. They are historical percentile estimates, not separate outputs from the saved point-prediction model and not delivery guarantees.

- Arrival lead derived from `delay_p10` = `max(expected_lead_days + delay_p10, 0)`.
- Arrival lead derived from `delay_p90` = `max(expected_lead_days + delay_p90, 0)`.
- The date derived from `delay_p10` is used for warehouse occupancy projection.
- The date derived from `delay_p90` is used for stock-availability projection.
- A negative delay remains negative. Only the total arrival lead is clamped at zero.
- Calendar dates derived from `delay_p10` / `delay_p90` use floor/ceil respectively because the prototype runs at daily, not hourly, resolution.
