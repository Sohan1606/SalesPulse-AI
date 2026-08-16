/** Settings — configuration, capability disclosure and system information. */

import { api } from '../services/api.js';
import { getState, setState } from '../services/store.js';
import { duration, esc, num } from '../utils/format.js';
import { errorState, icon, sectionHead, skeletonCard, statusDot, toast } from '../components/ui.js';

export const settingsPage = {
  title: 'Settings',
  heading: 'Settings',
  subtitle: 'Configuration, capabilities and what this deployment can honestly claim.',

  async render(root, ctx) {
    root.innerHTML = skeletonCard({ height: 200 });

    let health; let prompts;
    try {
      [health, prompts] = await Promise.all([api.health(), api.prompts()]);
    } catch (error) {
      root.innerHTML = errorState(error);
      return;
    }

    const state = getState();

    root.innerHTML = `
      <section class="grid grid-2">
        <div class="card">
          ${sectionHead('Preferences', 'Applied to every analytics view')}
          <div class="stack" style="gap:var(--sp-4)">
            <div class="field">
              <label class="field-label" for="set-window">Default analysis window</label>
              <select class="control" id="set-window" data-setting="window">
                ${[7, 30, 90, 180, 365, 730].map((d) => `<option value="${d}" ${state.window === d ? 'selected' : ''}>
                  Last ${d} days</option>`).join('')}
              </select>
            </div>
            <div class="field">
              <label class="field-label" for="set-motion">Motion</label>
              <select class="control" id="set-motion" data-setting="motion">
                <option value="system">Follow system preference</option>
                <option value="reduced">Always reduce motion</option>
              </select>
              <p class="kpi-context">Animations already respect your operating system's reduced-motion setting.</p>
            </div>
          </div>
        </div>

        <div class="card">
          ${sectionHead('System health', `${esc(health.environment)} · v${esc(health.version)}`)}
          <div class="stack" style="gap:var(--sp-3)">
            ${Object.entries(health.components || {}).map(([name, c]) => `<div class="health-tile">
              ${statusDot(c.status)}
              <div class="flex-1">
                <div class="health-name">${esc(name.replace(/_/g, ' '))}</div>
                <div class="health-detail">${esc(c.detail || c.status)}</div>
              </div>
              <span class="badge">${esc(c.status)}</span>
            </div>`).join('')}
          </div>
          <div class="grid grid-2 mt-5">
            <div><div class="decision-metric-label">Uptime</div>
              <div style="font-weight:var(--fw-semibold)">${duration(health.metrics.uptime_seconds)}</div></div>
            <div><div class="decision-metric-label">Avg response</div>
              <div style="font-weight:var(--fw-semibold)">${health.metrics.avg_response_ms} ms</div></div>
          </div>
        </div>
      </section>

      <section class="card card--warm mt-5">
        ${sectionHead('What this build actually does', 'Capability disclosure — no overclaiming')}
        <div class="grid grid-2" style="gap:var(--sp-5)">
          ${capability('AI insights & assistant', 'Deterministic analytics engine', true,
            `Insights and assistant answers are produced by a rule-based analytical engine over computed
             statistics. Intent detection selects a query plan; the wording is generated from whatever the
             numbers turn out to be. No external LLM is called in this deployment. The
             <code>LLMProvider</code> interface lets one be plugged in without changing callers.`)}
          ${capability('Forecasting', 'Baseline statistical models', true,
            `Seasonal-naive-with-damped-drift and ridge regression on calendar features. The winner is chosen by
             rolling-origin backtest. Reported MAE/RMSE/MAPE are genuine out-of-sample numbers. This is a strong
             baseline, not a deep time-series model.`)}
          ${capability('Machine learning', 'scikit-learn, time-based holdout', true,
            `Random Forest classifier and regressor trained on the active dataset, evaluated on the most recent
             20% of orders. Feature importance is permutation importance — <b>not</b> SHAP.`)}
          ${capability('Anomaly detection', 'Rolling z-score + Isolation Forest', true,
            `Two independent methods. Points flagged by both are marked as higher confidence.`)}
          ${capability('Cloud deployment', 'Cloud-ready, not currently deployed', false,
            `Dockerfiles, docker-compose and a GitHub Actions pipeline are included and working. Nothing here is
             running on AWS/Azure/GCP — the README documents the target architecture rather than claiming a live
             cloud deployment.`)}
          ${capability('Decision confidence', 'Transparent heuristic', false,
            `Confidence is a bounded score built from evidence count, statistical strength, effect size, data
             volume and period coverage. Each component is shown in the Decision Center. It is not a model
             probability.`)}
        </div>
      </section>

      <section class="card card--warm mt-5">
        ${sectionHead('About the reasoning engine', 'How Falcon Analyst actually produces answers')}
        <div class="grid grid-2" style="gap:var(--sp-5)">
          <div>
            <p style="font-size:var(--fs-md);line-height:var(--lh-normal)">
              The current assistant uses a <b>deterministic analytics reasoning engine</b>. Intent detection
              selects a query plan, the plan executes against the computed analytics context, and the answer is
              composed from the values that come back. <b>No external LLM is called in this deployment.</b>
            </p>
            <p class="mt-3" style="font-size:var(--fs-md);line-height:var(--lh-normal)">
              The provider interface is designed so an LLM can be connected later
              <b>without changing the grounding layer</b> — it would receive the same structured evidence,
              so it could rephrase an answer but not invent facts.
            </p>
          </div>
          <div>
            <div class="eyebrow mb-4">Answer pipeline</div>
            <ol class="stack" style="gap:var(--sp-2)">
              ${['Question', 'Intent detection', 'Analytics query', 'Evidence assembly',
                 'Reasoning', 'Answer + evidence + action'].map((step, i) => `
                <li class="row" style="gap:var(--sp-3);align-items:center">
                  <span class="badge badge--accent" style="flex:none">${i + 1}</span>
                  <span>${esc(step)}</span>
                </li>`).join('')}
            </ol>
          </div>
        </div>
      </section>

      <section class="card mt-5">
        ${sectionHead('Assistant prompts', 'Suggested questions offered in the assistant panel')}
        <div class="row wrap" style="gap:var(--sp-2)">
          ${(prompts.prompts || []).map((p) => `<span class="badge badge--accent">${esc(p)}</span>`).join('')}
        </div>
        <p class="kpi-context mt-3">Engine: <b>${esc(prompts.engine)}</b></p>
      </section>

      <section class="card mt-5">
        ${sectionHead('API', 'The backend that powers every view')}
        <div class="row wrap" style="gap:var(--sp-3)">
          <a class="btn btn--sm" href="/api/docs" target="_blank" rel="noopener">Open API docs</a>
          <a class="btn btn--sm" href="/api/v1/health" target="_blank" rel="noopener">Health endpoint</a>
          <a class="btn btn--sm" href="/api/openapi.json" target="_blank" rel="noopener">OpenAPI schema</a>
        </div>
        <p class="kpi-context mt-3">
          Configuration is environment-driven (<code>DATABASE_URL</code>, <code>MAX_UPLOAD_MB</code>,
          <code>LLM_PROVIDER</code>, <code>LLM_API_KEY</code>). No secrets are stored in the codebase or shipped
          to the browser.
        </p>
      </section>`;

    root.querySelector('[data-setting="window"]')?.addEventListener('change', (e) => {
      setState({ window: Number(e.target.value) }, 'window');
      toast('Default window updated.', { type: 'success' });
    });

    root.querySelector('[data-setting="motion"]')?.addEventListener('change', (e) => {
      document.documentElement.dataset.motion = e.target.value;
      toast(e.target.value === 'reduced' ? 'Motion reduced.' : 'Following system preference.');
    });
  },
};

function capability(name, mode, isStrong, description) {
  return `<div>
    <div class="row-between mb-4">
      <b>${esc(name)}</b>
      <span class="badge badge--${isStrong ? 'success' : 'warning'}">${esc(mode)}</span>
    </div>
    <p style="font-size:var(--fs-sm);line-height:var(--lh-normal)">${description}</p>
  </div>`;
}
