/** Sales Analytics — a filterable analytics workspace. */

import { api } from '../services/api.js';
import { markUpdated, queryParams } from '../services/store.js';
import { deltaArrow, deltaClass, esc, money, num, pct, shortDate } from '../utils/format.js';
import { barChart, donutChart, lineChart } from '../charts/charts.js';
import { emptyState, errorState, sectionHead, skeletonCard, skeletonKpis } from '../components/ui.js';

const METRICS = [
  { key: 'revenue', label: 'Revenue', format: money },
  { key: 'orders', label: 'Orders', format: (v) => num(v, { compact: true }) },
  { key: 'units', label: 'Units Sold', format: (v) => num(v, { compact: true }) },
  { key: 'aov', label: 'Avg Order Value', format: money },
  { key: 'profit', label: 'Gross Profit', format: money },
  { key: 'margin_pct', label: 'Margin', format: (v) => pct(v) },
  { key: 'growth_pct', label: 'Growth', format: (v) => pct(v, { sign: true }) },
];

export const analyticsPage = {
  title: 'Sales Analytics',
  heading: 'Sales Analytics',
  subtitle: 'Slice revenue, orders and margin across every dimension.',
  showFilters: true,

  async render(root) {
    root.innerHTML = `${skeletonKpis(4)}<div class="mt-5">${skeletonCard({ height: 300 })}</div>`;

    let data;
    try {
      data = await api.sales(queryParams());
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    if (!data.has_data) {
      root.innerHTML = emptyState({
        title: 'No orders match these filters',
        text: 'Nothing was found for the selected period and filters. Try widening the date range or clearing filters.',
        primary: { label: 'Clear filters', action: 'clear-filters' },
        secondary: { label: 'Explore demo data', action: 'load-demo' },
      });
      return;
    }

    const m = data.metrics;
    const hasProfit = Number(m.profit) !== 0 || Number(m.margin_pct) !== 0;
    const tiles = METRICS.filter((t) => hasProfit || !['profit', 'margin_pct'].includes(t.key));

    root.innerHTML = `
      <section class="grid grid-auto" aria-label="Sales metrics">
        ${tiles.map((t) => `<div class="card card--pad-sm reveal">
          <div class="kpi-label">${esc(t.label)}</div>
          <div style="font-size:var(--fs-xl);font-weight:var(--fw-semibold);letter-spacing:-0.02em"
            class="tnum">${esc(t.format(m[t.key]))}</div>
        </div>`).join('')}
      </section>

      <section class="card mt-5" aria-label="Revenue trend">
        ${sectionHead('Revenue Trend', `${data.granularity} · ${shortDate(data.period.start)} – ${shortDate(data.period.end)}`)}
        <div data-chart="trend"></div>
      </section>

      <section class="grid grid-2 mt-5">
        <div class="card">
          ${sectionHead('Category Performance', 'Revenue and growth by category')}
          <div data-chart="category"></div>
        </div>
        <div class="card">
          ${sectionHead('Regional Performance', 'Revenue and growth by region')}
          <div data-chart="region"></div>
        </div>
      </section>

      <section class="grid grid-2 mt-5">
        <div class="card">
          ${sectionHead('Sales Channel', 'Contribution by channel')}
          <div data-chart="channel"></div>
        </div>
        <div class="card">
          ${sectionHead('Customer Segment', 'Revenue split by segment')}
          <div data-chart="segment"></div>
        </div>
      </section>

      <section class="card card--flush mt-5" aria-label="Product contribution">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Product Contribution', 'Top products in this period')}
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr>
              <th>Product</th><th class="num">Revenue</th><th class="num">Share</th>
              <th class="num">Orders</th><th class="num">Units</th>
              <th class="num">AOV</th>${hasProfit ? '<th class="num">Margin</th>' : ''}<th class="num">Growth</th>
            </tr></thead>
            <tbody>${(data.by_product || []).map((p) => `<tr>
              <td>${esc(p.name)}</td>
              <td class="num">${esc(money(p.revenue))}</td>
              <td class="num">${p.share_pct}%</td>
              <td class="num">${num(p.orders)}</td>
              <td class="num">${num(p.units)}</td>
              <td class="num">${esc(money(p.aov))}</td>
              ${hasProfit ? `<td class="num">${p.margin_pct === null ? '—' : `${p.margin_pct}%`}</td>` : ''}
              <td class="num"><span class="delta ${deltaClass(p.growth_pct)}">${p.growth_pct === null ? '—'
                : `${deltaArrow(p.growth_pct)} ${Math.abs(p.growth_pct).toFixed(1)}%`}</span></td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>

      <section class="card card--flush mt-5" aria-label="Country performance">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Top Countries', 'Revenue by country')}
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr><th>Country</th><th class="num">Revenue</th><th class="num">Share</th>
              <th class="num">Orders</th><th class="num">Customers</th><th class="num">Growth</th></tr></thead>
            <tbody>${(data.by_country || []).map((c) => `<tr>
              <td>${esc(c.name)}</td>
              <td class="num">${esc(money(c.revenue))}</td>
              <td class="num">${c.share_pct}%</td>
              <td class="num">${num(c.orders)}</td>
              <td class="num">${num(c.customers)}</td>
              <td class="num"><span class="delta ${deltaClass(c.growth_pct)}">${c.growth_pct === null ? '—'
                : `${deltaArrow(c.growth_pct)} ${Math.abs(c.growth_pct).toFixed(1)}%`}</span></td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>`;

    const trend = data.trend || [];
    lineChart(root.querySelector('[data-chart="trend"]'), [{
      key: 'revenue', label: 'Revenue', color: '#ff6900',
      values: trend.map((p) => ({ y: p.value, label: shortDate(p.date) })),
    }], { height: 290, xLabels: trend.map((p) => shortDate(p.date)), ariaLabel: 'Revenue over time' });

    barChart(root.querySelector('[data-chart="category"]'), data.by_category, { ariaLabel: 'Revenue by category' });
    barChart(root.querySelector('[data-chart="region"]'), data.by_region, { ariaLabel: 'Revenue by region' });
    donutChart(root.querySelector('[data-chart="channel"]'), data.by_channel, { ariaLabel: 'Revenue by channel' });
    donutChart(root.querySelector('[data-chart="segment"]'), data.by_segment, { ariaLabel: 'Revenue by segment' });
  },
};
