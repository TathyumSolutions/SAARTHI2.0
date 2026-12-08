// The right-hand panel: guardrail details (with "Add as active guardrail") or the new-provider form.
import { $, $$, api, esc, fmt, toast } from '../common.js';
import { engineOn } from './cards.js';
import { readParams, renderParams, wireParams } from './params.js';
import { card, cardTokens, family, state } from './state.js';

function emptyPanel() {
    return `<h3>Guardrail details</h3>
        <p class="gv-muted" style="font-size:13px">Click <strong>+</strong> on any guardrail to see what it does, why it matters
        for Saarthi, what it costs in tokens, and to add it as the active check.</p>
        <p class="gv-muted">Saarthi is the default provider: every check runs on Saarthi unless you move it to a connected
        cloud provider. A check a provider does not offer stays where it is.</p>`;
}

function detailPanel(c) {
    const fam = family(state.family);
    const engines = c.engines[state.family] || [];
    const offered = engines.length > 0;
    const st = c.state;
    const isHere = st.enabled && st.family === state.family;
    const engine = isHere ? st.engine : (engines[0] || {}).engine;
    const engineInfo = engines.find((e) => e.engine === engine) || engines[0] || {};
    const famEngine = fam.engines.find((e) => e.engine === engine);
    const connected = state.family === 'saarthi' || (famEngine && famEngine.connected);
    const t = cardTokens(c, engine);
    const stateText = isHere ? `Active on ${fam.label}` : (st.enabled ? `Currently running on ${st.engine_label}` : 'Currently off');

    let body = '';
    if (!offered) {
        body = `<p class="gv-empty" style="text-align:left">${esc(fam.label)} does not offer this guardrail.
            ${st.enabled ? `It keeps running on ${esc(st.engine_label)}.` : 'It can run on Saarthi.'}</p>`;
    } else {
        const actions = c.actions.length ? `<label class="gv-field">Action on detection
            <select class="gv-select" id="sgAction">${c.actions.map((a) => `<option value="${esc(a[0])}" ${(st.action || c.actions[0][0]) === a[0] ? 'selected' : ''}>${esc(a[1])}</option>`).join('')}</select></label>` : '';
        const engineSelect = engines.length > 1 ? `<label class="gv-field">Engine
            <select class="gv-select" id="sgEngine">${engines.map((e) => `<option value="${esc(e.engine)}" ${e.engine === engine ? 'selected' : ''}>${esc(e.label)}</option>`).join('')}</select></label>`
            : `<label class="gv-field">Engine<input class="gv-input" value="${esc(engineInfo.label || '')}" readonly></label><input type="hidden" id="sgEngine" value="${esc(engine)}">`;
        const notConnected = connected ? '' : `<p class="gv-banner info" style="margin:0">${esc(engineInfo.label)} is not connected yet.
            <button type="button" class="gv-btn small" id="sgConnect">Connect it</button></p>`;
        const replaces = st.enabled && !isHere ? `<p class="gv-muted" style="color:#facc15">Now running on ${esc(st.engine_label)}. Adding it here moves the check to ${esc(fam.label)}.</p>` : '';
        const cta = isHere
            ? `<button type="button" class="gv-btn primary" id="sgSave">Save changes</button>
               <button type="button" class="gv-btn danger" id="sgOff">${state.family === 'saarthi' ? 'Turn off' : 'Move back to Saarthi'}</button>`
            : `<button type="button" class="gv-btn primary" id="sgAdd" ${connected ? '' : 'disabled'}>Add as active guardrail</button>`;
        body = `<div class="gv-grid2">${engineSelect}${actions}</div>
            <div id="sgParams">${renderParams(c, { models: state.models, piiTypes: state.data.pii_types })}</div>
            <div class="sg-tokens">
                <h4>Token usage ${t.measured ? '(measured)' : '(estimate)'}</h4>
                <div class="nums">
                    <div><div class="v">${fmt(t.in)}</div><div class="l">input tokens / question</div></div>
                    <div><div class="v">${fmt(t.out)}</div><div class="l">output tokens / question</div></div>
                    <div><div class="v">${t.latency != null ? `${fmt(t.latency)} ms` : '–'}</div><div class="l">average time</div></div>
                </div>
                <p class="gv-muted">${esc(engineInfo.billing || '')}</p>
            </div>
            ${notConnected}${replaces}
            ${c.notes ? `<p class="gv-muted">${esc(c.notes)}</p>` : ''}
            <div class="gv-actions">${cta}</div>
            <div class="gv-muted" id="sgMsg" role="status"></div>`;
    }
    return `<div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start">
            <div><div class="gv-muted">${c.stage === 'input' ? 'Input guardrail' : 'Output guardrail'} · ${esc(fam.label)}</div><h3>${esc(c.name)}</h3></div>
            <button type="button" class="gv-btn small" id="sgClose" aria-label="Close details">✕</button></div>
        <span class="gv-pill ${isHere ? 'ok' : ''}" style="align-self:flex-start">${esc(stateText)}</span>
        <div><h4>What it does</h4><p>${esc(c.what)}</p></div>
        <div><h4 class="why">Why it matters in Saarthi</h4><p>${esc(c.why)}</p></div>
        <div><h4>Example</h4><p class="gv-pre">${esc(c.example)}</p></div>
        ${body}`;
}

function fieldVisible(f, values) {
    return Object.entries(f.show_if || {}).every(([k, v]) => values[k] === v);
}

function providerPanel() {
    const types = Object.keys(state.schemas || {});
    const current = state.providerType || types[0];
    const schema = state.schemas[current];
    const row = (state.providers || []).find((p) => p.provider_type === current) || { config: {}, secrets_set: {} };
    const values = { ...row.config };
    const fields = schema.fields.map((f) => {
        const val = f.secret ? '' : (values[f.key] == null ? (f.default || '') : values[f.key]);
        const hidden = fieldVisible(f, values) ? '' : 'hidden';
        const placeholder = f.secret ? (row.secrets_set[f.key] ? 'Saved – leave blank to keep' : 'Not set') : (f.placeholder || '');
        let input;
        if (f.type === 'select') input = `<select class="gv-select" data-pf="${f.key}">${f.options.map((o) => `<option value="${esc(o[0])}" ${String(val) === o[0] ? 'selected' : ''}>${esc(o[1])}</option>`).join('')}</select>`;
        else if (f.type === 'textarea') input = `<textarea class="gv-textarea" data-pf="${f.key}" placeholder="${esc(placeholder)}"></textarea>`;
        else if (f.type === 'list') input = `<input class="gv-input" data-pf="${f.key}" value="${esc((val || []).join ? val.join(', ') : val)}">`;
        else input = `<input class="gv-input" data-pf="${f.key}" type="${f.type === 'password' ? 'password' : 'text'}" autocomplete="off" value="${esc(val)}" placeholder="${esc(placeholder)}">`;
        return `<label class="gv-field" data-field="${f.key}" ${hidden}>${esc(f.label + (f.required ? ' *' : ''))}${input}</label>`;
    }).join('');
    return `<div style="display:flex;justify-content:space-between;gap:10px;align-items:center">
            <h3>${row.configured ? 'Guardrail provider' : 'New guardrail provider'}</h3>
            <button type="button" class="gv-btn small" id="sgClose" aria-label="Close">✕</button></div>
        <label class="gv-field">Provider type<select class="gv-select" id="sgPType">${types.map((t) => `<option value="${t}" ${t === current ? 'selected' : ''}>${esc(state.schemas[t].label)}</option>`).join('')}</select></label>
        <p class="gv-muted">${esc(schema.help)}</p>
        <p class="gv-muted">${esc(schema.data_location)} Keys are encrypted at rest and never shown again. With "mask PII before cloud checks" on (Settings › Providers), Saarthi masks PII before text is sent.</p>
        <div id="sgPFields" style="display:flex;flex-direction:column;gap:10px">${fields}</div>
        <label class="gv-check"><input type="checkbox" id="sgPEnabled" ${row.enabled ? 'checked' : ''}> Enabled</label>
        <div class="gv-actions">
            <button type="button" class="gv-btn" id="sgPTest">Test connection</button>
            <button type="button" class="gv-btn primary" id="sgPSave">Save provider</button>
            ${row.configured ? '<button type="button" class="gv-btn danger" id="sgPDelete">Remove</button>' : ''}
        </div>
        <div class="gv-muted" id="sgPMsg" role="status">${row.last_test_message ? esc(row.last_test_message) : ''}</div>
        <p class="gv-muted">Once saved and enabled, pick the provider above and press + on the guardrails it should run.</p>`;
}

function providerValues() {
    const values = {};
    $$('#sgPFields [data-pf]').forEach((el) => { if (!el.closest('[data-field]').hidden) values[el.dataset.pf] = el.value; });
    return values;
}

export function renderPanel(reload) {
    const panel = $('#sgPanel');
    if (state.panel === 'detail' && state.selected) {
        const c = card(state.selected);
        panel.innerHTML = detailPanel(c);
        wireDetail(c, reload);
    } else if (state.panel === 'provider') {
        panel.innerHTML = providerPanel();
        wireProvider(reload);
    } else {
        panel.innerHTML = emptyPanel();
    }
    const close = $('#sgClose');
    if (close) close.addEventListener('click', () => { state.panel = 'empty'; state.selected = null; reload(false); });
}

async function saveCard(c, enabled, engine, reload) {
    const msg = $('#sgMsg');
    const body = { enabled, engine, version: state.data.version };
    const action = $('#sgAction');
    if (action) body.action = action.value;
    const params = $('#sgParams');
    if (params && enabled) body.params = readParams(params, c);
    try {
        if (msg) msg.textContent = 'Saving…';
        await api(`/api/guardrails/cards/${c.id}`, { method: 'PUT', body });
        toast(enabled ? `${c.name} is active on ${family(state.family).label}.` : `${c.name} updated.`);
        await reload(true);
    } catch (e) {
        if (msg) { msg.textContent = e.message; msg.style.color = '#F48771'; }
        toast(e.message, true);
    }
}

function wireDetail(c, reload) {
    const params = $('#sgParams');
    if (params) wireParams(params);
    const engineEl = () => $('#sgEngine');
    const add = $('#sgAdd');
    if (add) add.addEventListener('click', () => saveCard(c, true, engineEl().value, reload));
    const save = $('#sgSave');
    if (save) save.addEventListener('click', () => saveCard(c, true, engineEl().value, reload));
    const off = $('#sgOff');
    if (off) {
        off.addEventListener('click', () => {
            if (state.family === 'saarthi') saveCard(c, false, null, reload);
            else saveCard(c, true, engineOn(c, 'saarthi').engine, reload);
        });
    }
    const connect = $('#sgConnect');
    if (connect) {
        connect.addEventListener('click', () => {
            state.providerType = engineEl().value;
            state.panel = 'provider';
            reload(false);
        });
    }
}

function wireProvider(reload) {
    $('#sgPType').addEventListener('change', (ev) => { state.providerType = ev.target.value; renderPanel(reload); });
    $('#sgPFields').addEventListener('change', () => {
        const schema = state.schemas[$('#sgPType').value];
        const current = providerValues();
        schema.fields.forEach((f) => { const l = $(`[data-field="${f.key}"]`); if (l) l.hidden = !fieldVisible(f, current); });
    });
    const type = () => $('#sgPType').value;
    const msg = $('#sgPMsg');
    $('#sgPTest').addEventListener('click', async () => {
        msg.textContent = 'Testing…';
        try {
            const r = await api(`/api/guardrails/providers/${type()}/test`, { method: 'POST', body: { values: providerValues() } });
            msg.textContent = r.message; msg.style.color = r.ok ? '#4ec9b0' : '#F48771';
        } catch (e) { msg.textContent = e.message; msg.style.color = '#F48771'; }
    });
    $('#sgPSave').addEventListener('click', async () => {
        try {
            await api(`/api/guardrails/providers/${type()}`, { method: 'PUT', body: { values: providerValues(), enabled: $('#sgPEnabled').checked } });
            toast('Provider saved.');
            state.providers = null;
            await reload(true);
        } catch (e) { msg.textContent = e.message; msg.style.color = '#F48771'; }
    });
    const del = $('#sgPDelete');
    if (del) {
        del.addEventListener('click', async () => {
            // eslint-disable-next-line no-alert
            if (!window.confirm('Remove this provider connection? Guardrails using it fall back as set under Settings › Providers.')) return;
            await api(`/api/guardrails/providers/${type()}`, { method: 'DELETE' });
            state.providers = null;
            state.panel = 'empty';
            await reload(true);
        });
    }
}
