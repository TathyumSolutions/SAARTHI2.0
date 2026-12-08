// Governance > Security Guardrails: wiring.
import { $, $$, accessMessage, api, esc } from '../common.js';
import { renderRows } from './cards.js';
import { renderPanel } from './panel.js';
import { renderPipeline, renderProviders } from './providers.js';
import { state } from './state.js';

function banners() {
    const g = state.data.general;
    const out = [];
    if (!g.enabled) out.push('<div class="gv-banner off">Guardrails are switched off for your organisation. Turn them on under Settings › General.</div>');
    else if (g.monitor_mode) out.push('<div class="gv-banner monitor">Monitor mode: every active guardrail runs and is logged, but nothing is blocked, masked or regenerated. Switch to Enforce under Settings › General.</div>');
    (state.data.warnings || []).forEach((w) => out.push(`<div class="gv-banner info">${esc(w)}</div>`));
    $('#sgBanners').innerHTML = out.join('');
}

async function loadProviders() {
    if (state.providers && state.schemas) return;
    const [catalog, providers] = await Promise.all([api('/api/guardrails/catalog'), api('/api/guardrails/providers')]);
    state.schemas = catalog.provider_schemas;
    state.models = catalog.judge_models || [];
    state.providers = providers.providers;
}

async function render(refetch) {
    if (refetch) {
        state.data = await api('/api/guardrails/cards');
        await loadProviders();
    }
    banners();
    renderProviders(pickFamily, openProvider);
    renderPipeline();
    renderRows(openCard);
    renderPanel(render);
}

function pickFamily(key) {
    state.family = key;
    if (state.panel === 'provider') state.panel = 'empty';
    render(false);
}

function openCard(id) {
    state.selected = id;
    state.panel = 'detail';
    render(false);
    $('#sgPanel').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function openProvider() {
    state.panel = 'provider';
    state.providerType = null;
    render(false);
}

$$('#sgTabs [data-stage]').forEach((tab) => tab.addEventListener('click', () => {
    state.stage = tab.dataset.stage;
    $$('#sgTabs [data-stage]').forEach((t) => t.setAttribute('aria-selected', String(t === tab)));
    if (state.panel === 'detail') { state.panel = 'empty'; state.selected = null; }
    render(false);
}));

render(true).catch((e) => {
    $('#sgPage').innerHTML = `<div class="gv-banner off">${esc(accessMessage(e))}</div>`;
});
