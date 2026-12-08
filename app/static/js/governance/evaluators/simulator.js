// Simulator: one question through the real pipeline, traced stage by stage and
// scored; compare two configurations; replay from a stage; save the trace or
// turn it into a test case.
import { esc, fmt, money, toast, when } from '../common.js';
import {
    busy, call, closeDrawer, download, lanes, modelInput, openDrawer, queryPill, routeName,
    stageName, stageOptions, stages, state, verdictPill,
} from './state.js';

let root;
let suites = [];
let testSets = [];
let rows = [];
let result = null;     // {trace, verdicts, score, ...}
let comparison = null; // {a, b, compare, diff}
let partialStages = {};

const SOURCES = [['DB', 'Database'], ['FILES', 'Documents'], ['API', 'API'], ['SPREADSHEET', 'Spreadsheets']];
const META_KEYS = new Set(['ran', 'skipped_reason', 'duration_ms', 'tokens', 'cost_usd', 'models', 'llm_calls', 'input']);

export function init(el) {
    root = el;
    root.innerHTML = `<div class="ev-grid">
        <section class="gv-card ev-stack" aria-label="Question and settings">
            <h3 class="ev-card-title">Question</h3>
            <div class="ev-row">
                <label class="gv-field">Dataset row (optional)<select class="gv-select" id="simDataset"><option value="">Type a question instead</option></select></label>
                <label class="gv-field" id="simRowWrap" hidden>Row<select class="gv-select" id="simRow"></select></label>
            </div>
            <label class="gv-field">Question<textarea class="gv-textarea" id="simQuestion" placeholder="e.g. Total disbursed amount by branch for {{month}}"></textarea></label>
            <label class="gv-field">Placeholder values (JSON, optional)<input class="gv-input gv-mono" id="simParams" placeholder='{"month": "March 2026"}'></label>
            <h3 class="ev-card-title" style="margin-top:6px">Configuration ${'<label class="gv-check" style="font-weight:400"><input type="checkbox" id="simCompareOn"> Compare with a second configuration</label>'}</h3>
            ${configForm('A')}
            <div id="simConfigB" hidden>${configForm('B')}</div>
            <h3 class="ev-card-title" style="margin-top:6px">Scoring</h3>
            <div class="ev-row">
                <label class="gv-field">Score with<select class="gv-select" id="simSuite"><option value="">No scoring (trace only)</option></select></label>
                <label class="gv-field">Judge model (for LLM evaluators)${modelInput('simJudge', '', 'A strong model, different from the one tested')}</label>
            </div>
            <div class="ev-row">
                <label class="gv-field">Run up to<select class="gv-select" id="simStop">${stageOptions('', { blank: 'The end (all stages)' })}</select></label>
                <label class="gv-check" style="margin-bottom:8px"><input type="checkbox" id="simGates"> Stop at the suite's gates</label>
                <label class="gv-check" style="margin-bottom:8px" id="simPairWrap" hidden><input type="checkbox" id="simPairwise"> Ask a judge which answer is better</label>
            </div>
            <div class="gv-actions"><button class="gv-btn primary" id="simRun">Run</button>
                <button class="gv-btn" id="simLoad">Saved traces</button></div>
            <p class="gv-muted">Runs the real pipeline as ${state.meta.scope.cross_company ? "that company's admin" : 'you'}, with your data sources and guardrail policy. Nothing is written to Query Logs or the self-learning cache; costs are logged as evaluation. Each run is capped at $2.</p>
        </section>
        <section id="simResult" aria-live="polite"><div class="gv-empty">Run a question to see each stage, what it did and how it scored.</div></section>
    </div>`;
    root.querySelector('#simDataset').addEventListener('change', loadRows);
    root.querySelector('#simRow').addEventListener('change', fillFromRow);
    root.querySelector('#simCompareOn').addEventListener('change', (e) => {
        root.querySelector('#simConfigB').hidden = !e.target.checked;
        root.querySelector('#simPairWrap').hidden = !e.target.checked;
        root.querySelector('#simRun').textContent = e.target.checked ? 'Run both' : 'Run';
    });
    root.querySelector('#simRun').addEventListener('click', run);
    root.querySelector('#simLoad').addEventListener('click', savedTraces);
    loadLists();
}

export function show() { loadLists(); }

function configForm(tag) {
    const step = (state.meta.step_keys || []).map((k) => `<label class="gv-field">${esc(k.replace(/_/g, ' '))}${modelInput(`sim${tag}_step_${k}`, '', 'Same as the main model')}</label>`).join('');
    return `<div class="ev-stack" data-config="${tag}">
        <div class="ev-row">
            ${tag === 'B' ? '<span class="gv-pill info">B</span>' : ''}
            <label class="gv-field">Model${modelInput(`sim${tag}_model`, tag === 'A' ? (state.meta.models[0] || {}).model || '' : '', 'Model to test')}</label>
            <label class="gv-field">Guardrails<select class="gv-select" id="sim${tag}_guard"><option value="configured">As configured</option><option value="off">Off</option></select></label>
        </div>
        <div class="ev-chiplist">${SOURCES.map(([k, l]) => `<label class="gv-check"><input type="checkbox" data-src="${k}" checked> ${l}</label>`).join('')}</div>
        <details><summary class="gv-muted" style="cursor:pointer">Per-step models and instructions</summary>
            <div class="gv-grid2" style="margin-top:8px">${step}</div>
            <label class="gv-field" style="margin-top:8px">Extra system instructions<textarea class="gv-textarea" id="sim${tag}_sys"></textarea></label>
        </details></div>`;
}

function readConfig(tag) {
    const box = root.querySelector(`[data-config="${tag}"]`);
    const stepModels = {};
    (state.meta.step_keys || []).forEach((k) => { const v = box.querySelector(`#sim${tag}_step_${k}`).value.trim(); if (v) stepModels[k] = v; });
    const sources = [...box.querySelectorAll('[data-src]')].filter((c) => c.checked).map((c) => c.dataset.src);
    const model = box.querySelector(`#sim${tag}_model`).value.trim();
    return { label: tag === 'B' ? `B · ${model}` : model, model_name: model, guardrails: box.querySelector(`#sim${tag}_guard`).value,
        sources: sources.length === SOURCES.length ? null : sources, step_models: stepModels,
        system_instructions: box.querySelector(`#sim${tag}_sys`).value };
}

async function loadLists() {
    try {
        [{ suites }, { datasets: testSets }, partialStages] = await Promise.all([
            call('/suites'), call('/datasets', {}, { kind: 'test' }),
            call('/simulator/replayable').then((d) => d.partial),
        ]);
    } catch (e) { toast(e.message, true); return; }
    const sSel = root.querySelector('#simSuite');
    const keep = sSel.value;
    sSel.innerHTML = `<option value="">No scoring (trace only)</option>${suites.map((s) => `<option value="${s.id}">${esc(s.name)} · v${s.version}</option>`).join('')}`;
    sSel.value = keep || (suites[0] ? suites[0].id : '');
    const dSel = root.querySelector('#simDataset');
    const keepD = dSel.value;
    dSel.innerHTML = `<option value="">Type a question instead</option>${testSets.map((d) => `<option value="${d.id}">${esc(d.name)} (${fmt(d.row_count)} rows)</option>`).join('')}`;
    dSel.value = keepD;
}

async function loadRows() {
    const id = root.querySelector('#simDataset').value;
    root.querySelector('#simRowWrap').hidden = !id;
    root.querySelector('#simQuestion').disabled = !!id;
    if (!id) return;
    const d = await call(`/datasets/${id}`);
    rows = (d.rows || []).filter((r) => r.active !== false);
    root.querySelector('#simRow').innerHTML = rows.map((r) => `<option value="${esc(r.id)}">${esc(r.id)} · ${esc((r.question || '').slice(0, 70))}</option>`).join('');
    fillFromRow();
}

function fillFromRow() {
    const r = rows.find((x) => String(x.id) === root.querySelector('#simRow').value);
    root.querySelector('#simQuestion').value = r ? r.question : '';
}

function payload() {
    const data = {
        suite_id: root.querySelector('#simSuite').value || null,
        judge_model: root.querySelector('#simJudge').value.trim(),
        stop_after: root.querySelector('#simStop').value || null,
        use_gates: root.querySelector('#simGates').checked,
    };
    const ds = root.querySelector('#simDataset').value;
    if (ds) { data.dataset_id = Number(ds); data.row_id = root.querySelector('#simRow').value; }
    else data.question = root.querySelector('#simQuestion').value;
    const p = root.querySelector('#simParams').value.trim();
    if (p) { try { data.params = JSON.parse(p); } catch (e) { throw new Error('Placeholder values must be JSON.'); } }
    return data;
}

async function run() {
    const btn = root.querySelector('#simRun');
    let data;
    try { data = payload(); } catch (e) { toast(e.message, true); return; }
    const compareOn = root.querySelector('#simCompareOn').checked;
    const done = busy(btn, compareOn ? 'Running both…' : 'Running…');
    root.querySelector('#simResult').innerHTML = '<div class="gv-empty">Running the pipeline. This takes as long as a normal answer, plus scoring.</div>';
    try {
        if (compareOn) {
            comparison = await call('/simulator/compare', { method: 'POST', body: { ...data, config_a: readConfig('A'), config_b: readConfig('B'), pairwise: root.querySelector('#simPairwise').checked } });
            result = comparison.a;
            renderCompare();
        } else {
            comparison = null;
            result = (await call('/simulator/run', { method: 'POST', body: { ...data, config: readConfig('A') } })).result;
            state.lastTrace = result.trace;
            renderResult();
        }
    } catch (e) {
        root.querySelector('#simResult').innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`;
    } finally { done(); }
}

// ---------------------------------------------------------------- rendering

function summary(res, label = '') {
    const t = res.trace;
    const s = res.score || {};
    const warn = (res.verdicts || []).map((v) => v.details && v.details.warning).find(Boolean);
    return `<div class="gv-card" style="margin-bottom:12px">
        <div class="ev-card-title"><span>${label ? `<span class="gv-pill info">${esc(label)}</span> ` : ''}${esc(t.question)}</span>${queryPill(s.status)}</div>
        <div class="ev-meta"><span>Route <strong>${esc(routeName(t.route))}</strong></span><span>Score <strong>${s.score != null ? s.score.toFixed(2) : '–'}</strong></span>
            <span>${fmt(t.duration_ms)} ms</span><span>${fmt(t.tokens)} tokens</span><span>${money(t.cost_usd)} pipeline</span>
            <span>${money(res.judge_cost_usd)} judging</span><span>${esc((t.config || {}).model_name || '')}</span></div>
        ${s.reason ? `<p class="gv-muted" style="margin:8px 0 0">${esc(s.reason)}</p>` : ''}
        ${t.error ? `<div class="gv-banner off" style="margin:8px 0 0">${esc(t.error)}</div>` : ''}
        ${t.stopped ? `<div class="gv-banner info" style="margin:8px 0 0">Stopped after ${esc(stageName(t.stopped.after))} (${esc(String(t.stopped.reason).replace(/_/g, ' '))}).</div>` : ''}
        ${t.replay ? `<div class="gv-banner info" style="margin:8px 0 0">Replayed from ${esc(stageName(t.replay.from))}: ${esc(t.replay.note)}</div>` : ''}
        ${warn ? `<div class="gv-banner monitor" style="margin:8px 0 0">${esc(warn)}</div>` : ''}
    </div>`;
}

function worst(verdicts) {
    const order = ['fail', 'error', 'partial', 'pass'];
    for (const s of order) if (verdicts.some((v) => v.status === s)) return s === 'error' ? 'fail' : s;
    return null;
}

function fieldHtml(key, value) {
    if (value == null || value === '' || (Array.isArray(value) && !value.length)) return '';
    if (key === 'rows' && Array.isArray(value)) return '';
    if (typeof value === 'object') return `<dt>${esc(key.replace(/_/g, ' '))}</dt><dd><pre class="gv-pre">${esc(JSON.stringify(value, null, 2).slice(0, 4000))}</pre></dd>`;
    const text = String(value);
    if (key === 'sql' || text.length > 160) return `<dt>${esc(key.replace(/_/g, ' '))}</dt><dd><pre class="gv-pre">${esc(text.slice(0, 6000))}</pre></dd>`;
    return `<dt>${esc(key.replace(/_/g, ' '))}</dt><dd>${esc(text)}</dd>`;
}

function rowsTable(st) {
    if (!Array.isArray(st.rows) || !st.rows.length) return '';
    const cols = st.columns && st.columns.length ? st.columns : Object.keys(st.rows[0] || {});
    const body = st.rows.slice(0, 20).map((r) => `<tr>${cols.map((c, i) => `<td>${esc(Array.isArray(r) ? r[i] : r[c])}</td>`).join('')}</tr>`).join('');
    return `<div class="gv-scroll" style="margin-top:8px"><table class="gv-table"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>
        ${st.rows.length > 20 ? `<p class="gv-muted">First 20 of ${fmt(st.row_count || st.rows.length)} rows.</p>` : ''}</div>`;
}

function stageCard(key, st, verdicts, replayable) {
    const ran = st && st.ran;
    const status = worst(verdicts);
    const dot = status || (ran ? 'ran' : '');
    const fields = Object.entries(st || {}).filter(([k]) => !META_KEYS.has(k)).map(([k, v]) => fieldHtml(k, v)).join('');
    const calls = (st && st.llm_calls) || [];
    return `<details class="ev-stage ${ran ? '' : 'off'}" ${status === 'fail' ? 'open' : ''}>
        <summary><span class="ev-dot ${dot}"></span><span>${esc(stageName(key))}${verdicts.length ? ` <span class="gv-muted">· ${verdicts.length} check${verdicts.length > 1 ? 's' : ''}</span>` : ''}</span>
            <span class="ev-meta">${ran ? `${st.duration_ms != null ? `${fmt(st.duration_ms)} ms` : ''}${st.tokens ? ` · ${fmt(st.tokens)} tok` : ''}${st.cost_usd ? ` · ${money(st.cost_usd)}` : ''}` : esc((st && st.skipped_reason) || 'did not run')}</span></summary>
        <div class="ev-stage-body">
            ${verdicts.map((v) => `<div class="ev-verdict">${verdictPill(v.status)}<div><strong>${esc(v.name)}</strong> <span class="gv-muted">${v.family === 'llm' ? 'LLM judge' : 'rule'} · ${esc(v.severity)}</span>
                <div class="gv-muted">${esc([].concat(v.reasons || []).join(' '))}</div>${(v.issues || []).length ? `<ul class="gv-muted" style="margin:4px 0 0;padding-left:16px">${v.issues.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : ''}</div>
                <span class="gv-muted">${v.score != null ? v.score.toFixed(2) : ''}</span></div>`).join('')}
            ${ran ? `${st.models && st.models.length ? `<div class="ev-meta" style="margin-top:8px">Models: ${esc(st.models.join(', '))}${calls.length ? ` · ${calls.length} LLM call${calls.length > 1 ? 's' : ''}` : ''}</div>` : ''}
                ${st.input && Object.keys(st.input).length ? `<dl class="ev-kv"><dt>input</dt><dd><pre class="gv-pre">${esc(JSON.stringify(st.input, null, 2).slice(0, 3000))}</pre></dd></dl>` : ''}
                <dl class="ev-kv">${fields}</dl>${rowsTable(st)}
                ${replayable ? `<div class="gv-actions" style="margin-top:10px"><button class="gv-btn small" data-replay="${key}">Replay from here</button></div>` : ''}` : ''}
        </div></details>`;
}

function timeline(res, { replay = true } = {}) {
    const t = res.trace;
    const byStage = {};
    (res.verdicts || []).forEach((v) => { (byStage[v.stage] = byStage[v.stage] || []).push(v); });
    return lanes().map((lane) => {
        const keys = stages().filter((s) => s.lane === lane.key).map((s) => s.key)
            .filter((k) => k !== 'compare');
        const cards = keys.map((k) => {
            const st = (t.stages || {})[k];
            const vs = byStage[k] || [];
            if (!st && !vs.length) return '';
            if (st && !st.ran && !vs.some((v) => !['na', 'skipped'].includes(v.status)) && lane.key !== 'entry' && lane.key !== 'answer') return '';
            return stageCard(k, st, vs, replay && st && st.ran && k !== 'end_to_end' && k !== 'question');
        }).join('');
        if (!cards) return `<div class="ev-lane"><p class="ev-lane-name">${esc(lane.name)} <span style="text-transform:none">· not used for this question</span></p></div>`;
        return `<div class="ev-lane"><p class="ev-lane-name">${esc(lane.name)}</p>${cards}</div>`;
    }).join('');
}

function actions() {
    return `<div class="gv-actions" style="margin-bottom:12px">
        <button class="gv-btn small" id="simSave">Save trace</button>
        <button class="gv-btn small" id="simCase">Add as a test case</button>
        <button class="gv-btn small" id="simJson">Export JSON</button>
        <button class="gv-btn small" id="simPdf">Export PDF</button></div>`;
}

function renderResult() {
    const box = root.querySelector('#simResult');
    box.innerHTML = summary(result) + actions() + timeline(result);
    wireActions(box);
}

function renderCompare() {
    const box = root.querySelector('#simResult');
    const c = comparison;
    const diff = (c.diff || []).filter((d) => d.differs.length && !['end_to_end', 'compare'].includes(d.stage));
    box.innerHTML = `<div class="ev-cols2">${summary(c.a, 'A')}${summary(c.b, 'B')}</div>
        ${(c.compare || []).length ? `<div class="gv-card" style="margin-bottom:12px"><h3 class="ev-card-title">Head to head</h3>
            ${c.compare.map((v) => `<div class="ev-verdict">${verdictPill(v.status)}<div><strong>${esc(v.name)}</strong><div class="gv-muted">${esc([].concat(v.reasons || []).join(' '))}</div></div><span class="gv-muted">${v.score != null ? v.score.toFixed(2) : ''}</span></div>`).join('')}</div>` : ''}
        <div class="gv-card" style="margin-bottom:12px"><h3 class="ev-card-title">What differed <span class="gv-muted">${diff.length} stage${diff.length === 1 ? '' : 's'}</span></h3>
            ${diff.length ? `<table class="gv-table"><thead><tr><th>Stage</th><th>Ran (A / B)</th><th>Fields that differ</th></tr></thead><tbody>${diff.map((d) => `<tr><td>${esc(stageName(d.stage))}</td><td>${d.ran_a ? 'yes' : 'no'} / ${d.ran_b ? 'yes' : 'no'}</td><td>${esc(d.differs.map((f) => f.replace(/_/g, ' ')).join(', '))}</td></tr>`).join('')}</tbody></table>` : '<div class="gv-muted">Both configurations produced the same stage outputs.</div>'}</div>
        <div class="ev-cols2"><div><p class="ev-lane-name">A · ${esc(c.a.trace.config.label)}</p>${timeline(c.a, { replay: false })}</div>
            <div><p class="ev-lane-name">B · ${esc(c.b.trace.config.label)}</p>${timeline(c.b, { replay: false })}</div></div>`;
}

function wireActions(box) {
    box.querySelector('#simSave').addEventListener('click', async () => {
        const name = window.prompt('Name for this trace', result.trace.question.slice(0, 80));
        if (name === null) return;
        try { await call('/simulator/traces', { method: 'POST', body: { name, trace: result.trace } }); toast('Trace saved.'); } catch (e) { toast(e.message, true); }
    });
    box.querySelector('#simCase').addEventListener('click', testCase);
    box.querySelector('#simJson').addEventListener('click', () => download('/simulator/export', { format: 'json' }, { method: 'POST', body: { result } }).catch((e) => toast(e.message, true)));
    box.querySelector('#simPdf').addEventListener('click', () => download('/simulator/export', { format: 'pdf' }, { method: 'POST', body: { result } }).catch((e) => toast(e.message, true)));
    box.querySelectorAll('[data-replay]').forEach((b) => b.addEventListener('click', () => replayDrawer(b.dataset.replay)));
}

// ---------------------------------------------------------------- replay

function replayDrawer(stage) {
    const st = result.trace.stages[stage] || {};
    const partial = partialStages[stage];
    const conns = state.meta.connections || [];
    const cfg = result.trace.config || {};
    const body = openDrawer(`Replay from ${stageName(stage)}`, partial ? `
        <p class="gv-muted">${esc(partial)}</p>
        <label class="gv-field">SQL<textarea class="gv-textarea gv-mono" id="rpSql" style="min-height:220px">${esc(st.sql || (st.input || {}).sql || '')}</textarea></label>
        ${conns.length ? `<label class="gv-field" style="margin-top:10px">Connection<select class="gv-select" id="rpConn">${conns.map((c) => `<option value="${c.id}">${esc(c.name)} · ${esc(c.database)}</option>`).join('')}</select></label>` : ''}
        <div class="gv-actions" style="margin-top:12px"><button class="gv-btn primary" id="rpGo">Run the SQL and re-score</button></div>` : `
        <p class="gv-muted">The pipeline can't yet resume part-way through, so this runs the whole question again with the settings below. Earlier stages run again too and may differ.</p>
        <label class="gv-field">Model${modelInput('rpModel', cfg.model_name || '')}</label>
        <label class="gv-field" style="margin-top:10px">Model for this step only (Data Bridge steps)${modelInput('rpStep', '', 'Leave blank to keep')}</label>
        <div class="gv-actions" style="margin-top:12px"><button class="gv-btn primary" id="rpGo">Run again</button></div>`);
    body.querySelector('#rpGo').addEventListener('click', async (e) => {
        const done = busy(e.target, 'Replaying…');
        const changes = partial ? { sql: body.querySelector('#rpSql').value } : { config: { model_name: body.querySelector('#rpModel').value.trim() } };
        if (!partial) {
            const step = body.querySelector('#rpStep').value.trim();
            const stepKey = { query_simplifier: 'query_simplifier', query_sense: 'query_sense', query_validator: 'query_validator', sql_generator: 'sql_generator', insights: 'data_insight_generator' }[stage];
            if (step && stepKey) changes.config.step_models = { ...(cfg.step_models || {}), [stepKey]: step };
        }
        try {
            const data = payload();
            const res = await call('/simulator/replay', { method: 'POST', body: { ...data, trace: result.trace, stage, changes,
                connection_id: partial && body.querySelector('#rpConn') ? Number(body.querySelector('#rpConn').value) : null } });
            result = res.result;
            state.lastTrace = result.trace;
            closeDrawer();
            renderResult();
        } catch (err) { toast(err.message, true); } finally { done(); }
    });
}

// ---------------------------------------------------------------- traces and test cases

async function savedTraces() {
    const { traces } = await call('/simulator/traces');
    const body = openDrawer('Saved traces', traces.length ? `<table class="gv-table"><thead><tr><th>Name</th><th>Saved</th><th></th></tr></thead><tbody>
        ${traces.map((t) => `<tr><td>${esc(t.name)}</td><td>${when(t.created_at)}</td><td><button class="gv-btn small" data-open="${t.id}">Open</button> <button class="gv-btn small danger" data-del="${t.id}">Delete</button></td></tr>`).join('')}</tbody></table>`
        : '<div class="gv-empty">No saved traces yet.</div>');
    body.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', async () => {
        const d = await call(`/simulator/traces/${b.dataset.open}`);
        const suite = root.querySelector('#simSuite').value;
        const judge = root.querySelector('#simJudge').value.trim();
        result = suite
            ? (await call('/simulator/rescore', { method: 'POST', body: { trace: d.trace, suite_id: suite, judge_model: judge } })).result
            : { trace: d.trace, verdicts: [], score: {} };
        state.lastTrace = result.trace;
        closeDrawer();
        renderResult();
    }));
    body.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
        await call(`/simulator/traces/${b.dataset.del}`, { method: 'DELETE' });
        b.closest('tr').remove();
    }));
}

async function testCase() {
    let row;
    try { row = (await call('/simulator/test-case', { method: 'POST', body: { trace: result.trace } })).row; } catch (e) { toast(e.message, true); return; }
    const fields = [['question', 'Question'], ['tags', 'Tags (; separated)'], ['expected_route', 'Expected route'], ['expected_tables', 'Expected tables (; separated)'],
        ['reference_sql', 'Reference SQL'], ['expected_answer', 'Expected answer'], ['expected_facts', 'Expected facts (; separated)']];
    const val = (v) => (Array.isArray(v) ? v.join('; ') : v ?? '');
    const body = openDrawer('Add as a test case', `
        <p class="gv-muted">Pre-filled from what Saarthi did. Correct anything that was wrong before saving: the row becomes the expected behaviour.</p>
        <label class="gv-field">Dataset<select class="gv-select" id="tcDs">${testSets.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></label>
        ${!testSets.length ? '<div class="gv-banner info" style="margin-top:8px">Create a test dataset on the Datasets tab first.</div>' : ''}
        ${fields.map(([k, l]) => `<label class="gv-field" style="margin-top:10px">${l}${k === 'reference_sql' || k === 'expected_answer'
        ? `<textarea class="gv-textarea ${k === 'reference_sql' ? 'gv-mono' : ''}" data-f="${k}">${esc(val(row[k]))}</textarea>`
        : `<input class="gv-input" data-f="${k}" value="${esc(val(row[k]))}">`}</label>`).join('')}
        <div class="gv-actions" style="margin-top:12px"><button class="gv-btn primary" id="tcSave" ${testSets.length ? '' : 'disabled'}>Add to dataset</button></div>`);
    body.querySelector('#tcSave').addEventListener('click', async () => {
        const out = { ...row };
        body.querySelectorAll('[data-f]').forEach((i) => { out[i.dataset.f] = i.value; });
        delete out.id;
        try {
            const res = await call('/simulator/test-case', { method: 'POST', body: { dataset_id: Number(body.querySelector('#tcDs').value), row: out } });
            toast(`Added as ${res.row.id} (dataset version ${res.dataset_version}).`);
            closeDrawer();
        } catch (e) { toast(e.message, true); }
    });
}
