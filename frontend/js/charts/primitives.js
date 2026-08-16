/**
 * Chart primitives — dependency-free SVG rendering.
 *
 * Why hand-rolled instead of a charting library: the app needs ~7 chart types
 * with a specific visual language. A general-purpose library would add
 * hundreds of KB for features we do not use, and would still need heavy theme
 * overrides. These render as plain SVG, are responsive by construction
 * (viewBox + preserveAspectRatio) and are keyboard/screen-reader accessible.
 */

import { esc } from '../utils/format.js';

export const PALETTE = ['#ff6900', '#f7a072', '#4d8c35', '#2c6e9b', '#b7791f', '#9b6a9b', '#c0392b', '#6c8ea4'];

export function niceScale(min, max, ticks = 5) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 1, step: 0.25, ticks: [0, 0.25, 0.5, 0.75, 1] };
  if (min === max) {
    const pad = Math.abs(min) * 0.1 || 1;
    min -= pad; max += pad;
  }
  const range = max - min;
  const rawStep = range / ticks;
  const mag = 10 ** Math.floor(Math.log10(Math.abs(rawStep) || 1));
  const norm = rawStep / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
  const niceMin = Math.floor(min / step) * step;
  const niceMax = Math.ceil(max / step) * step;
  const out = [];
  for (let v = niceMin; v <= niceMax + step * 0.001; v += step) out.push(Number(v.toFixed(10)));
  return { min: niceMin, max: niceMax, step, ticks: out };
}

/** Catmull-Rom -> cubic bezier for smooth but non-overshooting lines. */
export function smoothPath(points) {
  if (points.length === 0) return '';
  if (points.length < 3) return points.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
  let d = `M${points[0].x.toFixed(2)},${points[0].y.toFixed(2)}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i - 1] || points[i];
    const p1 = points[i];
    const p2 = points[i + 1];
    const p3 = points[i + 2] || p2;
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C${c1x.toFixed(2)},${c1y.toFixed(2)} ${c2x.toFixed(2)},${c2y.toFixed(2)} ${p2.x.toFixed(2)},${p2.y.toFixed(2)}`;
  }
  return d;
}

export function svgEl(width, height, inner, { label = '', desc = '' } = {}) {
  return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="100%" preserveAspectRatio="none"
    role="img" aria-label="${esc(label)}" focusable="false">${desc ? `<desc>${esc(desc)}</desc>` : ''}${inner}</svg>`;
}

/** Sparkline: tiny trend line used inside KPI cards. */
export function sparkline(values, { color = 'var(--accent)', height = 34, fill = true } = {}) {
  const data = (values || []).map(Number).filter(Number.isFinite);
  if (data.length < 2) return '<div class="subtle" style="font-size:11px">Not enough points</div>';

  const W = 200;
  const H = height;
  const pad = 3;
  const min = Math.min(...data);
  const max = Math.max(...data);
  const span = max - min || 1;
  const points = data.map((v, i) => ({
    x: pad + (i / (data.length - 1)) * (W - pad * 2),
    y: H - pad - ((v - min) / span) * (H - pad * 2),
  }));
  const line = smoothPath(points);
  const area = fill ? `<path d="${line} L${points[points.length - 1].x.toFixed(2)},${H} L${points[0].x.toFixed(2)},${H} Z" fill="url(#sparkfill)" opacity="0.16"/>` : '';
  const id = `sg${Math.random().toString(36).slice(2, 8)}`;

  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" role="img"
    aria-label="Trend sparkline" focusable="false">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="${color}" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="${color}" stop-opacity="0"/>
    </linearGradient></defs>
    ${fill ? `<path d="${line} L${points[points.length - 1].x.toFixed(2)},${H} L${points[0].x.toFixed(2)},${H} Z" fill="url(#${id})"/>` : ''}
    <path d="${line}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"
      vector-effect="non-scaling-stroke"/>
  </svg>`;
}

/** Attach a shared tooltip to a chart host element. */
export function makeTooltip(host) {
  let tip = host.querySelector('.chart-tooltip');
  if (!tip) {
    tip = document.createElement('div');
    tip.className = 'chart-tooltip';
    tip.setAttribute('role', 'status');
    tip.setAttribute('aria-live', 'polite');
    host.appendChild(tip);
  }
  return {
    show(html, x, y) {
      tip.innerHTML = html;
      tip.style.left = `${x}px`;
      tip.style.top = `${Math.max(y - 8, 24)}px`;
      tip.dataset.visible = 'true';
    },
    hide() { tip.dataset.visible = 'false'; },
    el: tip,
  };
}

/** Render an accessible data table fallback for screen readers. */
export function a11yTable(caption, headers, rows) {
  return `<table class="sr-only"><caption>${esc(caption)}</caption><thead><tr>${
    headers.map((h) => `<th>${esc(h)}</th>`).join('')
  }</tr></thead><tbody>${
    rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')
  }</tbody></table>`;
}
