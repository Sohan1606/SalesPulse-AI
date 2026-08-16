/** Model / MLOps — registry, evaluation, explainability and system health. */

import { api } from '../services/api.js';
import { getState, markUpdated } from '../services/store.js';
import { duration, esc, money, num, relativeTime, titleCase } from '../utils/format.js';
import { importanceChart } from '../charts/charts.js';
import { emptyState, errorState, icon, sectionHead, skeletonCard, statusDot, toast } from '../components/ui.js';

const TASK_BADGE = { classification: 'info', regression: 'accent', forecasting: 'warning' };

export const mlopsPage = {
  title: 'Model / MLOps',
  heading: 'Models & MLOps',
  subtitle: 'Every metric here comes from a real evaluation on held-out data.',

  async render(root, ctx) {
    root.innerHTML = `
      <div class="card"><div class="thinking">
        <span class="thinking-dots"><i></i><i></i><i></i></span>
        <span>Training and evaluating models on the active dataset…</span>
      </div>
      <p class="kpi-context mt-3">Models are cached per data version, so this only runs when the data changes.</p>
      </div>
      <div class="mt-5">${skeletonCard({ height: 200 })}</div>`;

    let metrics; let status; let monitoring;
    try {
      [metrics, status, monitoring] = await Promise.all([
        api.modelMetrics({ dataset_id: getState().datasetId || undefined }),
        api.modelStatus({ dataset_id: getState().datasetId || undefined }),
        api.monitoring(),
      ]);
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    const models = metrics.models || [];
    if (!models.length) {
      root.innerHTML = emptyState({
        title: 'No models could be trained',
        text: 'This dataset does not have enough rows or variation to fit a model. At least 120 orders are needed.',
        primary: { label: 'Explore demo data', action: 'load-demo' },
      });
      return;
    }

    root.innerHTML = `
      <section class="card">
        ${sectionHead('MLOps pipeline', `Data version ${esc(metrics.data_version)} · trained in ${duration(metrics.training_seconds)}`,
          '<button class="btn btn--sm" data-retrain>Retrain models</button>')}
        <div class="pipeline">
          ${(status.pipeline || []).map((s) => `<div class="pipeline-step pipeline-step--${esc(s.status)}">
            <div class="row" style="gap:var(--sp-2)">${statusDot(s.status)}<span class="pipeline-name">${esc(s.stage)}</span></div>
            <span class="pipeline-value">${esc(s.value)}</span>
          </div>`).join('')}
        </div>
      </section>

      <section class="grid grid-3 mt-5" aria-label="Trained models">
        ${models.map(modelCard).join('')}
      </section>

      <section class="grid grid-2 mt-5">
        ${models.filter((m) => (m.feature_importance || []).length).slice(0, 2).map((m) => `
          <div class="card">
            ${sectionHead(`Why this prediction? — ${esc(m.name)}`, 'Permutation feature importance on held-out data')}
            <div data-importance="${esc(m.id)}"></div>
            <p class="kpi-context mt-3">
              Each feature is randomly shuffled and the resulting drop in score is measured. Larger drop = more
              important. This is <b>feature importance, not SHAP</b> — no per-prediction attributions are claimed.
            </p>
          </div>`).join('')}
      </section>

      <section class="card mt-5">
        ${sectionHead('Metric glossary', 'What each number actually means')}
        <div class="grid grid-2" style="gap:var(--sp-4)">
          ${Object.entries(metrics.glossary || {}).map(([key, text]) => `<div>
            <b class="mono">${esc(key)}</b>
            <p class="muted" style="font-size:var(--fs-sm);margin-top:2px">${esc(text)}</p>
          </div>`).join('')}
        </div>
        <div class="card card--warm mt-5">
          <b>Evaluation methodology</b>
          <p class="mt-2" style="font-size:var(--fs-sm)">${esc(metrics.evaluation_note)}</p>
          <p class="mt-2" style="font-size:var(--fs-sm)">${esc(metrics.explainability_note)}</p>
        </div>
      </section>

      <section class="card mt-5">
        ${sectionHead('System health', `Uptime ${duration(monitoring.uptime_seconds)}`)}
        <div class="grid grid-4">
          ${healthTile('API', monitoring.api.error_rate < 0.05 ? 'healthy' : 'degraded',
            `${monitoring.api.requests} requests · avg ${monitoring.api.avg_response_ms}ms`)}
          ${healthTile('Database', monitoring.database.status,
            `${esc(monitoring.database.engine)} · ${monitoring.database.latency_ms ?? '—'}ms`)}
          ${healthTile('Analytics engine', monitoring.analytics.status, monitoring.analytics.detail || '')}
          ${healthTile('ML models', status.models_trained ? 'ready' : 'idle',
            `${status.registry_entries} registry entries`)}
        </div>
        <div class="grid grid-4 mt-5">
          ${[['Requests observed', num(monitoring.api.requests)],
             ['Avg response', `${monitoring.api.avg_response_ms} ms`],
             ['p95 response', `${monitoring.api.p95_response_ms} ms`],
             ['Error rate', `${(monitoring.api.error_rate * 100).toFixed(2)}%`]]
            .map(([l, v]) => `<div><div class="decision-metric-label">${esc(l)}</div>
              <div class="tnum" style="font-size:var(--fs-lg);font-weight:var(--fw-semibold)">${esc(v)}</div></div>`).join('')}
        </div>
        <p class="kpi-context mt-4">
          Metrics are collected in-process over the last 500 requests. In a cloud deployment these would be
          exported to Prometheus or CloudWatch — see the monitoring section of the README.
        </p>
      </section>

      <section class="card card--flush mt-5">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Model registry', 'Every training run recorded against its data version')}
        </div>
        <div class="table-wrap"><table class="data">
          <thead><tr><th>Model</th><th>Task</th><th>Algorithm</th><th>Version</th>
            <th>Data version</th><th class="num">Train rows</th><th class="num">Test rows</th><th>Status</th></tr></thead>
          <tbody>${models.map((m) => `<tr>
            <td><b>${esc(m.name)}</b></td>
            <td><span class="badge badge--${TASK_BADGE[m.task] || 'info'}">${esc(m.task)}</span></td>
            <td class="mono" style="font-size:11px">${esc(m.algorithm)}</td>
            <td>${esc(m.version)}</td>
            <td class="mono" style="font-size:11px">${esc(metrics.data_version)}</td>
            <td class="num">${num(m.train_rows)}</td>
            <td class="num">${num(m.test_rows)}</td>
            <td><div class="row" style="gap:6px">${statusDot(m.status)}${esc(m.status)}</div></td>
          </tr>`).join('')}</tbody>
        </table></div>
      </section>`;

    models.filter((m) => (m.feature_importance || []).length).slice(0, 2).forEach((m) => {
      const host = root.querySelector(`[data-importance="${m.id}"]`);
      if (host) importanceChart(host, m.feature_importance);
    });

    const retrainBtn = root.querySelector('[data-retrain]');
    retrainBtn?.addEventListener('click', async () => {
      retrainBtn.disabled = true;
      retrainBtn.innerHTML = `${icon('refresh', { size: 14, cls: 'spin' })} Retraining…`;
      try {
        const result = await api.retrain({ dataset_id: getState().datasetId || undefined });
        toast(`Retrained ${result.models} models in ${duration(result.training_seconds)}.`, { type: 'success' });
        mlopsPage.render(root, ctx);
      } catch (error) {
        toast(error.detail || 'Retraining failed.', { type: 'error' });
        retrainBtn.disabled = false;
        retrainBtn.textContent = 'Retrain models';
      }
    });
  },
};

function modelCard(m) {
  const metrics = m.metrics || {};
  const primary = m.task === 'classification'
    ? [['Accuracy', fmtPct(metrics.accuracy)], ['Precision', fmtPct(metrics.precision)],
       ['Recall', fmtPct(metrics.recall)], ['F1', fmtPct(metrics.f1)]]
    : m.task === 'regression'
      ? [['MAE', money(metrics.mae)], ['RMSE', money(metrics.rmse)],
         ['R²', metrics.r2 === undefined ? '—' : Number(metrics.r2).toFixed(3)], ['MAPE', metrics.mape ? `${metrics.mape}%` : '—']]
      : [['MAE', money(metrics.mae)], ['RMSE', money(metrics.rmse)],
         ['MAPE', metrics.mape ? `${metrics.mape}%` : '—'], ['Folds', String(metrics.folds ?? '—')]];

  return `<article class="card reveal">
    <div class="card-head card-head--tight">
      <div>
        <h3 class="section-title">${esc(m.name)}</h3>
        <p class="section-sub mono" style="font-size:11px">${esc(m.algorithm)} · v${esc(m.version)}</p>
      </div>
      <div class="row" style="gap:6px">${statusDot(m.status)}<span class="badge badge--${TASK_BADGE[m.task] || 'info'}">${esc(m.task)}</span></div>
    </div>

    <div class="grid grid-2" style="gap:var(--sp-3)">
      ${primary.map(([label, value]) => `<div>
        <div class="decision-metric-label">${esc(label)}</div>
        <div class="tnum" style="font-size:var(--fs-xl);font-weight:var(--fw-semibold);letter-spacing:-0.02em">${esc(value)}</div>
      </div>`).join('')}
    </div>

    <div class="mt-4">
      <div class="eyebrow mb-4">Target</div>
      <p style="font-size:var(--fs-sm)">${esc(m.target_definition || '—')}</p>
    </div>

    <div class="mt-4">
      <div class="eyebrow mb-4">Notes</div>
      <ul class="stack" style="gap:var(--sp-2)">
        ${(Array.isArray(m.notes) ? m.notes : [m.notes]).filter(Boolean).map((n) => `<li class="row" style="align-items:flex-start;gap:6px">
          <span style="color:var(--accent)">•</span><span style="font-size:var(--fs-sm)">${esc(n)}</span></li>`).join('')}
      </ul>
    </div>

    <p class="kpi-context mt-4">${num(m.train_rows)} train / ${num(m.test_rows)} test rows</p>
  </article>`;
}

function fmtPct(v) {
  return v === undefined || v === null ? '—' : `${(Number(v) * 100).toFixed(1)}%`;
}

function healthTile(name, status, detail) {
  return `<div class="health-tile">
    ${statusDot(status)}
    <div class="flex-1">
      <div class="health-name">${esc(name)}</div>
      <div class="health-detail">${esc(detail)}</div>
    </div>
  </div>`;
}
