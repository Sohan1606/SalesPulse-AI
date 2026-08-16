/** Decision Center — where evidence becomes a reviewable decision. */

import { api } from '../services/api.js';
import { getState, markUpdated, queryParams } from '../services/store.js';
import { esc, money, pct } from '../utils/format.js';
import { emptyState, errorState, icon, sectionHead, skeletonCard, toast } from '../components/ui.js';

/** Decision review status is a client-side workflow aid, held in memory. */
const reviewed = new Map();

export const decisionsPage = {
  title: 'Decision Center',
  heading: 'Decision Center',
  subtitle: 'Ranked actions, the evidence behind them, and the expected upside.',

  async render(root) {
    root.innerHTML = `<div class="grid grid-2">${skeletonCard({ height: 260 })}${skeletonCard({ height: 260 })}</div>`;

    let data;
    try {
      data = await api.decisions({ window: getState().window, dataset_id: getState().datasetId || undefined, limit: 6 });
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }
    markUpdated();

    const decisions = data.decisions || [];
    if (!decisions.length) {
      root.innerHTML = emptyState({
        title: 'No decisions to review',
        text: 'Nothing in the current period meets the threshold for a recommended action. Metrics are tracking normally.',
        iconName: 'check',
        primary: { label: 'View insights', action: 'goto-insights' },
      });
      return;
    }

    root.innerHTML = `
      <section class="grid grid-2" aria-label="Recommended decisions">
        ${decisions.map(decisionCard).join('')}
      </section>

      <section class="card card--warm mt-6">
        ${sectionHead('How these numbers are produced', 'Stated plainly, because they drive real choices')}
        <div class="grid grid-2" style="gap:var(--sp-5)">
          <div>
            <div class="eyebrow mb-4">Confidence</div>
            <p>${esc(data.confidence_note)}</p>
          </div>
          <div>
            <div class="eyebrow mb-4">Expected impact</div>
            <p>${esc(data.impact_note)}</p>
          </div>
        </div>
      </section>`;

    root.querySelectorAll('[data-decision-action]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const { decisionId, decisionAction } = btn.dataset;
        reviewed.set(decisionId, decisionAction);
        const card = root.querySelector(`[data-decision="${decisionId}"]`);
        if (card) {
          const status = card.querySelector('[data-status]');
          if (status) {
            status.innerHTML = decisionAction === 'approve'
              ? '<span class="badge badge--success">Approved</span>'
              : '<span class="badge">Dismissed</span>';
          }
          card.querySelectorAll('[data-decision-action]').forEach((b) => { b.disabled = true; });
        }
        toast(decisionAction === 'approve' ? 'Decision approved and logged for this session.' : 'Decision dismissed.',
          { type: decisionAction === 'approve' ? 'success' : 'info' });
      });
    });

    root.querySelectorAll('[data-toggle-evidence]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const panel = root.querySelector(`[data-evidence="${btn.dataset.toggleEvidence}"]`);
        if (!panel) return;
        const open = panel.hidden;
        panel.hidden = !open;
        btn.setAttribute('aria-expanded', String(open));
        btn.textContent = open ? 'Hide evidence' : `View evidence (${btn.dataset.count})`;
      });
    });
  },
};

function decisionCard(d) {
  const status = reviewed.get(d.id);
  const impact = d.expected_impact || {};
  const riskBadge = { High: 'danger', Medium: 'warning', Low: 'success' }[d.risk] || 'info';

  return `<article class="decision reveal" data-decision="${esc(d.id)}">
    <div class="row-between wrap">
      <span class="badge badge--accent">${esc(d.action_type)}</span>
      <span data-status>${status
        ? (status === 'approve' ? '<span class="badge badge--success">Approved</span>' : '<span class="badge">Dismissed</span>')
        : `<span class="badge badge--${riskBadge}">${esc(d.risk)} risk</span>`}</span>
    </div>

    <div>
      <p class="decision-headline">${esc(d.headline)}</p>
      <h3 class="decision-text mt-2">${esc(d.decision)}</h3>
    </div>

    <div class="decision-metrics">
      <div>
        <div class="decision-metric-label">Confidence</div>
        <div class="decision-metric-value accent">${d.confidence}%</div>
        <div class="kpi-context">heuristic</div>
      </div>
      <div>
        <div class="decision-metric-label">Modelled impact</div>
        <div class="decision-metric-value success">${impact.value_pct === null || impact.value_pct === undefined
          ? '—' : `+${impact.value_pct}%`}</div>
        <div class="kpi-context">${impact.value_abs ? esc(money(impact.value_abs)) : 'scenario'}</div>
      </div>
      <div>
        <div class="decision-metric-label">Evidence</div>
        <div class="decision-metric-value">${d.evidence_count}</div>
        <div class="kpi-context">signals</div>
      </div>
      <div>
        <div class="decision-metric-label">Risk</div>
        <div class="decision-metric-value">${esc(d.risk)}</div>
        <div class="kpi-context">${esc(d.severity)} severity</div>
      </div>
    </div>

    <div class="reasoning">
      <div class="reasoning-step">
        <span class="reasoning-tag">Observed</span>
        <p class="reasoning-body">${esc(d.observation)}</p>
      </div>
      <div class="reasoning-step">
        <span class="reasoning-tag">Why</span>
        <p class="reasoning-body">${esc(d.interpretation)}</p>
      </div>
    </div>

    <div>
      <button class="btn btn--sm btn--ghost" data-toggle-evidence="${esc(d.id)}"
        data-count="${d.evidence_count}" aria-expanded="false">View evidence (${d.evidence_count})</button>
      <div data-evidence="${esc(d.id)}" hidden class="mt-3">
        <div class="evidence-grid" style="border-top:none;padding-top:0">
          ${(d.evidence || []).map((e) => `<div class="evidence-item">
            <div class="evidence-label">${esc(e.label)}</div>
            <div class="evidence-value">${esc(e.value)}</div>
          </div>`).join('')}
        </div>
        <div class="mt-4">
          <div class="eyebrow mb-4">Confidence breakdown</div>
          <div class="confidence-bars">
            ${(d.confidence_breakdown || []).map((c) => `<div class="confidence-row" title="${esc(c.detail)}">
              <span class="muted nowrap">${esc(c.factor)}</span>
              <div class="meter"><i style="width:${Math.round((c.points / c.max) * 100)}%"></i></div>
              <b class="tnum" style="text-align:right">${c.points}</b>
            </div>`).join('')}
          </div>
        </div>
        <p class="kpi-context mt-3">Impact assumption: ${esc(impact.basis || 'not stated')}</p>
      </div>
    </div>

    <div class="decision-actions">
      <button class="btn btn--primary btn--sm" data-decision-action="approve" data-decision-id="${esc(d.id)}"
        ${status ? 'disabled' : ''}>${icon('check', { size: 14 })} Approve</button>
      <button class="btn btn--sm" data-decision-action="dismiss" data-decision-id="${esc(d.id)}"
        ${status ? 'disabled' : ''}>Dismiss</button>
    </div>
  </article>`;
}
