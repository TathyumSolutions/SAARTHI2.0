// Evaluators: built-in library plus the company's own. Create, edit (each save
// is a new version), clone, archive, try on the last simulator trace, calibrate.
import { esc, lines, pct, toast, when } from '../common.js';
import {
    busy, call, closeDrawer, familyPill, modelInput, openDrawer, parseJSONField, routeName,
    stageName, stageOptions, stages, state, verdictPill,
} from './state.js';

let root;
let all = [];

export function init(el) {
    root = el;
    root.innerHTML = `
        <div class="gv-head" style="margin-bottom:12px">
            <div class="ev-row">
                <label class="gv-field">Stage<select class="gv-select" id="libStage">${stageOptions('', { blank: 'All stages' })}</select></label>
                <label class="gv-field">Family<select class="gv-select" id="libFamily"><option value="">Rules and LLM judges</option><option value="rule">Rules</option><option value="llm">LLM judges</option></select></label>
                <label class="gv-field">Search<input class="gv-input" id="libSearch" placeholder="Name, type or tag"></label>
            </div>
            <div class="gv-actions"><button class="gv-btn primary" id="libNew">New evaluator</button></div>
        </div>
        <p class="gv-muted" style="margin:0 0 12px">Rules are deterministic checks: cheap, fast and exact. LLM judges grade what rules can't, such as correctness of meaning or faithfulness, at the cost of a model call; calibrate them against human labels before trusting them for critical checks. Built-in evaluators can't be edited: clone one to adapt it.</p>
        <div class="gv-scroll"><table class="gv-table" id="libTable"></table></div>`;
    ['#libStage', '#libFamily'].forEach((s) => root.querySelector(s).addEventListener('change', render));
    root.querySelector('#libSearch').addEventListener('input', render);
    root.querySelector('#libNew').addEventListener('click', () => editor(null));
    load();
}

export function show() { load(); }

async function load() {
    try { all = (await call('/evaluators')).evaluators; } catch (e) { toast(e.message, true); return; }
    render();
}

function typeLabel(ev) {
    const list = ev.family === 'llm' ? state.meta.templates : state.meta.rule_types;
    const t = list.find((x) => x.key === ev.type);
    return t ? t.label : ev.type;
}

function render() {
    const stage = root.querySelector('#libStage').value;
    const fam = root.querySelector('#libFamily').value;
    const q = root.querySelector('#libSearch').value.trim().toLowerCase();
    const rows = all.filter((e) => (!stage || e.stages.includes(stage)) && (!fam || e.family === fam)
        && (!q || `${e.name} ${e.type} ${(e.tags || []).join(' ')} ${e.description}`.toLowerCase().includes(q)));
    root.querySelector('#libTable').innerHTML = `<thead><tr><th>Evaluator</th><th>Family</th><th>Check</th><th>Stages</th><th>Severity</th><th>Agreement</th><th>Version</th></tr></thead>
        <tbody>${rows.map((e) => `<tr class="clickable" data-id="${e.id}"><td><strong>${esc(e.name)}</strong>${e.is_builtin ? ' <span class="gv-pill">Built-in</span>' : ''}</td>
            <td>${familyPill(e.family)}</td><td>${esc(typeLabel(e))}</td><td>${esc(e.stage_names.join(', '))}</td>
            <td><span class="gv-pill ${e.severity === 'critical' ? 'fail' : e.severity === 'major' ? 'warn' : ''}">${esc(e.severity)}</span></td>
            <td>${e.family === 'llm' ? (e.calibration ? `κ ${e.calibration.kappa != null ? e.calibration.kappa.toFixed(2) : '–'}` : '<span class="gv-muted">not calibrated</span>') : '<span class="gv-muted">n/a</span>'}</td>
            <td>v${e.version}</td></tr>`).join('') || '<tr><td colspan="7" class="gv-muted">No evaluators match.</td></tr>'}</tbody>`;
    root.querySelectorAll('[data-id]').forEach((tr) => tr.addEventListener('click', () => detail(Number(tr.dataset.id))));
}

// ---------------------------------------------------------------- detail

async function detail(id) {
    const d = await call(`/evaluators/${id}`);
    const e = d.evaluator;
    const cal = e.calibration;
    const body = openDrawer(e.name, `
        <div class="ev-chiplist" style="margin-bottom:10px">${familyPill(e.family)} <span class="gv-pill">${esc(typeLabel(e))}</span> <span class="gv-pill">v${e.version}</span>${e.is_builtin ? ' <span class="gv-pill">Built-in</span>' : ''}</div>
        <p class="gv-muted">${esc(e.description || 'No description.')}</p>
        <dl class="ev-kv"><dt>Stages</dt><dd>${esc(e.stage_names.join(', '))}</dd>
            <dt>Routes</dt><dd>${e.routes.length ? esc(e.routes.map(routeName).join(', ')) : 'All'}</dd>
            <dt>Pass / partial at</dt><dd>${e.pass_threshold}${e.partial_threshold != null ? ` / ${e.partial_threshold}` : ''}</dd>
            <dt>Severity, weight</dt><dd>${esc(e.severity)}, ${e.weight}</dd>
            <dt>Inputs</dt><dd><pre class="gv-pre">${esc(JSON.stringify(e.inputs, null, 2))}</pre></dd>
            <dt>Settings</dt><dd><pre class="gv-pre">${esc(JSON.stringify(e.params, null, 2))}</pre></dd>
            ${e.family === 'llm' ? `<dt>Agreement</dt><dd>${cal ? `κ ${cal.kappa ?? '–'} · accuracy ${pct(cal.accuracy)} · precision ${pct(cal.precision)} · recall ${pct(cal.recall)} on ${cal.rows} rows (${when(cal.measured_at)})` : 'Not calibrated.'}</dd>` : ''}
        </dl>
        <div class="gv-actions" style="margin-top:14px">
            ${d.editable ? '<button class="gv-btn primary" id="evEdit">Edit</button>' : ''}
            <button class="gv-btn" id="evClone">Clone</button>
            <button class="gv-btn" id="evTry">Try on the last simulator trace</button>
            <button class="gv-btn" id="evCal">Calibrate</button>
            ${!e.is_builtin ? '<button class="gv-btn danger" id="evArchive">Archive</button>' : ''}
        </div>
        <div id="evOut" style="margin-top:12px"></div>
        <h4 class="ev-sub">Versions</h4>
        <table class="gv-table"><thead><tr><th>Version</th><th>Note</th><th>Saved</th></tr></thead><tbody>
        ${d.versions.map((v) => `<tr><td>v${v.version}</td><td>${esc(v.note || '')}</td><td>${when(v.created_at)}</td></tr>`).join('')}</tbody></table>`);
    if (d.editable) body.querySelector('#evEdit').addEventListener('click', () => editor(e));
    body.querySelector('#evClone').addEventListener('click', async () => {
        try { const r = await call(`/evaluators/${id}/clone`, { method: 'POST', body: {} }); toast('Cloned.'); await load(); editor(r.evaluator); } catch (err) { toast(err.message, true); }
    });
    body.querySelector('#evTry').addEventListener('click', () => tryIt(body, { evaluator_id: id }, e.stages[0]));
    body.querySelector('#evCal').addEventListener('click', () => calibrateForm(body, e));
    if (!e.is_builtin) {
        body.querySelector('#evArchive').addEventListener('click', async () => {
            if (!window.confirm('Archive this evaluator? Suites that use it keep their pinned version.')) return;
            await call(`/evaluators/${id}`, { method: 'DELETE' });
            closeDrawer();
            load();
        });
    }
}

async function tryIt(body, data, stage) {
    const out = body.querySelector('#evOut');
    if (!state.lastTrace) { out.innerHTML = '<div class="gv-banner info">Run a question in the Simulator first; the evaluator is then tried on that trace.</div>'; return; }
    try {
        const { verdict } = await call('/evaluators/try', { method: 'POST', body: { ...data, stage, trace: state.lastTrace, judge_model: body.querySelector('#edJudge')?.value || '' } });
        out.innerHTML = `<div class="gv-card"><div class="ev-verdict">${verdictPill(verdict.status)}<div><strong>${esc(stageName(verdict.stage))}</strong><div class="gv-muted">${esc([].concat(verdict.reasons || []).join(' '))}</div></div><span>${verdict.score != null ? verdict.score.toFixed(2) : ''}</span></div></div>`;
    } catch (err) { out.innerHTML = `<div class="gv-banner off">${esc(err.message)}</div>`; }
}

async function calibrateForm(body, e) {
    const out = body.querySelector('#evOut');
    const { datasets } = await call('/datasets', {}, { kind: 'calibration' });
    if (!datasets.length) {
        out.innerHTML = `<div class="gv-banner info">Add a calibration dataset on the Datasets tab: recorded outputs with a human label (pass, partial, fail) and this evaluator's name, built-in key (${esc(e.builtin_key || '–')}) or id (${e.id}) in the evaluator column.</div>`;
        return;
    }
    out.innerHTML = `<div class="gv-card ev-stack"><div class="ev-row">
        <label class="gv-field">Calibration dataset<select class="gv-select" id="calDs">${datasets.map((d) => `<option value="${d.id}">${esc(d.name)} (${d.row_count} rows)</option>`).join('')}</select></label>
        ${e.family === 'llm' ? `<label class="gv-field">Judge model${modelInput('calJudge', (e.params || {}).judge_model || '')}</label>` : ''}</div>
        <button class="gv-btn primary" id="calGo">Measure agreement</button><div id="calOut"></div></div>`;
    out.querySelector('#calGo').addEventListener('click', async (ev) => {
        const done = busy(ev.target, 'Measuring…');
        try {
            const { calibration: c } = await call(`/evaluators/${e.id}/calibrate`, { method: 'POST', body: { dataset_id: Number(out.querySelector('#calDs').value), judge_model: out.querySelector('#calJudge')?.value || '' } });
            out.querySelector('#calOut').innerHTML = `<div class="gv-kpis" style="margin-top:10px">
                ${[['Kappa', c.kappa != null ? c.kappa.toFixed(2) : '–'], ['Accuracy', pct(c.accuracy)], ['Precision', pct(c.precision)], ['Recall', pct(c.recall)], ['Rows', c.rows]].map(([k, v]) => `<div class="gv-kpi"><div class="ev-kpi-label">${k}</div><div class="ev-kpi-value">${v}</div></div>`).join('')}</div>
                ${c.note ? `<p class="gv-muted">${esc(c.note)}</p>` : ''}
                <p class="gv-muted">Kappa corrects for chance: above 0.6 is substantial agreement, above 0.8 near-perfect.${c.errors ? ` ${c.errors} rows could not be graded.` : ''}</p>
                ${c.disagreements.length ? `<table class="gv-table"><thead><tr><th>Row</th><th>Human</th><th>Evaluator</th><th>Why</th></tr></thead><tbody>${c.disagreements.map((x) => `<tr><td>${esc(x.id)}</td><td>${esc(x.human)}</td><td>${esc(x.evaluator)}</td><td class="gv-muted">${esc(x.reason)}</td></tr>`).join('')}</tbody></table>` : ''}`;
            load();
        } catch (err) { toast(err.message, true); } finally { done(); }
    });
}

// ---------------------------------------------------------------- editor

function paramField(p, value) {
    const v = value !== undefined ? value : p.default;
    const id = `edP_${p.key}`;
    if (p.type === 'bool') return `<label class="gv-check"><input type="checkbox" id="${id}" ${v ? 'checked' : ''}> ${esc(p.label)}</label>`;
    if (p.type === 'select') return `<label class="gv-field">${esc(p.label)}<select class="gv-select" id="${id}">${(p.options || []).map(([k, l]) => `<option value="${esc(k)}" ${k === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>`;
    if (p.type === 'list') return `<label class="gv-field">${esc(p.label)}<textarea class="gv-textarea gv-mono" id="${id}">${esc((v || []).join('\n'))}</textarea></label>`;
    if (p.type === 'json' || p.type === 'object') return `<label class="gv-field">${esc(p.label)}<textarea class="gv-textarea gv-mono" id="${id}">${esc(v != null ? JSON.stringify(v, null, 2) : '')}</textarea></label>`;
    if (p.type === 'number') return `<label class="gv-field">${esc(p.label)}<input class="gv-input" type="number" step="any" id="${id}" value="${v ?? ''}"></label>`;
    return `<label class="gv-field">${esc(p.label)}<${p.key === 'expression' ? 'textarea class="gv-textarea gv-mono"' : 'input class="gv-input"'} id="${id}" ${p.key === 'expression' ? '' : `value="${esc(v ?? '')}"`}>${p.key === 'expression' ? `${esc(v ?? '')}</textarea>` : ''}</label>`;
}

function readParam(body, p) {
    const el = body.querySelector(`#edP_${p.key}`);
    if (!el) return undefined;
    if (p.type === 'bool') return el.checked;
    if (p.type === 'number') return el.value === '' ? null : Number(el.value);
    if (p.type === 'list') return lines(el.value);
    if (p.type === 'json' || p.type === 'object') return parseJSONField(el.value, p.label);
    return el.value;
}

const LLM_PARAMS = [
    { key: 'judge_model', label: 'Judge model (blank: the one chosen for the run)', type: 'model' },
    { key: 'criterion', label: 'Criterion (blank: the template\'s)', type: 'textarea' },
    { key: 'rubric', label: 'Score levels (optional)', type: 'textarea' },
    { key: 'scale', label: 'Scale', type: 'select', options: [['', 'Template default'], ['pass_fail', 'Pass / fail'], ['cpi', 'Correct / partial / incorrect'], ['1_5', '1 to 5'], ['0_100', '0 to 100']] },
    { key: 'votes', label: 'Votes', type: 'select', options: [['1', '1'], ['3', '3 (median, for critical checks)']] },
    { key: 'few_shot', label: 'Give up to 3 human-graded examples from calibration datasets', type: 'bool' },
];

function llmParams(params) {
    return LLM_PARAMS.map((p) => {
        const v = params[p.key];
        if (p.type === 'model') return `<label class="gv-field">${esc(p.label)}${modelInput('edJudge', v || '')}</label>`;
        if (p.type === 'textarea') return `<label class="gv-field">${esc(p.label)}<textarea class="gv-textarea" id="edL_${p.key}">${esc(v || '')}</textarea></label>`;
        if (p.type === 'bool') return `<label class="gv-check"><input type="checkbox" id="edL_${p.key}" ${v ? 'checked' : ''}> ${esc(p.label)}</label>`;
        return `<label class="gv-field">${esc(p.label)}<select class="gv-select" id="edL_${p.key}">${p.options.map(([k, l]) => `<option value="${k}" ${String(v ?? '') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>`;
    }).join('');
}

function pathHints() {
    const fields = stages().flatMap((s) => (s.recorded || []).map((f) => `${s.key}.${f}`));
    const cols = (state.meta.columns.test || []).map((c) => `row.${c.key}`);
    return `<datalist id="edPaths">${['question', '{stage}.answer', ...fields, ...cols, 'params.'].map((p) => `<option value="${esc(p)}">`).join('')}</datalist>`;
}

function editor(ev) {
    const isNew = !ev || !ev.id;
    const e = ev || { family: 'rule', type: 'text.contains', stages: ['final_answer'], routes: [], inputs: {}, params: {}, pass_threshold: 1, partial_threshold: null, severity: 'major', weight: 1, tags: [], name: '', description: '' };
    const body = openDrawer(isNew ? 'New evaluator' : `Edit: ${e.name}`, `
        ${pathHints()}
        <div class="ev-stack">
            <label class="gv-field">Name<input class="gv-input" id="edName" value="${esc(e.name)}"></label>
            <label class="gv-field">What it checks and why<textarea class="gv-textarea" id="edDesc">${esc(e.description || '')}</textarea></label>
            <div class="ev-row">
                <label class="gv-field">Family<select class="gv-select" id="edFamily"><option value="rule" ${e.family === 'rule' ? 'selected' : ''}>Rule</option><option value="llm" ${e.family === 'llm' ? 'selected' : ''}>LLM judge</option></select></label>
                <label class="gv-field">Check<select class="gv-select" id="edType"></select></label>
            </div>
            <p class="gv-muted" id="edTypeHelp"></p>
            <fieldset class="gv-card"><legend class="gv-muted">Stages it applies to</legend><div class="ev-chiplist">
                ${stages().map((s) => `<label class="gv-check"><input type="checkbox" data-stage="${s.key}" ${e.stages.includes(s.key) ? 'checked' : ''}> ${esc(s.name)}</label>`).join('')}</div></fieldset>
            <fieldset class="gv-card"><legend class="gv-muted">Only for routes (none ticked: all)</legend><div class="ev-chiplist">
                ${state.meta.routes.map((r) => `<label class="gv-check"><input type="checkbox" data-route="${r}" ${e.routes.includes(r) ? 'checked' : ''}> ${esc(routeName(r))}</label>`).join('')}</div></fieldset>
            <h4 class="ev-sub">Inputs <span class="gv-muted">where each value comes from: a stage field (e.g. sql_generator.sql), the dataset row (row.expected_answer) or params.</span></h4>
            <div id="edInputs" class="gv-grid2"></div>
            <h4 class="ev-sub">Settings</h4>
            <div id="edParams" class="ev-stack"></div>
            <div class="ev-row">
                <label class="gv-field">Pass at score ≥<input class="gv-input" type="number" step="0.05" min="0" max="1" id="edPass" value="${e.pass_threshold}"></label>
                <label class="gv-field">Partial at score ≥ (optional)<input class="gv-input" type="number" step="0.05" min="0" max="1" id="edPart" value="${e.partial_threshold ?? ''}"></label>
            </div>
            <div class="ev-row">
                <label class="gv-field">Severity<select class="gv-select" id="edSev">${['critical', 'major', 'minor'].map((s) => `<option ${s === e.severity ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
                <label class="gv-field">Weight<input class="gv-input" type="number" step="0.5" min="0.1" id="edWeight" value="${e.weight}"></label>
                <label class="gv-field">Tags (comma separated)<input class="gv-input" id="edTags" value="${esc((e.tags || []).join(', '))}"></label>
            </div>
            ${!isNew ? '<label class="gv-field">Change note<input class="gv-input" id="edNote" placeholder="What changed and why"></label>' : ''}
            <div class="gv-actions"><button class="gv-btn primary" id="edSave">${isNew ? 'Create' : 'Save as a new version'}</button><button class="gv-btn" id="edTry">Try on the last simulator trace</button></div>
            <div id="evOut"></div>
        </div>`);
    const famSel = body.querySelector('#edFamily');
    const typeSel = body.querySelector('#edType');
    const fillTypes = () => {
        const list = famSel.value === 'llm' ? state.meta.templates : state.meta.rule_types;
        typeSel.innerHTML = list.map((t) => `<option value="${t.key}" ${t.key === e.type ? 'selected' : ''}>${esc(t.label)}${t.category ? ` · ${esc(t.category)}` : ''}</option>`).join('');
        fillSpec();
    };
    const fillSpec = () => {
        const llm = famSel.value === 'llm';
        const spec = (llm ? state.meta.templates : state.meta.rule_types).find((t) => t.key === typeSel.value) || { inputs: [], params: [] };
        const same = spec.key === e.type;
        body.querySelector('#edTypeHelp').textContent = llm ? spec.criterion || '' : spec.description || '';
        body.querySelector('#edInputs').innerHTML = spec.inputs.map((i) => `<label class="gv-field">${esc(i.label)}${i.required ? ' *' : ''}${i.expected ? ' <span class="gv-muted">(ground truth)</span>' : ''}
            <input class="gv-input gv-mono" list="edPaths" data-input="${i.name}" value="${esc(same ? (e.inputs[i.name] || '') : '')}" placeholder="${i.name === 'question' ? 'question' : ''}"></label>`).join('');
        body.querySelector('#edParams').innerHTML = llm ? llmParams(same ? e.params : {}) : (spec.params || []).map((p) => paramField(p, same ? e.params[p.key] : undefined)).join('') || '<span class="gv-muted">No settings.</span>';
        body.querySelector('#edParams').dataset.spec = JSON.stringify(spec.params || []);
    };
    famSel.addEventListener('change', () => { e.type = ''; fillTypes(); });
    typeSel.addEventListener('change', fillSpec);
    fillTypes();

    const read = () => {
        const llm = famSel.value === 'llm';
        const inputs = {};
        body.querySelectorAll('[data-input]').forEach((i) => { if (i.value.trim()) inputs[i.dataset.input] = i.value.trim(); });
        let params = {};
        if (llm) {
            LLM_PARAMS.forEach((p) => {
                const el = p.type === 'model' ? body.querySelector('#edJudge') : body.querySelector(`#edL_${p.key}`);
                const v = p.type === 'bool' ? el.checked : el.value.trim();
                if (v) params[p.key] = p.key === 'votes' ? Number(v) : v;
            });
        } else {
            JSON.parse(body.querySelector('#edParams').dataset.spec || '[]').forEach((p) => { const v = readParam(body, p); if (v !== undefined) params[p.key] = v; });
        }
        params = { ...(e.type === typeSel.value ? Object.fromEntries(Object.entries(e.params || {}).filter(([k]) => ['majority'].includes(k))) : {}), ...params };
        return {
            name: body.querySelector('#edName').value, description: body.querySelector('#edDesc').value, family: famSel.value, type: typeSel.value,
            stages: [...body.querySelectorAll('[data-stage]')].filter((c) => c.checked).map((c) => c.dataset.stage),
            routes: [...body.querySelectorAll('[data-route]')].filter((c) => c.checked).map((c) => c.dataset.route),
            inputs, params, pass_threshold: body.querySelector('#edPass').value, partial_threshold: body.querySelector('#edPart').value,
            severity: body.querySelector('#edSev').value, weight: body.querySelector('#edWeight').value,
            tags: body.querySelector('#edTags').value.split(',').map((t) => t.trim()).filter(Boolean),
            note: body.querySelector('#edNote') ? body.querySelector('#edNote').value : '',
        };
    };
    body.querySelector('#edSave').addEventListener('click', async (evt) => {
        let cfg;
        try { cfg = read(); } catch (err) { toast(err.message, true); return; }
        const done = busy(evt.target, 'Saving…');
        try {
            const res = isNew ? await call('/evaluators', { method: 'POST', body: cfg }) : await call(`/evaluators/${e.id}`, { method: 'PUT', body: cfg });
            toast(isNew ? 'Evaluator created.' : `Saved as version ${res.evaluator.version}.`);
            await load();
            detail(res.evaluator.id);
        } catch (err) { toast(err.message, true); } finally { done(); }
    });
    body.querySelector('#edTry').addEventListener('click', () => {
        let cfg;
        try { cfg = read(); } catch (err) { toast(err.message, true); return; }
        tryIt(body, { config: cfg }, cfg.stages[0]);
    });
}
