# Stockwise

**Retail inventory analytics and omnichannel operations dashboard**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Visit%20Stockwise-2ea44f?style=for-the-badge)](https://stockwise-up0l.onrender.com)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?logo=sqlite&logoColor=white)](https://sqlite.org/)

> [!TIP]
> **Explore the deployed application:** [https://stockwise-up0l.onrender.com](https://stockwise-up0l.onrender.com)
>
> The demo may take a few moments to wake from Render's free-tier sleep mode.

Stockwise is a validated retail-sales pipeline and buyer-facing portfolio application for:

- identifying product/store combinations that may run short;
- explaining replenishment recommendations;
- comparing simple demand forecasts with a seasonal benchmark;
- evaluating supplier delivery performance;
- reviewing buyer decisions; and
- estimating store-level omnichannel availability.

> [!IMPORTANT]
> **Demo-data notice:** All included sales and inventory records are synthetic and deterministic. This application is a local learning and portfolio project, not a production purchasing or availability system. Do not use its recommendations to place real orders.

---

## Why Stockwise

Retail buyers need to connect demand, inventory, supplier lead times, and fulfillment signals before deciding whether to replenish stock. Stockwise brings those signals into one workflow and records each buyer action for later review.

The project demonstrates:

- a relational SQLite data model;
- strict, transactional CSV ingestion;
- explainable inventory and reorder calculations;
- rolling-origin forecast evaluation;
- omnichannel available-to-promise logic;
- supplier and purchase-order analytics;
- a responsive browser dashboard; and
- automated Python and SQL verification.

---

## Key capabilities

### Operations dashboard

- 30-day sales revenue, units, inventory at retail value, at-risk positions, and suggested reorder units.
- Daily sales trends and category sales mix for configurable 30-, 60-, and 90-day ranges.
- Searchable worklists filtered by store and inventory-risk status.
- Product details with recent sales history and recommendation inputs.
- Buyer actions for **ordered** or **dismissed** decisions, with notes and an audit history.
- CSV exports for Excel and Power BI.

### Data pipeline and validation

- Validates the exact sales CSV header:
  `sales_date,store_id,product_id,units_sold`
- Checks ISO dates, future dates, store and product IDs, integer units, duplicate keys, malformed rows, file size, and row limits.
- Validates a complete batch before writing.
- Commits accepted imports atomically.
- Updates existing date/store/product records on re-import.
- Records import outcome, accepted row count, and validation feedback.

### Replenishment planning

The explainable baseline estimates:

1. weighted daily demand from recent 7-day and 28-day sales;
2. a variability buffer based on the difference between the averages and supplier lead time;
3. target stock for lead time plus seven days of coverage; and
4. recommended units as the positive difference between target stock and on-hand units.

The dashboard also provides a read-only scenario lab for changing supplier lead time and coverage assumptions without creating purchase orders or changing inventory.

### Omnichannel availability

Available-to-promise is calculated conservatively for pickup and ship-from-store:

```text
Available to promise =
  max(0, on hand - active reservations - safety buffer)

Safety buffer =
  ceil(average daily demand over the latest 28 days × 0.5)
```

The calculation:

- subtracts active reservations across all channels;
- applies a demand-based safety buffer;
- suppresses stale inventory snapshots;
- identifies replenishment expectations separately from usable stock; and
- does not treat inbound purchase orders as immediately promiseable.

This is a deterministic prototype, not a live reservation or warehouse-management service.

### Forecast monitoring

The dashboard backtests two transparent methods over the latest 28 observed dates using a rolling-origin, chronological holdout:

| Method | Definition |
|---|---|
| Weighted moving average | 60% of the latest 7-day mean plus 40% of the latest 28-day mean |
| Same weekday | Observation from seven calendar days before the target date |

Reported metrics include WAPE, MAE, and signed bias. Only observations before each forecast target are used.

### Supplier and SQL analytics

- Supplier on-time delivery, average delay, open orders, product coverage, and purchase value.
- Five executable SQLite queries in [`sql/`](sql/):
  - 90-day product performance;
  - inventory risk by store;
  - supplier delivery scorecards;
  - ABC product classification; and
  - open purchase orders.

---

## Technology stack

| Layer | Technology |
|---|---|
| Data and analytics | Python, SQLite, relational SQL |
| Web API | Python standard-library `http.server` |
| Frontend | HTML, CSS, JavaScript |
| Demo data | Deterministic Python seed generator |
| Testing | Python `unittest` |
| Deployment | Render Blueprint |
| CI | GitHub Actions |

The application uses only Python's standard library. No third-party Python package installation is required.

---

## Run locally on Windows

### Requirements

- Python 3.11 or newer
- A modern web browser

### Start the application

Open PowerShell in the project directory and run:

```powershell
python seed_data.py
python server.py
```

Then open <http://127.0.0.1:8000>.

Stop the server with `Ctrl+C`.

### Rerun the demo safely

The seed command refuses to overwrite a database that already contains sales data. Earlier databases are left untouched.

To rebuild the demo database locally, remove only the generated database if you explicitly want to reset it:

```powershell
Remove-Item data\stockwise_omnichannel.db
python seed_data.py
```

The generated demo contains 210,240 daily sales observations:

```text
365 days × 48 product/store combinations × 12 stores
```

---

## Run automated tests

```powershell
python -m unittest discover -s tests -v
```

The test suite covers inventory calculations, API-facing service behavior, CSV validation, schema constraints, and the SQL analytics pack.

---

## Deploy to Render

The repository includes [`render.yaml`](render.yaml) for a Render Blueprint deployment.

**Live deployment:** [https://stockwise-up0l.onrender.com](https://stockwise-up0l.onrender.com)

1. Push the project to a public or private GitHub repository.
2. In Render, select **New → Blueprint**.
3. Connect the repository and deploy the `stockwise` service.
4. Open the HTTPS URL assigned by Render.

Render runs:

```text
Build: python seed_data.py
Start: python server.py --host 0.0.0.0 --port $PORT
```

> [!CAUTION]
> Render's free instance is ephemeral. Database changes and CSV imports may be lost when the service restarts. This deployment has no authentication and should not store real operational data.

---

## Architecture

```text
CSV or deterministic demo generator
                 |
      validation and quality checks
                 |
      SQLite relational fact model
       /                         \
Python analytics and API         SQL reports
       \                         /
     browser operations dashboard
                 |
         buyer decision audit
```

### Core modules

| File | Responsibility |
|---|---|
| [`schema.sql`](schema.sql) | Relational schema, constraints, and indexes |
| [`data_pipeline.py`](data_pipeline.py) | CSV parsing and whole-batch validation |
| [`inventory.py`](inventory.py) | Inventory, forecast, availability, and supplier analytics |
| [`seed_data.py`](seed_data.py) | Deterministic demo-data generation |
| [`server.py`](server.py) | HTTP routes and static application hosting |
| [`data/static/`](data/static/) | Browser HTML, CSS, and JavaScript |
| [`sql/`](sql/) | Executable business-analysis queries |
| [`tests/`](tests/) | Unit and SQL verification |

---

## Database model

- `products`: SKU, name, category, and listed unit price.
- `stores`: store identifiers and display names.
- `sales`: daily units at date/store/product grain.
- `inventory_snapshots`: dated on-hand quantity and supplier lead time.
- `store_fulfillment_channels`: pickup and ship-from-store capabilities.
- `inventory_reservations`: channel reservations and lifecycle state.
- `suppliers` and `product_suppliers`: sourcing relationships.
- `purchase_orders` and `purchase_order_lines`: commitments and received quantities.
- `recommendation_actions`: buyer decisions, units, and notes.
- `data_import_runs`: upload outcome and validation results.

The sales grain is one row per date, store, and product. A composite primary key prevents duplicate observations and supports repeatable imports.

---

## API reference

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Application liveness |
| GET | `/api/summary` | Operating metrics |
| GET | `/api/recommendations` | Product/store replenishment worklist |
| GET | `/api/availability?product_id=P001&channel=pickup&units=1` | Store-level availability |
| GET | `/api/products/{product_id}?store_id={store_id}` | Product/store detail |
| GET | `/api/analytics/trends?days=30` | Daily sales trend |
| GET | `/api/analytics/categories?days=30` | Category sales mix |
| GET | `/api/analytics/backtest` | Forecast evaluation |
| GET | `/api/suppliers/scorecards` | Supplier performance |
| GET | `/api/data/quality` | Data-health status |
| GET | `/api/actions?limit=20` | Recent buyer decisions |
| GET | `/api/template/sales.csv` | Sales CSV template |
| POST | `/api/data/import` | Import sales CSV JSON |
| POST | `/api/scenarios/replenishment` | Run a non-mutating replenishment scenario |
| POST | `/api/products/{product_id}/actions` | Record a buyer action |

### CSV exports

| Dataset | URL |
|---|---|
| Sales | `http://127.0.0.1:8000/api/export/sales.csv` |
| Recommendations | `http://127.0.0.1:8000/api/export/recommendations.csv` |
| Daily trends | `http://127.0.0.1:8000/api/export/trends.csv?days=90` |
| Forecast backtest | `http://127.0.0.1:8000/api/export/backtest.csv` |

---

## Portfolio presentation

### Recommended demo flow

1. Start with the business question: which product/store combinations need attention and why.
2. Filter the replenishment worklist and explain days of cover, lead time, and target stock.
3. Open the scenario lab and show that it is read-only.
4. Compare pickup and ship-from-store availability.
5. Explain reservation deduction, safety stock, stale snapshots, and inbound purchase orders.
6. Review supplier scorecards and distinguish received from open orders.
7. Examine forecast WAPE, MAE, and bias.
8. Demonstrate CSV validation and the decision audit log.
9. Close with the limitations and the changes needed for production.

### Discussion topics

- Why a chronological holdout reduces look-ahead leakage for time-series evaluation.
- When WAPE, MAE, and bias can be misleading.
- Why duplicate sales keys must be prevented.
- Why invalid imports should fail as a whole.
- Why open purchase orders are excluded from received-order on-time metrics.
- Why stale inventory cannot be safely promised.
- Why a replenishment scenario should not mutate inventory or create purchase orders.

### Resume summary

> Built a retail inventory analytics application using Python, SQL, SQLite, and JavaScript. Implemented validated CSV ingestion, explainable replenishment logic, omnichannel available-to-promise calculations, supplier scorecards, chronological forecast backtesting, buyer decision logging, CSV exports, automated tests, CI, and Render deployment.

---

## Limitations

- Synthetic data supports reproducible demonstrations, not real-world impact claims.
- Forecast evaluation uses transparent baselines, not a production-selected forecasting model.
- Reorder thresholds are illustrative and do not represent a validated safety-stock policy.
- The application has no authentication or role-based access control.
- The Python HTTP server and SQLite database are not a production-deployment architecture.
- A real implementation would need live inventory sources, atomic reservations, production monitoring, scheduled refreshes, access control, and operationally defined service levels.
