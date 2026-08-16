/** Product performance + opportunity matrix. */

import { api } from '../services/api.js';
import { markUpdated, queryParams } from '../services/store.js';
import { deltaArrow, deltaClass, esc, money, num, pct } from '../utils/format.js';
import { barChart, scatterChart } from '../charts/charts.js';
import { emptyState, errorState, sectionHead, skeletonCard } from '../components/ui.js';

const QUADRANTS = [
  { name: 'Stars', color: '#4d8c35', meaning: 'High revenue, high growth — protect and scale.' },
  { name: 'Growth Opportunities', color: '#ff6900', meaning: 'Small but accelerating — invest here.' },
  { name: 'Cash Cows', color: '#2c6e9b', meaning: 'High revenue, slowing — harvest and defend.' },
  { name: 'Underperformers', color: '#c0392b', meaning: 'Low revenue, declining — fix or retire.' },
];

export const productsPage = {
  title: 'Products',
  heading: 'Product Performance',
  subtitle: 'What sells, what is accelerating, and where to place your next bet.',
  showFilters: true,

  async render(root) {
    root.innerHTML = `${skeletonCard({ height: 320 })}<div class="mt-5">${skeletonCard({ height: 260 })}</div>`;

    let data;
    try {
      data = await api.products(queryParams());
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    if (!data.has_data || !(data.products || []).length) {
      root.innerHTML = emptyState({
        title: 'No product data',
        text: 'No products were sold in the selected period. Adjust the filters or load a dataset.',
        primary: { label: 'Clear filters', action: 'clear-filters' },
        secondary: { label: 'Explore demo data', action: 'load-demo' },
      });
      return;
    }

    const matrix = data.matrix || [];
    const counts = matrix.reduce((acc, m) => { acc[m.quadrant] = (acc[m.quadrant] || 0) + 1; return acc; }, {});
    const hasMargin = (data.products || []).some((p) => p.margin_pct !== null);

    root.innerHTML = `
      <section class="grid grid-2">
        <div class="card">
          ${sectionHead('Top Products', 'By revenue in this period')}
          <div data-chart="top"></div>
        </div>
        <div class="card">
          ${sectionHead('Category Performance', 'Revenue and growth by category')}
          <div data-chart="categories"></div>
        </div>
      </section>

      <section class="card mt-5" aria-label="Product opportunity matrix">
        ${sectionHead('Product Opportunity Matrix',
          `Revenue vs growth · quadrant splits at the medians (${money(data.thresholds?.revenue_median || 0)} revenue, ${(data.thresholds?.growth_median ?? 0).toFixed(1)}% growth)`)}
        <div class="quadrant-legend mb-4">
          ${QUADRANTS.map((q) => `<span class="quadrant-key" title="${esc(q.meaning)}">
            <span class="quadrant-swatch" style="background:${q.color}"></span>${esc(q.name)}
            <b class="tnum">${counts[q.name] || 0}</b></span>`).join('')}
        </div>
        <div data-chart="matrix"></div>
        <p class="kpi-context mt-3">Bubble size reflects units sold. Products without a comparable previous period are excluded.</p>
      </section>

      <section class="grid grid-2 mt-5">
        ${quadrantList('Stars', matrix.filter((m) => m.quadrant === 'Stars'), '#4d8c35',
          'High revenue and above-median growth. These carry the business.')}
        ${quadrantList('Growth Opportunities', matrix.filter((m) => m.quadrant === 'Growth Opportunities'), '#ff6900',
          'Below-median revenue but growing fast. Highest-leverage place to invest.')}
      </section>

      <section class="grid grid-2 mt-5">
        ${quadrantList('Cash Cows', matrix.filter((m) => m.quadrant === 'Cash Cows'), '#2c6e9b',
          'Large but slowing. Defend share and manage cost.')}
        ${quadrantList('Underperformers', matrix.filter((m) => m.quadrant === 'Underperformers'), '#c0392b',
          'Low revenue and declining. Decide whether to fix or retire.')}
      </section>

      <section class="card card--flush mt-5" aria-label="All products">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('All Products', `${(data.products || []).length} products in this period`)}
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr>
              <th>Product</th><th class="num">Revenue</th><th class="num">Share</th>
              <th class="num">Units</th><th class="num">Orders</th><th class="num">AOV</th>
              ${hasMargin ? '<th class="num">Margin</th>' : ''}<th class="num">Growth</th><th>Quadrant</th>
            </tr></thead>
            <tbody>${(data.products || []).map((p) => {
              const q = matrix.find((m) => m.name === p.name);
              const color = QUADRANTS.find((x) => x.name === q?.quadrant)?.color || '#9a9a9a';
              return `<tr>
                <td>${esc(p.name)}</td>
                <td class="num">${esc(money(p.revenue))}</td>
                <td class="num">${p.share_pct}%</td>
                <td class="num">${num(p.units)}</td>
                <td class="num">${num(p.orders)}</td>
                <td class="num">${esc(money(p.aov))}</td>
                ${hasMargin ? `<td class="num">${p.margin_pct === null ? '—' : `${p.margin_pct}%`}</td>` : ''}
                <td class="num"><span class="delta ${deltaClass(p.growth_pct)}">${p.growth_pct === null ? '—'
                  : `${deltaArrow(p.growth_pct)} ${Math.abs(p.growth_pct).toFixed(1)}%`}</span></td>
                <td><span class="quadrant-swatch" style="background:${color};display:inline-block;margin-right:6px"></span>${esc(q?.quadrant || '—')}</td>
              </tr>`;
            }).join('')}</tbody>
          </table>
        </div>
      </section>`;

    barChart(root.querySelector('[data-chart="top"]'), (data.products || []).slice(0, 8), { ariaLabel: 'Top products by revenue' });
    barChart(root.querySelector('[data-chart="categories"]'), data.categories, { ariaLabel: 'Revenue by category', color: '#2c6e9b' });
    scatterChart(root.querySelector('[data-chart="matrix"]'), matrix, {
      xMedian: data.thresholds?.revenue_median || 0,
      yMedian: data.thresholds?.growth_median || 0,
      ariaLabel: 'Product opportunity matrix: revenue versus growth',
    });
  },
};

function quadrantList(name, items, color, meaning) {
  return `<div class="card">
    <div class="card-head card-head--tight">
      <div>
        <h3 class="section-title" style="display:flex;align-items:center;gap:8px">
          <span class="quadrant-swatch" style="background:${color}"></span>${esc(name)}</h3>
        <p class="section-sub">${esc(meaning)}</p>
      </div>
      <span class="badge">${items.length}</span>
    </div>
    ${items.length ? `<ul class="stack" style="gap:var(--sp-3)">${items.slice(0, 6).map((m) => `<li class="row-between">
      <span class="flex-1 nowrap" title="${esc(m.name)}">${esc(m.name)}</span>
      <b class="tnum nowrap">${esc(money(m.revenue))}</b>
      <span class="delta ${deltaClass(m.growth_pct)} nowrap" style="min-width:62px;justify-content:flex-end">
        ${m.growth_pct === null ? '—' : `${deltaArrow(m.growth_pct)} ${Math.abs(m.growth_pct).toFixed(1)}%`}</span>
    </li>`).join('')}</ul>` : '<p class="muted">No products in this quadrant.</p>'}
  </div>`;
}
