/**
 * Chart components. Each exports `render(host, data, options)` and manages its
 * own interaction + cleanup so pages can swap views without leaking listeners.
 */

import { esc, money, num, pct, shortDate } from '../utils/format.js';
import { PALETTE, a11yTable, makeTooltip, niceScale, smoothPath } from './primitives.js';

const AXIS_COLOR = '#e6e2de';
const TEXT_COLOR = '#9a9a9a';

/** Registry of teardown callbacks so re-rendering never leaks listeners. */
const cleanups = new WeakMap();

function resetHost(host) {
  const prev = cleanups.get(host);
  if (prev) { prev(); cleanups.delete(host); }
  host.innerHTML = '';
}

function registerCleanup(host, fn) { cleanups.set(host, fn); }

export function destroyChart(host) {
  if (host) resetHost(host);
}

/* ------------------------------------------------------------------ line */
/**
 * Multi-series line/area chart with hover crosshair.
 * series: [{ key, label, color, dashed, values: [{x, y, label}] }]
 */
export function lineChart(host, series, options = {}) {
  resetHost(host);
  const {
    height = 280, yFormat = money, xLabels = [], showArea = true,
    ariaLabel = 'Line chart', emptyText = 'No data for this period.',
  } = options;

  const active = (series || []).filter((s) => s.values && s.values.length);
  if (!active.length) { host.innerHTML = emptyState(emptyText); return; }

  const W = 900;
  const H = height;
  const padL = 62; const padR = 16; const padT = 16; const padB = 34;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;

  const allY = active.flatMap((s) => s.values.map((p) => p.y)).filter(Number.isFinite);
  const scale = niceScale(Math.min(0, Math.min(...allY)), Math.max(...allY));
  const maxLen = Math.max(...active.map((s) => s.values.length));

  const xAt = (i) => padL + (maxLen === 1 ? innerW / 2 : (i / (maxLen - 1)) * innerW);
  const yAt = (v) => padT + innerH - ((v - scale.min) / (scale.max - scale.min || 1)) * innerH;

  const gridLines = scale.ticks.map((t) => {
    const y = yAt(t);
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${AXIS_COLOR}" stroke-width="1"/>
      <text x="${padL - 8}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="${TEXT_COLOR}">${esc(yFormat(t))}</text>`;
  }).join('');

  const tickEvery = Math.max(1, Math.ceil(maxLen / 7));
  const xTicks = [];
  for (let i = 0; i < maxLen; i += tickEvery) {
    const raw = xLabels[i] ?? active[0].values[i]?.label ?? '';
    xTicks.push(`<text x="${xAt(i).toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">${esc(raw)}</text>`);
  }

  const paths = active.map((s, si) => {
    const pts = s.values.map((p, i) => ({ x: xAt(i), y: yAt(p.y) })).filter((p) => Number.isFinite(p.y));
    if (!pts.length) return '';
    const d = smoothPath(pts);
    const color = s.color || PALETTE[si % PALETTE.length];
    const gid = `grad-${si}-${Math.random().toString(36).slice(2, 7)}`;
    const area = showArea && !s.dashed
      ? `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${color}" stop-opacity="0.20"/>
          <stop offset="100%" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
         <path d="${d} L${pts[pts.length - 1].x.toFixed(1)},${padT + innerH} L${pts[0].x.toFixed(1)},${padT + innerH} Z" fill="url(#${gid})"/>`
      : '';
    return `${area}<path d="${d}" fill="none" stroke="${color}" stroke-width="2"
      stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"
      ${s.dashed ? 'stroke-dasharray="5 4" opacity="0.85"' : ''}/>`;
  }).join('');

  host.innerHTML = `<div class="chart-host" style="height:${height}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="img"
      aria-label="${esc(ariaLabel)}" focusable="false">
      ${gridLines}${xTicks.join('')}${paths}
      <g class="hover-layer"></g>
    </svg>
  </div>
  ${a11yTable(ariaLabel, ['Point', ...active.map((s) => s.label)],
    Array.from({ length: Math.min(maxLen, 40) }, (_, i) => [
      String(active[0].values[i]?.label ?? i + 1),
      ...active.map((s) => (s.values[i] ? yFormat(s.values[i].y) : '—')),
    ]))}`;

  const chartHost = host.querySelector('.chart-host');
  const svg = chartHost.querySelector('svg');
  const layer = svg.querySelector('.hover-layer');
  const tip = makeTooltip(chartHost);

  const onMove = (event) => {
    const rect = chartHost.getBoundingClientRect();
    const relX = ((event.clientX - rect.left) / rect.width) * W;
    const idx = Math.round(((relX - padL) / innerW) * (maxLen - 1));
    if (!Number.isFinite(idx) || idx < 0 || idx >= maxLen) { tip.hide(); layer.innerHTML = ''; return; }

    const cx = xAt(idx);
    const dots = active.map((s, si) => {
      const p = s.values[idx];
      if (!p || !Number.isFinite(p.y)) return '';
      const color = s.color || PALETTE[si % PALETTE.length];
      return `<circle cx="${cx.toFixed(1)}" cy="${yAt(p.y).toFixed(1)}" r="4" fill="#fff" stroke="${color}" stroke-width="2"/>`;
    }).join('');
    layer.innerHTML = `<line x1="${cx.toFixed(1)}" y1="${padT}" x2="${cx.toFixed(1)}" y2="${padT + innerH}"
      stroke="${AXIS_COLOR}" stroke-width="1" stroke-dasharray="3 3"/>${dots}`;

    const label = xLabels[idx] ?? active[0].values[idx]?.label ?? '';
    const rows = active.map((s, si) => {
      const p = s.values[idx];
      if (!p || !Number.isFinite(p.y)) return '';
      const color = s.color || PALETTE[si % PALETTE.length];
      return `<div><span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${color};margin-right:6px"></span>${esc(s.label)}: <b>${esc(yFormat(p.y))}</b></div>`;
    }).join('');
    tip.show(`<div style="font-weight:600;margin-bottom:2px">${esc(label)}</div>${rows}`,
      (cx / W) * rect.width, ((yAt(active[0].values[idx]?.y ?? scale.min) / H) * rect.height));
  };
  const onLeave = () => { tip.hide(); layer.innerHTML = ''; };

  chartHost.addEventListener('pointermove', onMove);
  chartHost.addEventListener('pointerleave', onLeave);
  registerCleanup(host, () => {
    chartHost.removeEventListener('pointermove', onMove);
    chartHost.removeEventListener('pointerleave', onLeave);
  });
}

/* ------------------------------------------------------- forecast chart */
export function forecastChart(host, history, forecast, options = {}) {
  resetHost(host);
  const { height = 300, ariaLabel = 'Revenue forecast with confidence interval' } = options;
  if (!history?.length && !forecast?.length) { host.innerHTML = emptyState('No forecast available.'); return; }

  const W = 900; const H = height;
  const padL = 62; const padR = 16; const padT = 16; const padB = 34;
  const innerW = W - padL - padR; const innerH = H - padT - padB;

  const all = [...history, ...forecast];
  const values = [
    ...history.map((p) => p.value),
    ...forecast.map((p) => p.upper),
    ...forecast.map((p) => p.lower),
  ].filter(Number.isFinite);
  const scale = niceScale(Math.min(0, Math.min(...values)), Math.max(...values));
  const n = all.length;
  const xAt = (i) => padL + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const yAt = (v) => padT + innerH - ((v - scale.min) / (scale.max - scale.min || 1)) * innerH;

  const grid = scale.ticks.map((t) => {
    const y = yAt(t);
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${AXIS_COLOR}"/>
      <text x="${padL - 8}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="${TEXT_COLOR}">${esc(money(t))}</text>`;
  }).join('');

  const histPts = history.map((p, i) => ({ x: xAt(i), y: yAt(p.value) }));
  const fcPts = forecast.map((p, i) => ({ x: xAt(history.length + i), y: yAt(p.value) }));
  const joined = histPts.length ? [histPts[histPts.length - 1], ...fcPts] : fcPts;

  const bandTop = forecast.map((p, i) => ({ x: xAt(history.length + i), y: yAt(p.upper) }));
  const bandBottom = forecast.map((p, i) => ({ x: xAt(history.length + i), y: yAt(p.lower) })).reverse();
  const band = bandTop.length
    ? `<path d="${smoothPath(bandTop)} L${bandBottom.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' L')} Z"
        fill="#ff6900" opacity="0.11"/>`
    : '';

  const divider = histPts.length && fcPts.length
    ? `<line x1="${histPts[histPts.length - 1].x.toFixed(1)}" y1="${padT}" x2="${histPts[histPts.length - 1].x.toFixed(1)}"
        y2="${padT + innerH}" stroke="#d8d2cc" stroke-width="1" stroke-dasharray="4 4"/>
       <text x="${(histPts[histPts.length - 1].x + 6).toFixed(1)}" y="${padT + 12}" font-size="10" fill="${TEXT_COLOR}">forecast →</text>`
    : '';

  const tickEvery = Math.max(1, Math.ceil(n / 7));
  const xTicks = [];
  for (let i = 0; i < n; i += tickEvery) {
    xTicks.push(`<text x="${xAt(i).toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">${esc(shortDate(all[i].date))}</text>`);
  }

  host.innerHTML = `<div class="chart-host" style="height:${height}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="img"
      aria-label="${esc(ariaLabel)}" focusable="false">
      ${grid}${xTicks.join('')}${band}${divider}
      ${histPts.length ? `<path d="${smoothPath(histPts)}" fill="none" stroke="#282828" stroke-width="2"
        stroke-linecap="round" vector-effect="non-scaling-stroke"/>` : ''}
      ${joined.length > 1 ? `<path d="${smoothPath(joined)}" fill="none" stroke="#ff6900" stroke-width="2"
        stroke-dasharray="5 4" stroke-linecap="round" vector-effect="non-scaling-stroke"/>` : ''}
      <g class="hover-layer"></g>
    </svg>
  </div>
  ${a11yTable('Forecast values', ['Date', 'Type', 'Value', 'Lower', 'Upper'],
    forecast.slice(0, 30).map((p) => [p.date, 'forecast', money(p.value), money(p.lower), money(p.upper)]))}`;

  const chartHost = host.querySelector('.chart-host');
  const layer = chartHost.querySelector('.hover-layer');
  const tip = makeTooltip(chartHost);

  const onMove = (event) => {
    const rect = chartHost.getBoundingClientRect();
    const relX = ((event.clientX - rect.left) / rect.width) * W;
    const idx = Math.round(((relX - padL) / innerW) * (n - 1));
    if (idx < 0 || idx >= n) { tip.hide(); layer.innerHTML = ''; return; }
    const point = all[idx];
    const isForecast = idx >= history.length;
    const y = yAt(isForecast ? point.value : point.value);
    layer.innerHTML = `<line x1="${xAt(idx).toFixed(1)}" y1="${padT}" x2="${xAt(idx).toFixed(1)}" y2="${padT + innerH}"
      stroke="${AXIS_COLOR}" stroke-dasharray="3 3"/>
      <circle cx="${xAt(idx).toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="#fff"
        stroke="${isForecast ? '#ff6900' : '#282828'}" stroke-width="2"/>`;
    tip.show(
      `<div style="font-weight:600">${esc(shortDate(point.date))}</div>
       <div>${isForecast ? 'Forecast' : 'Actual'}: <b>${esc(money(point.value))}</b></div>
       ${isForecast ? `<div style="opacity:.8">Range ${esc(money(point.lower))} – ${esc(money(point.upper))}</div>` : ''}`,
      (xAt(idx) / W) * rect.width, (y / H) * rect.height,
    );
  };
  const onLeave = () => { tip.hide(); layer.innerHTML = ''; };
  chartHost.addEventListener('pointermove', onMove);
  chartHost.addEventListener('pointerleave', onLeave);
  registerCleanup(host, () => {
    chartHost.removeEventListener('pointermove', onMove);
    chartHost.removeEventListener('pointerleave', onLeave);
  });
}

/* ------------------------------------------------------------------- bar */
export function barChart(host, items, options = {}) {
  resetHost(host);
  const {
    valueKey = 'revenue', labelKey = 'name', horizontal = true,
    format = money, height = null, showGrowth = true, color = null,
    emptyText = 'No data for this selection.', ariaLabel = 'Bar chart',
  } = options;

  const data = (items || []).filter((d) => Number.isFinite(Number(d[valueKey])));
  if (!data.length) { host.innerHTML = emptyState(emptyText); return; }

  const max = Math.max(...data.map((d) => Number(d[valueKey])), 0) || 1;

  // Ranking bars stay monochrome: one accent hue, stepped opacity. Using the
  // full categorical palette here makes a simple ranking read as a rainbow and
  // fights the restrained visual language.
  const rampColor = (i) => {
    const alpha = Math.max(0.34, 1 - i * 0.11);
    return `rgba(255, 105, 0, ${alpha.toFixed(2)})`;
  };

  if (horizontal) {
    host.innerHTML = `<div class="bar-list">${data.map((d, i) => {
      const value = Number(d[valueKey]);
      const width = Math.max(1.5, (value / max) * 100);
      const growth = d.growth_pct;
      const barColor = color || rampColor(i);
      return `<div class="bar-row">
        <div class="bar-row-head">
          <span class="bar-label" title="${esc(d[labelKey])}">${esc(d[labelKey])}</span>
          <span class="bar-values">
            <b class="tnum">${esc(format(value))}</b>
            ${showGrowth && growth !== null && growth !== undefined
              ? `<span class="delta ${growth > 0 ? 'delta--up' : growth < 0 ? 'delta--down' : 'delta--flat'}">${growth > 0 ? '↑' : growth < 0 ? '↓' : '→'} ${Math.abs(growth).toFixed(1)}%</span>`
              : ''}
          </span>
        </div>
        <div class="bar-track"><i style="width:${width.toFixed(1)}%;background:${barColor}"></i></div>
      </div>`;
    }).join('')}</div>
    ${a11yTable(ariaLabel, ['Name', 'Value', 'Change'], data.map((d) => [String(d[labelKey]), format(d[valueKey]), d.growth_pct != null ? `${d.growth_pct}%` : '—']))}`;
    return;
  }

  // Vertical bars
  const W = 900; const H = height || 260;
  const padL = 58; const padR = 12; const padT = 14; const padB = 42;
  const innerW = W - padL - padR; const innerH = H - padT - padB;
  const scale = niceScale(0, max);
  const bw = Math.min(52, (innerW / data.length) * 0.62);
  const step = innerW / data.length;

  const grid = scale.ticks.map((t) => {
    const y = padT + innerH - ((t - scale.min) / (scale.max - scale.min || 1)) * innerH;
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${AXIS_COLOR}"/>
      <text x="${padL - 8}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="${TEXT_COLOR}">${esc(format(t))}</text>`;
  }).join('');

  const bars = data.map((d, i) => {
    const value = Number(d[valueKey]);
    const h = ((value - scale.min) / (scale.max - scale.min || 1)) * innerH;
    const x = padL + step * i + (step - bw) / 2;
    const y = padT + innerH - h;
    const label = String(d[labelKey]);
    const short = label.length > 12 ? `${label.slice(0, 11)}…` : label;
    return `<g><rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, h).toFixed(1)}"
      rx="4" fill="${color || rampColor(i)}"><title>${esc(label)}: ${esc(format(value))}</title></rect>
      <text x="${(x + bw / 2).toFixed(1)}" y="${H - 14}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">${esc(short)}</text></g>`;
  }).join('');

  host.innerHTML = `<div class="chart-host" style="height:${H}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="img"
      aria-label="${esc(ariaLabel)}" focusable="false">${grid}${bars}</svg></div>
    ${a11yTable(ariaLabel, ['Name', 'Value'], data.map((d) => [String(d[labelKey]), format(d[valueKey])]))}`;
}

/* --------------------------------------------------------------- donut */
export function donutChart(host, items, options = {}) {
  resetHost(host);
  const { valueKey = 'revenue', labelKey = 'name', size = 190, format = money, ariaLabel = 'Composition' } = options;
  const data = (items || []).filter((d) => Number(d[valueKey]) > 0).slice(0, 7);
  if (!data.length) { host.innerHTML = emptyState('No data to display.'); return; }

  const total = data.reduce((sum, d) => sum + Number(d[valueKey]), 0);
  const R = size / 2; const r = R * 0.62;
  let angle = -Math.PI / 2;

  const arcs = data.map((d, i) => {
    const value = Number(d[valueKey]);
    const sweep = (value / total) * Math.PI * 2;
    const end = angle + sweep;
    const large = sweep > Math.PI ? 1 : 0;
    const p = (rad, a) => `${(R + rad * Math.cos(a)).toFixed(2)},${(R + rad * Math.sin(a)).toFixed(2)}`;
    const path = `M${p(R, angle)} A${R},${R} 0 ${large} 1 ${p(R, end)} L${p(r, end)} A${r},${r} 0 ${large} 0 ${p(r, angle)} Z`;
    angle = end;
    return `<path d="${path}" fill="${PALETTE[i % PALETTE.length]}" stroke="#fff" stroke-width="1.5">
      <title>${esc(d[labelKey])}: ${esc(format(value))} (${((value / total) * 100).toFixed(1)}%)</title></path>`;
  }).join('');

  host.innerHTML = `<div class="donut-wrap">
    <svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" role="img" aria-label="${esc(ariaLabel)}" focusable="false">
      ${arcs}
      <text x="${R}" y="${R - 4}" text-anchor="middle" font-size="9" fill="${TEXT_COLOR}" letter-spacing="0.5">TOTAL</text>
      <text x="${R}" y="${R + 13}" text-anchor="middle" font-size="15" font-weight="600" fill="#282828">${esc(money(total))}</text>
    </svg>
    <ul class="donut-legend">${data.map((d, i) => `<li>
      <span class="quadrant-swatch" style="background:${PALETTE[i % PALETTE.length]}"></span>
      <span class="flex-1 nowrap" title="${esc(d[labelKey])}">${esc(d[labelKey])}</span>
      <b class="tnum">${((Number(d[valueKey]) / total) * 100).toFixed(1)}%</b>
    </li>`).join('')}</ul>
  </div>
  ${a11yTable(ariaLabel, ['Name', 'Value', 'Share'], data.map((d) => [String(d[labelKey]), format(d[valueKey]), `${((Number(d[valueKey]) / total) * 100).toFixed(1)}%`]))}`;
}

/* ------------------------------------------------------------- scatter */
/** Product opportunity matrix: revenue (x) vs growth (y) with quadrants. */
export function scatterChart(host, items, options = {}) {
  resetHost(host);
  const {
    height = 340, xKey = 'revenue', yKey = 'growth_pct',
    xMedian = 0, yMedian = 0, ariaLabel = 'Opportunity matrix',
  } = options;

  const data = (items || []).filter((d) => Number.isFinite(Number(d[xKey])) && Number.isFinite(Number(d[yKey])));
  if (!data.length) { host.innerHTML = emptyState('Not enough comparable history to plot the matrix.'); return; }

  const W = 900; const H = height;
  const padL = 62; const padR = 90; const padT = 24; const padB = 44;
  const innerW = W - padL - padR; const innerH = H - padT - padB;

  const xs = data.map((d) => Number(d[xKey]));
  const ys = data.map((d) => Number(d[yKey]));
  const xScale = niceScale(0, Math.max(...xs));
  const yScale = niceScale(Math.min(...ys), Math.max(...ys));

  const xAt = (v) => padL + ((v - xScale.min) / (xScale.max - xScale.min || 1)) * innerW;
  const yAt = (v) => padT + innerH - ((v - yScale.min) / (yScale.max - yScale.min || 1)) * innerH;

  const mx = xAt(xMedian); const my = yAt(yMedian);
  const maxR = Math.max(...data.map((d) => Number(d.units) || 1));

  const grid = `${xScale.ticks.map((t) => `<text x="${xAt(t).toFixed(1)}" y="${H - 14}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">${esc(money(t))}</text>`).join('')}
    ${yScale.ticks.map((t) => `<line x1="${padL}" y1="${yAt(t).toFixed(1)}" x2="${padL + innerW}" y2="${yAt(t).toFixed(1)}" stroke="${AXIS_COLOR}"/>
      <text x="${padL - 8}" y="${(yAt(t) + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="${TEXT_COLOR}">${t.toFixed(0)}%</text>`).join('')}`;

  const quadrantLabels = `
    <text x="${padL + innerW - 6}" y="${padT + 13}" text-anchor="end" font-size="10" font-weight="600" fill="#4d8c35" opacity="0.75">STARS</text>
    <text x="${padL + 6}" y="${padT + 13}" font-size="10" font-weight="600" fill="#ff6900" opacity="0.75">GROWTH OPPORTUNITIES</text>
    <text x="${padL + innerW - 6}" y="${padT + innerH - 6}" text-anchor="end" font-size="10" font-weight="600" fill="#2c6e9b" opacity="0.75">CASH COWS</text>
    <text x="${padL + 6}" y="${padT + innerH - 6}" font-size="10" font-weight="600" fill="#c0392b" opacity="0.7">UNDERPERFORMERS</text>`;

  const dots = data.map((d, i) => {
    const x = xAt(Number(d[xKey])); const y = yAt(Number(d[yKey]));
    const radius = 5 + Math.sqrt((Number(d.units) || 1) / maxR) * 9;
    const color = d.quadrant === 'Stars' ? '#4d8c35'
      : d.quadrant === 'Growth Opportunities' ? '#ff6900'
      : d.quadrant === 'Cash Cows' ? '#2c6e9b' : '#c0392b';
    return `<g class="scatter-dot" tabindex="0" role="listitem"
      aria-label="${esc(d.name)}: revenue ${esc(money(d[xKey]))}, growth ${Number(d[yKey]).toFixed(1)} percent, ${esc(d.quadrant)}">
      <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${radius.toFixed(1)}" fill="${color}" fill-opacity="0.65"
        stroke="${color}" stroke-width="1.5"><title>${esc(d.name)}
Revenue: ${esc(money(d[xKey]))}
Growth: ${Number(d[yKey]).toFixed(1)}%
Quadrant: ${esc(d.quadrant)}</title></circle></g>`;
  }).join('');

  host.innerHTML = `<div class="chart-host" style="height:${height}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="list"
      aria-label="${esc(ariaLabel)}">
      ${grid}
      <line x1="${mx.toFixed(1)}" y1="${padT}" x2="${mx.toFixed(1)}" y2="${padT + innerH}" stroke="#d8d2cc" stroke-dasharray="4 4"/>
      <line x1="${padL}" y1="${my.toFixed(1)}" x2="${padL + innerW}" y2="${my.toFixed(1)}" stroke="#d8d2cc" stroke-dasharray="4 4"/>
      ${quadrantLabels}${dots}
      <text x="${(padL + innerW / 2).toFixed(1)}" y="${H - 2}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">Revenue →</text>
    </svg></div>
    ${a11yTable('Product opportunity matrix', ['Product', 'Revenue', 'Growth', 'Quadrant'],
      data.map((d) => [String(d.name), money(d[xKey]), `${Number(d[yKey]).toFixed(1)}%`, String(d.quadrant)]))}`;
}

/* ------------------------------------------------------- anomaly chart */
export function anomalyChart(host, points, anomalies, options = {}) {
  resetHost(host);
  const { height = 260 } = options;
  if (!points?.length) { host.innerHTML = emptyState('Not enough history for anomaly detection.'); return; }

  const W = 900; const H = height;
  const padL = 62; const padR = 16; const padT = 16; const padB = 34;
  const innerW = W - padL - padR; const innerH = H - padT - padB;

  const values = points.map((p) => p.value).filter(Number.isFinite);
  const expected = points.map((p) => p.expected).filter(Number.isFinite);
  const scale = niceScale(0, Math.max(...values, ...expected));
  const n = points.length;
  const xAt = (i) => padL + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const yAt = (v) => padT + innerH - ((v - scale.min) / (scale.max - scale.min || 1)) * innerH;

  const grid = scale.ticks.map((t) => `<line x1="${padL}" y1="${yAt(t).toFixed(1)}" x2="${W - padR}" y2="${yAt(t).toFixed(1)}" stroke="${AXIS_COLOR}"/>
    <text x="${padL - 8}" y="${(yAt(t) + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="${TEXT_COLOR}">${esc(money(t))}</text>`).join('');

  const linePts = points.map((p, i) => ({ x: xAt(i), y: yAt(p.value) }));
  const expPts = points.map((p, i) => (Number.isFinite(p.expected) ? { x: xAt(i), y: yAt(p.expected) } : null)).filter(Boolean);

  const byDate = new Map(points.map((p, i) => [p.date, i]));
  const marks = (anomalies || []).map((a) => {
    const i = byDate.get(a.date);
    if (i === undefined) return '';
    const color = a.direction === 'spike' ? '#ff6900' : '#c0392b';
    return `<g><circle cx="${xAt(i).toFixed(1)}" cy="${yAt(a.value).toFixed(1)}" r="6" fill="none" stroke="${color}" stroke-width="2"/>
      <circle cx="${xAt(i).toFixed(1)}" cy="${yAt(a.value).toFixed(1)}" r="2.5" fill="${color}">
      <title>${esc(a.date)}: ${esc(money(a.value))} (${a.deviation_pct > 0 ? '+' : ''}${a.deviation_pct}% vs expected, ${esc(a.severity)} severity)</title></circle></g>`;
  }).join('');

  const tickEvery = Math.max(1, Math.ceil(n / 7));
  const xTicks = [];
  for (let i = 0; i < n; i += tickEvery) {
    xTicks.push(`<text x="${xAt(i).toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="${TEXT_COLOR}">${esc(shortDate(points[i].date))}</text>`);
  }

  host.innerHTML = `<div class="chart-host" style="height:${height}px">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" preserveAspectRatio="none" role="img"
      aria-label="Revenue with detected anomalies" focusable="false">
      ${grid}${xTicks.join('')}
      ${expPts.length ? `<path d="${smoothPath(expPts)}" fill="none" stroke="#9a9a9a" stroke-width="1.5" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>` : ''}
      <path d="${smoothPath(linePts)}" fill="none" stroke="#282828" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
      ${marks}
    </svg></div>
    ${a11yTable('Detected anomalies', ['Date', 'Value', 'Expected', 'Deviation', 'Severity'],
      (anomalies || []).slice(0, 20).map((a) => [a.date, money(a.value), money(a.expected), `${a.deviation_pct}%`, a.severity]))}`;
}

/* ----------------------------------------------------- feature bars */
export function importanceChart(host, features, options = {}) {
  resetHost(host);
  const { labelKey = 'label', valueKey = 'importance_pct', emptyText = 'Feature importance is not available for this model.' } = options;
  const data = (features || []).filter((f) => Number(f[valueKey]) > 0);
  if (!data.length) { host.innerHTML = emptyState(emptyText); return; }
  const max = Math.max(...data.map((f) => Number(f[valueKey])));
  host.innerHTML = `<div class="bar-list">${data.map((f) => `
    <div class="bar-row">
      <div class="bar-row-head">
        <span class="bar-label">${esc(f[labelKey] || f.feature)}</span>
        <b class="tnum">${Number(f[valueKey]).toFixed(1)}%</b>
      </div>
      <div class="bar-track"><i style="width:${((Number(f[valueKey]) / max) * 100).toFixed(1)}%;background:var(--accent)"></i></div>
    </div>`).join('')}</div>`;
}

function emptyState(text) {
  return `<div class="state" style="padding:var(--sp-8) var(--sp-4)">
    <p class="state-text">${esc(text)}</p></div>`;
}
