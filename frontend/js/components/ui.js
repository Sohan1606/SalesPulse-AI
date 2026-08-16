/** Shared UI building blocks: states, KPI cards, icons, toasts. */

import { deltaArrow, deltaClass, esc, metricValue, money, num, pct } from '../utils/format.js';
import { sparkline } from '../charts/primitives.js';

export const icons = {
  overview: '<path d="M3 3h7v7H3zM14 3h7v4h-7zM14 10h7v11h-7zM3 13h7v8H3z"/>',
  sales: '<path d="M3 17l5-5 4 4 8-8"/><path d="M16 8h5v5"/>',
  customers: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20a6 6 0 0112 0"/><circle cx="17.5" cy="9" r="2.4"/><path d="M15 20a5 5 0 016-4.6"/>',
  products: '<path d="M20 7.5L12 3 4 7.5v9L12 21l8-4.5z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
  forecast: '<path d="M3 16l4-6 4 3 4-7 4 5"/><path d="M3 20h18"/>',
  insights: '<path d="M12 2a6.5 6.5 0 00-3.7 11.8c.6.4.9 1 .9 1.7v.5h5.6v-.5c0-.7.3-1.3.9-1.7A6.5 6.5 0 0012 2z"/><path d="M9.5 20h5M10 22h4"/>',
  decisions: '<path d="M12 3v6M12 15v6M5.6 5.6l4.2 4.2M14.2 14.2l4.2 4.2M3 12h6M15 12h6M5.6 18.4l4.2-4.2M14.2 9.8l4.2-4.2"/>',
  data: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6M4 11.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  model: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M6 8.5v3a2 2 0 002 2h1M18 8.5v3a2 2 0 01-2 2h-1"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.6 1.6 0 00-1.8-.3 1.6 1.6 0 00-1 1.5V21a2 2 0 11-4 0v-.1A1.6 1.6 0 008 19.4a1.6 1.6 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.6 1.6 0 00.3-1.8 1.6 1.6 0 00-1.5-1H2a2 2 0 110-4h.1A1.6 1.6 0 004.6 8a1.6 1.6 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.6 1.6 0 001.8.3H9a1.6 1.6 0 001-1.5V2a2 2 0 114 0v.1a1.6 1.6 0 001 1.5 1.6 1.6 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.6 1.6 0 00-.3 1.8V9a1.6 1.6 0 001.5 1H22a2 2 0 110 4h-.1a1.6 1.6 0 00-1.5 1z"/>',
  refresh: '<path d="M21 12a9 9 0 11-2.6-6.4"/><path d="M21 3v6h-6"/>',
  download: '<path d="M12 3v12"/><path d="M7 11l5 5 5-5"/><path d="M4 20h16"/>',
  upload: '<path d="M12 19V7"/><path d="M7 11l5-5 5 5"/><path d="M4 20h16"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  send: '<path d="M4 12l16-8-6 16-3-6-7-2z"/>',
  alert: '<path d="M12 3l9.5 17H2.5z"/><path d="M12 9v5M12 17.5v.5"/>',
  check: '<path d="M4 12.5l5 5 11-11"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  empty: '<path d="M4 7h16v13H4z"/><path d="M4 7l2-3h12l2 3M9 12h6"/>',
  filter: '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
};

export function icon(name, { size = 16, cls = '' } = {}) {
  const path = icons[name] || icons.empty;
  return `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true" focusable="false">${path}</svg>`;
}

/* ------------------------------------------------------------- states */
export function emptyState({
  title = 'No data yet',
  text = 'Upload a sales dataset to get started.',
  primary = null,
  secondary = null,
  iconName = 'empty',
} = {}) {
  return `<div class="state">
    <div class="state-icon">${icon(iconName, { size: 22 })}</div>
    <h3 class="state-title">${esc(title)}</h3>
    <p class="state-text">${esc(text)}</p>
    ${primary || secondary ? `<div class="state-actions">
      ${primary ? `<button class="btn btn--primary" data-action="${esc(primary.action)}">${esc(primary.label)}</button>` : ''}
      ${secondary ? `<button class="btn" data-action="${esc(secondary.action)}">${esc(secondary.label)}</button>` : ''}
    </div>` : ''}
  </div>`;
}

export function errorState(error, { retryAction = 'retry' } = {}) {
  const detail = error?.detail || error?.message || 'An unexpected problem occurred.';
  return `<div class="state state--error">
    <div class="state-icon">${icon('alert', { size: 22 })}</div>
    <h3 class="state-title">Something went wrong</h3>
    <p class="state-text">${esc(error?.message || 'The request could not be completed.')}</p>
    <div class="state-actions">
      <button class="btn btn--primary" data-action="${esc(retryAction)}">Retry</button>
    </div>
    <details class="error-toggle mt-3">
      <summary>View details</summary>
      <div class="error-details">${esc(detail)}${error?.code ? ` (${esc(error.code)})` : ''}</div>
    </details>
  </div>`;
}

export function skeletonKpis(count = 4) {
  return `<div class="grid grid-4">${Array.from({ length: count }, () => '<div class="skeleton skeleton--kpi"></div>').join('')}</div>`;
}

export function skeletonCard({ height = 220, title = true } = {}) {
  return `<div class="card">
    ${title ? '<div class="skeleton skeleton--title"></div>' : ''}
    <div class="skeleton skeleton--chart" style="height:${height}px"></div>
  </div>`;
}

export function skeletonLines(count = 4) {
  return `<div>${Array.from({ length: count }, (_, i) => `<div class="skeleton skeleton--text" style="width:${100 - i * 12}%"></div>`).join('')}</div>`;
}

/* ---------------------------------------------------------- KPI cards */
export function kpiCard(kpi) {
  const change = kpi.change_pct;
  const hasChange = change !== null && change !== undefined;
  return `<article class="kpi reveal" aria-label="${esc(kpi.label)}">
    <div class="row-between">
      <span class="kpi-label">${esc(kpi.label)}</span>
      ${hasChange ? `<span class="delta ${deltaClass(change)}">${deltaArrow(change)} ${Math.abs(change).toFixed(1)}%</span>`
        : '<span class="badge">No baseline</span>'}
    </div>
    <div class="kpi-value">${esc(metricValue(kpi.value, kpi.format))}</div>
    ${(kpi.sparkline || []).length > 1 ? `<div class="kpi-spark">${sparkline(kpi.sparkline)}</div>` : ''}
    <div class="kpi-foot">
      <span class="kpi-context">${esc(kpi.context || '')}</span>
      ${hasChange ? `<span class="kpi-prev nowrap">from ${esc(metricValue(kpi.previous, kpi.format))}</span>` : ''}
    </div>
  </article>`;
}

/* -------------------------------------------------------------- toast */
let toastHost = null;
export function toast(message, { type = 'info', timeout = 4200 } = {}) {
  if (!toastHost) {
    toastHost = document.createElement('div');
    toastHost.className = 'toast-host';
    toastHost.setAttribute('role', 'status');
    toastHost.setAttribute('aria-live', 'polite');
    document.body.appendChild(toastHost);
  }
  const el = document.createElement('div');
  el.className = `toast toast--${type}`;
  el.innerHTML = `<span>${icon(type === 'error' ? 'alert' : 'check', { size: 15 })}</span><span>${esc(message)}</span>`;
  toastHost.appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity 200ms, transform 200ms';
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    setTimeout(() => el.remove(), 220);
  }, timeout);
}

/* ------------------------------------------------------------- misc */
export function sectionHead(title, subtitle, right = '') {
  return `<div class="card-head">
    <div>
      <h2 class="section-title">${esc(title)}</h2>
      ${subtitle ? `<p class="section-sub">${esc(subtitle)}</p>` : ''}
    </div>
    ${right ? `<div class="row">${right}</div>` : ''}
  </div>`;
}

export function statusDot(status) {
  const map = {
    healthy: 'healthy', ready: 'healthy', complete: 'healthy',
    degraded: 'warning', pending: 'warning', not_trained: 'warning',
    unhealthy: 'danger', error: 'danger',
    idle: 'idle', insufficient_data: 'idle',
  };
  return `<span class="dot dot--${map[status] || 'idle'}" aria-hidden="true"></span>`;
}

export function metricTile(label, value, { hint = '', accent = false } = {}) {
  return `<div>
    <div class="decision-metric-label">${esc(label)}</div>
    <div class="decision-metric-value ${accent ? 'accent' : ''}">${esc(value)}</div>
    ${hint ? `<div class="kpi-context">${esc(hint)}</div>` : ''}
  </div>`;
}
