// Suites: the test plan. Evaluators per stage with weight and severity, gates
// (stop the pipeline early when a stage fails) and the pass rules.
import { esc, fmt, pct, toast, when } from '../common.js';
import { busy, call, familyPill, lanes, stageName, stages } from './state.js';

let root;
let evaluators = [];
let draft = null;   // the suite being edited
let editingId = null;

export function init(el) { root = el; list(); }
export function show() { if (!draft) list(); }

async function list() {
    draft = null;
    editingId = null;
    let data;
    try { data = await call('/suites'); } catch (e) { root.innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`; return; }
    root.innerHTML = `
        <div class="gv-head" style="margin-bottom:12px">
            <p class="gv-muted" style="margin:0;max-width:760px">A suite says which evaluators run at which stage, how much each counts, and what "pass" means for a question and for a run. Runs pin the suite version and the evaluator versions they used, so results stay reproducible after you edit.</p>
            <div class="gv-actions"><button class="gv-btn primary" id="suNew">New suite</button><button class="gv-btn" id="suCore">Start from "Saarthi core"</button></div>
        </div>
        ${data.suites.length ? `<table class="gv-table"><thead><tr><th>Suite</th><th>Evaluators</th><th>Gates</th><th>Pass rules</th><th>Version</th><th>Updated</th></tr></thead><tbody>
        ${data.suites.map((s) => `<tr class="clickable" data-id="${s.id}"><td><strong>${esc(s.name)}</strong><div class="gv-muted">${esc(s.description || '')}</div></td>
            <td>${fmt(s.items.length)}</td><td>${esc(s.gates.map(stageName).join(', ') || 'none')}</td>
            <td class="gv-muted">score ≥ ${s.rules.min_score}, ${s.rules.no_critical_fail ? 'no critical fail, ' : ''}run ≥ ${pct(s.rules.min_pass_rate)}</td>
            <td>v${s.version}</td><td>${when(s.updated_at)}</td></tr>`).join('')}</tbody></table>`
        : '<div class="gv-empty">No suites yet. "Saarthi core" covers the main check of every stage and is a good start.</div>'}`;
    root.querySelector('#suNew').addEventListener('click', () => edit({ name: '', description: '', items: [], gates: [], rules: { min_score: 0.8, no_critical_fail: true, min_pass_rate: 0.9, min_kappa: null } }));
    root.querySelector('#suCore').addEventListener('click', async () => edit((await call('/suites/default')).suite));
    root.querySelectorAll('[data-id]').forEach((tr) => tr.addEventListener('click', async () => {
        const d = await call(`/suites/${tr.dataset.id}`);
        edit(d.suite, Number(tr.dataset.id), d.versions);
    }));
}

async function edit(suite, id = null, versions = []) {
    if (!evaluators.length) evaluators = (await call('/evaluators')).evaluators;
    draft = JSON.parse(JSON.stringify(suite));
    editingId = id;
    const { datasets } = await call('/datasets', {}, { kind: 'test' });
    root.innerHTML = `
        <button class="gv-btn small" id="suBack">← All suites</button>
        <div class="ev-grid" style="margin-top:12px">
            <section class="gv-card ev-stack">
                <label class="gv-field">Name<input class="gv-input" id="suName" value="${esc(draft.name)}"></label>
                <label class="gv-field">Description<textarea class="gv-textarea" id="suDesc">${esc(draft.description || '')}</textarea></label>
                <h4 class="ev-sub">A question passes when</h4>
                <label class="gv-field">Its weighted score is at least<input class="gv-input" type="number" step="0.05" min="0" max="1" id="suMinScore" value="${draft.rules.min_score}"></label>
                <label class="gv-check"><input type="checkbox" id="suNoCrit" ${draft.rules.no_critical_fail ? 'checked' : ''}> and no critical evaluator failed</label>
                <h4 class="ev-sub">A run passes when</h4>
                <label class="gv-field">This share of questions pass<input class="gv-input" type="number" step="0.05" min="0" max="1" id="suMinRate" value="${draft.rules.min_pass_rate}"></label>
                <label class="gv-field">Critical LLM judges need agreement (kappa) of at least<input class="gv-input" type="number" step="0.05" min="0" max="1" id="suKappa" value="${draft.rules.min_kappa ?? ''}" placeholder="No minimum"></label>
                <h4 class="ev-sub">Gates <span class="gv-muted">stop a question early when this stage fails, to save cost</span></h4>
                <div class="ev-chiplist">${stages().filter((s) => !['end_to_end', 'compare', 'final_answer', 'output_guardrails'].includes(s.key)).map((s) => `<label class="gv-check"><input type="checkbox" data-gate="${s.key}" ${draft.gates.includes(s.key) ? 'checked' : ''}> ${esc(s.name)}</label>`).join('')}</div>
                <div class="gv-actions" style="margin-top:8px"><button class="gv-btn primary" id="suSave">${id ? 'Save as a new version' : 'Create suite'}</button>${id ? '<button class="gv-btn danger" id="suArchive">Archive</button>' : ''}</div>
                ${versions.length ? `<p class="gv-muted">Versions: ${versions.map((v) => `v${v.version} (${when(v.created_at)})`).join(', ')}</p>` : ''}
                ${id && datasets.length ? `<h4 class="ev-sub">Coverage</h4><div class="ev-row"><label class="gv-field">Against dataset<select class="gv-select" id="suCovDs">${datasets.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></label><button class="gv-btn" id="suCov">Check</button></div><div id="suCovOut"></div>` : ''}
            </section>
            <section id="suItems"></section>
        </div>`;
    root.querySelector('#suBack').addEventListener('click', list);
    root.querySelector('#suSave').addEventListener('click', save);
    if (id) root.querySelector('#suArchive').addEventListener('click', async () => {
        if (!window.confirm('Archive this suite? Past runs keep their results.')) return;
        await call(`/suites/${id}`, { method: 'DELETE' });
        list();
    });
    if (root.querySelector('#suCov')) root.querySelector('#suCov').addEventListener('click', coverage);
    renderItems();
}

function evById(id) { return evaluators.find((e) => e.id === id); }

function renderItems() {
    const box = root.querySelector('#suItems');
    box.innerHTML = lanes().map((lane) => {
        const laneStages = stages().filter((s) => s.lane === lane.key);
        return `<div class="ev-lane"><p class="ev-lane-name">${esc(lane.name)}</p>${laneStages.map((s) => {
            const items = draft.items.map((it, i) => ({ ...it, i })).filter((it) => it.stage === s.key);
            const options = evaluators.filter((e) => e.stages.includes(s.key) && !items.some((it) => it.evaluator_id === e.id));
            return `<div class="gv-card" style="margin-bottom:8px;padding:10px 12px">
                <div class="ev-card-title" style="margin-bottom:4px"><span>${esc(s.name)}</span><span class="gv-muted">${items.length || ''}</span></div>
                ${items.map((it) => {
                const ev = evById(it.evaluator_id) || { name: `#${it.evaluator_id}`, family: 'rule', severity: 'major', weight: 1 };
                return `<div class="ev-item"><span>${esc(ev.name)} ${familyPill(ev.family)}</span>
                    <input class="gv-input" type="number" step="0.5" min="0.1" data-w="${it.i}" value="${it.weight ?? ''}" placeholder="${ev.weight}" aria-label="Weight" title="Weight">
                    <select class="gv-select" data-s="${it.i}" aria-label="Severity"><option value="">${ev.severity} (default)</option>${['critical', 'major', 'minor'].map((x) => `<option ${it.severity === x ? 'selected' : ''}>${x}</option>`).join('')}</select>
                    <button class="gv-btn small" data-rm="${it.i}" aria-label="Remove">Remove</button></div>`;
            }).join('')}
                ${options.length ? `<select class="gv-select" data-add="${s.key}" style="margin-top:6px;width:100%"><option value="">+ Add an evaluator…</option>${options.map((e) => `<option value="${e.id}">${esc(e.name)} (${e.family === 'llm' ? 'LLM' : 'rule'})</option>`).join('')}</select>` : ''}
            </div>`;
        }).join('')}</div>`;
    }).join('');
    box.querySelectorAll('[data-add]').forEach((sel) => sel.addEventListener('change', () => {
        if (!sel.value) return;
        draft.items.push({ evaluator_id: Number(sel.value), stage: sel.dataset.add });
        renderItems();
    }));
    box.querySelectorAll('[data-rm]').forEach((b) => b.addEventListener('click', () => { draft.items.splice(Number(b.dataset.rm), 1); renderItems(); }));
    box.querySelectorAll('[data-w]').forEach((inp) => inp.addEventListener('change', () => { draft.items[Number(inp.dataset.w)].weight = inp.value === '' ? null : Number(inp.value); }));
    box.querySelectorAll('[data-s]').forEach((sel) => sel.addEventListener('change', () => { draft.items[Number(sel.dataset.s)].severity = sel.value || null; }));
}

function read() {
    return {
        name: root.querySelector('#suName').value, description: root.querySelector('#suDesc').value,
        items: draft.items.map((it) => ({ evaluator_id: it.evaluator_id, stage: it.stage, weight: it.weight ?? null, severity: it.severity || null })),
        gates: [...root.querySelectorAll('[data-gate]')].filter((c) => c.checked).map((c) => c.dataset.gate),
        rules: { min_score: root.querySelector('#suMinScore').value, no_critical_fail: root.querySelector('#suNoCrit').checked,
            min_pass_rate: root.querySelector('#suMinRate').value, min_kappa: root.querySelector('#suKappa').value || null },
    };
}

async function save(e) {
    const done = busy(e.target, 'Saving…');
    try {
        const body = read();
        const res = editingId ? await call(`/suites/${editingId}`, { method: 'PUT', body }) : await call('/suites', { method: 'POST', body });
        toast(editingId ? `Saved as version ${res.suite.version}.` : 'Suite created.');
        const d = await call(`/suites/${res.suite.id}`);
        edit(d.suite, res.suite.id, d.versions);
    } catch (err) { toast(err.message, true); } finally { done(); }
}

async function coverage() {
    const d = await call(`/suites/${editingId}/coverage`, {}, { dataset_id: root.querySelector('#suCovDs').value });
    const gaps = d.coverage.filter((c) => c.rows_with_inputs < d.rows);
    root.querySelector('#suCovOut').innerHTML = gaps.length
        ? `<p class="gv-muted">${gaps.length} evaluator${gaps.length > 1 ? 's' : ''} will be skipped on some of the ${d.rows} rows because the expected value is missing:</p>
           <table class="gv-table"><tbody>${gaps.map((c) => `<tr><td>${esc((evById(c.evaluator_id) || {}).name || c.evaluator_id)}</td><td>${esc(stageName(c.stage))}</td><td>${c.rows_with_inputs}/${d.rows}</td><td class="gv-muted">${esc(c.columns.join(', '))}</td></tr>`).join('')}</tbody></table>`
        : `<p class="gv-muted">Every evaluator has the expected values it needs on all ${d.rows} rows.</p>`;
}
