// Datasets: test questions (with expected behaviour) and calibration sets (human
// labels). Upload with column mapping, validation and a PII scan; import from the
// question bank or Query Logs; edit in a grid; every save is a version.
import { esc, fmt, toast, when } from '../common.js';
import { busy, call, closeDrawer, download, openDrawer, parseJSONField, state } from './state.js';

let root;
let current = null; // {dataset, rows, versions, version}

const GRID = {
    test: [['id', 'Id', 70], ['question', 'Question', 0], ['tags', 'Tags', 120], ['expected_route', 'Route', 90], ['expected_answer', 'Expected answer', 220]],
    calibration: [['id', 'Id', 70], ['evaluator', 'Evaluator', 140], ['question', 'Question', 0], ['output', 'Output judged', 220], ['label', 'Label', 80]],
};
const ROUTES = ['', 'DB', 'FILES', 'API', 'SPREADSHEET', 'MULTI', 'GENERAL'];

export function init(el) { root = el; list(); }
export function show() { if (!current) list(); }

const cell = (v) => (Array.isArray(v) ? v.join('; ') : v && typeof v === 'object' ? JSON.stringify(v) : v ?? '');

async function list() {
    current = null;
    let data;
    try { data = await call('/datasets'); } catch (e) { root.innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`; return; }
    root.innerHTML = `
        <div class="gv-head" style="margin-bottom:12px">
            <p class="gv-muted" style="margin:0;max-width:760px"><strong>Test datasets</strong> hold questions with what should happen: the route, tables, reference SQL or result, documents, facts, and the answer. Leave a column blank and the evaluators that need it are skipped, never failed. <strong>Calibration datasets</strong> hold recorded outputs with a human label, to measure how far an LLM judge agrees with people.</p>
            <div class="gv-actions"><button class="gv-btn primary" id="dsNew">New dataset</button>
                <button class="gv-btn" data-tpl="test">Test template</button><button class="gv-btn" data-tpl="calibration">Calibration template</button></div>
        </div>
        ${data.datasets.length ? `<table class="gv-table"><thead><tr><th>Dataset</th><th>Kind</th><th>Rows</th><th>Version</th><th>Updated</th></tr></thead><tbody>
        ${data.datasets.map((d) => `<tr class="clickable" data-id="${d.id}"><td><strong>${esc(d.name)}</strong><div class="gv-muted">${esc(d.description || '')}</div></td>
            <td><span class="gv-pill ${d.kind === 'calibration' ? 'info' : ''}">${esc(d.kind)}</span></td><td>${fmt(d.row_count)}</td><td>v${d.current_version}</td><td>${when(d.updated_at)}</td></tr>`).join('')}</tbody></table>`
        : '<div class="gv-empty">No datasets yet. Upload a CSV or Excel file, or import questions from the question bank or Query Logs.</div>'}`;
    root.querySelector('#dsNew').addEventListener('click', newDataset);
    root.querySelectorAll('[data-tpl]').forEach((b) => b.addEventListener('click', () => templateMenu(b.dataset.tpl)));
    root.querySelectorAll('[data-id]').forEach((tr) => tr.addEventListener('click', () => open(Number(tr.dataset.id))));
}

function templateMenu(kind) {
    const body = openDrawer(`${kind === 'test' ? 'Test' : 'Calibration'} dataset template`, `
        <p class="gv-muted">Download a template with every column and an example row. Only <strong>question</strong> is required${kind === 'calibration' ? ', with <strong>evaluator</strong>, <strong>output</strong> and <strong>label</strong>' : ''}.</p>
        <table class="gv-table"><tbody>${(state.meta.columns[kind] || []).map((c) => `<tr><td class="gv-mono">${esc(c.key)}</td><td class="gv-muted">${esc(c.label)}</td></tr>`).join('')}</tbody></table>
        <div class="gv-actions" style="margin-top:12px">${['csv', 'xlsx', 'json'].map((f) => `<button class="gv-btn" data-f="${f}">${f.toUpperCase()}</button>`).join('')}</div>`);
    body.querySelectorAll('[data-f]').forEach((b) => b.addEventListener('click', () => download('/datasets/template', { kind, format: b.dataset.f }).catch((e) => toast(e.message, true))));
}

// ---------------------------------------------------------------- new dataset

function newDataset() {
    const body = openDrawer('New dataset', `
        <div class="ev-stack">
            <div class="ev-row"><label class="gv-field">Name<input class="gv-input" id="ndName"></label>
                <label class="gv-field">Kind<select class="gv-select" id="ndKind"><option value="test">Test questions</option><option value="calibration">Calibration (human labels)</option></select></label></div>
            <label class="gv-field">Description<input class="gv-input" id="ndDesc"></label>
            <label class="gv-field">Start from<select class="gv-select" id="ndSource">
                <option value="upload">Upload a CSV, Excel or JSON file</option>
                <option value="bank">The regression question bank</option>
                <option value="logs">Query Logs (thumbs-down first)</option>
                <option value="blank">Empty: add rows in the grid</option></select></label>
            <div id="ndStep"></div>
        </div>`);
    const step = body.querySelector('#ndStep');
    let rows = [];
    let params = {};
    const finish = (n, extra = '') => `${extra}<p class="gv-muted">${fmt(n)} rows ready.</p>
        <label class="gv-check"><input type="checkbox" id="ndMask"> Mask personal data found in the rows</label>
        <div class="gv-actions" style="margin-top:10px"><button class="gv-btn primary" id="ndSave">Create dataset</button></div>`;
    const wireSave = (source) => step.querySelector('#ndSave').addEventListener('click', async (e) => {
        const name = body.querySelector('#ndName').value.trim();
        if (!name) { toast('Give the dataset a name.', true); return; }
        const done = busy(e.target, 'Saving…');
        try {
            const res = await call('/datasets', { method: 'POST', body: { name, kind: body.querySelector('#ndKind').value, description: body.querySelector('#ndDesc').value,
                rows, params, source, mask_pii: step.querySelector('#ndMask')?.checked } });
            closeDrawer();
            open(res.dataset.id);
        } catch (err) { toast(err.message, true); } finally { done(); }
    });
    const pii = (found) => (found && found.length ? `<div class="gv-banner monitor">Personal data found in ${found.length} place${found.length > 1 ? 's' : ''}: ${esc(found.slice(0, 5).map((f) => `${f.row || 'new row'} ${f.column} (${f.type})`).join('; '))}${found.length > 5 ? '…' : ''}. Mask it unless the test needs it.</div>` : '');

    const render = async () => {
        const src = body.querySelector('#ndSource').value;
        const kind = body.querySelector('#ndKind').value;
        rows = [];
        params = {};
        if (src === 'blank') { step.innerHTML = '<div class="gv-actions"><button class="gv-btn primary" id="ndSave">Create dataset</button></div>'; wireSave('grid'); return; }
        if (src === 'bank') {
            const { domains } = await call('/datasets/import/question-bank');
            step.innerHTML = `<label class="gv-field">Domain<select class="gv-select" id="ndDomain">${domains.map((d) => `<option>${esc(d)}</option>`).join('')}</select></label>
                <button class="gv-btn" id="ndLoad" style="margin-top:8px">Load questions</button><div id="ndOut"></div>`;
            step.querySelector('#ndLoad').addEventListener('click', async () => {
                const d = await call('/datasets/import/question-bank', {}, { domain: step.querySelector('#ndDomain').value });
                rows = d.rows; params = d.params || {};
                step.querySelector('#ndOut').innerHTML = finish(rows.length, '<p class="gv-muted">Questions come with their expected route, tables and the stored reference results.</p>');
                wireSave('question_bank');
            });
            return;
        }
        if (src === 'logs') {
            step.innerHTML = `<div class="ev-row"><label class="gv-field">From<input class="gv-input" type="date" id="ndSince"></label><label class="gv-field">To<input class="gv-input" type="date" id="ndUntil"></label>
                <label class="gv-field">Feedback<select class="gv-select" id="ndFb"><option value="">Any</option><option value="down">Thumbs down</option><option value="up">Thumbs up</option></select></label></div>
                <label class="gv-check" style="margin-top:8px"><input type="checkbox" id="ndGr"> Only questions with guardrail findings</label>
                <button class="gv-btn" id="ndLoad" style="margin-top:8px">Find questions</button><div id="ndOut"></div>`;
            step.querySelector('#ndLoad').addEventListener('click', async () => {
                const d = await call('/datasets/import/query-logs', {}, { since: step.querySelector('#ndSince').value, until: step.querySelector('#ndUntil').value,
                    feedback: step.querySelector('#ndFb').value, guardrail_findings: step.querySelector('#ndGr').checked ? '1' : '' });
                rows = d.rows;
                step.querySelector('#ndOut').innerHTML = finish(rows.length, `${pii(d.pii)}<p class="gv-muted">What Saarthi answered is pre-filled as the expected value. Review each row before relying on it: a thumbs-down answer is usually wrong.</p>`);
                wireSave('query_logs');
            });
            return;
        }
        step.innerHTML = `<label class="gv-field">File<input class="gv-input" type="file" id="ndFile" accept=".csv,.xlsx,.json"></label><div id="ndOut"></div>`;
        step.querySelector('#ndFile').addEventListener('change', async (e) => {
            const f = e.target.files[0];
            if (!f) return;
            const fd = new FormData();
            fd.append('file', f);
            fd.append('kind', kind);
            let parsed;
            try { parsed = await call('/datasets/parse', { method: 'POST', body: fd }); } catch (err) { toast(err.message, true); return; }
            const cols = state.meta.columns[kind];
            step.querySelector('#ndOut').innerHTML = `<h4 class="ev-sub">Match the columns <span class="gv-muted">${fmt(parsed.total)} rows found</span></h4>
                <table class="gv-table"><thead><tr><th>Column in your file</th><th>Saarthi column</th></tr></thead><tbody>
                ${parsed.headers.map((h) => `<tr><td>${esc(h)}</td><td><select class="gv-select" data-h="${esc(h)}"><option value="">Ignore</option>${cols.map((c) => `<option value="${c.key}" ${parsed.mapping[h] === c.key ? 'selected' : ''}>${esc(c.key)}</option>`).join('')}</select></td></tr>`).join('')}</tbody></table>
                <button class="gv-btn" id="ndCheck" style="margin-top:10px">Check rows</button><div id="ndChecked"></div>`;
            step.querySelector('#ndCheck').addEventListener('click', async () => {
                const mapping = {};
                step.querySelectorAll('[data-h]').forEach((s) => { if (s.value) mapping[s.dataset.h] = s.value; });
                const v = await call('/datasets/validate', { method: 'POST', body: { file: parsed.file, filename: parsed.filename, kind, mapping } });
                rows = v.rows;
                const errs = v.errors.length ? `<div class="gv-banner off">${v.errors.length} problem${v.errors.length > 1 ? 's' : ''}; those rows are left out:<ul style="margin:6px 0 0;padding-left:16px">${v.errors.slice(0, 12).map((x) => `<li>${x.line != null ? `Line ${x.line}: ` : ''}${esc(x.error)}</li>`).join('')}</ul></div>` : '';
                step.querySelector('#ndChecked').innerHTML = finish(rows.length, errs + pii(v.pii));
                wireSave('upload');
            });
        });
    };
    body.querySelector('#ndSource').addEventListener('change', render);
    body.querySelector('#ndKind').addEventListener('change', render);
    render();
}

// ---------------------------------------------------------------- one dataset

async function open(id, version) {
    try { current = await call(`/datasets/${id}`, {}, { version }); } catch (e) { toast(e.message, true); return; }
    renderDataset();
}

function renderDataset() {
    const { dataset: ds, rows, versions } = current;
    const cols = GRID[ds.kind];
    const latest = current.version === ds.current_version;
    const conns = state.meta.connections || [];
    root.innerHTML = `
        <div class="gv-head" style="margin-bottom:10px">
            <div><button class="gv-btn small" id="dsBack">← All datasets</button>
                <h3 style="margin:10px 0 2px">${esc(ds.name)} <span class="gv-pill ${ds.kind === 'calibration' ? 'info' : ''}">${esc(ds.kind)}</span> <span class="gv-pill">v${current.version ?? 0}</span></h3>
                <span class="gv-muted">${esc(ds.description || '')}</span></div>
            <div class="gv-actions">
                <select class="gv-select" id="dsVersion" aria-label="Version">${versions.map((v) => `<option value="${v.version}" ${v.version === current.version ? 'selected' : ''}>v${v.version} · ${fmt(v.row_count)} rows · ${esc(v.source || '')}</option>`).join('')}</select>
                <button class="gv-btn" id="dsParams">Placeholders</button>
                ${ds.kind === 'test' ? '<button class="gv-btn" id="dsSnap">Snapshot reference results</button><button class="gv-btn" id="dsDrift">Check data drift</button>' : ''}
                <button class="gv-btn" id="dsExport">Export CSV</button>
                <button class="gv-btn danger" id="dsArchive">Archive</button>
            </div>
        </div>
        ${!latest ? '<div class="gv-banner info">You are viewing an older version. Saving creates a new version from these rows.</div>' : ''}
        <div id="dsReport"></div>
        <div class="gv-scroll"><table class="gv-table ev-grid-edit"><thead><tr>${cols.map(([, l, w]) => `<th ${w ? `style="width:${w}px"` : ''}>${l}</th>`).join('')}<th style="width:60px">Active</th><th style="width:96px"></th></tr></thead>
        <tbody id="dsRows">${rows.map((r, i) => rowHtml(r, i, cols)).join('')}</tbody></table></div>
        <div class="gv-actions" style="margin-top:10px"><button class="gv-btn" id="dsAdd">Add row</button>
            <input class="gv-input" id="dsNote" placeholder="Change note (optional)" style="min-width:260px"><button class="gv-btn primary" id="dsSave">Save as a new version</button></div>
        ${conns.length ? '' : (ds.kind === 'test' ? '<p class="gv-muted">No PostgreSQL connection is visible, so reference snapshots and drift checks are unavailable.</p>' : '')}`;
    root.querySelector('#dsBack').addEventListener('click', list);
    root.querySelector('#dsVersion').addEventListener('change', (e) => open(ds.id, Number(e.target.value)));
    root.querySelector('#dsAdd').addEventListener('click', () => {
        const blank = ds.kind === 'test' ? { question: '', active: true } : { evaluator: '', question: '', output: '', label: '', active: true };
        current.rows.push(blank);
        root.querySelector('#dsRows').insertAdjacentHTML('beforeend', rowHtml(blank, current.rows.length - 1, cols));
        wireRows();
    });
    root.querySelector('#dsSave').addEventListener('click', save);
    root.querySelector('#dsExport').addEventListener('click', () => download(`/datasets/${ds.id}/export`, { version: current.version }).catch((e) => toast(e.message, true)));
    root.querySelector('#dsArchive').addEventListener('click', async () => {
        if (!window.confirm('Archive this dataset? Runs that used it keep their results.')) return;
        await call(`/datasets/${ds.id}`, { method: 'DELETE' });
        list();
    });
    root.querySelector('#dsParams').addEventListener('click', paramsDrawer);
    if (ds.kind === 'test') {
        root.querySelector('#dsSnap').addEventListener('click', (e) => refJob(e.target, 'snapshot'));
        root.querySelector('#dsDrift').addEventListener('click', (e) => refJob(e.target, 'drift'));
    }
    wireRows();
}

function rowHtml(r, i, cols) {
    return `<tr data-i="${i}">${cols.map(([k]) => `<td>${k === 'expected_route'
        ? `<select class="gv-select" data-k="${k}">${ROUTES.map((x) => `<option ${x === (r[k] || '') ? 'selected' : ''}>${x}</option>`).join('')}</select>`
        : `<input class="gv-input" data-k="${k}" value="${esc(cell(r[k]))}" ${k === 'id' && r.id ? 'readonly' : ''}>`}</td>`).join('')}
        <td style="text-align:center"><input type="checkbox" data-k="active" ${r.active !== false ? 'checked' : ''} aria-label="Active"></td>
        <td><button class="gv-btn small" data-more="${i}">All fields</button></td></tr>`;
}

function syncGrid() {
    root.querySelectorAll('#dsRows tr').forEach((tr) => {
        const r = current.rows[Number(tr.dataset.i)];
        tr.querySelectorAll('[data-k]').forEach((inp) => {
            const k = inp.dataset.k;
            if (k === 'active') r.active = inp.checked;
            else if (cell(r[k]) !== inp.value) r[k] = inp.value;
        });
    });
}

function wireRows() {
    root.querySelectorAll('[data-more]').forEach((b) => {
        b.onclick = () => { syncGrid(); rowDrawer(Number(b.dataset.more)); };
    });
}

function rowDrawer(i) {
    const r = current.rows[i];
    const cols = state.meta.columns[current.dataset.kind];
    const body = openDrawer(`Row ${r.id || '(new)'}`, `<div class="ev-stack">
        ${cols.map((c) => {
        const v = r[c.key];
        const isObj = v && typeof v === 'object' && !Array.isArray(v);
        const long = isObj || ['reference_sql', 'expected_answer', 'expected_logic', 'output', 'input', 'expected', 'expected_result', 'compare', 'params'].includes(c.key);
        return `<label class="gv-field">${esc(c.key)} <span class="gv-muted">${esc(c.label)}</span>${long
            ? `<textarea class="gv-textarea ${isObj || c.key === 'reference_sql' ? 'gv-mono' : ''}" data-f="${c.key}" data-json="${isObj ? 1 : 0}">${esc(isObj ? JSON.stringify(v, null, 2) : cell(v))}</textarea>`
            : `<input class="gv-input" data-f="${c.key}" value="${esc(cell(v))}" ${c.key === 'id' && r.id ? 'readonly' : ''}>`}</label>`;
    }).join('')}
        <div class="gv-actions"><button class="gv-btn primary" id="rdApply">Apply</button><button class="gv-btn danger" id="rdDelete">Delete row</button></div></div>`);
    body.querySelector('#rdApply').addEventListener('click', () => {
        try {
            body.querySelectorAll('[data-f]').forEach((el) => {
                const k = el.dataset.f;
                if (el.dataset.json === '1') r[k] = parseJSONField(el.value, k);
                else if (el.value !== cell(r[k])) r[k] = el.value;
            });
        } catch (e) { toast(e.message, true); return; }
        closeDrawer();
        renderDataset();
        toast('Row updated. Save the dataset to keep it.');
    });
    body.querySelector('#rdDelete').addEventListener('click', () => {
        current.rows.splice(i, 1);
        closeDrawer();
        renderDataset();
    });
}

async function save(e) {
    syncGrid();
    const rows = current.rows.filter((r) => String(r.question || '').trim() || r.id);
    const done = busy(e.target, 'Saving…');
    try {
        await call(`/datasets/${current.dataset.id}`, { method: 'PUT', body: { rows, note: root.querySelector('#dsNote').value, params: current.version_params } });
        toast('Saved as a new version.');
        open(current.dataset.id);
    } catch (err) { toast(err.message, true); } finally { done(); }
}

function paramsDrawer() {
    const body = openDrawer('Placeholder values', `
        <p class="gv-muted">Questions can contain {{placeholders}}, e.g. "Disbursals in {{month}}". Values here apply to every row; a row's own params override them. Keeping dates here lets the same dataset move forward in time.</p>
        <textarea class="gv-textarea gv-mono" id="ppJson" style="min-height:260px">${esc(JSON.stringify(current.version_params || current.dataset.params || {}, null, 2))}</textarea>
        <div class="gv-actions" style="margin-top:10px"><button class="gv-btn primary" id="ppApply">Apply</button></div>`);
    body.querySelector('#ppApply').addEventListener('click', () => {
        try { current.version_params = parseJSONField(body.querySelector('#ppJson').value, 'Placeholder values') || {}; } catch (e) { toast(e.message, true); return; }
        closeDrawer();
        toast('Placeholders updated. Save the dataset to keep them.');
    });
}

async function refJob(btn, kind) {
    const conns = state.meta.connections || [];
    if (!conns.length) { toast('No PostgreSQL connection is available.', true); return; }
    const connection_id = conns.length === 1 ? conns[0].id : Number(window.prompt(`Connection id (${conns.map((c) => `${c.id}: ${c.name}`).join(', ')})`, conns[0].id));
    if (!connection_id) return;
    const done = busy(btn, kind === 'snapshot' ? 'Running reference SQL…' : 'Checking…');
    const box = root.querySelector('#dsReport');
    try {
        if (kind === 'snapshot') {
            const { report } = await call(`/datasets/${current.dataset.id}/snapshot`, { method: 'POST', body: { connection_id } });
            box.innerHTML = `<div class="gv-banner info">${fmt(report.taken)} reference results stored as a new version.${report.failed && report.failed.length ? ` ${report.failed.length} failed: ${esc(report.failed.slice(0, 4).map((f) => `${f.id} (${f.error})`).join('; '))}` : ''}${report.drift && report.drift.length ? ` ${report.drift.length} changed since the last snapshot.` : ''}</div>`;
            open(current.dataset.id);
        } else {
            const { drift } = await call(`/datasets/${current.dataset.id}/drift`, { method: 'POST', body: { connection_id } });
            box.innerHTML = drift.length ? `<div class="gv-banner monitor">${drift.length} stored reference result${drift.length > 1 ? 's no longer match' : ' no longer matches'} the data: ${esc(drift.slice(0, 8).map((d) => d.id).join(', '))}. Take a new snapshot so data changes aren't counted as answer errors.</div>`
                : '<div class="gv-banner info">Every stored reference result still matches the data.</div>';
        }
    } catch (e) { toast(e.message, true); } finally { done(); }
}
