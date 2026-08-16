/**
 * Application state.
 *
 * A tiny observable store: pages subscribe to the slices they care about and
 * re-render only on relevant change. Avoids a framework while keeping data flow
 * one-directional (action -> store -> render).
 */

const listeners = new Set();

const state = {
  datasetId: null,
  datasets: [],
  window: 90,
  filters: { region: '', category: '', segment: '', channel: '', product: '', country: '' },
  filterOptions: {},
  dateBounds: { min: '', max: '' },
  lastUpdated: null,
  health: null,
  refreshing: false,
};

export function getState() {
  return state;
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function emit(reason) {
  listeners.forEach((fn) => {
    try { fn(state, reason); } catch (err) { console.error('store listener failed', err); }
  });
}

export function setState(patch, reason = 'update') {
  Object.assign(state, patch);
  emit(reason);
}

export function setFilter(key, value) {
  state.filters = { ...state.filters, [key]: value };
  emit('filters');
}

export function resetFilters() {
  state.filters = { region: '', category: '', segment: '', channel: '', product: '', country: '' };
  emit('filters');
}

export function hasActiveFilters() {
  return Object.values(state.filters).some((v) => v !== '' && v !== null && v !== undefined);
}

/** Query params shared by every analytics endpoint. */
export function queryParams(extra = {}) {
  return {
    window: state.window,
    dataset_id: state.datasetId || undefined,
    ...state.filters,
    ...extra,
  };
}

export function markUpdated() {
  state.lastUpdated = new Date();
  emit('updated');
}
