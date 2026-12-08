// Shared state and helpers for the Evaluators page.
import { $, api, esc, pct } from '../common.js';

export const state = {
    meta: null,        // /meta: stages, rule types, templates, models, connections, companies, scope
    company: '',       // a superadmin may work on another company
    lastTrace: null,   // the simulator's latest result, for "try an evaluator"
};

const listeners = new Map();
export function on(event, fn) { (listeners.get(event) || listeners.set(event, []).get(event)).push(fn); }
export function emit(event, data) { (listeners.get(event) || []).forEach((fn) => fn(data)); }

export function url(path, params = {}) {
    const u = new URL(`/api/evaluators${path}`, window.location.origin);
    if (state.company) u.searchParams.set('company', state.company);
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') u.searchParams.set(k, v); });
    return u.pathname + u.search;
}

export const call = (path, options = {}, params = {}) => api(url(path, params), options);

/** Downloads a file response (exports, templates) through authFetch. */
export async function download(path, params = {}, options = {}) {
    const opts = { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } };
    if (opts.body && typeof opts.body !== 'string') opts.body = JSON.stringify(opts.body);
    // eslint-disable-next-line no-undef
    const res = await authFetch(url(path, params), opts);
    if (!res.ok) {
        let msg = `Download failed (${res.status})`;
        try { msg = (await res.json()).message || msg; } catch (e) { /* not JSON */ }
        throw new Error(msg);
    }
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const name = (disp.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i) || [])[1] || 'download';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = decodeURIComponent(name);
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// ---------------------------------------------------------------- labels

const Q_CLASS = { PASS: 'pass', PARTIAL: 'partial', REVIEW: 'review', FAIL: 'fail', ERROR: 'err', SKIPPED: '' };
const V_LABEL = { pass: 'Pass', partial: 'Partial', fail: 'Fail', error: 'Error', skipped: 'Skipped', na: 'N/A' };
const V_CLASS = { pass: 'pass', partial: 'partial', fail: 'fail', error: 'err', skipped: '', na: '' };
const RUN_CLASS = { completed: 'ok', running: 'info', queued: 'info', paused: 'warn', stopped: 'warn',
    interrupted: 'warn', failed: 'err', cancelled: '' };

export function queryPill(status) {
    if (!status) return '';
    const label = status.charAt(0) + status.slice(1).toLowerCase();
    return `<span class="gv-pill ${Q_CLASS[status] ?? ''}">${esc(label)}</span>`;
}
export function verdictPill(status) {
    return `<span class="gv-pill ${V_CLASS[status] ?? ''}">${esc(V_LABEL[status] || status)}</span>`;
}
export function runPill(status) {
    return `<span class="gv-pill ${RUN_CLASS[status] ?? ''}">${esc(status)}</span>`;
}
export function familyPill(family) {
    return `<span class="gv-pill ${family === 'llm' ? 'info' : ''}">${family === 'llm' ? 'LLM judge' : 'Rule'}</span>`;
}
export function scoreBar(score) {
    if (score == null) return '<span class="gv-muted">–</span>';
    const cls = score >= 0.8 ? '' : score >= 0.5 ? 'mid' : 'low';
    return `<div class="ev-bar ${cls}" title="${pct(score)}"><span style="width:${Math.round(score * 100)}%"></span></div>`;
}

export function stages() { return (state.meta && state.meta.stages.stages) || []; }
export function lanes() { return (state.meta && state.meta.stages.lanes) || []; }
export function byStageOrder(entries) {
    const order = Object.fromEntries(stages().map((s, i) => [s.key, i]));
    return [...entries].sort((a, b) => (order[a[0]] ?? 99) - (order[b[0]] ?? 99));
}
export function stageName(key) { const s = stages().find((x) => x.key === key); return s ? s.name : key; }
export function routeName(key) { return (state.meta && state.meta.route_labels[key]) || key || '–'; }

export function modelOptions(selected = '', { blank = '' } = {}) {
    const models = (state.meta && state.meta.models) || [];
    const opts = models.map((m) => `<option value="${esc(m.model)}" ${m.model === selected ? 'selected' : ''}>${esc(m.name)}${m.provider ? ` · ${esc(m.provider)}` : ''}</option>`);
    if (selected && !models.some((m) => m.model === selected)) opts.unshift(`<option value="${esc(selected)}" selected>${esc(selected)}</option>`);
    return (blank ? `<option value="">${esc(blank)}</option>` : '') + opts.join('');
}
export function stageOptions(selected = '', { blank = '' } = {}) {
    return (blank ? `<option value="">${esc(blank)}</option>` : '')
        + stages().map((s) => `<option value="${s.key}" ${s.key === selected ? 'selected' : ''}>${esc(s.name)}</option>`).join('');
}

/** A text field that suggests model names but takes any. */
export function modelInput(id, value = '', placeholder = 'Model') {
    return `<input class="gv-input" id="${id}" list="evModelList" value="${esc(value)}" placeholder="${esc(placeholder)}">`;
}
export function modelDatalist() {
    const models = (state.meta && state.meta.models) || [];
    return `<datalist id="evModelList">${models.map((m) => `<option value="${esc(m.model)}">${esc(m.name)}</option>`).join('')}</datalist>`;
}

// ---------------------------------------------------------------- drawer

let onClose = null;
export function openDrawer(title, html, { onClosed } = {}) {
    $('#evDrawerTitle').textContent = title;
    $('#evDrawerBody').innerHTML = html;
    $('#evDrawer').hidden = false;
    $('#evBackdrop').hidden = false;
    onClose = onClosed || null;
    $('#evDrawerBody').scrollTop = 0;
    return $('#evDrawerBody');
}
export function closeDrawer() {
    $('#evDrawer').hidden = true;
    $('#evBackdrop').hidden = true;
    const fn = onClose;
    onClose = null;
    if (fn) fn();
}
export function drawerBody() { return $('#evDrawerBody'); }

export function sparkline(values, width = 140, height = 34) {
    const pts = values.filter((v) => v != null);
    if (pts.length < 2) return '';
    const step = width / (pts.length - 1);
    const y = (v) => height - 3 - v * (height - 6);
    const d = pts.map((v, i) => `${i ? 'L' : 'M'}${(i * step).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
    const last = pts[pts.length - 1];
    return `<svg class="ev-spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Pass-rate trend"><path d="${d}"/><circle cx="${width}" cy="${y(last).toFixed(1)}" r="2.5"/></svg>`;
}

export function busy(button, text = 'Working…') {
    const original = button.innerHTML;
    button.disabled = true;
    button.textContent = text;
    return () => { button.disabled = false; button.innerHTML = original; };
}

export function parseJSONField(text, label) {
    const t = String(text || '').trim();
    if (!t) return null;
    try { return JSON.parse(t); } catch (e) { throw new Error(`${label} is not valid JSON.`); }
}
