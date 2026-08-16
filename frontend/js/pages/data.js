/** Data — upload, validation, quality scoring and the preprocessing log. */

import { api, ApiError } from '../services/api.js';
import { getState, setState, markUpdated } from '../services/store.js';
import { esc, mediumDate, money, num, relativeTime } from '../utils/format.js';
import { emptyState, errorState, icon, sectionHead, skeletonCard, toast } from '../components/ui.js';

const MAX_MB = 25;

export const dataPage = {
  title: 'Data',
  heading: 'Data',
  subtitle: 'Upload a CSV, inspect quality, and see exactly what was changed.',

  async render(root, ctx) {
    root.innerHTML = skeletonCard({ height: 200 });

    let quality; let datasets; let preview;
    try {
      [datasets, quality, preview] = await Promise.all([
        api.datasets(),
        api.quality({ dataset_id: getState().datasetId || undefined }).catch(() => null),
        api.preview({ dataset_id: getState().datasetId || undefined, limit: 12 }).catch(() => null),
      ]);
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    const report = quality?.report || {};
    const breakdown = report.quality_breakdown || {};
    const score = quality?.quality_score ?? 0;

    root.innerHTML = `
      <section class="grid split-1-125">
        <div class="card">
          ${sectionHead('Upload a dataset', `CSV up to ${MAX_MB} MB`)}
          <div class="dropzone" data-dropzone tabindex="0" role="button"
            aria-label="Upload a CSV file. Click to browse or drop a file here.">
            <div class="state-icon" style="margin:0 auto">${icon('upload', { size: 22 })}</div>
            <p style="font-weight:var(--fw-semibold);margin-top:var(--sp-3)">Drop your CSV here</p>
            <p class="muted" style="font-size:var(--fs-sm)">or click to browse</p>
            <input type="file" accept=".csv,text/csv" hidden data-file-input>
          </div>
          <div data-upload-progress hidden class="mt-4">
            <div class="row-between mb-4">
              <span class="muted" data-progress-label>Uploading…</span>
              <b class="tnum" data-progress-value>0%</b>
            </div>
            <div class="meter"><i style="width:0%" data-progress-bar></i></div>
          </div>
          <div data-upload-error hidden class="mt-4"></div>
          <div class="mt-4">
            <p class="kpi-context">
              Your file is validated, cleaned and profiled on the server. Required: a date column and a
              revenue column (or unit price + quantity). Common column names are detected automatically —
              <code>invoice_date</code>, <code>sales</code>, <code>qty</code> and similar all work.
            </p>
          </div>
        </div>

        <div class="card">
          ${sectionHead('Data Quality', quality ? `${esc(quality.name)} · ${num(quality.rows)} rows × ${quality.columns} columns` : 'No dataset loaded')}
          ${quality ? `
            <div class="row" style="gap:var(--sp-5);align-items:flex-start">
              <div style="flex:none">
                ${qualityRing(score)}
              </div>
              <div class="flex-1 stack" style="gap:var(--sp-3)">
                ${Object.entries({
                  'Missing values': breakdown.missing_values,
                  'Duplicate records': breakdown.duplicate_records,
                  'Valid dates': breakdown.invalid_dates,
                  'Valid numerics': breakdown.invalid_numeric,
                }).map(([label, value]) => `<div>
                  <div class="row-between" style="font-size:var(--fs-sm)">
                    <span>${esc(label)}</span><b class="tnum">${(value ?? 0).toFixed(1)}%</b>
                  </div>
                  <div class="meter ${scoreClass(value)}"><i style="width:${Math.max(0, Math.min(100, value ?? 0))}%"></i></div>
                </div>`).join('')}
              </div>
            </div>
            ${(report.warnings || []).length ? `<div class="mt-5">
              <div class="eyebrow mb-4">Warnings</div>
              <ul class="stack" style="gap:var(--sp-2)">${report.warnings.map((w) => `<li class="row" style="align-items:flex-start;gap:var(--sp-2)">
                <span style="color:var(--warning)">${icon('alert', { size: 14 })}</span>
                <span style="font-size:var(--fs-sm)">${esc(w)}</span></li>`).join('')}</ul>
            </div>` : ''}
          ` : '<p class="muted">Load a dataset to see its quality profile.</p>'}
        </div>
      </section>

      ${quality ? `
      <section class="card mt-5">
        ${sectionHead('Preprocessing pipeline', 'Every transformation applied to your file, in order')}
        <ol class="stack" style="gap:var(--sp-3)">
          ${(report.transformations || []).map((t, i) => `<li class="row" style="align-items:flex-start;gap:var(--sp-3)">
            <span class="badge badge--accent" style="flex:none">${i + 1}</span>
            <div class="flex-1">
              <b>${esc(t.stage.replace(/_/g, ' '))}</b>
              <p class="muted" style="font-size:var(--fs-sm)">${esc(t.detail)}</p>
            </div>
            ${t.rows_affected ? `<span class="badge nowrap">${num(t.rows_affected)} rows</span>` : ''}
          </li>`).join('')}
        </ol>
        <div class="grid grid-4 mt-5">
          ${[['Rows in', num(report.rows_in)], ['Rows out', num(report.rows_out)],
             ['Duplicates removed', num(report.duplicates_removed)], ['Invalid dates dropped', num(report.invalid_dates_dropped)]]
            .map(([l, v]) => `<div><div class="decision-metric-label">${esc(l)}</div>
              <div class="tnum" style="font-size:var(--fs-lg);font-weight:var(--fw-semibold)">${esc(v)}</div></div>`).join('')}
        </div>
      </section>

      <section class="card mt-5">
        ${sectionHead('Column mapping', 'How your columns were matched to the internal schema')}
        <div class="table-wrap"><table class="data">
          <thead><tr><th>Source column</th><th>Mapped to</th><th>Type</th><th class="num">Missing</th><th class="num">Unique</th></tr></thead>
          <tbody>${(quality.schema || []).map((c) => {
            const source = Object.entries(report.mapping || {}).find(([, v]) => v === c.column)?.[0];
            return `<tr>
              <td class="mono">${esc(source || '—')}</td>
              <td><b>${esc(c.column)}</b></td>
              <td class="mono" style="font-size:11px">${esc(c.dtype)}</td>
              <td class="num">${num(c.missing)}</td>
              <td class="num">${c.unique === null ? '—' : num(c.unique)}</td>
            </tr>`;
          }).join('')}</tbody>
        </table></div>
        ${(report.derived_columns || []).length ? `<div class="mt-4">
          <div class="eyebrow mb-4">Derived fields</div>
          <div class="row wrap" style="gap:var(--sp-2)">
            ${report.derived_columns.map((d) => `<span class="badge badge--info">${esc(d)}</span>`).join('')}
          </div>
        </div>` : ''}
      </section>` : ''}

      ${preview?.rows?.length ? `<section class="card card--flush mt-5">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Data preview', `First ${preview.rows.length} of ${num(preview.total_rows)} processed rows`)}
        </div>
        <div class="table-wrap"><table class="data">
          <thead><tr>${preview.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead>
          <tbody>${preview.rows.map((r) => `<tr>${preview.columns.map((c) => {
            const v = r[c];
            const isNum = typeof v === 'number';
            return `<td class="${isNum ? 'num' : ''}">${v === null || v === undefined ? '<span class="subtle">—</span>' : esc(String(v))}</td>`;
          }).join('')}</tr>`).join('')}</tbody>
        </table></div>
      </section>` : ''}

      <section class="card card--flush mt-5">
        <div style="padding:var(--card-pad) var(--card-pad) var(--sp-4)">
          ${sectionHead('Datasets', `${(datasets.datasets || []).length} registered`)}
        </div>
        <div class="table-wrap"><table class="data">
          <thead><tr><th>Name</th><th>Source</th><th class="num">Rows</th><th class="num">Quality</th>
            <th>Range</th><th class="num">Revenue</th><th>Version</th><th></th></tr></thead>
          <tbody>${(datasets.datasets || []).map((d) => `<tr>
            <td><b>${esc(d.name)}</b>${d.is_active ? ' <span class="badge badge--success">active</span>' : ''}</td>
            <td><span class="badge">${esc(d.source)}</span></td>
            <td class="num">${num(d.rows)}</td>
            <td class="num">${d.quality_score.toFixed(1)}%</td>
            <td class="nowrap">${esc(d.date_start)} → ${esc(d.date_end)}</td>
            <td class="num">${esc(money(d.total_revenue))}</td>
            <td class="mono" style="font-size:11px">${esc(d.data_version)}</td>
            <td>
              <div class="row" style="gap:var(--sp-2)">
                ${d.is_active ? '' : `<button class="btn btn--sm" data-activate="${esc(d.id)}">Activate</button>`}
                ${d.source === 'demo' ? '' : `<button class="btn btn--sm btn--ghost" data-delete="${esc(d.id)}"
                  aria-label="Delete ${esc(d.name)}">Delete</button>`}
              </div>
            </td>
          </tr>`).join('')}</tbody>
        </table></div>
      </section>`;

    wireUpload(root, ctx);
    wireDatasetActions(root, ctx);
  },
};

function scoreClass(value) {
  if (value >= 95) return 'meter--success';
  if (value >= 80) return '';
  return 'meter--danger';
}

function qualityRing(score) {
  const r = 44;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - Math.max(0, Math.min(100, score)) / 100);
  const color = score >= 90 ? 'var(--success)' : score >= 70 ? 'var(--warning)' : 'var(--danger)';
  return `<svg width="112" height="112" viewBox="0 0 112 112" role="img"
    aria-label="Data quality score ${score.toFixed(1)} percent">
    <circle cx="56" cy="56" r="${r}" fill="none" stroke="#ececec" stroke-width="9"/>
    <circle cx="56" cy="56" r="${r}" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round"
      stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
      transform="rotate(-90 56 56)"/>
    <text x="56" y="52" text-anchor="middle" font-size="22" font-weight="600" fill="#282828">${score.toFixed(0)}%</text>
    <text x="56" y="68" text-anchor="middle" font-size="9.5" fill="#9a9a9a" letter-spacing="0.5">QUALITY</text>
  </svg>`;
}

function wireUpload(root, ctx) {
  const zone = root.querySelector('[data-dropzone]');
  const input = root.querySelector('[data-file-input]');
  if (!zone || !input) return;

  const progress = root.querySelector('[data-upload-progress]');
  const bar = root.querySelector('[data-progress-bar]');
  const value = root.querySelector('[data-progress-value]');
  const label = root.querySelector('[data-progress-label]');
  const errorBox = root.querySelector('[data-upload-error]');

  const showError = (error) => {
    errorBox.hidden = false;
    errorBox.innerHTML = `<div class="card" style="border-color:var(--danger);background:var(--danger-soft)">
      <b>${esc(error.message || 'Upload failed')}</b>
      <p style="font-size:var(--fs-sm);margin-top:6px">${esc(error.detail || '')}</p>
    </div>`;
  };

  const submit = async (file) => {
    errorBox.hidden = true;
    if (!file) return;
    if (!/\.csv$/i.test(file.name)) {
      showError(new ApiError('Unsupported file type', { detail: 'Only .csv files can be uploaded.' }));
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      showError(new ApiError('File too large', { detail: `${(file.size / 1024 / 1024).toFixed(1)} MB exceeds the ${MAX_MB} MB limit.` }));
      return;
    }

    progress.hidden = false;
    label.textContent = 'Uploading…';
    bar.style.width = '0%';
    value.textContent = '0%';

    try {
      const result = await api.upload(file, (p) => {
        bar.style.width = `${p}%`;
        value.textContent = `${p}%`;
        if (p >= 100) label.textContent = 'Validating and profiling…';
      });
      toast(`${result.dataset.name} loaded · ${num(result.dataset.rows)} rows · quality ${result.dataset.quality_score.toFixed(1)}%`, { type: 'success' });
      setState({ datasetId: result.dataset.id }, 'dataset');
      await ctx.reloadDatasets();
      ctx.navigate('overview');
    } catch (error) {
      progress.hidden = true;
      showError(error);
    }
  };

  zone.addEventListener('click', () => input.click());
  zone.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); }
  });
  input.addEventListener('change', () => submit(input.files?.[0]));

  ['dragenter', 'dragover'].forEach((evt) => zone.addEventListener(evt, (e) => {
    e.preventDefault(); zone.classList.add('dropzone--active');
  }));
  ['dragleave', 'drop'].forEach((evt) => zone.addEventListener(evt, (e) => {
    e.preventDefault();
    if (evt === 'dragleave' && zone.contains(e.relatedTarget)) return;
    zone.classList.remove('dropzone--active');
  }));
  zone.addEventListener('drop', (e) => submit(e.dataTransfer?.files?.[0]));
}

function wireDatasetActions(root, ctx) {
  root.querySelectorAll('[data-activate]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await api.activate(btn.dataset.activate);
        setState({ datasetId: btn.dataset.activate }, 'dataset');
        await ctx.reloadDatasets();
        toast('Dataset activated.', { type: 'success' });
        dataPage.render(root, ctx);
      } catch (error) {
        toast(error.message || 'Could not activate dataset.', { type: 'error' });
        btn.disabled = false;
      }
    });
  });

  root.querySelectorAll('[data-delete]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.delete;
      if (!window.confirm('Delete this dataset? This cannot be undone.')) return;
      btn.disabled = true;
      try {
        await api.deleteDataset(id);
        if (getState().datasetId === id) setState({ datasetId: null }, 'dataset');
        await ctx.reloadDatasets();
        toast('Dataset deleted.', { type: 'success' });
        dataPage.render(root, ctx);
      } catch (error) {
        toast(error.message || 'Could not delete dataset.', { type: 'error' });
        btn.disabled = false;
      }
    });
  });
}
