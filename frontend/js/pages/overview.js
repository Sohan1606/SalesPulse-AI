/** Overview — the executive answer to: what happened, why, what now. */

import { api } from '../services/api.js';
import { getState, markUpdated, queryParams } from '../services/store.js';
import { deltaArrow, deltaClass, esc, money, num, pct, shortDate } from '../utils/format.js';
import { barChart, donutChart, lineChart } from '../charts/charts.js';
import { drawDecisionFlow, drawSparkle } from '../charts/canvas.js';
import {
  emptyState, errorState, icon, kpiCard, sectionHead, skeletonCard, skeletonKpis,
} from '../components/ui.js';

let teardown = [];

function cleanup() {
  teardown.forEach((fn) => { try { fn(); } catch { /* noop */ } });
  teardown = [];
}

export const overviewPage = {
  title: 'Overview',
  heading: 'Sales Intelligence',
  subtitle: "Understand performance. Predict what's next. Act with confidence.",
  showFilters: true,

  async render(root, ctx) {
    cleanup();
    root.innerHTML = `
      ${skeletonKpis()}
      <div class="grid grid-2 mt-5">
        ${skeletonCard({ height: 300 })}${skeletonCard({ height: 300 })}
      </div>`;

    let overview; let insights;
    try {
      [overview, insights] = await Promise.all([
        api.overview(queryParams()),
        api.insights(queryParams({ limit: 4 })),
      ]);
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    if (!overview.has_data) {
      root.innerHTML = emptyState({
        title: 'No sales data in this period',
        text: 'There are no orders in the selected range or filters. Widen the date range, clear filters, or load a dataset.',
        primary: { label: 'Explore demo data', action: 'load-demo' },
        secondary: { label: 'Upload dataset', action: 'goto-data' },
      });
      return;
    }

    const { kpis, revenue_performance: perf, drivers, breakdowns, funnel, totals } = overview;
    const summary = buildSummary(overview, insights.insights);
    const topInsights = (insights.insights || []).slice(0, 3);

    root.innerHTML = `
      <section aria-label="Key performance indicators">
        <div class="grid grid-4">${kpis.map(kpiCard).join('')}</div>
      </section>

      <section class="grid split-21-1 mt-5" aria-label="Revenue performance">
        <div class="card">
          ${sectionHead('Revenue Performance', `${perf.granularity} · ${shortDate(overview.period.start)} – ${shortDate(overview.period.end)}`,
            `<div class="chart-legend">
              <span class="legend-key"><span class="legend-swatch" style="background:var(--accent)"></span>Current</span>
              <span class="legend-key" style="color:var(--text-subtle)"><span class="legend-swatch legend-swatch--dashed"></span>Previous</span>
            </div>`)}
          <div data-chart="revenue"></div>
        </div>
        <div class="card card--warm">
          ${sectionHead('Performance Summary', 'Generated from this period’s figures')}
          <div class="stack" style="gap:var(--sp-4)">
            <p style="font-size:var(--fs-md);line-height:var(--lh-normal)">${summary.headline}</p>
            ${summary.drivers.length ? `<div>
              <div class="eyebrow mb-4">Main drivers</div>
              <ul class="stack" style="gap:var(--sp-2)">${summary.drivers.map((d) => `<li class="driver-row">
                <span class="driver-name">${esc(d.name)}</span>
                <span class="delta ${deltaClass(d.growth_pct)} nowrap">${deltaArrow(d.growth_pct)} ${d.growth_pct === null ? '—' : `${Math.abs(d.growth_pct).toFixed(1)}%`}</span>
                <b class="tnum driver-value">${esc(money(d.delta))}</b>
              </li>`).join('')}</ul>
            </div>` : ''}
            <div class="answer-block">
              <div class="answer-block-label">What to do</div>
              <div class="action-callout">${esc(summary.action)}</div>
            </div>
          </div>
        </div>
      </section>

      <section class="mt-6" aria-label="What needs your attention">
        <div class="row-between mb-4">
          <div>
            <h2 class="section-title">What needs your attention?</h2>
            <p class="section-sub">Ranked by materiality — computed from this period's data</p>
          </div>
          <button class="btn btn--sm" data-action="goto-insights">View all insights</button>
        </div>
        <div class="grid grid-3">${topInsights.length ? topInsights.map(insightCard).join('')
          : `<div class="card" style="grid-column:1/-1">${emptyState({
              title: 'Nothing needs attention',
              text: 'No signal in this period clears the materiality threshold. Metrics are tracking within their normal range.',
              iconName: 'check',
            })}</div>`}</div>
      </section>

      <section class="mt-6" aria-label="Platform capabilities">
        <div class="triptych">${falconCards(overview, insights.insights)}</div>
      </section>

      <section class="grid grid-2 mt-6" aria-label="Breakdowns">
        <div class="card">
          ${sectionHead('Regional Performance', 'Revenue and period-over-period change')}
          <div data-chart="regions"></div>
        </div>
        <div class="card">
          ${sectionHead('Category Mix', 'Share of revenue this period')}
          <div data-chart="categories"></div>
        </div>
      </section>

      <section class="grid split-12-1 mt-6" aria-label="Funnel and channels">
        <div class="card">
          ${sectionHead('Customer Journey', funnel.bottleneck
            ? `Biggest drop-off at ${funnel.bottleneck}` : 'Derived from transaction behaviour')}
          ${funnelMarkup(funnel)}
        </div>
        <div class="card">
          ${sectionHead('Sales Channels', 'Revenue by channel')}
          <div data-chart="channels"></div>
        </div>
      </section>`;

    // ---- charts
    const points = perf.points || [];
    lineChart(root.querySelector('[data-chart="revenue"]'), [
      { key: 'current', label: 'Current period', color: '#ff6900',
        values: points.map((p) => ({ y: p.current, label: shortDate(p.date) })) },
      { key: 'previous', label: 'Previous period', color: '#b9b3ad', dashed: true,
        values: points.map((p) => ({ y: p.previous, label: shortDate(p.date) })) },
    ], { height: 300, ariaLabel: 'Revenue this period compared with the previous period', xLabels: points.map((p) => shortDate(p.date)) });

    barChart(root.querySelector('[data-chart="regions"]'), breakdowns.region, { ariaLabel: 'Revenue by region' });
    donutChart(root.querySelector('[data-chart="categories"]'), breakdowns.category, { ariaLabel: 'Revenue by category' });
    barChart(root.querySelector('[data-chart="channels"]'), breakdowns.channel, { ariaLabel: 'Revenue by channel', color: '#2c6e9b' });

    // ---- canvases
    const sparkleCanvas = root.querySelector('[data-canvas="sparkle"]');
    if (sparkleCanvas) teardown.push(drawSparkle(sparkleCanvas));
    const flowCanvas = root.querySelector('[data-canvas="flow"]');
    if (flowCanvas) teardown.push(drawDecisionFlow(flowCanvas));
  },

  destroy: cleanup,
};

/* --------------------------------------------------------------- parts */
function buildSummary(overview, insights) {
  const { totals, previous_totals: prev, drivers, period } = overview;
  const change = prev.revenue ? ((totals.revenue - prev.revenue) / Math.abs(prev.revenue)) * 100 : null;
  const regionDrivers = (drivers.region || []).filter((d) => d.delta !== 0).slice(0, 3);
  const segDriver = (drivers.segment || [])[0];

  let headline;
  if (change === null) {
    headline = `Revenue is <b>${money(totals.revenue)}</b> across ${num(totals.orders)} orders. There is no comparable previous period in this dataset.`;
  } else {
    const dir = change >= 0 ? 'increased' : 'decreased';
    const lead = regionDrivers[0];
    const segPart = segDriver && segDriver.growth_pct !== null
      ? ` and the ${esc(segDriver.name)} segment (${segDriver.growth_pct > 0 ? '+' : ''}${segDriver.growth_pct.toFixed(1)}%)` : '';
    headline = `Revenue <b>${dir} ${Math.abs(change).toFixed(1)}%</b> to <b>${money(totals.revenue)}</b> compared with the previous period`
      + (lead ? `, primarily driven by ${esc(lead.name)}${segPart}.` : '.');
  }

  const action = insights?.[0]?.action
    || (change !== null && change < 0
      ? 'Review the weakest region and product lines before the next cycle.'
      : 'Maintain investment in the leading region and confirm supply can support demand.');

  return { headline, drivers: regionDrivers, action };
}

function insightCard(item) {
  return `<article class="insight insight--${esc(item.category)} reveal">
    <div class="row-between">
      <span class="badge badge--${severityBadge(item.severity)}">${esc(item.category)}</span>
      <span class="badge">${esc(item.severity)}</span>
    </div>
    <h3 class="insight-title">${esc(item.title)}</h3>
    <div class="reasoning">
      <div class="reasoning-step">
        <span class="reasoning-tag">Observed</span>
        <p class="reasoning-body">${esc(item.observation)}</p>
      </div>
      <div class="reasoning-step reasoning-step--action">
        <span class="reasoning-tag">Action</span>
        <p class="reasoning-body">${esc(item.action)}</p>
      </div>
    </div>
  </article>`;
}

export function severityBadge(severity) {
  return { high: 'danger', medium: 'warning', info: 'info', low: 'info' }[severity] || 'info';
}

function funnelMarkup(funnel) {
  const stages = funnel.stages || [];
  if (!stages.length) return '<p class="muted">Not enough activity to build a funnel.</p>';
  const top = Math.max(1, stages[0].count);
  return `<div>${stages.map((s) => {
    const isBottleneck = s.stage === funnel.bottleneck;
    const width = Math.max(6, (s.count / top) * 100);
    return `<div class="funnel-stage">
      <div class="row-between">
        <span style="font-weight:var(--fw-medium)">${esc(s.stage)}
          ${isBottleneck ? '<span class="badge badge--danger" style="margin-left:6px">bottleneck</span>' : ''}</span>
        <span class="muted tnum">${num(s.count)} · ${s.step_conversion_pct}%</span>
      </div>
      <div class="funnel-bar-track">
        <div class="funnel-bar ${isBottleneck ? 'funnel-bar--bottleneck' : ''}" style="width:${width.toFixed(1)}%">
          ${s.conversion_from_top_pct}%
        </div>
      </div>
      <span class="kpi-context">${esc(s.definition)}</span>
    </div>`;
  }).join('')}
  <p class="kpi-context mt-3">Stages are behavioural cohorts derived from completed transactions, not CRM pipeline stages.</p></div>`;
}

/** The three Falcon-inspired cards: Visibility → Automation → Decision. */
function falconCards(overview, insights) {
  const { totals, revenue_performance: perf } = overview;
  const anomalyInsight = (insights || []).find((i) => i.category === 'anomaly');
  const topDecision = (insights || [])[0];

  const projectedPct = topDecision ? Math.min(20, topDecision.score / 10).toFixed(1) : '0.0';
  const evidenceCount = topDecision?.evidence?.length || 0;

  return `
  <article class="falcon-card reveal">
    <div>
      <h3>Instant Visibility</h3>
      <p class="falcon-sub">Real-time analytics across your sales operation.</p>
    </div>
    <div class="falcon-visual">
      <div class="eyebrow">Revenue this period</div>
      <div class="timeline-metric">${esc(money(totals.revenue))}</div>
      <div class="muted" style="font-size:var(--fs-sm);margin-top:4px">
        ${num(totals.orders)} orders · ${num(totals.customers)} customers
      </div>
      <div class="timeline-track">
        <div class="timeline-line"></div>
        <div class="timeline-nodes">
          ${['Start', 'Active', 'Peak', 'Complete'].map((label, i) => `
            <div class="timeline-node ${i === 2 ? 'timeline-node--active' : ''}">
              <span class="timeline-label">${label}</span>
            </div>`).join('')}
        </div>
      </div>
    </div>
  </article>

  <article class="falcon-card reveal">
    <div>
      <h3>Autonomous Workflows</h3>
      <p class="falcon-sub">Turn detected signals into standing rules.</p>
    </div>
    <div class="falcon-visual">
      <div class="automate-panel">
        <div class="automate-row">
          <canvas class="sparkle-canvas" data-canvas="sparkle" aria-hidden="true"></canvas>
          <span class="automate-q">How can I help you automate?</span>
        </div>
        <p class="automate-rule">When a sales anomaly is detected, raise an alert and notify the regional sales lead.</p>
        <button class="btn btn--primary btn--sm" data-action="goto-assistant">
          ${icon('spark', { size: 14 })} Automate
        </button>
      </div>
      <svg class="cursor-hint" viewBox="0 0 15 20" fill="#282828" aria-hidden="true">
        <path d="M0 0l14 8.5-6 1.3L4.6 16z"/>
      </svg>
    </div>
    <p class="kpi-context">${anomalyInsight
      ? esc(`Live example: ${anomalyInsight.title}`)
      : 'No anomalies detected in the current period.'}</p>
  </article>

  <article class="falcon-card reveal">
    <div>
      <h3>Faster Decisions</h3>
      <p class="falcon-sub">Converging evidence into one recommended action.</p>
    </div>
    <div class="falcon-visual">
      <canvas class="decision-flow-canvas" data-canvas="flow"
        aria-label="Five evidence streams converging into a single optimised decision"></canvas>
      <div class="flow-tags mt-3">
        <div class="flow-tag"><span class="muted">Action</span><b>Approve</b></div>
        <div class="flow-tag"><span class="muted">Supporting signals</span><b>${evidenceCount}</b></div>
        <div class="flow-tag"><span class="muted">Modelled upside</span><b style="color:var(--accent)">+${projectedPct}%</b></div>
      </div>
    </div>
    <button class="btn btn--sm" data-action="goto-decisions">Open Decision Center</button>
  </article>`;
}
