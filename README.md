# Stockwise | Retail Operations Intelligence

Stockwise is a portfolio project for retail inventory planning. It combines a
validated sales-data pipeline, a relational data model, demand analytics, a
time-ordered forecast evaluation, explainable reorder recommendations, and a
buyer-facing operations dashboard.

> **Demo-data notice:** the included sales and stock levels are synthetic and
> deterministic. This is a local learning and portfolio application, not a
> production purchasing system. Do not use its recommendations to place real
> orders.

## Business problem

Retail buyers need to identify product/store combinations that may run short,
understand how a suggested replenishment quantity was calculated, and tell
whether the demand forecast performs better than a simple benchmark. Stockwise
brings those signals together and records a buyer's decision for later review.

## Run locally (Windows)

Requirements: Python 3.10+ and a modern browser. The app uses only Python's
standard library; no package installation is required.

From PowerShell in this folder:

```powershell
python seed_data.py
python server.py
```

Open <http://127.0.0.1:8000>. Stop the server with `Ctrl+C`.

## Deploy to Render

The repository includes `render.yaml` for a Render Python web service.

1. Push this folder to a public or private GitHub repository.
2. In Render, select **New > Blueprint** and connect the repository.
3. Render will run `python seed_data.py` during the build, then start:
   `python server.py --host 0.0.0.0 --port $PORT`.
4. Open the HTTPS URL assigned by Render.

The demo database is rebuilt when the service is deployed. Render's free
instance is ephemeral, so database changes and uploaded CSV data may be lost
when the service restarts. This deployment is suitable for demonstration only;
it has no authentication and should not store real operational data.

The database is created at `data/stockwise_omnichannel.db` and is ignored by Git.
Seeding creates 210,240 daily sales observations (365 days × 48 product/pack
combinations × 12 stores) plus one simulated inventory snapshot per
product/store, channel capabilities, reservations, and purchase-order
examples. The seed command refuses to overwrite a database containing sales.
Earlier databases are left untouched.

Run the automated tests:

```powershell
python -m unittest discover -s tests -v
```

The repository also includes a GitHub Actions workflow that runs the Python
suite on Python 3.11–3.14 and checks browser JavaScript syntax.

## Product capabilities

### Operations dashboard

- 30-day sales revenue, units, inventory-at-retail value, at-risk positions,
  and suggested reorder units.
- Daily sales trend and category sales mix with 30/60/90-day ranges.
- Searchable and filterable replenishment worklist by store and risk status.
- Product detail with recent sales history and the inputs behind its estimate.
- Buyer actions (ordered/dismissed) with notes and a durable audit log.
- CSV exports for analysis in Excel and Power BI.
- A what-if scenario lab for testing supplier lead-time and coverage policies
  without changing stock or creating orders.
- Supplier scorecards for on-time delivery, average delay, open orders,
  product coverage, and estimated purchase value.
- Omnichannel availability by product and fulfillment method (pickup or
  ship-from-store), with location-level available-to-promise quantities.
- Reservations across channels are deducted from shared stock, with a
  demand-based safety buffer. Stale inventory snapshots are suppressed from
  customer promises, and inbound purchase orders are shown only as
  replenishment signals.
- Keyboard-accessible workspace tabs for overview, inventory planning,
  customer availability, scenario analysis, suppliers, forecast monitoring,
  data operations, and decision history.

### Data pipeline and data quality

- CSV ingestion checks the required header, ISO date, future dates, non-negative
  integer quantities, product/store IDs, duplicate input keys, malformed rows,
  file size, and row-count limit.
- Validation is performed for the complete batch before writes. An invalid
  batch is rejected as a whole; accepted rows are committed together.
- Import history records success/failure and row-level validation feedback is
  returned to the user.
- Existing `(sales_date, store_id, product_id)` keys are updated on re-import,
  making corrected batches repeatable.
- Data health checks report sales coverage, future-dated records, inventory
  snapshot coverage, snapshot freshness, supplier mapping, and order history.

### Procurement and scenario planning

- Supplier history is modeled as purchase-order headers and lines, linked to
  suppliers, products, and stores.
- Supplier service levels use only received orders; open orders are reported
  separately and excluded from on-time-rate denominators.
- The scenario API recomputes a single product/store reorder estimate with
  user-selected lead time and post-delivery coverage. It explicitly holds
  demand constant and does not create purchase orders or mutate inventory.
- Seeded supplier and purchase-order histories are synthetic. Metrics are
  workflow examples, not evidence about real vendors.

  ### Omnichannel availability promise

  The Customer Availability tab makes the inventory decision more useful than a
  basic in-stock/out-of-stock badge. For each eligible store and chosen
  fulfillment method it calculates:

  ```text
  available to promise = max(0, on hand - active reservations - safety buffer)
  safety buffer = ceil(average daily demand over the latest 28 days × 0.5)
  ```

  Held reservations count only before expiry; confirmed reservations count
  until released or fulfilled. Reservations from pickup, ship-from-store, and
  web channels all reduce the same store/product stock to prevent double
  promising. Only active store fulfillment capabilities are offered. The UI
  labels low stock, insufficient requested quantity, out of stock, expected
  replenishment, stale inventory, and missing inventory separately. A snapshot
  older than one day returns zero promiseable units and asks the user to verify
  stock. Open purchase orders due in the next 7 and 30 days are informational;
  they are never added to sellable inventory.

  This is a deterministic prototype, not a live promise engine: it does not
  reserve stock, contact a warehouse/OMS, account for picking capacity or
  delivery cutoffs, or guarantee an order. In a production implementation, the
  availability service would need atomic reservation/commit semantics, a live
  inventory source, fulfillment cutoffs, and explicit handling for in-flight
  inventory updates.

### Forecast evaluation

The dashboard compares two daily methods using a rolling-origin, chronological
holdout over the latest 28 observed dates per product/store series:

1. **Weighted moving average:** 60% of the previous 7 calendar days' mean plus
   40% of the previous 28 calendar days' mean.
2. **Same weekday last week:** the observation from 7 days before the forecast
   target.

Only observations before each target date are used as model inputs. Windows
without complete preceding history are excluded and counted. Metrics include:

- **WAPE:** total absolute error divided by total actual demand.
- **MAE:** average absolute error in units.
- **Bias:** average forecast minus actual; positive values indicate
  over-forecasting.

This compact demo evaluates on the data currently in the database. For a real
deployment, preserve a fixed evaluation period, monitor accuracy over time,
segment performance by category/store, and compare with operational costs.

### Reorder recommendation logic

The simple, explainable rule calculates:

1. A weighted daily demand estimate from recent 7- and 28-day sales.
2. A variability buffer from the gap between those averages, scaled by the
   square root of supplier lead time.
3. Target stock for lead time plus 7 days of coverage.
4. Recommended units as the positive difference between target stock and
   current on-hand stock.

Position labels include at-risk, reorder soon, healthy, overstocked, and no
recent demand. This is a transparent baseline, not a validated safety-stock
policy. Stockout and lost-sales conclusions cannot be drawn from the generated
data: sample inventory is simulated and historical sales do not identify
unobserved demand during stockouts.

## Architecture

```text
CSV / deterministic demo generator
              |
       validation pipeline
              |
       SQLite fact model
         /           \
 Python analytics    CSV / JSON API
         \           /
     browser operations dashboard
              |
        buyer decision log
```

| Area | Implementation |
|---|---|
| Data storage | SQLite, relational schema, foreign keys, checks, indexes |
| Ingestion | `data_pipeline.py`, strict CSV validation, transactional import |
| Business logic | `inventory.py`, demand metrics, recommendation logic, quality checks |
| Forecast evaluation | Rolling-origin holdout and seasonal benchmark in `inventory.py` |
| HTTP API | Python standard-library server in `server.py` |
| Frontend | Responsive HTML, CSS, and JavaScript in `static/` |
| Demo data | Deterministic generator in `seed_data.py` |
| SQL portfolio | Five executable business-analysis queries in `sql/` |
| Verification | `unittest` service tests and executable SQL checks in `tests/` |
| Continuous integration | `.github/workflows/quality.yml` |

## SQL analytics portfolio

The `sql/` folder contains interview-ready queries that run against the local
SQLite schema:

1. `01_product_performance_90d.sql`: compare current and prior 90-day sales,
   calculate revenue, and handle a zero-denominator growth rate.
2. `02_inventory_risk_by_store.sql`: use a window function to select the latest
   inventory snapshot and join it to product/store demand.
3. `03_supplier_delivery_scorecard.sql`: calculate delivery reliability from
   received purchase orders only and keep open commitments separate.
4. `04_abc_product_classification.sql`: use running revenue and window
   functions to segment products into configurable A/B/C groups.
5. `05_open_purchase_orders.sql`: identify open/overdue commitments and
   estimate their value.

Run one query in Power BI's SQL editor or a SQLite client, or run the automated
check for the whole query pack with the unit tests. The SQL uses SQLite date,
window, and `julianday` functions; converting it to PostgreSQL, SQL Server, or
MySQL requires adapting those dialect-specific expressions.

## Interview and portfolio walkthrough

### Two-minute demo flow

1. **Business question (15 seconds):** “How can a retailer identify which
   product/store needs attention and understand the reorder estimate?”
2. **Inventory Planning (25 seconds):** filter the worklist by store/status,
   open one item, and explain days of cover, supplier lead time, and the
   recommendation.
3. **Scenario Lab (20 seconds):** change lead time or coverage; explain that
   it is a read-only what-if and state which demand assumptions remain fixed.
4. **Customer Availability (25 seconds):** compare pickup with ship-from-store,
   change the requested quantity, and explain reservation subtraction,
   safety stock, stale-data suppression, and inbound stock as a signal—not a
   promise.
5. **Supplier Scorecards (15 seconds):** compare on-time delivery and open
   orders; clarify that the demonstration records are synthetic.
6. **Forecast Monitoring (20 seconds):** show the chronological holdout,
   benchmark, WAPE, MAE, and bias; explain why a simple baseline is useful.
7. **Data Operations (15 seconds):** show the CSV contract, whole-batch
   validation, and pipeline status; mention how you test bad inputs.
8. **Close (10 seconds):** state limitations, what data a real retailer would
   need to provide, and what you would validate next.

### Resume bullet (edit to match your own contribution)

> Built a retail inventory analytics application using Python, SQL, SQLite,
> and JavaScript; implemented omnichannel available-to-promise logic with
> cross-channel reservation deduction and stale-snapshot safeguards, plus
> validated CSV ingestion, supplier scorecards, and chronological forecast
> backtesting with automated tests and CI.

Do not claim business savings, improved forecast accuracy, production use, or
real supplier insights from this project unless you have independently
measured and verified those outcomes.

### Topics to be ready to discuss

- Why the sales grain is one row per date, store, and product—and what the
  composite key prevents.
- Why an invalid import is rejected as a whole, and how re-import handles
  existing keys.
- How a chronological holdout reduces look-ahead leakage compared with a
  random train/test split for time-series data.
- What WAPE, MAE, and signed bias communicate, and when each metric can mislead.
- Why an open purchase order is not automatically considered late in a
  supplier on-time metric.
- How shared ATP avoids double-promising across channels, why stale inventory
  is suppressed, and why an inbound PO is not immediately promiseable.
- Why the scenario is read-only, which assumptions it varies, and which it
  holds constant.
- Why synthetic data is useful for a demo but cannot validate operational
  benefits or represent real supplier performance.
- What you would change for production: PostgreSQL, authentication, role-based
  access, scheduled idempotent jobs, monitoring, data retention, and review of
  the inventory policy with buyers.

### Honest project limitations

- Generated data supports a reproducible demo, not a real-world impact claim.
- There is no authentication or role-based access control.
- The app uses a local standard-library HTTP server and SQLite, not a
  production deployment architecture.
- Forecast evaluation uses two transparent baselines, not a selected or
  production-approved forecasting model.
- Recommendation thresholds are illustrative; service-level goals, pack
  sizes, minimum order quantities, promotions, returns, and stockout-censored
  demand need real business definitions.

## API reference

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/summary` | Key operating metrics |
| GET | `/api/recommendations` | Product/store worklist |
| GET | `/api/availability?product_id=P001&channel=pickup&units=1` | Store-level omnichannel availability and promise signals |
| GET | `/api/products/{product_id}?store_id={store_id}` | Position and 30-day sales history |
| GET | `/api/analytics/trends?days=30` | Daily units and revenue (7–90 days) |
| GET | `/api/analytics/categories?days=30` | Category sales mix (7–90 days) |
| GET | `/api/analytics/backtest` | Rolling forecast evaluation |
| GET | `/api/suppliers/scorecards` | Delivery performance and PO summary by supplier |
| GET | `/api/data/quality` | Pipeline health checks and latest import |
| GET | `/api/actions?limit=20` | Recent buyer decisions (1–100) |
| GET | `/api/template/sales.csv` | Required sales CSV header |
| POST | `/api/data/import` | Import `{"csv_text":"..."}` |
| POST | `/api/scenarios/replenishment` | Run a non-mutating lead-time/coverage scenario |
| POST | `/api/products/{product_id}/actions` | Record ordered/dismissed action |
| GET | `/api/export/sales.csv` | Power BI/Excel sales fact export |
| GET | `/api/export/recommendations.csv` | Power BI/Excel replenishment export |
| GET | `/api/export/trends.csv?days=30` | Power BI/Excel daily trend export |
| GET | `/api/export/backtest.csv` | Power BI/Excel forecast comparison |

The server binds to `127.0.0.1` by default. It has no authentication, user
management, or production deployment hardening.

## Excel and Power BI

While the server is running:

- Sales: <http://127.0.0.1:8000/api/export/sales.csv>
- Recommendations: <http://127.0.0.1:8000/api/export/recommendations.csv>
- Daily trends: <http://127.0.0.1:8000/api/export/trends.csv?days=90>
- Forecast backtest: <http://127.0.0.1:8000/api/export/backtest.csv>
- Supplier scorecards: <http://127.0.0.1:8000/api/suppliers/scorecards>

In Power BI Desktop, choose **Get data → Web** and use one of the export URLs,
or download the CSV and import it. In Excel, open the CSV URL or import the
downloaded file. The exports contain product/store/date fields suitable for
filtering and building relationships. Refresh to pull in updated data.

## Database tables

- `products`: SKU, name, category, listed unit price.
- `stores`: store identifiers and display names.
- `sales`: daily units at product/store grain; composite primary key prevents
  duplicate observations.
- `inventory_snapshots`: dated on-hand quantity and supplier lead time.
- `store_fulfillment_channels`: active pickup/ship-from-store capability by
  location.
- `inventory_reservations`: held/confirmed quantities deducted across all
  channels, with hold expiry and lifecycle status.
- `suppliers` and `product_suppliers`: supplier dimensions and product sourcing.
- `purchase_orders` and `purchase_order_lines`: promised/received dates and
  ordered quantities/costs.
- `recommendation_actions`: ordered/dismissed decision, units, and note.
- `data_import_runs`: upload outcome, row count, and validation details.

## Project layout

```text
schema.sql
data_pipeline.py
inventory.py
seed_data.py
server.py
sql/
  01_product_performance_90d.sql
  02_inventory_risk_by_store.sql
  03_supplier_delivery_scorecard.sql
  04_abc_product_classification.sql
  05_open_purchase_orders.sql
static/
  index.html
  app.js
  styles.css
tests/
  test_inventory.py
  test_sql_analytics.py
.github/
  workflows/
    quality.yml
data/                     # local SQLite database, generated on first seed
```

## Portfolio discussion

When presenting this project, explain the business decision first, then walk
through data grain and quality, forecast methodology, benchmark results,
supplier reliability, scenario assumptions, and the limitations of synthetic
data. A strong next iteration is to load documented retail and procurement
data, preserve a fixed holdout, add scheduled refresh and forecast-run
metadata, then move to PostgreSQL and a deployed application only after
defining access control and operational monitoring.
#   R e t a i l _ i n v e n t o r y _ a n a l y t i c s _ p r o j e c t  
 #   R e t a i l _ I n v e n t o r y _ A n a l y t i c s _ p r o j e c t  
 #   R e t a i l _ I n v e n t o r y _ A n a l y t i c s _ p r o j e c t  
 