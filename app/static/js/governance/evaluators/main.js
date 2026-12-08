// Governance > Evaluators: tab switching, the superadmin company picker and lazy tab loading.
import { $, $$, accessMessage, esc } from '../common.js';
import { call, closeDrawer, emit, modelDatalist, on, state } from './state.js';
import * as overview from './overview.js';
import * as simulator from './simulator.js';
import * as library from './library.js';
import * as datasets from './datasets.js';
import * as suites from './suites.js';
import * as runs from './runs.js';
import * as live from './live.js';

const TABS = { overview, simulator, library, datasets, suites, runs, live };
const loaded = new Set();

function panel(name) { return $(`[data-panel="${name}"]`); }

export function showTab(name, options = {}) {
    if (!TABS[name]) name = 'overview';
    $$('#evTabs .gv-tab').forEach((t) => t.setAttribute('aria-selected', String(t.dataset.tab === name)));
    $$('[data-panel]').forEach((p) => { p.hidden = p.dataset.panel !== name; });
    const url = new URL(window.location.href);
    url.searchParams.set('tab', name);
    window.history.replaceState(null, '', url);
    if (!loaded.has(name)) {
        loaded.add(name);
        TABS[name].init(panel(name), options);
    } else if (TABS[name].show) {
        TABS[name].show(options);
    }
}
on('navigate', ({ tab, ...options }) => showTab(tab, options));

function reloadAll() {
    loaded.clear();
    Object.keys(TABS).forEach((name) => { panel(name).innerHTML = ''; });
    const current = ($('#evTabs .gv-tab[aria-selected="true"]') || {}).dataset?.tab || 'overview';
    showTab(current);
}

function banners() {
    const s = state.meta.scope;
    const out = [];
    if (s.cross_company) {
        out.push(`<div class="gv-banner monitor">You are working on <strong>${esc(s.company_code || s.key)}</strong> as a superadmin. Its pipeline runs as that company's first active admin, and every change you make is recorded in the audit log.</div>`);
    }
    if (!state.meta.models.length) {
        out.push('<div class="gv-banner info">No models are configured for this company yet. Add one under Model Configuration to run the simulator or batch runs; you can still build datasets, evaluators and suites.</div>');
    }
    $('#evBanners').innerHTML = out.join('');
}

async function loadMeta() {
    state.meta = await call('/meta');
    const old = document.getElementById('evModelList');
    if (old) old.remove();
    document.body.insertAdjacentHTML('beforeend', modelDatalist());
    if (state.meta.scope.superadmin) {
        const sel = $('#evCompany');
        const own = state.meta.scope.key;
        sel.innerHTML = `<option value="">My company</option>${state.meta.companies.map((c) => `<option value="${esc(c.code)}" ${c.code === state.company ? 'selected' : ''}>${esc(c.name)} (${esc(c.code)})</option>`).join('')}`;
        if (!state.company) sel.value = '';
        $('#evCompanyWrap').hidden = false;
        sel.title = own;
    }
    banners();
}

async function start() {
    const params = new URLSearchParams(window.location.search);
    state.company = params.get('company') || '';
    try {
        await loadMeta();
    } catch (err) {
        $('#evPage').innerHTML = `<div class="gv-empty">${esc(accessMessage(err))}</div>`;
        return;
    }
    $$('#evTabs .gv-tab').forEach((t) => t.addEventListener('click', () => showTab(t.dataset.tab)));
    $('#evCompany').addEventListener('change', async (e) => {
        state.company = e.target.value;
        const url = new URL(window.location.href);
        if (state.company) url.searchParams.set('company', state.company); else url.searchParams.delete('company');
        window.history.replaceState(null, '', url);
        await loadMeta();
        reloadAll();
    });
    $('#evDrawerClose').addEventListener('click', closeDrawer);
    $('#evBackdrop').addEventListener('click', closeDrawer);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#evDrawer').hidden) closeDrawer(); });
    showTab(params.get('tab') || 'overview');
    emit('ready');
}

start();
