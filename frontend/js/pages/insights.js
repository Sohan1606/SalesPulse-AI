/** AI Insights — Observation → Interpretation → Recommended Action. */

import { api } from '../services/api.js';
import { markUpdated, queryParams } from '../services/store.js';
import { esc, money, num, shortDate } from '../utils/format.js';
import { anomalyChart } from '../charts/charts.js';
import { emptyState, errorState, icon, sectionHead, skeletonCard } from '../components/ui.js';
import { severityBadge } from './overview.js';

let filterCategory = 'all';

export const insightsPage = {
  title: 'AI Insights',
  heading: 'What needs your attention?',
  subtitle: 'Every insight is computed from your data, with the evidence attached.',
  showFilters: true,

  async render(root) {
    root.innerHTML = `<div class="grid grid-2">${skeletonCard({ height: 180 })}${skeletonCard({ height: 180 })}</div>`;

    let data; let anomalies;
    try {
      [data, anomalies] = await Promise.all([
        api.insights(queryParams({ limit: 14 })),
        api.anomalies({ dataset_id: queryParams().dataset_id, freq: 'D', window: 180 }),
      ]);
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    const items = data.insights || [];
    if (!items.length) {
      root.innerHTML = emptyState({
        title: 'Nothing needs your attention',
        text: 'No signal in this period clears the materiality threshold. That is a good result — metrics are tracking within their normal range.',
        iconName: 'check',
        primary: { label: 'View analytics', action: 'goto-sales' },
      });
      return;
    }

    const counts = data.counts || {};
    const visible = filterCategory === 'all' ? items : items.filter((i) => i.category === filterCategory);

    root.innerHTML = `
      <div class="row-between mb-4 wrap">
        <div class="segmented" role="group" aria-label="Filter insights by category">
          ${[['all', `All ${items.length}`], ['risk', `Risks ${counts.risk || 0}`],
             ['opportunity', `Opportunities ${counts.opportunity || 0}`],
             ['anomaly', `Anomalies ${counts.anomaly || 0}`],
             ['recommendation', `Recommendations ${counts.recommendation || 0}`]]
            .map(([key, label]) => `<button type="button" data-category="${key}"
              aria-pressed="${filterCategory === key}">${esc(label)}</button>`).join('')}
        </div>
        <span class="muted" style="font-size:var(--fs-sm)">
          Engine: <b>${esc(data.engine)}</b> · ${esc(shortDate(data.period.start))} – ${esc(shortDate(data.period.end))}
        </span>
      </div>

      <section class="grid grid-2" aria-label="Insights" data-insights>
        ${visible.map(insightCard).join('') || `<div class="card" style="grid-column:1/-1">
          ${emptyState({ title: 'No insights in this category', text: 'Switch to another category to see what was found.', iconName: 'filter' })}</div>`}
      </section>

      <section class="card mt-6" aria-label="Anomaly detection">
        ${sectionHead('Anomaly Detection',
          anomalies.available
            ? `${anomalies.summary.total} anomalies across ${anomalies.summary.periods_analysed} ${anomalies.granularity} periods · ${anomalies.summary.confirmed_by_both} confirmed by both methods`
            : 'Not enough history for anomaly detection')}
        ${anomalies.available ? `
          <div data-chart="anomalies"></div>
          <div class="grid grid-2 mt-5">
            ${(anomalies.methods || []).map((m) => `<div class="card card--warm card--pad-sm">
              <b>${esc(m.name)}</b>
              <p class="kpi-context mt-2">${esc(m.detail)}</p>
            </div>`).join('')}
          </div>
          ${(anomalies.anomalies || []).length ? `<div class="table-wrap mt-5"><table class="data">
            <thead><tr><th>Date</th><th>Direction</th><th class="num">Actual</th><th class="num">Expected</th>
              <th class="num">Deviation</th><th class="num">Z-score</th><th>Severity</th><th>Detected by</th></tr></thead>
            <tbody>${anomalies.anomalies.slice(0, 12).map((a) => `<tr>
              <td>${esc(shortDate(a.date))}</td>
              <td>${a.direction === 'spike' ? '↑ spike' : '↓ drop'}</td>
              <td class="num">${esc(money(a.value))}</td>
              <td class="num">${a.expected === null ? '—' : esc(money(a.expected))}</td>
              <td class="num">${a.deviation_pct === null ? '—' : `${a.deviation_pct > 0 ? '+' : ''}${a.deviation_pct}%`}</td>
              <td class="num">${a.z_score === null ? '—' : a.z_score}</td>
              <td><span class="badge badge--${severityBadge(a.severity)}">${esc(a.severity)}</span></td>
              <td class="mono" style="font-size:11px">${esc((a.methods || []).join(', '))}</td>
            </tr>`).join('')}</tbody></table></div>` : ''}
        ` : `<p class="muted">${esc(anomalies.note || 'Not enough periods to run detection.')}</p>`}
      </section>`;

    if (anomalies.available) {
      anomalyChart(root.querySelector('[data-chart="anomalies"]'), anomalies.points, anomalies.anomalies, { height: 270 });
    }

    root.querySelectorAll('[data-category]').forEach((btn) => {
      btn.addEventListener('click', () => {
        filterCategory = btn.dataset.category;
        insightsPage.render(root);
      });
    });
  },
};

function insightCard(item) {
  return `<article class="insight insight--${esc(item.category)} reveal">
    <div class="row-between wrap">
      <div class="row" style="gap:var(--sp-2)">
        <span class="badge badge--${severityBadge(item.severity)}">${esc(item.category)}</span>
        <span class="badge">${esc(item.severity)} severity</span>
        <span class="badge">${esc(item.confidence)} confidence</span>
      </div>
      <span class="subtle mono" style="font-size:11px">#${item.rank}</span>
    </div>

    <h3 class="insight-title">${esc(item.title)}</h3>

    <div class="reasoning">
      <div class="reasoning-step">
        <span class="reasoning-tag">Observed</span>
        <p class="reasoning-body">${esc(item.observation)}</p>
      </div>
      <div class="reasoning-connector"></div>
      <div class="reasoning-step">
        <span class="reasoning-tag">Why</span>
        <p class="reasoning-body">${esc(item.interpretation)}</p>
      </div>
      <div class="reasoning-connector"></div>
      <div class="reasoning-step reasoning-step--action">
        <span class="reasoning-tag">Action</span>
        <p class="reasoning-body">${esc(item.action)}</p>
      </div>
    </div>

    ${(item.evidence || []).length ? `<div class="evidence-grid">
      ${item.evidence.map((e) => `<div class="evidence-item">
        <div class="evidence-label">${esc(e.label)}</div>
        <div class="evidence-value">${esc(e.value)}</div>
      </div>`).join('')}
    </div>` : ''}

    <p class="kpi-context">Basis: ${esc(item.basis)}</p>
  </article>`;
}
