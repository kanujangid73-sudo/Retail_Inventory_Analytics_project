const numberFormat = new Intl.NumberFormat("en-US");
const currencyFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
let selectedItem = null;
let allRecommendations = [];
let selectedFileText = "";

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || `Request failed (${response.status})`);
    error.payload = payload;
    throw error;
  }
  return payload;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function renderSummary(summary) {
  document.querySelector("#revenue").textContent =
    currencyFormat.format(summary.revenue_last_30_days);
  document.querySelector("#units-sold").textContent =
    numberFormat.format(summary.units_sold_last_30_days);
  document.querySelector("#at-risk").textContent =
    numberFormat.format(summary.at_risk_count);
  document.querySelector("#reorder-units").textContent =
    numberFormat.format(summary.recommended_units_total);
  document.querySelector("#inventory-value").textContent =
    currencyFormat.format(summary.inventory_retail_value);
}

function renderStoreFilter(items) {
  const select = document.querySelector("#store-filter");
  const stores = [...new Map(items.map((item) => [item.store_id, item.store_name]))];
  for (const [storeId, storeName] of stores) {
    const option = document.createElement("option");
    option.value = storeId;
    option.textContent = storeName;
    select.append(option);
  }
}

function renderScenarioOptions(items) {
  const productSelect = document.querySelector("#scenario-product");
  const storeSelect = document.querySelector("#scenario-store");
  const products = [...new Map(
    items.map((item) => [item.product_id, item.product_name]),
  )].sort((a, b) => a[1].localeCompare(b[1]));
  const stores = [...new Map(
    items.map((item) => [item.store_id, item.store_name]),
  )].sort((a, b) => a[1].localeCompare(b[1]));
  productSelect.replaceChildren(...products.map(([id, name]) => {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = name;
    return option;
  }));
  storeSelect.replaceChildren(...stores.map(([id, name]) => {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = name;
    return option;
  }));
  updateScenarioLeadTime();
}

function renderAvailabilityProducts(items) {
  const productSelect = document.querySelector("#availability-product");
  const selectedProduct = productSelect.value;
  const products = [...new Map(
    items.map((item) => [item.product_id, item.product_name]),
  )].sort((a, b) => a[1].localeCompare(b[1]));
  productSelect.replaceChildren(...products.map(([id, name]) => {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = name;
    return option;
  }));
  if (products.some(([id]) => id === selectedProduct)) {
    productSelect.value = selectedProduct;
  }
}

function availabilityMessage(offer) {
  const messages = {
    available: `Available · ${numberFormat.format(offer.available_to_promise_units)} units`,
    low_stock: `Low stock · ${numberFormat.format(offer.available_to_promise_units)} units`,
    insufficient_quantity: "Not enough available for this quantity",
    replenishment_expected: `Out of stock · inbound ${offer.earliest_inbound_date || "within 30 days"}`,
    out_of_stock: "Out of stock · no inbound signal",
    verify_stock: "Verify stock · inventory snapshot is stale",
    unknown: "Availability unknown · no inventory snapshot",
  };
  return messages[offer.availability_status] || "Availability unknown";
}

function renderAvailability(result) {
  const summary = document.querySelector("#availability-summary");
  const rows = document.querySelector("#availability-rows");
  const fulfillment = result.channel === "pickup" ? "pickup" : "ship from store";
  summary.innerHTML = `<p><strong>${numberFormat.format(result.promiseable_store_count)}</strong> of
    ${numberFormat.format(result.store_count)} eligible stores can fulfill
    ${numberFormat.format(result.requested_units)} unit(s) via ${fulfillment} for
    <strong>${escapeHtml(result.product.product_name)}</strong>.</p>`;
  if (result.offers.length === 0) {
    rows.innerHTML = '<tr><td colspan="8" class="empty-state">No stores currently support this fulfillment method.</td></tr>';
    return;
  }
  rows.innerHTML = result.offers.map((offer) => {
    const snapshot = offer.snapshot_date
      ? `${escapeHtml(offer.snapshot_date)} · ${offer.snapshot_age_days}d old`
      : "No snapshot";
    const inbound = `${numberFormat.format(offer.inbound_units_7_days)} / ${numberFormat.format(offer.inbound_units_30_days)}`;
    const onHand = offer.on_hand_units === null
      ? "—" : numberFormat.format(offer.on_hand_units);
    return `<tr>
      <td>${escapeHtml(offer.store_name)}</td>
      <td>${onHand}</td>
      <td>${numberFormat.format(offer.active_reserved_units)}</td>
      <td>${numberFormat.format(offer.safety_buffer_units)}</td>
      <td><strong>${numberFormat.format(offer.available_to_promise_units)}</strong></td>
      <td>${inbound}</td>
      <td>${snapshot}</td>
      <td><span class="availability-status availability-${escapeHtml(offer.availability_status)}">${escapeHtml(availabilityMessage(offer))}</span></td>
    </tr>`;
  }).join("");
  document.querySelector("#availability-policy").textContent = result.policy;
}

async function submitAvailability(event) {
  event.preventDefault();
  const summary = document.querySelector("#availability-summary");
  const rows = document.querySelector("#availability-rows");
  const button = event.currentTarget.querySelector("button[type=submit]");
  const params = new URLSearchParams({
    product_id: document.querySelector("#availability-product").value,
    channel: document.querySelector("#availability-channel").value,
    units: document.querySelector("#availability-units").value,
  });
  button.disabled = true;
  summary.textContent = "Checking store availability…";
  try {
    renderAvailability(await fetchJson(`/api/availability?${params}`));
  } catch (error) {
    summary.textContent = `Availability check failed: ${error.message}`;
    rows.innerHTML = '<tr><td colspan="8" class="empty-state">No availability result. Correct the inputs and try again.</td></tr>';
  } finally {
    button.disabled = false;
  }
}

function updateScenarioLeadTime() {
  const item = allRecommendations.find((position) =>
    position.product_id === document.querySelector("#scenario-product").value
    && position.store_id === document.querySelector("#scenario-store").value,
  );
  if (item) {
    document.querySelector("#scenario-lead-time").value = item.lead_time_days;
  }
}

function renderScenario(result) {
  const baseline = result.baseline;
  const scenario = result.scenario;
  const delta = result.change_units;
  const deltaLabel = delta > 0 ? `+${numberFormat.format(delta)}` : numberFormat.format(delta);
  const deltaClass = delta > 0
    ? "scenario-delta-positive"
    : delta < 0 ? "scenario-delta-negative" : "";
  document.querySelector("#scenario-results").innerHTML = `
    <div class="scenario-stat"><span>Current recommendation</span>
      <strong>${numberFormat.format(baseline.recommended_units)} units</strong>
      <small>${baseline.lead_time_days} day lead · ${baseline.coverage_days} day coverage</small></div>
    <div class="scenario-stat scenario-highlight"><span>Scenario recommendation</span>
      <strong>${numberFormat.format(scenario.recommended_units)} units</strong>
      <small>${scenario.lead_time_days} day lead · ${scenario.coverage_days} day coverage</small></div>
    <div class="scenario-stat ${deltaClass}"><span>Change vs. current</span>
      <strong>${deltaLabel} units</strong>
      <small>${delta === 0 ? "No quantity change" : delta > 0 ? "Additional stock suggested" : "Fewer units suggested"}</small></div>
    <div class="scenario-stat"><span>Target stock</span>
      <strong>${numberFormat.format(scenario.target_stock_units)} units</strong>
      <small>${numberFormat.format(result.on_hand_units)} units currently on hand</small></div>
    <p class="scenario-context">${escapeHtml(result.product_name)} · ${escapeHtml(result.store_name)} · ${result.average_daily_units} units average daily demand</p>`;
}

function renderSupplierScorecards(scorecards) {
  const receivedOrders = scorecards.reduce((total, item) => total + item.received_orders, 0);
  const onTimeOrders = scorecards.reduce(
    (total, item) => total + item.on_time_orders,
    0,
  );
  const openOrders = scorecards.reduce((total, item) => total + item.open_orders, 0);
  const poValue = scorecards.reduce((total, item) => total + item.procurement_spend, 0);
  const overallRate = receivedOrders ? (onTimeOrders / receivedOrders) * 100 : null;
  document.querySelector("#supplier-kpis").innerHTML = [
    ["Active suppliers", numberFormat.format(scorecards.length)],
    ["Portfolio on-time rate", overallRate === null ? "—" : `${overallRate.toFixed(1)}%`],
    ["Open purchase orders", numberFormat.format(openOrders)],
    ["Estimated PO value", currencyFormat.format(poValue)],
  ].map(([label, value]) => `<div class="supplier-kpi"><span>${label}</span><strong>${value}</strong></div>`).join("");
  const body = document.querySelector("#supplier-rows");
  if (!scorecards.length) {
    body.innerHTML = '<tr><td colspan="10" class="empty-state">No supplier history is available in this database.</td></tr>';
    return;
  }
  body.innerHTML = scorecards.map((item) => {
    const rate = item.on_time_rate_percent;
    const ratingClass = item.performance_status.replaceAll(" ", "-");
    const rateValue = rate === null ? "—" : `${rate.toFixed(1)}%`;
    const leadTime = item.average_actual_lead_time_days === null
      ? "—" : `${item.average_actual_lead_time_days} d`;
    const delay = item.average_delay_days === null
      ? "—" : `${item.average_delay_days > 0 ? "+" : ""}${item.average_delay_days} d`;
    return `<tr>
      <td><strong>${escapeHtml(item.supplier_name)}</strong><span class="product-sku">${escapeHtml(item.supplier_id)}</span></td>
      <td>${escapeHtml(item.region)}<span class="product-sku">${escapeHtml(item.product_focus)}</span></td>
      <td>${numberFormat.format(item.products_supported)}</td>
      <td>${numberFormat.format(item.received_orders)}</td>
      <td>${numberFormat.format(item.open_orders)}</td>
      <td class="supplier-rate-cell">${rateValue}${rate === null ? "" : `<div class="supplier-rate-track"><span style="width:${Math.max(0, Math.min(100, rate))}%"></span></div>`}</td>
      <td>${leadTime}<span class="product-sku">promised ${item.nominal_lead_time_days} d</span></td>
      <td>${delay}</td>
      <td>${currencyFormat.format(item.procurement_spend)}</td>
      <td><span class="supplier-rating supplier-rating-${ratingClass}">${escapeHtml(item.performance_status)}</span></td>
    </tr>`;
  }).join("");
}

function renderRecommendations() {
  const store = document.querySelector("#store-filter").value;
  const status = document.querySelector("#status-filter").value;
  const search = document.querySelector("#search-input").value.trim().toLowerCase();
  const visible = allRecommendations.filter((item) => {
    const storeMatches = store === "all" || item.store_id === store;
    const statusMatches = status === "all" || item.status === status;
    const searchMatches = `${item.product_name} ${item.sku} ${item.category}`
      .toLowerCase().includes(search);
    return storeMatches && statusMatches && searchMatches;
  }).sort((a, b) => b.recommended_units - a.recommended_units);

  document.querySelector("#result-count").textContent =
    `${visible.length} positions`;
  const tbody = document.querySelector("#recommendation-rows");
  if (!visible.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty-state">No product positions match these filters.</td></tr>';
    return;
  }
  tbody.innerHTML = visible.map((item) => {
    const cover = item.days_of_cover === null ? "—" : `${item.days_of_cover} d`;
    const statusClass = item.status.replaceAll(" ", "-");
    return `<tr>
      <td><button class="product-link" data-product="${escapeHtml(item.product_id)}"
        data-store="${escapeHtml(item.store_id)}">${escapeHtml(item.product_name)}</button>
        <span class="product-sku">${escapeHtml(item.sku)}</span></td>
      <td>${escapeHtml(item.store_name)}</td>
      <td>${escapeHtml(item.category)}</td>
      <td>${numberFormat.format(item.units_last_28_days)}</td>
      <td>${numberFormat.format(item.on_hand_units)}</td>
      <td>${item.lead_time_days} d</td>
      <td>${cover}</td>
      <td><span class="status status-${statusClass}">${escapeHtml(item.status)}</span></td>
      <td class="reorder-value">${numberFormat.format(item.recommended_units)} units</td>
    </tr>`;
  }).join("");
}

function renderTrendChart(rows) {
  const chart = document.querySelector("#trend-chart");
  if (!rows.length) {
    chart.innerHTML = '<p class="empty-state">No sales in the selected period.</p>';
    return;
  }
  const width = 720;
  const height = 190;
  const pad = { top: 12, right: 12, bottom: 30, left: 38 };
  const maxUnits = Math.max(1, ...rows.map((row) => row.units_sold));
  const plotWidth = width - pad.left - pad.right;
  const plotHeight = height - pad.top - pad.bottom;
  const points = rows.map((row, index) => {
    const x = pad.left + (index / Math.max(1, rows.length - 1)) * plotWidth;
    const y = pad.top + (1 - row.units_sold / maxUnits) * plotHeight;
    return { ...row, x, y };
  });
  const path = points.map((point, index) =>
    `${index === 0 ? "M" : "L"}${point.x.toFixed(1)},${point.y.toFixed(1)}`,
  ).join(" ");
  const tickIndexes = [...new Set([0, Math.floor((rows.length - 1) / 3),
    Math.floor(2 * (rows.length - 1) / 3), rows.length - 1])];
  const gridLines = [0, 0.5, 1].map((fraction) => {
    const y = pad.top + fraction * plotHeight;
    const value = Math.round(maxUnits * (1 - fraction));
    return `<line class="chart-gridline" x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}"/>
      <text class="chart-axis" x="${pad.left - 8}" y="${y + 4}" text-anchor="end">${numberFormat.format(value)}</text>`;
  }).join("");
  const xLabels = tickIndexes.map((index) => {
    const point = points[index];
    return `<text class="chart-axis" x="${point.x}" y="${height - 5}" text-anchor="middle">${escapeHtml(point.sales_date.slice(5))}</text>`;
  }).join("");
  const circles = points.map((point) =>
    `<circle class="chart-point" cx="${point.x}" cy="${point.y}" r="2.4">
      <title>${escapeHtml(point.sales_date)}: ${numberFormat.format(point.units_sold)} units</title>
    </circle>`,
  ).join("");
  chart.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Daily units sold">
    ${gridLines}<path class="chart-area" d="${path} L${points.at(-1).x},${height - pad.bottom} L${points[0].x},${height - pad.bottom} Z"/>
    <path class="chart-line" d="${path}"/>${circles}${xLabels}
  </svg>`;
  const units = rows.reduce((total, row) => total + row.units_sold, 0);
  document.querySelector("#trend-total").textContent = `${numberFormat.format(units)} units`;
}

function renderCategories(categories) {
  const container = document.querySelector("#category-breakdown");
  const total = categories.reduce((sum, item) => sum + item.revenue, 0);
  if (!total) {
    container.innerHTML = '<p class="empty-state">No category sales to display.</p>';
    return;
  }
  const colors = ["#2f7657", "#5a9a77", "#91b69d", "#c5d8ca"];
  container.innerHTML = categories.map((item, index) => {
    const share = (item.revenue / total) * 100;
    return `<div class="category-row">
      <div class="category-label"><span><i style="--category-color:${colors[index % colors.length]}"></i>${escapeHtml(item.category)}</span>
        <strong>${currencyFormat.format(item.revenue)}</strong></div>
      <div class="category-track"><span style="width:${share}%;--category-color:${colors[index % colors.length]}"></span></div>
      <small>${share.toFixed(1)}% of sales · ${numberFormat.format(item.units_sold)} units</small>
    </div>`;
  }).join("");
}

function renderBacktest(result) {
  const summary = document.querySelector("#backtest-summary");
  const best = result.metrics.find((metric) => metric.model === result.best_model_by_wape);
  summary.innerHTML = [
    ["Evaluation points", numberFormat.format(result.evaluated_points)],
    ["Product/store series", numberFormat.format(result.product_store_series)],
    ["Evaluation dates", numberFormat.format(result.evaluation_days)],
    ["Best observed WAPE", best ? `${best.wape_percent.toFixed(2)}%` : "Unavailable"],
  ].map(([label, value]) => `<div class="backtest-stat"><span>${label}</span><strong>${value}</strong></div>`).join("");
  const body = document.querySelector("#backtest-rows");
  body.innerHTML = result.metrics.map((metric) => {
    const isBest = metric.model === result.best_model_by_wape;
    const title = metric.model === "weighted_moving_average"
      ? "Weighted moving average" : "Same weekday last week";
    return `<tr><td>${title}${isBest ? ' <span class="best-tag">BEST</span>' : ""}</td>
      <td>${metric.wape_percent === null ? "—" : `${metric.wape_percent.toFixed(2)}%`}</td>
      <td>${metric.mae_units === null ? "—" : `${metric.mae_units.toFixed(2)} units`}</td>
      <td>${metric.bias_units === null ? "—" : `${metric.bias_units > 0 ? "+" : ""}${metric.bias_units.toFixed(2)} units`}</td>
      <td>${numberFormat.format(result.evaluated_points)} forecasts</td></tr>`;
  }).join("");
  document.querySelector("#backtest-method").textContent =
    `${result.methodology} ${result.skipped_points ? `${result.skipped_points} incomplete windows were excluded.` : ""}`;
}

function renderQuality(quality) {
  const badge = document.querySelector("#quality-badge");
  badge.className = `quality-badge quality-${quality.overall_status}`;
  badge.textContent = quality.overall_status.toUpperCase();
  document.querySelector("#quality-checks").innerHTML = quality.checks.map((check) => `
    <article class="quality-card">
      <div class="quality-card-head"><strong>${escapeHtml(check.name)}</strong>
        <span class="quality-state quality-${check.status}">${escapeHtml(check.status)}</span></div>
      <div class="quality-value">${escapeHtml(check.value)}</div>
      <p>${escapeHtml(check.detail)}</p>
    </article>`).join("");
  const dates = quality.sales_date_range;
  const dateRange = dates.first
    ? `Sales coverage: ${dates.first} through ${dates.latest} · ${numberFormat.format(quality.sales_row_count)} rows`
    : "Sales coverage: no data loaded.";
  const latestImport = quality.latest_import
    ? `Latest import: ${quality.latest_import.status} · ${quality.latest_import.imported_at} · ${numberFormat.format(quality.latest_import.rows_imported)} rows`
    : "No uploaded sales batches yet.";
  document.querySelector("#quality-date-range").textContent =
    `${dateRange} · ${latestImport}`;
}

function renderActions(actions) {
  const body = document.querySelector("#action-rows");
  if (!actions.length) {
    body.innerHTML = '<tr><td colspan="6" class="empty-state">No buyer decisions have been recorded yet.</td></tr>';
    return;
  }
  body.innerHTML = actions.map((action) => `<tr>
    <td>${escapeHtml(action.created_at)}</td><td>${escapeHtml(action.product_name)}<span class="product-sku">${escapeHtml(action.sku)}</span></td>
    <td>${escapeHtml(action.store_name)}</td><td><span class="status status-${escapeHtml(action.action)}">${escapeHtml(action.action)}</span></td>
    <td>${numberFormat.format(action.recommended_units)} units</td><td>${escapeHtml(action.note || "—")}</td>
  </tr>`).join("");
}

function renderDetail(item) {
  selectedItem = item;
  const panel = document.querySelector("#detail-panel");
  panel.hidden = false;
  document.querySelector("#detail-title").textContent =
    `${item.product_name} · ${item.store_name}`;
  document.querySelector("#detail-stats").innerHTML = [
    ["28-day demand", `${numberFormat.format(item.units_last_28_days)} units`],
    ["7-day forecast", `${item.forecast_7_day_units} units`],
    ["Target stock", `${numberFormat.format(item.target_stock_units)} units`],
    ["Suggested order", `${numberFormat.format(item.recommended_units)} units`],
  ].map(([label, value]) => `<span class="detail-stat">${label}: <strong>${value}</strong></span>`).join("");
  const chart = document.querySelector("#sales-chart");
  const maxUnits = Math.max(1, ...item.sales_history.map((day) => day.units_sold));
  chart.innerHTML = item.sales_history.map((day) => {
    const height = Math.max(3, (day.units_sold / maxUnits) * 100);
    const dateLabel = day.sales_date.slice(5);
    return `<div class="bar" title="${escapeHtml(dateLabel)}: ${day.units_sold} units"
      style="height:${height}%"><span>${escapeHtml(dateLabel.slice(-2))}</span></div>`;
  }).join("");
  document.querySelector("#action-note").value = "";
  document.querySelector("#action-message").textContent = "";
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadDashboard() {
  const error = document.querySelector("#load-error");
  try {
    const [summary, items, trends, categories, backtest, quality, actions, suppliers] = await Promise.all([
      fetchJson("/api/summary"),
      fetchJson("/api/recommendations"),
      fetchJson("/api/analytics/trends?days=30"),
      fetchJson("/api/analytics/categories?days=30"),
      fetchJson("/api/analytics/backtest"),
      fetchJson("/api/data/quality"),
      fetchJson("/api/actions?limit=20"),
      fetchJson("/api/suppliers/scorecards"),
    ]);
    allRecommendations = items;
    renderSummary(summary);
    renderStoreFilter(items);
    renderScenarioOptions(items);
    renderAvailabilityProducts(items);
    renderRecommendations();
    renderTrendChart(trends);
    renderCategories(categories);
    renderBacktest(backtest);
    renderQuality(quality);
    renderActions(actions);
    renderSupplierScorecards(suppliers);
    error.hidden = true;
  } catch (loadError) {
    error.textContent = `Dashboard data could not be loaded: ${loadError.message}`;
    error.hidden = false;
  }
}

async function submitScenario(event) {
  event.preventDefault();
  const errorElement = document.querySelector("#scenario-error");
  errorElement.textContent = "";
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const scenario = await fetchJson("/api/scenarios/replenishment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        product_id: document.querySelector("#scenario-product").value,
        store_id: document.querySelector("#scenario-store").value,
        lead_time_days: Number(document.querySelector("#scenario-lead-time").value),
        coverage_days: Number(document.querySelector("#scenario-coverage").value),
      }),
    });
    renderScenario(scenario);
  } catch (error) {
    errorElement.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function loadTrendRange(days) {
  try {
    const [trends, categories] = await Promise.all([
      fetchJson(`/api/analytics/trends?days=${days}`),
      fetchJson(`/api/analytics/categories?days=${days}`),
    ]);
    renderTrendChart(trends);
    renderCategories(categories);
    document.querySelector(".category-surface .subtle-label").textContent = `Last ${days} days`;
  } catch (error) {
    document.querySelector("#load-error").textContent = `Could not load trend: ${error.message}`;
    document.querySelector("#load-error").hidden = false;
  }
}

document.querySelector("#current-date").textContent =
  new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(new Date());
document.querySelector("#store-filter").addEventListener("change", renderRecommendations);
document.querySelector("#status-filter").addEventListener("change", renderRecommendations);
document.querySelector("#search-input").addEventListener("input", renderRecommendations);
document.querySelector("#trend-range").addEventListener("change", (event) => {
  loadTrendRange(event.target.value);
});
document.querySelector("#close-detail").addEventListener("click", () => {
  document.querySelector("#detail-panel").hidden = true;
});

document.querySelector("#recommendation-rows").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-product]");
  if (!button) return;
  try {
    const detail = await fetchJson(
      `/api/products/${encodeURIComponent(button.dataset.product)}?store_id=${encodeURIComponent(button.dataset.store)}`,
    );
    renderDetail(detail);
  } catch (error) {
    const alert = document.querySelector("#load-error");
    alert.textContent = `Could not load product detail: ${error.message}`;
    alert.hidden = false;
  }
});

document.querySelector("#action-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedItem) return;
  const button = event.submitter;
  const message = document.querySelector("#action-message");
  button.disabled = true;
  message.textContent = "Saving decision…";
  try {
    await fetchJson(`/api/products/${encodeURIComponent(selectedItem.product_id)}/actions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        store_id: selectedItem.store_id,
        action: button.value,
        recommended_units: selectedItem.recommended_units,
        note: document.querySelector("#action-note").value,
      }),
    });
    message.textContent = `Decision recorded as ${button.value}.`;
    renderActions(await fetchJson("/api/actions?limit=20"));
  } catch (error) {
    message.textContent = `Could not save decision: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#sales-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  selectedFileText = "";
  document.querySelector("#import-button").disabled = true;
  document.querySelector("#import-errors").hidden = true;
  document.querySelector("#import-status").textContent = "";
  if (!file) return;
  document.querySelector("#file-name").textContent = file.name;
  if (!file.name.toLowerCase().endsWith(".csv") || file.size > 5_000_000) {
    document.querySelector("#import-status").textContent =
      "Choose a .csv file no larger than 5 MB.";
    return;
  }
  try {
    selectedFileText = await file.text();
    document.querySelector("#import-button").disabled = false;
    document.querySelector("#import-status").textContent =
      `${numberFormat.format(file.size)} bytes ready to validate.`;
  } catch (error) {
    document.querySelector("#import-status").textContent = `Could not read file: ${error.message}`;
  }
});

document.querySelector("#import-button").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const status = document.querySelector("#import-status");
  const errors = document.querySelector("#import-errors");
  button.disabled = true;
  status.textContent = "Validating and importing…";
  errors.hidden = true;
  try {
    const result = await fetchJson("/api/data/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_text: selectedFileText }),
    });
    status.textContent = `${numberFormat.format(result.imported_rows)} rows imported successfully.`;
    selectedFileText = "";
    document.querySelector("#sales-file").value = "";
    document.querySelector("#file-name").textContent = "Choose a sales CSV file";
    await loadDashboard();
  } catch (error) {
    status.textContent = `Import rejected: ${error.message}`;
    if (error.payload && Array.isArray(error.payload.errors)) {
      errors.innerHTML = error.payload.errors
        .map((item) => `<div>Row ${numberFormat.format(item.row)}: ${escapeHtml(item.message)}</div>`)
        .join("");
      errors.hidden = false;
    }
  } finally {
    button.disabled = !selectedFileText;
  }
});

function activateView(name, updateHistory = false) {
  const tab = [...document.querySelectorAll(".nav-link")]
    .find((link) => link.dataset.view === name);
  const panel = document.querySelector(`[data-panel="${name}"]`);
  if (!tab || !panel) return;
  for (const link of document.querySelectorAll(".nav-link")) {
    const active = link === tab;
    link.classList.toggle("active", active);
    link.setAttribute("aria-selected", String(active));
    link.tabIndex = active ? 0 : -1;
  }
  for (const view of document.querySelectorAll(".tab-panel")) {
    view.hidden = view !== panel;
  }
  if (updateHistory) {
    history.replaceState(null, "", `#view-${name}`);
  }
}

const navigationTabs = [...document.querySelectorAll(".nav-link")];
for (const [index, link] of navigationTabs.entries()) {
  link.addEventListener("click", (event) => {
    event.preventDefault();
    activateView(link.dataset.view, true);
  });
  link.addEventListener("keydown", (event) => {
    let targetIndex = index;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      targetIndex = (index + 1) % navigationTabs.length;
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      targetIndex = (index - 1 + navigationTabs.length) % navigationTabs.length;
    } else if (event.key === "Home") {
      targetIndex = 0;
    } else if (event.key === "End") {
      targetIndex = navigationTabs.length - 1;
    } else {
      return;
    }
    event.preventDefault();
    navigationTabs[targetIndex].focus();
    activateView(navigationTabs[targetIndex].dataset.view, true);
  });
}

window.addEventListener("hashchange", () => {
  const name = location.hash.replace("#view-", "");
  activateView(name);
});
const initialView = location.hash.startsWith("#view-")
  ? location.hash.slice("#view-".length) : "overview";
activateView(initialView);
document.querySelector("#scenario-product").addEventListener("change", updateScenarioLeadTime);
document.querySelector("#scenario-store").addEventListener("change", updateScenarioLeadTime);
document.querySelector("#scenario-form").addEventListener("submit", submitScenario);
document.querySelector("#availability-form").addEventListener("submit", submitAvailability);
loadDashboard();
