/**
 * Application shell: navigation, routing, global controls and page lifecycle.
 */

import { api } from './services/api.js';
import { getState, hasActiveFilters, markUpdated, resetFilters, setFilter, setState, subscribe } from './services/store.js';
import { esc, num, relativeTime, titleCase } from './utils/format.js';
import { icon, toast } from './components/ui.js';
import { assistantPanel, mountAssistant } from './components/assistant.js';

import { overviewPage } from './pages/overview.js';
import { analyticsPage } from './pages/analytics.js';
import { customersPage } from './pages/customers.js';
import { productsPage } from './pages/products.js';
import { forecastPage } from './pages/forecast.js';
import { insightsPage } from './pages/insights.js';
import { decisionsPage } from './pages/decisions.js';
import { dataPage } from './pages/data.js';
import { mlopsPage } from './pages/mlops.js';
import { settingsPage } from './pages/settings.js';

const ROUTES = {
  overview: { page: overviewPage, icon: 'overview', group: 'Analyse', label: 'Overview' },
  sales: { page: analyticsPage, icon: 'sales', group: 'Analyse', label: 'Sales Analytics' },
  customers: { page: customersPage, icon: 'customers', group: 'Analyse', label: 'Customers' },
  products: { page: productsPage, icon: 'products', group: 'Analyse', label: 'Products' },
  forecast: { page: forecastPage, icon: 'forecast', group: 'Intelligence', label: 'Forecast' },
  insights: { page: insightsPage, icon: 'insights', group: 'Intelligence', label: 'AI Insights' },
  decisions: { page: decisionsPage, icon: 'decisions', group: 'Intelligence', label: 'Decision Center' },
  data: { page: dataPage, icon: 'data', group: 'Platform', label: 'Data' },
  model: { page: mlopsPage, icon: 'model', group: 'Platform', label: 'Model / MLOps' },
  settings: { page: settingsPage, icon: 'settings', group: 'Platform', label: 'Settings' },
};

const GROUPS = ['Analyse', 'Intelligence', 'Platform'];
const FILTER_FIELDS = [
  { key: 'region', label: 'Region', all: 'All regions' },
  { key: 'category', label: 'Category', all: 'All categories' },
  { key: 'segment', label: 'Segment', all: 'All segments' },
  { key: 'channel', label: 'Channel', all: 'All channels' },
];

const WINDOWS = [
  [7, 'Last 7 days'], [30, 'Last 30 days'], [90, 'Last 90 days'],
  [180, 'Last 6 months'], [365, 'Last 12 months'], [730, 'Last 24 months'],
];

let currentRoute = 'overview';
let currentPage = null;
let assistantTeardown = null;
let timestampTimer = null;

const els = {};

/* ------------------------------------------------------------- routing */
function routeFromHash() {
  const hash = window.location.hash.replace(/^#\/?/, '').split('?')[0];
  return ROUTES[hash] ? hash : 'overview';
}

export function navigate(route) {
  if (!ROUTES[route]) route = 'overview';
  if (window.location.hash !== `#/${route}`) {
    window.location.hash = `#/${route}`;
  } else {
    renderRoute();
  }
}

async function renderRoute() {
  const route = routeFromHash();
  currentRoute = route;
  const { page } = ROUTES[route];

  if (currentPage?.destroy) {
    try { currentPage.destroy(); } catch { /* noop */ }
  }
  currentPage = page;

  document.title = `${page.title} · SalesPulse AI`;
  els.pageTitle.textContent = page.heading;
  els.pageSubtitle.textContent = page.subtitle;
  els.topbarTitle.textContent = page.title;

  document.querySelectorAll('.nav-item[data-route]').forEach((item) => {
    const active = item.dataset.route === route;
    item.setAttribute('aria-current', active ? 'page' : 'false');
  });

  els.filtersBar.hidden = !page.showFilters;
  closeSidebar();

  els.content.scrollTop = 0;
  window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });

  try {
    await page.render(els.pageRoot, ctx);
  } catch (error) {
    console.error('page render failed', error);
    els.pageRoot.innerHTML = `<div class="card"><div class="state state--error">
      <h3 class="state-title">This page could not be displayed</h3>
      <p class="state-text">${esc(error.message || 'Unexpected error.')}</p>
      <div class="state-actions"><button class="btn btn--primary" data-action="retry">Retry</button></div>
    </div></div>`;
  }
}

/* --------------------------------------------------------------- shell */
function shellMarkup() {
  return `
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <div class="scrim" data-scrim></div>

  <div class="app">
    <aside class="sidebar" data-sidebar aria-label="Main navigation">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4"
            stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l5-6 4 3 5-8 4 5"/></svg>
        </div>
        <div>
          <div class="brand-name">SalesPulse AI</div>
          <div class="brand-sub">Sales Intelligence</div>
        </div>
      </div>

      <nav class="nav">
        ${GROUPS.map((group) => `<div class="nav-group">
          <div class="nav-group-label">${esc(group)}</div>
          ${Object.entries(ROUTES).filter(([, r]) => r.group === group).map(([key, r]) => `
            <a class="nav-item" href="#/${key}" data-route="${key}">
              <span class="nav-icon">${icon(r.icon, { size: 16 })}</span>
              <span>${esc(r.label)}</span>
            </a>`).join('')}
        </div>`).join('')}
      </nav>

      <div class="sidebar-foot">
        <button class="health-strip" data-health-strip type="button" title="View system health">
          <span class="dot dot--idle" data-health-dot></span>
          <span class="flex-1" style="text-align:left" data-health-text>Checking…</span>
        </button>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <button class="btn btn--ghost btn--icon menu-btn" data-menu aria-label="Open navigation" aria-expanded="false">
          ${icon('menu', { size: 18 })}
        </button>
        <div>
          <div class="topbar-title" data-topbar-title>Overview</div>
          <div class="topbar-meta" data-updated>Loading…</div>
        </div>
        <div class="topbar-actions">
          <label class="sr-only" for="dataset-select">Dataset</label>
          <select class="control" id="dataset-select" data-dataset-select style="max-width:210px"></select>

          <label class="sr-only" for="window-select">Date range</label>
          <select class="control" id="window-select" data-window-select>
            ${WINDOWS.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}
          </select>

          <button class="btn" data-refresh aria-label="Refresh data">
            ${icon('refresh', { size: 15 })}<span class="refresh-label">Refresh</span>
          </button>
          <button class="btn btn--primary" data-export>
            ${icon('download', { size: 15 })}<span>Export</span>
          </button>
        </div>
      </header>

      <main class="content" id="main-content" tabindex="-1">
        <div class="page-head">
          <div>
            <h1 class="page-title" data-page-title>Sales Intelligence</h1>
            <p class="page-subtitle" data-page-subtitle></p>
          </div>
        </div>

        <div class="filters-bar" data-filters-bar hidden>
          ${FILTER_FIELDS.map(({ key, label, all }) => `
            <div class="field">
              <label class="field-label" for="filter-${key}">${esc(label)}</label>
              <select class="control" id="filter-${key}" data-filter="${key}">
                <option value="">${esc(all)}</option>
              </select>
            </div>`).join('')}
          <button class="btn btn--ghost" data-clear-filters hidden>Clear filters</button>
        </div>

        <div data-page-root></div>

        <section class="grid mt-6" style="grid-template-columns:minmax(0,1fr)" aria-label="Falcon Analyst assistant">
          <div data-assistant-host></div>
        </section>
      </main>
    </div>
  </div>`;
}

/* ------------------------------------------------------------ controls */
const ctx = {
  navigate,
  async reloadDatasets() {
    try {
      const data = await api.datasets();
      const active = data.active_id;
      setState({ datasets: data.datasets || [], datasetId: getState().datasetId || active }, 'datasets');
      renderDatasetSelect();
      await loadFilterOptions();
    } catch (error) {
      console.error('failed to load datasets', error);
    }
  },
  refresh: () => refresh(),
};

function renderDatasetSelect() {
  const select = els.datasetSelect;
  const { datasets, datasetId } = getState();
  if (!datasets.length) {
    select.innerHTML = '<option>No datasets</option>';
    select.disabled = true;
    return;
  }
  select.disabled = false;
  const activeId = datasetId || datasets.find((d) => d.is_active)?.id || datasets[0].id;
  select.innerHTML = datasets.map((d) => `<option value="${esc(d.id)}" ${d.id === activeId ? 'selected' : ''}>
    ${esc(d.name)} · ${num(d.rows)} rows</option>`).join('');
}

async function loadFilterOptions() {
  try {
    const data = await api.filters({ dataset_id: getState().datasetId || undefined });
    setState({ filterOptions: data.options || {}, dateBounds: data.date_bounds || {} }, 'filter-options');
    renderFilterOptions();
  } catch {
    // Filters are progressive enhancement: absence must not break the page.
  }
}

function renderFilterOptions() {
  const { filterOptions, filters } = getState();
  FILTER_FIELDS.forEach(({ key, all }) => {
    const select = document.querySelector(`[data-filter="${key}"]`);
    if (!select) return;
    const values = filterOptions[key] || [];
    const current = filters[key] || '';
    select.innerHTML = `<option value="">${esc(all)}</option>`
      + values.map((v) => `<option value="${esc(v)}" ${v === current ? 'selected' : ''}>${esc(v)}</option>`).join('');
    select.disabled = values.length === 0;
  });
  const clearBtn = document.querySelector('[data-clear-filters]');
  if (clearBtn) clearBtn.hidden = !hasActiveFilters();
}

async function refresh() {
  const btn = els.refreshBtn;
  if (getState().refreshing) return;
  setState({ refreshing: true }, 'refresh');
  const label = btn.querySelector('.refresh-label');
  const original = label ? label.textContent : '';
  btn.disabled = true;
  btn.querySelector('svg')?.classList.add('spin');
  if (label) label.textContent = 'Refreshing…';

  try {
    await renderRoute();
    await checkHealth();
    markUpdated();
  } finally {
    setState({ refreshing: false }, 'refresh');
    btn.disabled = false;
    btn.querySelector('svg')?.classList.remove('spin');
    if (label) label.textContent = original || 'Refresh';
  }
}

async function checkHealth() {
  try {
    const health = await api.health();
    setState({ health }, 'health');
    const dot = document.querySelector('[data-health-dot]');
    const text = document.querySelector('[data-health-text]');
    if (dot && text) {
      dot.className = `dot dot--${health.status === 'healthy' ? 'healthy' : 'warning'}`;
      text.textContent = health.status === 'healthy' ? 'All systems healthy' : 'Degraded — see MLOps';
    }
  } catch {
    const dot = document.querySelector('[data-health-dot]');
    const text = document.querySelector('[data-health-text]');
    if (dot && text) {
      dot.className = 'dot dot--danger';
      text.textContent = 'API unreachable';
    }
  }
}

function updateTimestamp() {
  const { lastUpdated } = getState();
  if (els.updated) {
    els.updated.textContent = lastUpdated ? `Last updated ${relativeTime(lastUpdated)}` : 'Not yet loaded';
  }
}

function openSidebar() {
  els.sidebar.dataset.open = 'true';
  els.scrim.dataset.open = 'true';
  els.menuBtn.setAttribute('aria-expanded', 'true');
}
function closeSidebar() {
  if (!els.sidebar) return;
  delete els.sidebar.dataset.open;
  delete els.scrim.dataset.open;
  els.menuBtn?.setAttribute('aria-expanded', 'false');
}

/* -------------------------------------------------- global delegation */
function wireGlobalActions() {
  document.addEventListener('click', async (event) => {
    const target = event.target.closest('[data-action]');
    if (!target) return;
    const action = target.dataset.action;

    if (action === 'retry') { refresh(); return; }
    if (action === 'clear-filters') { resetFilters(); renderFilterOptions(); renderRoute(); return; }
    if (action === 'goto-data') { navigate('data'); return; }
    if (action === 'goto-insights') { navigate('insights'); return; }
    if (action === 'goto-decisions') { navigate('decisions'); return; }
    if (action === 'goto-sales') { navigate('sales'); return; }
    if (action === 'goto-assistant') {
      document.querySelector('[data-assistant-input]')?.focus();
      document.querySelector('[data-assistant-host]')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    if (action === 'load-demo') {
      target.disabled = true;
      try {
        const result = await api.loadDemo();
        setState({ datasetId: result.dataset_id }, 'dataset');
        await ctx.reloadDatasets();
        toast(`Demo dataset loaded · ${num(result.rows)} rows`, { type: 'success' });
        renderRoute();
      } catch (error) {
        toast(error.detail || 'Could not load the demo dataset.', { type: 'error' });
      } finally {
        target.disabled = false;
      }
    }
  });
}

/* ---------------------------------------------------------------- boot */
async function boot() {
  document.getElementById('app-root').innerHTML = shellMarkup();

  els.sidebar = document.querySelector('[data-sidebar]');
  els.scrim = document.querySelector('[data-scrim]');
  els.menuBtn = document.querySelector('[data-menu]');
  els.content = document.querySelector('.content');
  els.pageRoot = document.querySelector('[data-page-root]');
  els.pageTitle = document.querySelector('[data-page-title]');
  els.pageSubtitle = document.querySelector('[data-page-subtitle]');
  els.topbarTitle = document.querySelector('[data-topbar-title]');
  els.updated = document.querySelector('[data-updated]');
  els.filtersBar = document.querySelector('[data-filters-bar]');
  els.datasetSelect = document.querySelector('[data-dataset-select]');
  els.windowSelect = document.querySelector('[data-window-select]');
  els.refreshBtn = document.querySelector('[data-refresh]');

  els.windowSelect.value = String(getState().window);

  // Assistant is mounted once and persists across route changes.
  const assistantHost = document.querySelector('[data-assistant-host]');
  assistantHost.innerHTML = assistantPanel();
  assistantTeardown = mountAssistant(assistantHost);

  els.menuBtn.addEventListener('click', () => {
    if (els.sidebar.dataset.open) closeSidebar(); else openSidebar();
  });
  els.scrim.addEventListener('click', closeSidebar);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeSidebar();
  });

  els.datasetSelect.addEventListener('change', async (e) => {
    const id = e.target.value;
    try {
      await api.activate(id);
      setState({ datasetId: id }, 'dataset');
      await loadFilterOptions();
      resetFilters();
      renderFilterOptions();
      await renderRoute();
      toast('Dataset switched.', { type: 'success' });
    } catch (error) {
      toast(error.detail || 'Could not switch dataset.', { type: 'error' });
    }
  });

  els.windowSelect.addEventListener('change', (e) => {
    setState({ window: Number(e.target.value) }, 'window');
    renderRoute();
  });

  els.refreshBtn.addEventListener('click', refresh);

  document.querySelector('[data-export]').addEventListener('click', () => {
    const params = { kind: 'summary', window: getState().window, dataset_id: getState().datasetId || undefined };
    const link = document.createElement('a');
    link.href = api.exportUrl(params);
    link.download = '';
    document.body.appendChild(link);
    link.click();
    link.remove();
    toast('Executive summary exported as CSV.', { type: 'success' });
  });

  document.querySelector('[data-health-strip]').addEventListener('click', () => navigate('model'));

  document.querySelectorAll('[data-filter]').forEach((select) => {
    select.addEventListener('change', () => {
      setFilter(select.dataset.filter, select.value);
      renderFilterOptions();
      renderRoute();
    });
  });

  document.querySelector('[data-clear-filters]').addEventListener('click', () => {
    resetFilters();
    renderFilterOptions();
    renderRoute();
  });

  wireGlobalActions();

  window.addEventListener('hashchange', renderRoute);
  subscribe((_, reason) => { if (reason === 'updated') updateTimestamp(); });
  timestampTimer = setInterval(updateTimestamp, 30000);

  await ctx.reloadDatasets();
  await renderRoute();
  await checkHealth();
  updateTimestamp();
}

window.addEventListener('beforeunload', () => {
  if (timestampTimer) clearInterval(timestampTimer);
  if (assistantTeardown) assistantTeardown();
});

boot().catch((error) => {
  console.error('boot failed', error);
  document.getElementById('app-root').innerHTML = `<div style="padding:48px;text-align:center;font-family:system-ui">
    <h1>SalesPulse AI could not start</h1>
    <p style="color:#777">${esc(error.message || 'Unexpected error')}</p>
    <button onclick="location.reload()" style="margin-top:16px;padding:10px 18px;border-radius:10px;
      border:none;background:#ff6900;color:#fff;font-weight:600;cursor:pointer">Reload</button>
  </div>`;
});
