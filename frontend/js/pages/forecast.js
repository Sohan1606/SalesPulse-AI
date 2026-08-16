/** Revenue forecast with honest model labelling and backtested metrics. */

import { api } from '../services/api.js';
import { getState, markUpdated, queryParams, setState } from '../services/store.js';
import { esc, money, num, pct, titleCase } from '../utils/format.js';
import { forecastChart, importanceChart } from '../charts/charts.js';
import { emptyState, errorState, icon, sectionHead, skeletonCard } from '../components/ui.js';

let horizon = 30;

export const forecastPage = {
  title: 'Forecast',
  heading: 'Revenue Forecast',
  subtitle: 'A baseline statistical projection with genuine out-of-sample error bounds.',

  async render(root) {
    root.innerHTML = skeletonCard({ height: 320 });

    let data;
    try {
      data = await api.forecast({ horizon, dataset_id: getState().datasetId || undefined });
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    if (!data.has_data) {
      root.innerHTML = emptyState({
        title: 'Not enough history to forecast',
        text: (data.notes || []).join(' ') || 'Load a dataset with more history to enable forecasting.',
        primary: { label: 'Explore demo data', action: 'load-demo' },
        secondary: { label: 'Upload dataset', action: 'goto-data' },
      });
      return;
    }

    const s = data.summary || {};
    const metrics = data.metrics || {};
    const changeUp = (s.expected_change_pct ?? 0) >= 0;

    root.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="section-title">Projected revenue · next ${data.horizon} days</h2>
            <p class="section-sub">Model: <b>${esc(titleCase(data.model))}</b>
              ${data.is_baseline ? '<span class="badge badge--warning" style="margin-left:6px">baseline model</span>' : ''}</p>
          </div>
          <div class="segmented" role="group" aria-label="Forecast horizon">
            ${[7, 30, 90].map((h) => `<button type="button" data-horizon="${h}"
              aria-pressed="${h === horizon}">${h} days</button>`).join('')}
          </div>
        </div>

        <div class="grid grid-auto" style="margin-bottom:var(--sp-5)">
          <div>
            <div class="decision-metric-label">Projected total</div>
            <div class="decision-metric-value accent">${esc(money(s.projected_total))}</div>
            <div class="kpi-context">Sum of daily point forecasts</div>
          </div>
          <div>
            <div class="decision-metric-label">Comparable recent</div>
            <div class="decision-metric-value">${esc(money(s.comparable_recent_total))}</div>
            <div class="kpi-context">Last ${data.horizon} days of actuals</div>
          </div>
          <div>
            <div class="decision-metric-label">Expected change</div>
            <div class="decision-metric-value ${changeUp ? 'success' : ''}"
              style="${changeUp ? '' : 'color:var(--danger)'}">${s.expected_change_pct === null ? '—' : pct(s.expected_change_pct, { sign: true })}</div>
            <div class="kpi-context">Versus the comparable window</div>
          </div>
          <div>
            <div class="decision-metric-label">Interval (95%)</div>
            <div class="decision-metric-value" style="font-size:var(--fs-lg)">${esc(money(s.interval_low))} – ${esc(money(s.interval_high))}</div>
            <div class="kpi-context">From backtest residual spread</div>
          </div>
        </div>

        <div class="chart-legend mb-4">
          <span class="legend-key"><span class="legend-swatch" style="background:#282828"></span>Actual</span>
          <span class="legend-key"><span class="legend-swatch legend-swatch--dashed" style="color:#ff6900"></span>Forecast</span>
          <span class="legend-key"><span class="legend-swatch" style="background:#ffdfca;height:8px"></span>95% interval</span>
        </div>
        <div data-chart="forecast"></div>
      </section>

      <section class="grid grid-2 mt-5">
        <div class="card">
          ${sectionHead('Accuracy', 'Measured out-of-sample by rolling-origin backtest')}
          ${Object.keys(metrics).length ? `<div class="stack" style="gap:var(--sp-4)">
            ${metricRow('MAE', money(metrics.mae), 'Mean absolute error — the average daily miss, in revenue.')}
            ${metricRow('RMSE', money(metrics.rmse), 'Root mean squared error — penalises large misses more heavily.')}
            ${metricRow('MAPE', metrics.mape === null || metrics.mape === undefined ? '—' : `${metrics.mape}%`,
              'Mean absolute percentage error — the average miss as a share of actual revenue.')}
            ${metricRow('Backtest folds', String(metrics.folds ?? '—'), `Evaluated over ${num(metrics.test_points || 0)} out-of-sample days.`)}
          </div>` : '<p class="muted">Not enough history for backtesting on this dataset.</p>'}
        </div>

        <div class="card">
          ${sectionHead('Why this prediction?', 'Relative weight of each calendar signal')}
          <div data-chart="drivers"></div>
          <p class="kpi-context mt-3">
            Derived from the magnitude of the fitted ridge coefficients on standardised calendar features.
            This is feature importance — <b>not</b> SHAP values.
          </p>
        </div>
      </section>

      ${(data.candidates || []).length > 1 ? `<section class="card mt-5">
        ${sectionHead('Model selection', 'Every candidate is backtested; the lowest RMSE wins')}
        <div class="table-wrap"><table class="data">
          <thead><tr><th>Model</th><th class="num">MAE</th><th class="num">RMSE</th><th class="num">MAPE</th>
            <th class="num">Folds</th><th>Selected</th></tr></thead>
          <tbody>${data.candidates.map((c) => `<tr>
            <td>${esc(titleCase(c.model))}</td>
            <td class="num">${esc(money(c.mae))}</td>
            <td class="num">${esc(money(c.rmse))}</td>
            <td class="num">${c.mape === null ? '—' : `${c.mape}%`}</td>
            <td class="num">${c.folds}</td>
            <td>${c.model === data.model ? '<span class="badge badge--success">selected</span>' : ''}</td>
          </tr>`).join('')}</tbody>
        </table></div>
      </section>` : ''}

      <section class="card card--warm mt-5">
        ${sectionHead('How to read this forecast', 'Limitations stated plainly')}
        <ul class="stack" style="gap:var(--sp-2)">
          ${(data.notes || []).map((n) => `<li class="row" style="align-items:flex-start;gap:var(--sp-2)">
            <span style="color:var(--accent);line-height:1.4">•</span><span>${esc(n)}</span></li>`).join('')}
          <li class="row" style="align-items:flex-start;gap:var(--sp-2)">
            <span style="color:var(--accent);line-height:1.4">•</span>
            <span>The model sees only historical revenue and the calendar. It cannot know about planned campaigns,
              pricing changes, new launches or one-off deals — factor those in yourself.</span></li>
        </ul>
      </section>`;

    forecastChart(root.querySelector('[data-chart="forecast"]'), data.history || [], data.forecast || [], { height: 320 });
    importanceChart(root.querySelector('[data-chart="drivers"]'), (data.drivers || []).map((d) => ({
      label: d.feature, importance_pct: d.importance_pct,
    })), { emptyText: 'The selected model does not expose feature weights.' });

    root.querySelectorAll('[data-horizon]').forEach((btn) => {
      btn.addEventListener('click', () => {
        horizon = Number(btn.dataset.horizon);
        forecastPage.render(root);
      });
    });
  },
};

function metricRow(label, value, explanation) {
  return `<div>
    <div class="row-between">
      <span style="font-weight:var(--fw-medium)">${esc(label)}</span>
      <b class="tnum">${esc(value)}</b>
    </div>
    <p class="kpi-context">${esc(explanation)}</p>
  </div>`;
}
