# Smart Inventory Management System — Logic Prototype

This repository contains the inventory logic for **six products stored across three dedicated warehouses**. The demand CSV is the master source for product IDs, product-to-warehouse assignments, and warehouse capacities.

## Current modules

- `LOGICAL CODE/spike_allocation.py`: loads the six-product demand history and calculates:
  - `X_kg`: mean weekly baseline demand per product.
  - `Y_kg`: 95th percentile of positive extra demand on weeks explicitly flagged as spikes.
  - `total_limit_kg = X_kg + Y_kg`.
  - Warehouse-level allocation, headroom, and utilisation.
- `block1.py` through `block6.py`: reorder point, order quantity, single-warehouse factory issue, FEFO, warehouse space projection, and reuse.
- `LOGICAL CODE/receiving.py`: moves due inbound orders into batch-level on-hand stock, removing them from inbound quantities so they are not double-counted.
- `LOGICAL CODE/forecast_bridge.py`: combines demand and supplier-delay forecasts.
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
4. Block 5 projects each product's stock separately and checks the sum against the shared warehouse capacity. The daily loop calls it after today's factory issue, so today's demand is not deducted twice.
5. X and Y are weekly planning allocations, not live on-hand quantities and not a substitute for the reorder-point safety-stock calculation.

## Known model limitation

`demand_model_v1.joblib` is not currently included. Until that trained artifact is supplied, the demand adapter uses X as a baseline-only estimate and sets no predicted spike. The daily loop is therefore runnable in degraded baseline mode, but it is not a complete ML demand-forecasting system.
