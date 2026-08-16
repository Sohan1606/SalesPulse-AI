/** Formatting helpers. Consistent number/date presentation across the app. */

const currency0 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const currency2 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 });
const number0 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const number1 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });

export function money(value, { compact = true } = {}) {
  const v = Number(value);
  if (!Number.isFinite(v)) return '—';
  if (!compact) return currency2.format(v);
  const abs = Math.abs(v);
  if (abs >= 1_000_000_000) return `$${number1.format(v / 1_000_000_000)}B`;
  if (abs >= 1_000_000) return `$${number1.format(v / 1_000_000)}M`;
  if (abs >= 10_000) return `$${number1.format(v / 1_000)}K`;
  if (abs >= 1_000) return currency0.format(v);
  return currency2.format(v);
}

export function num(value, { compact = false } = {}) {
  const v = Number(value);
  if (!Number.isFinite(v)) return '—';
  if (compact) {
    const abs = Math.abs(v);
    if (abs >= 1_000_000) return `${number1.format(v / 1_000_000)}M`;
    if (abs >= 10_000) return `${number1.format(v / 1_000)}K`;
  }
  return number0.format(v);
}

export function pct(value, { digits = 1, sign = false } = {}) {
  const v = Number(value);
  if (!Number.isFinite(v)) return '—';
  const formatted = v.toFixed(digits);
  return `${sign && v > 0 ? '+' : ''}${formatted}%`;
}

export function metricValue(value, format) {
  switch (format) {
    case 'currency': return money(value);
    case 'percent': return pct(value);
    case 'number': return num(value, { compact: true });
    default: return num(value);
  }
}

export function deltaClass(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return 'delta--flat';
  const v = Number(value);
  if (v > 0.05) return 'delta--up';
  if (v < -0.05) return 'delta--down';
  return 'delta--flat';
}

export function deltaArrow(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '';
  const v = Number(value);
  if (v > 0.05) return '↑';
  if (v < -0.05) return '↓';
  return '→';
}

export function shortDate(iso) {
  if (!iso) return '';
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export function mediumDate(iso) {
  if (!iso) return '';
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function relativeTime(date) {
  if (!date) return 'never';
  const then = date instanceof Date ? date : new Date(date);
  const seconds = Math.floor((Date.now() - then.getTime()) / 1000);
  if (seconds < 5) return 'just now';
  if (seconds < 60) return `${seconds} seconds ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? '' : 's'} ago`;
}

export function duration(seconds) {
  const s = Number(seconds) || 0;
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function titleCase(text) {
  return String(text || '').replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Escape untrusted text before inserting into innerHTML. */
export function esc(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/**
 * Minimal, safe markdown subset for assistant answers:
 * **bold**, `code`, bullet lines and paragraphs. Input is escaped first.
 */
export function miniMarkdown(text) {
  const safe = esc(text);
  const blocks = safe.split(/\n{2,}/);
  return blocks.map((block) => {
    const lines = block.split('\n');
    const isList = lines.every((l) => /^\s*[•\-*]\s+/.test(l) || l.trim() === '');
    const inline = (s) => s
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/`(.+?)`/g, '<code>$1</code>');
    if (isList) {
      const items = lines.filter((l) => l.trim()).map((l) => `<li>${inline(l.replace(/^\s*[•\-*]\s+/, ''))}</li>`).join('');
      return `<ul class="md-list">${items}</ul>`;
    }
    return `<p>${lines.map(inline).join('<br>')}</p>`;
  }).join('');
}
