/**
 * API client.
 *
 * All network access goes through here so error shapes, timeouts and query
 * building stay consistent. Uses relative URLs so the app works behind any
 * proxy/CDN without configuration.
 */

const BASE = '/api/v1';
const DEFAULT_TIMEOUT = 45000;

export class ApiError extends Error {
  constructor(message, { status = 0, detail = '', code = 'error' } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

function buildQuery(params = {}) {
  const usp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '' || value === 'all') return;
    usp.append(key, String(value));
  });
  const qs = usp.toString();
  return qs ? `?${qs}` : '';
}

async function request(path, { method = 'GET', body, params, timeout = DEFAULT_TIMEOUT, raw = false } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  const init = { method, signal: controller.signal, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(`${BASE}${path}${buildQuery(params)}`, init);
  } catch (err) {
    clearTimeout(timer);
    if (err.name === 'AbortError') {
      throw new ApiError('The request timed out.', {
        code: 'timeout',
        detail: 'The server took too long to respond. It may be processing a large dataset.',
      });
    }
    throw new ApiError('Could not reach the server.', {
      code: 'network',
      detail: 'Check that the API is running and reachable.',
    });
  }
  clearTimeout(timer);

  if (raw) {
    if (!response.ok) throw new ApiError('Export failed.', { status: response.status });
    return response;
  }

  let payload = null;
  const text = await response.text();
  if (text) {
    try { payload = JSON.parse(text); } catch { payload = null; }
  }

  if (!response.ok) {
    throw new ApiError(payload?.error || 'Request failed', {
      status: response.status,
      detail: payload?.detail || response.statusText || 'Unexpected server response.',
      code: payload?.code || `http_${response.status}`,
    });
  }
  return payload;
}

export const api = {
  health: () => request('/health'),
  monitoring: () => request('/monitoring'),

  datasets: () => request('/data/datasets'),
  upload: (file, onProgress) => uploadWithProgress(file, onProgress),
  loadDemo: () => request('/data/demo', { method: 'POST' }),
  activate: (id) => request(`/data/activate/${encodeURIComponent(id)}`, { method: 'POST' }),
  deleteDataset: (id) => request(`/data/datasets/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  quality: (params) => request('/data/quality', { params }),
  preview: (params) => request('/data/preview', { params }),
  exportUrl: (params) => `${BASE}/data/export${buildQuery(params)}`,

  overview: (params) => request('/analytics/overview', { params }),
  sales: (params) => request('/analytics/sales', { params }),
  customers: (params) => request('/analytics/customers', { params }),
  products: (params) => request('/analytics/products', { params }),
  filters: (params) => request('/analytics/filters', { params }),

  forecast: (params) => request('/forecast', { params }),
  anomalies: (params) => request('/anomalies', { params }),
  insights: (params) => request('/insights', { params }),
  decisions: (params) => request('/decisions', { params }),

  ask: (payload) => request('/assistant/ask', { method: 'POST', body: payload }),
  prompts: () => request('/assistant/prompts'),

  modelStatus: (params) => request('/model/status', { params }),
  modelMetrics: (params) => request('/model/metrics', { params, timeout: 180000 }),
  retrain: (params) => request('/model/retrain', { method: 'POST', params, timeout: 180000 }),
  registry: () => request('/model/registry'),
};

/**
 * Upload with real progress events. fetch() cannot report upload progress,
 * so XMLHttpRequest is used here specifically for the progress bar.
 */
function uploadWithProgress(file, onProgress) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append('file', file);

    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}/data/upload`);
    xhr.timeout = 180000;

    xhr.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable && typeof onProgress === 'function') {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });

    xhr.addEventListener('load', () => {
      let payload = null;
      try { payload = JSON.parse(xhr.responseText); } catch { /* handled below */ }
      if (xhr.status >= 200 && xhr.status < 300 && payload) {
        resolve(payload);
      } else {
        reject(new ApiError(payload?.error || 'Upload failed', {
          status: xhr.status,
          detail: payload?.detail || 'The file could not be processed.',
          code: payload?.code || `http_${xhr.status}`,
        }));
      }
    });
    xhr.addEventListener('error', () => reject(new ApiError('Upload failed.', {
      code: 'network', detail: 'The connection was interrupted during upload.',
    })));
    xhr.addEventListener('timeout', () => reject(new ApiError('Upload timed out.', {
      code: 'timeout', detail: 'The file took too long to upload.',
    })));

    xhr.send(form);
  });
}
