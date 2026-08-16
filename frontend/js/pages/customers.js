/** Customer intelligence. */

import { api } from '../services/api.js';
import { markUpdated, queryParams } from '../services/store.js';
import { deltaArrow, deltaClass, esc, money, num, pct } from '../utils/format.js';
import { barChart, donutChart, lineChart } from '../charts/charts.js';
import { emptyState, errorState, sectionHead, skeletonCard, skeletonKpis } from '../components/ui.js';

const QUADRANT_COLORS = {
  Champions: '#4d8c35',
  'High value, low frequency': '#ff6900',
  'Loyal, low spend': '#2c6e9b',
  Developing: '#9a9a9a',
};

export const customersPage = {
  title: 'Customers',
  heading: 'Customer Intelligence',
  subtitle: 'Who buys, how often, and where the value is concentrated.',
  showFilters: true,

  async render(root) {
    root.innerHTML = `${skeletonKpis(4)}<div class="mt-5">${skeletonCard({ height: 280 })}</div>`;

    let data;
    try {
      data = await api.customers(queryParams());
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    const m = data.metrics || {};
    if (!data.has_data || !m.active_customers) {
      root.innerHTML = emptyState({
        title: 'No customer activity',
        text: 'No customers were active in the selected period. Adjust the filters or load a dataset.',
        primary: { label: 'Clear filters', action: 'clear-filters' },
        secondary: { label: 'Explore demo data', action: 'load-demo' },
      });
      return;
    }

    const tiles = [
      ['Total customers', num(m.total_customers), 'All time in this dataset'],
      ['Active customers', num(m.active_customers), 'Ordered in this period'],
      ['New customers', num(m.new_customers), 'First-ever order in this period'],
      ['Returning', num(m.returning_customers), 'Ordered before this period'],
      ['Avg customer value', money(m.avg_customer_value), `Median ${money(m.median_customer_value)}`],
      ['Repeat rate', pct(m.repeat_rate_pct), 'More than one order'],
      ['Retention', m.retention_pct === null ? '—' : pct(m.retention_pct), 'Also active last period'],
      ['Orders / customer', (m.avg_orders_per_customer ?? 0).toFixed(2), 'Average in this period'],
    ];

    const opportunities = data.opportunities || [];
    const quadrantCounts = opportunities.reduce((acc, o) => {
      acc[o.quadrant] = (acc[o.quadrant] || 0) + 1;
      return acc;
    }, {});

    root.innerHTML = `
      <section class="grid grid-auto" aria-label="Customer metrics">
        ${tiles.map(([label, value, hint]) => `<div class="card card--pad-sm reveal">
          <div class="kpi-label">${esc(label)}</div>
          <div class="tnum" style="font-size:var(--fs-xl);font-weight:var(--fw-semibold);letter-spacing:-0.02em">${esc(value)}</div>
          <div class="kpi-context">${esc(hint)}</div>
        </div>`).join('')}
      </section>

      <section class="grid grid-2 mt-5">
        <div class="card">
          ${sectionHead('Customer Growth', 'New and cumulative customers by month')}
          <div data-chart="growth"></div>
        </div>
        <div class="card">
          ${sectionHead('Revenue by Segment', 'Contribution in this period')}
          <div data-chart="segments"></div>
        </div>
      </section>

      <section class="card mt-5" aria-label="Segment detail">
        ${sectionHead('Segment Performance', 'Value and behaviour per segment')}
        <div class="table-wrap">
          <table class="data">
            <thead><tr>
              <th>Segment</th><th class="num">Revenue</th><th class="num">Share</th>
              <th class="num">Customers</th><th class="num">New</th><th class="num">Orders</th>
              <th class="num">AOV</th><th class="num">Value / customer</th><th class="num">Growth</th>
            </tr></thead>
            <tbody>${(data.segments || []).map((s) => `<tr>
              <td>${esc(s.name)}</td>
              <td class="num">${esc(money(s.revenue))}</td>
              <td class="num">${s.share_pct}%</td>
              <td class="num">${num(s.customers)}</td>
              <td class="num">${num(s.new_customers ?? 0)}</td>
              <td class="num">${num(s.orders)}</td>
              <td class="num">${esc(money(s.aov))}</td>
              <td class="num">${esc(money(s.avg_customer_value ?? 0))}</td>
              <td class="num"><span class="delta ${deltaClass(s.growth_pct)}">${s.growth_pct === null ? '—'
                : `${deltaArrow(s.growth_pct)} ${Math.abs(s.growth_pct).toFixed(1)}%`}</span></td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>

      <section class="card mt-5" aria-label="Customer opportunity map">
        ${sectionHead('Customer Opportunity Map',
          `Value vs frequency quadrants · thresholds: top-quartile value ${money(data.thresholds?.value_p75 || 0)}, ${(data.thresholds?.frequency_p60 || 0).toFixed(0)}+ orders`)}
        <div class="quadrant-legend mb-4">
          ${Object.entries(QUADRANT_COLORS).map(([name, color]) => `<span class="quadrant-key">
            <span class="quadrant-swatch" style="background:${color}"></span>${esc(name)}
            <b class="tnum">${quadrantCounts[name] || 0}</b></span>`).join('')}
        </div>
        <div data-chart="opportunity"></div>
      </section>

      <section class="card card--flush mt-5" aria-label="Top customers">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Highest Value Accounts', 'Ranked by revenue in this period')}
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr><th>Customer</th><th>Segment</th><th class="num">Revenue</th>
              <th class="num">Orders</th><th class="num">AOV</th></tr></thead>
            <tbody>${(data.top_customers || []).map((c) => `<tr>
              <td class="mono">${esc(c.customer_id)}</td>
              <td>${esc(c.segment)}</td>
              <td class="num">${esc(money(c.revenue))}</td>
              <td class="num">${num(c.orders)}</td>
              <td class="num">${esc(money(c.aov))}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>`;

    const growth = data.growth || [];
    lineChart(root.querySelector('[data-chart="growth"]'), [
      { key: 'new', label: 'New customers', color: '#ff6900', values: growth.map((g) => ({ y: g.new_customers, label: g.month })) },
      { key: 'active', label: 'Active customers', color: '#2c6e9b', values: growth.map((g) => ({ y: g.active_customers, label: g.month })) },
    ], { height: 250, yFormat: (v) => num(v, { compact: true }), xLabels: growth.map((g) => g.month), ariaLabel: 'Customer growth by month' });

    donutChart(root.querySelector('[data-chart="segments"]'), data.segments, { ariaLabel: 'Revenue by customer segment' });
    renderOpportunityMap(root.querySelector('[data-chart="opportunity"]'), opportunities);
  },
};

/** Value (x) vs order frequency (y) scatter with quadrant colouring. */
function renderOpportunityMap(host, opportunities) {
  if (!host) return;
  if (!opportunities.length) {
    host.innerHTML = '<p class="muted">Not enough customers in this period to build the map.</p>';
    return;
  }
  const W = 900; const H = 320;
  const padL = 62; const padR = 20; const padT = 18; const padB = 42;
  const innerW = W - padL - padR; const innerH = H - padT - padB;

  const maxRevenue = Math.max(...opportunities.map((o) => o.revenue));
  const maxOrders = Math.max(...opportunities.map((o) => o.orders), 2);
  const xAt = (v) => padL + (v / maxRevenue) * innerW;
  const yAt = (v) => padT + innerH - (v / maxOrders) * innerH;

  const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => {
    const y = padT + innerH - f * innerH;
    const x = padL + f * innerW;
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${padL + innerW}" y2="${y.toFixed(1)}" stroke="#e6e2de"/>
      <text x="${padL - 8}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="#9a9a9a">${Math.round(f * maxOrders)}</text>
      <text x="${x.toFixed(1)}" y="${H - 14}" text-anchor="middle" font-size="10" fill="#9a9a9a">${money(f * maxRevenue)}</text>`;
  }).join('');

  const dots = opportunities.map((o) => `<circle cx="${xAt(o.revenue).toFixed(1)}" cy="${yAt(o.orders).toFixed(1)}"
    r="4.5" fill="${QUADRANT_COLORS[o.quadrant] || '#9a9a9a'}" fill-opacity="0.62"
    stroke="${QUADRANT_COLORS[o.quadrant] || '#9a9a9a'}" stroke-width="1">
    <title>${esc(o.customer_id)} (${esc(o.segment)})
Revenue: ${money(o.revenue)}
Orders: ${o.orders}
${o.quadrant}</title></circle>`).join('');

  host.innerHTML = `<div class="chart-host" style="height:${H}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="img"
      aria-label="Customer value versus order frequency" focusable="false">
      ${grid}${dots}
      <text x="${(padL + innerW / 2).toFixed(1)}" y="${H - 2}" text-anchor="middle" font-size="10" fill="#9a9a9a">Customer revenue →</text>
    </svg></div>`;
}
