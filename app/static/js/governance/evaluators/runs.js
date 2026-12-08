// Runs & compare: start batch runs (with an estimate first), follow progress,
// pause / cancel / resume, read results, export, compare two runs, and set up
// schedules, CI tokens and the budget.
import { esc, fmt, money, pct, toast, when } from '../common.js';
import {
    busy, byStageOrder, call, closeDrawer, download, modelInput, openDrawer, queryPill, routeName, runPill,
    scoreBar, stageName, state, verdictPill,
} from './state.js';

let root;
let view = 'list';
let timer = null;
let suites = [];
let datasets = [];

export function init(el, options = {}) {
    root = el;
    root.innerHTML = `<div class="gv-actions" style="margin-bottom:14px" role="tablist" aria-label="Runs views">
        <button class="gv-btn small" data-view="list">Runs</button>
        <button class="gv-btn small" data-view="compare">Compare</button>
        <button class="gv-btn small" data-view="automation">Schedules, CI and budget</button></div>
        <div id="rnBody"></div>`;
    root.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => go(b.dataset.view)));
    show(options);
}

export function show(options = {}) {
    if (options.run) openRun(options.run);
    else go(view === 'run' ? 'list' : view);
}

function body() { return root.querySelector('#rnBody'); }

function go(v) {
    clearInterval(timer);
    view = v;
    root.querySelectorAll('[data-view]').forEach((b) => b.classList.toggle('primary', b.dataset.view === v));
    if (v === 'compare') compareView();
    else if (v === 'automation') automation();
    else listView();
}

async function lists() {
    [{ suites }, { datasets }] = await Promise.all([call('/suites'), call('/datasets', {}, { kind: 'test' })]);
}

// ---------------------------------------------------------------- start form

function configRow(i, c = {}) {
    return `<div class="ev-row" data-cfg="${i}"><span class="gv-pill info">${i + 1}</span>
        <label class="gv-field">Model${modelInput(`rnM${i}`, c.model_name || '')}</label>
        <label class="gv-field">Label<input class="gv-input" id="rnL${i}" value="${esc(c.label || '')}" placeholder="Optional"></label>
        <label class="gv-field">Guardrails<select class="gv-select" id="rnG${i}"><option value="configured">As configured</option><option value="off" ${c.guardrails === 'off' ? 'selected' : ''}>Off</option></select></label>
        ${i ? `<button class="gv-btn small" data-rmcfg="${i}">Remove</button>` : ''}</div>`;
}

function startForm(prefill = {}) {
    const cfgs = prefill.configs && prefill.configs.length ? prefill.configs : [{ model_name: (state.meta.models[0] || {}).model || '' }];
    return `<details class="gv-card" id="rnStart" ${prefill.open ? 'open' : ''}><summary style="cursor:pointer;font-weight:600">Start a run</summary>
        <div class="ev-stack" style="margin-top:12px">
            <div class="ev-row">
                <label class="gv-field">Name<input class="gv-input" id="rnName" placeholder="Optional"></label>
                <label class="gv-field">Dataset<select class="gv-select" id="rnDs">${datasets.map((d) => `<option value="${d.id}">${esc(d.name)} (${fmt(d.row_count)} rows)</option>`).join('')}</select></label>
                <label class="gv-field">Suite<select class="gv-select" id="rnSuite">${suites.map((s) => `<option value="${s.id}">${esc(s.name)} · v${s.version}</option>`).join('')}</select></label>
            </div>
            <div class="ev-row">
                <label class="gv-field">Only rows tagged (comma separated)<input class="gv-input" id="rnTags" placeholder="All active rows"></label>
                <label class="gv-field">Only row ids<input class="gv-input" id="rnIds" placeholder="e.g. R1, R7"></label>
            </div>
            <h4 class="ev-sub">Model configurations <span class="gv-muted">up to four, scored on the same questions</span></h4>
            <div id="rnCfgs">${cfgs.map((c, i) => configRow(i, c)).join('')}</div>
            <div><button class="gv-btn small" id="rnAddCfg">Add a configuration</button></div>
            <div class="ev-row">
                <label class="gv-field">Judge model${modelInput('rnJudge', prefill.judge_model || '', 'For LLM evaluators')}</label>
                <label class="gv-field">Repetitions<select class="gv-select" id="rnReps">${[1, 2, 3, 4, 5].map((n) => `<option>${n}</option>`).join('')}</select></label>
                <label class="gv-field">Parallel questions<select class="gv-select" id="rnConc">${[1, 2, 4, 6, 8].map((n) => `<option ${n === 4 ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
                <label class="gv-field">Budget (USD)<input class="gv-input" type="number" step="0.5" min="0" id="rnBudget" placeholder="No cap"></label>
            </div>
            <label class="gv-check"><input type="checkbox" id="rnGates"> Stop questions at the suite's gates</label>
            <div class="gv-actions"><button class="gv-btn" id="rnEstimate">Estimate</button><button class="gv-btn primary" id="rnGo" disabled>Start run</button><button class="gv-btn" id="rnSchedule">Schedule these settings…</button></div>
            <div id="rnEst"></div>
            <p class="gv-muted">Repetitions show how stable answers are: the same question asked again should score the same. Runs continue in the background; you can leave this page.</p>
        </div></details>`;
}

function readStart() {
    const configs = [...root.querySelectorAll('[data-cfg]')].map((row) => {
        const i = row.dataset.cfg;
        const model = root.querySelector(`#rnM${i}`).value.trim();
        return { model_name: model, label: root.querySelector(`#rnL${i}`).value.trim() || model, guardrails: root.querySelector(`#rnG${i}`).value };
    });
    const split = (v) => v.split(',').map((x) => x.trim()).filter(Boolean);
    return {
        name: root.querySelector('#rnName').value, dataset_id: Number(root.querySelector('#rnDs').value), suite_id: Number(root.querySelector('#rnSuite').value),
        tags: split(root.querySelector('#rnTags').value), ids: split(root.querySelector('#rnIds').value), configs,
        judge_model: root.querySelector('#rnJudge').value.trim(), repetitions: Number(root.querySelector('#rnReps').value),
        concurrency: Number(root.querySelector('#rnConc').value), budget_usd: root.querySelector('#rnBudget').value,
        use_gates: root.querySelector('#rnGates').checked,
    };
}

function wireStart() {
    const box = root.querySelector('#rnStart');
    if (!box) return;
    const invalidate = () => { root.querySelector('#rnGo').disabled = true; };
    box.addEventListener('input', invalidate);
    box.addEventListener('change', invalidate);
    root.querySelector('#rnAddCfg').addEventListener('click', () => {
        const n = root.querySelectorAll('[data-cfg]').length;
        if (n >= 4) { toast('At most four configurations.', true); return; }
        root.querySelector('#rnCfgs').insertAdjacentHTML('beforeend', configRow(n));
        wireCfgRemove();
    });
    wireCfgRemove();
    root.querySelector('#rnEstimate').addEventListener('click', async (e) => {
        const done = busy(e.target, 'Estimating…');
        try {
            const { estimate: est } = await call('/runs/estimate', { method: 'POST', body: readStart() });
            root.querySelector('#rnEst').innerHTML = `<div class="gv-kpis" style="margin-top:6px">
                ${[['Questions × configs × reps', `${est.questions} × ${est.configs} × ${est.repetitions} = ${est.items}`], ['LLM calls', `about ${fmt(est.llm_calls)}`], ['Cost', `about ${money(est.cost_usd)}`], ['Time', `about ${est.minutes} min`]]
        .map(([k, v]) => `<div class="gv-kpi"><div class="ev-kpi-label">${k}</div><div class="ev-kpi-value" style="font-size:17px">${v}</div></div>`).join('')}</div>
                <p class="gv-muted">Based on ${esc(est.basis)}.${est.month_left_usd != null ? ` ${money(est.month_left_usd)} left in this month's budget.` : ''}</p>
                ${(est.warnings || []).map((w) => `<div class="gv-banner monitor">${esc(w)}</div>`).join('')}`;
            root.querySelector('#rnGo').disabled = false;
        } catch (err) { toast(err.message, true); } finally { done(); }
    });
    root.querySelector('#rnGo').addEventListener('click', async (e) => {
        const done = busy(e.target, 'Starting…');
        try {
            const { run } = await call('/runs', { method: 'POST', body: readStart() });
            toast(`Run #${run.id} started.`);
            openRun(run.id);
        } catch (err) { toast(err.message, true); done(); }
    });
    root.querySelector('#rnSchedule').addEventListener('click', () => scheduleDrawer(null, readStart()));
}

function wireCfgRemove() {
    root.querySelectorAll('[data-rmcfg]').forEach((b) => { b.onclick = () => { b.closest('[data-cfg]').remove(); root.querySelector('#rnGo').disabled = true; }; });
}

// ---------------------------------------------------------------- list

async function listView() {
    body().innerHTML = '<div class="gv-muted">Loading…</div>';
    try { await lists(); } catch (e) { body().innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`; return; }
    const { runs } = await call('/runs');
    const ready = datasets.length && suites.length;
    body().innerHTML = `${ready ? startForm({ open: !runs.length }) : `<div class="gv-banner info">To start a run you need ${!datasets.length ? 'a test dataset' : ''}${!datasets.length && !suites.length ? ' and ' : ''}${!suites.length ? 'a suite' : ''}.</div>`}
        <section class="gv-section" style="margin-top:16px">
        ${runs.length ? `<table class="gv-table"><thead><tr><th>Run</th><th>Status</th><th>Progress</th><th>Pass rate</th><th>Result</th><th>Cost</th><th>Trigger</th><th>Started</th></tr></thead><tbody>
            ${runs.map((r) => `<tr class="clickable" data-run="${r.id}"><td>#${r.id} ${esc(r.name)}</td><td>${runPill(r.status)}</td>
                <td><div class="ev-progress" title="${r.done}/${r.total}"><span style="width:${r.total ? Math.round((r.done / r.total) * 100) : 0}%"></span></div><span class="gv-muted">${r.done}/${r.total}</span></td>
                <td>${pct(r.pass_rate)}</td><td>${r.passed == null ? '–' : r.passed ? '<span class="gv-pill pass">Passed</span>' : '<span class="gv-pill fail">Failed</span>'}</td>
                <td>${money(r.spent_usd)}</td><td>${esc(r.trigger)}</td><td>${when(r.created_at)}</td></tr>`).join('')}</tbody></table>`
        : '<div class="gv-empty">No runs yet.</div>'}</section>`;
    if (ready) wireStart();
    body().querySelectorAll('[data-run]').forEach((tr) => tr.addEventListener('click', () => openRun(Number(tr.dataset.run))));
    if (runs.some((r) => ['running', 'queued'].includes(r.status))) {
        timer = setInterval(async () => {
            if (view !== 'list' || root.querySelector('#rnStart[open]')) return;
            const fresh = (await call('/runs')).runs;
            if (!fresh.some((r) => ['running', 'queued'].includes(r.status))) clearInterval(timer);
            listView();
        }, 5000);
    }
}

// ---------------------------------------------------------------- one run

async function openRun(id) {
    clearInterval(timer);
    view = 'run';
    root.querySelectorAll('[data-view]').forEach((b) => b.classList.remove('primary'));
    await renderRun(id);
}

async function renderRun(id) {
    let run;
    try { run = (await call(`/runs/${id}`)).run; } catch (e) { body().innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`; return; }
    const s = run.summary || {};
    const v = run.versions || {};
    const live = ['running', 'queued'].includes(run.status);
    const canResume = ['paused', 'stopped', 'failed', 'interrupted', 'completed'].includes(run.status);
    body().innerHTML = `
        <div class="gv-head" style="margin-bottom:10px">
            <div><button class="gv-btn small" id="rdBack">← All runs</button>
                <h3 style="margin:10px 0 2px">Run #${run.id}: ${esc(run.name)} ${runPill(run.status)} ${run.passed == null ? '' : run.passed ? '<span class="gv-pill pass">Passed</span>' : '<span class="gv-pill fail">Failed</span>'}</h3>
                <span class="gv-muted">${run.done}/${run.total} questions · ${money(run.spent_usd)}${run.budget_usd != null ? ` of ${money(run.budget_usd)}` : ''} · started ${when(run.started_at || run.created_at)}${run.finished_at ? ` · finished ${when(run.finished_at)}` : ''}</span></div>
            <div class="gv-actions">
                ${live ? '<button class="gv-btn" data-act="pause">Pause</button><button class="gv-btn danger" data-act="cancel">Cancel</button>' : ''}
                ${canResume && run.done < run.total ? '<button class="gv-btn" data-act="resume">Resume</button>' : ''}
                ${canResume && (s.status_counts || {}).ERROR ? '<button class="gv-btn" data-act="resume_errors">Re-run errors</button>' : ''}
                ${!live ? '<button class="gv-btn" id="rdRerun">Re-run with the same settings</button>' : ''}
                <button class="gv-btn" data-exp="xlsx">Excel</button><button class="gv-btn" data-exp="pdf">PDF</button><button class="gv-btn" data-exp="json">JSON</button>
            </div>
        </div>
        ${run.status === 'interrupted' ? '<div class="gv-banner monitor">This run stopped reporting progress (the server may have restarted). Resume it to finish the remaining questions.</div>' : ''}
        ${run.error ? `<div class="gv-banner ${run.status === 'stopped' ? 'monitor' : 'off'}">${esc(run.error)}</div>` : ''}
        ${live ? `<div class="ev-progress" style="height:8px;margin-bottom:14px"><span style="width:${run.total ? Math.round((run.done / run.total) * 100) : 0}%"></span></div>` : ''}
        ${s.items ? summaryHtml(run, s) : '<div class="gv-empty">Results appear here as questions finish.</div>'}
        <details class="gv-card" style="margin-top:16px"><summary style="cursor:pointer;font-weight:600">Reproducibility record</summary>
            <dl class="ev-kv"><dt>Dataset</dt><dd>${esc((v.dataset || {}).name)} v${esc((v.dataset || {}).version)}${run.row_filter && (run.row_filter.tags || []).length ? ` · tags ${esc(run.row_filter.tags.join(', '))}` : ''}${run.row_filter && (run.row_filter.ids || []).length ? ` · ids ${esc(run.row_filter.ids.join(', '))}` : ''}</dd>
                <dt>Suite</dt><dd>${esc((v.suite || {}).name)} v${esc((v.suite || {}).version)}</dd>
                <dt>Evaluator versions</dt><dd class="gv-mono">${esc(Object.entries(v.evaluators || {}).map(([k, x]) => `#${k} v${x}`).join(', '))}</dd>
                <dt>Configurations</dt><dd><pre class="gv-pre">${esc(JSON.stringify(v.configs || run.configs, null, 2))}</pre></dd>
                <dt>Judge model</dt><dd>${esc(run.judge_model || 'none')}</dd>
                <dt>Guardrail policy</dt><dd>version ${esc(v.guardrail_policy_version ?? '–')}</dd>
                <dt>App commit</dt><dd class="gv-mono">${esc(v.app_commit || 'unknown')}</dd>
                <dt>Started by</dt><dd>${esc(v.started_by || '')} (${esc(run.trigger)})</dd>
                <dt>Repetitions, parallel</dt><dd>${run.repetitions}, ${run.concurrency}</dd>
                <dt>Estimate</dt><dd>${run.estimate ? `${money(run.estimate.cost_usd)}, ${run.estimate.minutes} min` : '–'}</dd></dl></details>
        <section class="gv-section" style="margin-top:16px"><h3>Questions</h3>
            <div class="ev-row" style="margin-bottom:8px">
                <label class="gv-field">Status<select class="gv-select" id="rdStatus"><option value="">All</option>${['PASS', 'PARTIAL', 'REVIEW', 'FAIL', 'ERROR', 'SKIPPED'].map((x) => `<option>${x}</option>`).join('')}</select></label>
                ${run.configs.length > 1 ? `<label class="gv-field">Configuration<select class="gv-select" id="rdCfg"><option value="">All</option>${run.configs.map((c, i) => `<option value="${i}">${i + 1}. ${esc(c.label || c.model_name)}</option>`).join('')}</select></label>` : ''}
            </div><div id="rdResults"></div></section>`;
    body().querySelector('#rdBack').addEventListener('click', () => go('list'));
    body().querySelectorAll('[data-act]').forEach((b) => b.addEventListener('click', async () => {
        if (b.dataset.act === 'cancel' && !window.confirm('Cancel this run? Finished questions keep their results.')) return;
        try { await call(`/runs/${run.id}/${b.dataset.act}`, { method: 'POST', body: {} }); renderRun(run.id); } catch (e) { toast(e.message, true); }
    }));
    const rerun = body().querySelector('#rdRerun');
    if (rerun) rerun.addEventListener('click', async () => {
        try { const r = await call(`/runs/${run.id}/rerun`, { method: 'POST', body: {} }); toast(`Run #${r.run.id} started.`); openRun(r.run.id); } catch (e) { toast(e.message, true); }
    });
    body().querySelectorAll('[data-exp]').forEach((b) => b.addEventListener('click', () => download(`/runs/${run.id}/export`, { format: b.dataset.exp }).catch((e) => toast(e.message, true))));
    const loadResults = () => results(run, body().querySelector('#rdStatus').value, body().querySelector('#rdCfg') ? body().querySelector('#rdCfg').value : '', 1);
    body().querySelector('#rdStatus').addEventListener('change', loadResults);
    if (body().querySelector('#rdCfg')) body().querySelector('#rdCfg').addEventListener('change', loadResults);
    body().querySelectorAll('[data-heat]').forEach((td) => td.addEventListener('click', () => results(run, 'FAIL,PARTIAL', '', 1, td.dataset.heat)));
    loadResults();
    if (live) timer = setInterval(() => { if (view === 'run' && document.getElementById('evDrawer').hidden) renderRun(run.id); }, 5000);
}

function summaryHtml(run, s) {
    const counts = s.status_counts || {};
    const byCfg = s.by_config || {};
    const heat = s.heatmap || [];
    const heatStages = [...new Set(heat.map((h) => h.stage))];
    return `<div class="gv-kpis">
            <div class="gv-kpi"><div class="ev-kpi-label">Pass rate</div><div class="ev-kpi-value">${pct(s.pass_rate)}</div><div class="ev-kpi-note">needs ${pct((s.rules || {}).min_pass_rate)} · ${s.counted} scored</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Mean score</div><div class="ev-kpi-value">${s.mean_score != null ? s.mean_score.toFixed(2) : '–'}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Outcomes</div><div class="ev-kpi-note" style="margin-top:6px">${Object.entries(counts).filter(([, n]) => n).map(([k, n]) => `${queryPill(k)} ${n}`).join(' ') || '–'}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Latency p50 / p90</div><div class="ev-kpi-value" style="font-size:18px">${fmt((s.latency_ms || {}).p50)} / ${fmt((s.latency_ms || {}).p90)} ms</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Cost per question p50 / p90</div><div class="ev-kpi-value" style="font-size:18px">${money((s.cost || {}).p50)} / ${money((s.cost || {}).p90)}</div></div>
            ${s.stability ? `<div class="gv-kpi"><div class="ev-kpi-label">Stable across repetitions</div><div class="ev-kpi-value">${pct(s.stability.rate)}</div><div class="ev-kpi-note">${s.stability.stable}/${s.stability.groups} questions</div></div>` : ''}
        </div>
        ${run.configs.length > 1 ? `<div class="gv-card" style="margin-bottom:12px"><h3 class="ev-card-title">By configuration</h3><table class="gv-table"><thead><tr><th>Configuration</th><th>Pass rate</th><th>Mean score</th><th>Cost</th></tr></thead><tbody>
            ${run.configs.map((c, i) => { const x = byCfg[i] || byCfg[String(i)] || {}; return `<tr><td>${i + 1}. ${esc(c.label || c.model_name)}</td><td>${pct(x.pass_rate)}</td><td>${x.mean_score != null ? x.mean_score.toFixed(2) : '–'}</td><td>${money(x.cost_usd)}</td></tr>`; }).join('')}</tbody></table></div>` : ''}
        <div class="ev-cols2">
            <div class="gv-card"><h3 class="ev-card-title">Scores by stage</h3>${byStageOrder(Object.entries(s.stage_scores || {})).map(([k, x]) => `<div class="ev-barrow"><span>${esc(stageName(k))}</span>${scoreBar(x)}<span class="gv-muted">${pct(x)}</span></div>`).join('') || '<span class="gv-muted">–</span>'}</div>
            <div class="gv-card"><h3 class="ev-card-title">Top failure reasons</h3>${(s.top_failure_reasons || []).length ? `<table class="gv-table"><tbody>${s.top_failure_reasons.map((f) => `<tr><td>${esc(f.reason)}</td><td>${f.count}</td></tr>`).join('')}</tbody></table>` : '<span class="gv-muted">No failures.</span>'}</div>
        </div>
        ${heat.length ? `<div class="gv-card" style="margin-top:12px"><h3 class="ev-card-title">Evaluators by stage <span class="gv-muted">mean score; click a cell to list failing questions</span></h3>
            <div class="gv-scroll"><table class="gv-table ev-heat"><thead><tr><th>Evaluator</th><th>Stage</th><th>Mean</th><th>n</th></tr></thead><tbody>
            ${heatStages.flatMap((st) => heat.filter((h) => h.stage === st).map((h) => `<tr><td>${esc(h.evaluator)}</td><td>${esc(stageName(st))}</td>
                <td class="cell clickable" data-heat="${esc(st)}" style="cursor:pointer;background:color-mix(in srgb, ${h.mean_score >= 0.8 ? 'var(--accent-green)' : h.mean_score >= 0.5 ? 'var(--status-warn)' : 'var(--status-error)'} 22%, transparent)">${h.mean_score != null ? h.mean_score.toFixed(2) : '–'}</td><td class="gv-muted">${h.n}</td></tr>`)).join('')}</tbody></table></div></div>` : ''}`;
}

async function results(run, status, config, page, stageFailed = '') {
    const box = body().querySelector('#rdResults');
    if (!box) return;
    const d = await call(`/runs/${run.id}/results`, {}, { status, config, page, size: 50, stage_failed: stageFailed });
    box.innerHTML = `${stageFailed ? `<div class="gv-banner info">Questions with a failing evaluator at ${esc(stageName(stageFailed))}. <button class="gv-btn small" id="rdClear">Show all</button></div>` : ''}
        ${d.results.length ? `<div class="gv-scroll"><table class="gv-table"><thead><tr><th>Row</th>${run.configs.length > 1 ? '<th>Config</th>' : ''}${run.repetitions > 1 ? '<th>Rep</th>' : ''}<th>Question</th><th>Route</th><th>Status</th><th>Score</th><th>Why</th><th>ms</th><th>Cost</th></tr></thead><tbody>
        ${d.results.map((x) => `<tr class="clickable" data-res="${x.id}"><td>${esc(x.row_id)}</td>${run.configs.length > 1 ? `<td>${x.config_index + 1}</td>` : ''}${run.repetitions > 1 ? `<td>${x.repetition}</td>` : ''}
            <td>${esc((x.question || '').slice(0, 90))}</td><td>${esc(routeName(x.route))}</td><td>${queryPill(x.status)}</td><td>${x.score != null ? x.score.toFixed(2) : '–'}</td>
            <td class="gv-muted">${esc((x.reason || '').slice(0, 110))}</td><td>${fmt(x.duration_ms)}</td><td>${money((x.cost_usd || 0) + (x.judge_cost_usd || 0))}</td></tr>`).join('')}</tbody></table></div>
        ${d.total > 50 ? `<div class="gv-actions" style="margin-top:8px">${page > 1 ? '<button class="gv-btn small" id="rdPrev">Previous</button>' : ''}<span class="gv-muted">Page ${page} of ${Math.ceil(d.total / 50)}</span>${page * 50 < d.total ? '<button class="gv-btn small" id="rdNext">Next</button>' : ''}</div>` : ''}`
        : '<div class="gv-empty">No questions match.</div>'}`;
    box.querySelectorAll('[data-res]').forEach((tr) => tr.addEventListener('click', () => resultDrawer(run, Number(tr.dataset.res))));
    if (box.querySelector('#rdPrev')) box.querySelector('#rdPrev').addEventListener('click', () => results(run, status, config, page - 1, stageFailed));
    if (box.querySelector('#rdNext')) box.querySelector('#rdNext').addEventListener('click', () => results(run, status, config, page + 1, stageFailed));
    if (box.querySelector('#rdClear')) box.querySelector('#rdClear').addEventListener('click', () => results(run, '', '', 1));
}

async function resultDrawer(run, id) {
    const { result: x } = await call(`/runs/${run.id}/results/${id}`);
    const t = x.trace || { stages: {} };
    const ran = Object.entries(t.stages || {}).filter(([, st]) => st.ran);
    const body = openDrawer(`Row ${x.row_id}${run.configs.length > 1 ? ` · config ${x.config_index + 1}` : ''}${run.repetitions > 1 ? ` · rep ${x.repetition}` : ''}`, `
        <p>${esc(x.question)}</p>
        <div class="ev-meta" style="margin-bottom:10px">${queryPill(x.status)}<span>score ${x.score != null ? x.score.toFixed(2) : '–'}</span><span>${esc(routeName(x.route))}</span><span>${fmt(x.duration_ms)} ms</span><span>${fmt(x.tokens)} tokens</span><span>${money(x.cost_usd)} + ${money(x.judge_cost_usd)} judging</span></div>
        ${x.reason ? `<p class="gv-muted">${esc(x.reason)}</p>` : ''}${x.error ? `<div class="gv-banner off">${esc(x.error)}</div>` : ''}
        <h4 class="ev-sub">Evaluators</h4>
        ${(x.verdicts || []).filter((v) => v.status !== 'na').map((v) => `<div class="ev-verdict">${verdictPill(v.status)}<div><strong>${esc(v.name)}</strong> <span class="gv-muted">${esc(v.stage_name)} · ${esc(v.severity)}</span><div class="gv-muted">${esc([].concat(v.reasons || []).join(' '))}</div></div><span class="gv-muted">${v.score != null ? v.score.toFixed(2) : ''}</span></div>`).join('') || '<span class="gv-muted">None applied.</span>'}
        <h4 class="ev-sub">Stages that ran</h4>
        ${ran.map(([k, st]) => `<details class="ev-stage"><summary><span class="ev-dot ran"></span><span>${esc(stageName(k))}</span><span class="ev-meta">${st.duration_ms != null ? `${fmt(st.duration_ms)} ms` : ''}</span></summary>
            <div class="ev-stage-body"><pre class="gv-pre">${esc(JSON.stringify(Object.fromEntries(Object.entries(st).filter(([f]) => !['llm_calls'].includes(f))), null, 2).slice(0, 8000))}</pre></div></details>`).join('')}
        <div class="gv-actions" style="margin-top:12px"><button class="gv-btn" id="rsSim">Open in the simulator</button></div>`);
    body.querySelector('#rsSim').addEventListener('click', () => {
        state.lastTrace = t;
        closeDrawer();
        toast('The trace is loaded: the Evaluators tab can try evaluators on it, and the simulator can re-run the question.');
    });
}

// ---------------------------------------------------------------- compare

async function compareView() {
    const { runs } = await call('/runs');
    const done = runs.filter((r) => r.done > 0);
    const opt = (sel) => done.map((r) => `<option value="${r.id}" ${r.id === sel ? 'selected' : ''}>#${r.id} ${esc(r.name)} (${pct(r.pass_rate)})</option>`).join('');
    body().innerHTML = done.length ? `<div class="gv-card"><div class="ev-row">
            <label class="gv-field">Run A (baseline)<select class="gv-select" id="cmpA">${opt(done[1] ? done[1].id : done[0].id)}</select></label>
            <label class="gv-field">Configuration A<select class="gv-select" id="cmpCA"></select></label>
            <label class="gv-field">Run B (candidate)<select class="gv-select" id="cmpB">${opt(done[0].id)}</select></label>
            <label class="gv-field">Configuration B<select class="gv-select" id="cmpCB"></select></label>
            <button class="gv-btn primary" id="cmpGo">Compare</button></div>
            <p class="gv-muted">Compare two runs, or two configurations of the same multi-model run. Use the same dataset version for a fair comparison.</p></div>
        <div id="cmpOut" style="margin-top:14px"></div>` : '<div class="gv-empty">Run a dataset first; comparisons need finished questions.</div>';
    if (!done.length) return;
    const fillCfg = (runSel, cfgSel) => {
        const r = done.find((x) => x.id === Number(body().querySelector(runSel).value));
        body().querySelector(cfgSel).innerHTML = `<option value="">All</option>${(r.configs || []).map((c, i) => `<option value="${i}">${i + 1}. ${esc(c.label || c.model_name)}</option>`).join('')}`;
        if (r.configs.length > 1 && cfgSel === '#cmpCB' && body().querySelector('#cmpA').value === body().querySelector('#cmpB').value) body().querySelector(cfgSel).value = '1';
    };
    body().querySelector('#cmpA').addEventListener('change', () => fillCfg('#cmpA', '#cmpCA'));
    body().querySelector('#cmpB').addEventListener('change', () => fillCfg('#cmpB', '#cmpCB'));
    fillCfg('#cmpA', '#cmpCA');
    fillCfg('#cmpB', '#cmpCB');
    body().querySelector('#cmpGo').addEventListener('click', runCompare);
}

async function runCompare() {
    const q = (s) => body().querySelector(s).value;
    let c;
    try { c = await call('/runs/compare', {}, { a: q('#cmpA'), b: q('#cmpB'), config_a: q('#cmpCA'), config_b: q('#cmpCB') }); } catch (e) { toast(e.message, true); return; }
    const d = c.pass_rate_delta;
    const cls = (x) => (x == null ? '' : x > 0 ? 'ev-up' : x < 0 ? 'ev-down' : '');
    body().querySelector('#cmpOut').innerHTML = `
        ${!c.same_dataset ? '<div class="gv-banner monitor">The runs used different datasets; differences may come from the questions, not the configuration.</div>' : ''}
        ${c.sample_note ? `<div class="gv-banner info">${esc(c.sample_note)}</div>` : ''}
        <div class="gv-kpis">
            <div class="gv-kpi"><div class="ev-kpi-label">A · ${esc(c.a.label)}</div><div class="ev-kpi-value">${pct(c.a.pass_rate)}</div><div class="ev-kpi-note">${c.a.questions} questions · ${money(c.a.cost_usd)}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">B · ${esc(c.b.label)}</div><div class="ev-kpi-value">${pct(c.b.pass_rate)}</div><div class="ev-kpi-note">${c.b.questions} questions · ${money(c.b.cost_usd)}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Change</div><div class="ev-kpi-value ${cls(d)}">${d == null ? '–' : `${d > 0 ? '+' : ''}${(d * 100).toFixed(1)} pts`}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Questions</div><div class="ev-kpi-note" style="margin-top:6px"><span class="ev-down">${c.counts.regressed} regressed</span> · <span class="ev-up">${c.counts.improved} improved</span> · ${c.counts.unchanged} unchanged</div></div>
        </div>
        <div class="ev-cols2">
            <div class="gv-card"><h3 class="ev-card-title">By stage</h3><table class="gv-table"><thead><tr><th>Stage</th><th>A</th><th>B</th><th>Change</th></tr></thead><tbody>
                ${byStageOrder(c.stages.map((s) => [s.stage, s])).map(([, s]) => `<tr><td>${esc(stageName(s.stage))}</td><td>${pct(s.a)}</td><td>${pct(s.b)}</td><td class="${cls(s.delta)}">${s.delta == null ? '–' : `${s.delta > 0 ? '+' : ''}${(s.delta * 100).toFixed(1)}`}</td></tr>`).join('')}</tbody></table></div>
            <div class="gv-card"><h3 class="ev-card-title">Evaluators that moved most</h3><div class="gv-scroll"><table class="gv-table ev-heat"><thead><tr><th>Evaluator</th><th>Stage</th><th>A</th><th>B</th><th>Change</th></tr></thead><tbody>
                ${c.heatmap.filter((h) => h.delta).slice(0, 15).map((h) => `<tr><td>${esc(h.evaluator)}</td><td>${esc(stageName(h.stage))}</td><td>${pct(h.a)}</td><td>${pct(h.b)}</td>
                    <td class="cell" style="background:color-mix(in srgb, ${h.delta > 0 ? 'var(--accent-green)' : 'var(--status-error)'} ${Math.min(60, Math.round(Math.abs(h.delta) * 100))}%, transparent)">${h.delta > 0 ? '+' : ''}${(h.delta * 100).toFixed(0)}</td></tr>`).join('') || '<tr><td colspan="5" class="gv-muted">No evaluator pass rate changed.</td></tr>'}</tbody></table></div></div>
        </div>
        <section class="gv-section" style="margin-top:14px"><h3>Per question</h3><div class="gv-scroll"><table class="gv-table"><thead><tr><th>Row</th><th>Question</th><th>A</th><th>B</th><th>Change</th></tr></thead><tbody>
            ${c.rows.map((r) => `<tr><td>${esc(r.row_id)}</td><td>${esc((r.question || '').slice(0, 100))}</td><td>${r.a ? queryPill(r.a.status) : '–'}</td><td>${r.b ? queryPill(r.b.status) : '–'}</td>
                <td><span class="gv-pill ${r.change === 'regressed' ? 'fail' : r.change === 'improved' ? 'pass' : ''}">${esc({ only_a: 'only in A', only_b: 'only in B' }[r.change] || r.change)}</span></td></tr>`).join('')}</tbody></table></div></section>`;
}

// ---------------------------------------------------------------- automation

async function automation() {
    body().innerHTML = '<div class="gv-muted">Loading…</div>';
    await lists();
    const [{ schedules }, { tokens }, budget] = await Promise.all([call('/schedules'), call('/ci-tokens'), call('/budget')]);
    const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    body().innerHTML = `
        <section class="gv-card gv-section"><h3 class="ev-card-title">Schedules <button class="gv-btn small" id="auNewSch">New schedule</button></h3>
            <p class="gv-muted">Nightly or weekly runs catch regressions from data, prompt or model changes. They start when <span class="gv-mono">flask run-due-evaluations</span> runs (hourly, from cron), which also deletes runs older than the retention period.</p>
            ${schedules.length ? `<table class="gv-table"><thead><tr><th>Name</th><th>When (UTC)</th><th>Next run</th><th>Last run</th><th>On</th><th></th></tr></thead><tbody>
            ${schedules.map((s) => `<tr><td>${esc(s.name)}</td><td>${s.frequency === 'weekly' ? `${days[s.weekday || 0]}s` : 'Nightly'} at ${String(s.hour_utc).padStart(2, '0')}:00</td><td>${when(s.next_run_at)}</td>
                <td>${s.last_run_id ? `<a href="#" data-openrun="${s.last_run_id}">#${s.last_run_id}</a>` : '–'}</td>
                <td><input type="checkbox" data-toggle="${s.id}" ${s.enabled ? 'checked' : ''} aria-label="Enabled"></td>
                <td><button class="gv-btn small" data-editsch="${s.id}">Edit</button> <button class="gv-btn small danger" data-delsch="${s.id}">Delete</button></td></tr>`).join('')}</tbody></table>` : '<div class="gv-muted">No schedules.</div>'}
        </section>
        <section class="gv-card gv-section"><h3 class="ev-card-title">CI tokens <button class="gv-btn small" id="auNewTok">New token</button></h3>
            <p class="gv-muted">Let a build pipeline start a run and wait for pass or fail before deploying. Send the token as <span class="gv-mono">Authorization: Bearer &lt;token&gt;</span>:</p>
            <pre class="gv-pre">POST ${esc(window.location.origin)}/api/evaluators/ci/runs   {"schedule_id": 1}  or the run settings
GET  ${esc(window.location.origin)}/api/evaluators/ci/runs/&lt;run_id&gt;   → {"finished": true, "result": "pass" | "fail", ...}</pre>
            <div id="auTokOut"></div>
            ${tokens.length ? `<table class="gv-table" style="margin-top:10px"><thead><tr><th>Name</th><th>Token</th><th>Created</th><th>Last used</th><th></th></tr></thead><tbody>
            ${tokens.map((t) => `<tr><td>${esc(t.name)}</td><td class="gv-mono">${esc(t.prefix)}…</td><td>${when(t.created_at)}</td><td>${when(t.last_used_at)}</td>
                <td>${t.revoked ? '<span class="gv-pill">revoked</span>' : `<button class="gv-btn small danger" data-revoke="${t.id}">Revoke</button>`}</td></tr>`).join('')}</tbody></table>` : ''}
        </section>
        <section class="gv-card gv-section"><h3 class="ev-card-title">Budget and retention</h3>
            <p class="gv-muted">Spent this month on evaluation: <strong>${money(budget.month_spend_usd)}</strong>${budget.monthly_usd != null ? ` of ${money(budget.monthly_usd)}` : ''}. Runs stop before exceeding the monthly budget.</p>
            <div class="ev-row"><label class="gv-field">Monthly budget (USD)<input class="gv-input" type="number" min="0" step="1" id="auBudget" value="${budget.monthly_usd ?? ''}" placeholder="No limit" ${budget.editable ? '' : 'disabled'}></label>
                <label class="gv-field">Keep runs for (days)<input class="gv-input" type="number" min="7" max="3650" id="auRet" value="${budget.retention_days}" ${budget.editable ? '' : 'disabled'}></label>
                ${budget.editable ? '<button class="gv-btn primary" id="auSaveBudget">Save</button>' : ''}</div>
            ${budget.editable ? '' : '<p class="gv-muted">Only a superadmin can change these.</p>'}
        </section>`;
    body().querySelector('#auNewSch').addEventListener('click', () => scheduleDrawer(null, null));
    body().querySelectorAll('[data-editsch]').forEach((b) => b.addEventListener('click', () => scheduleDrawer(schedules.find((s) => s.id === Number(b.dataset.editsch)))));
    body().querySelectorAll('[data-delsch]').forEach((b) => b.addEventListener('click', async () => {
        if (!window.confirm('Delete this schedule?')) return;
        await call(`/schedules/${b.dataset.delsch}`, { method: 'DELETE' });
        automation();
    }));
    body().querySelectorAll('[data-toggle]').forEach((c) => c.addEventListener('change', async () => {
        try { await call(`/schedules/${c.dataset.toggle}`, { method: 'PUT', body: { enabled: c.checked } }); } catch (e) { toast(e.message, true); }
    }));
    body().querySelectorAll('[data-openrun]').forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); openRun(Number(a.dataset.openrun)); }));
    body().querySelector('#auNewTok').addEventListener('click', async () => {
        const name = window.prompt('Name for the token (e.g. the pipeline it is for)', 'CI');
        if (!name) return;
        const r = await call('/ci-tokens', { method: 'POST', body: { name } });
        await automation();
        body().querySelector('#auTokOut').innerHTML = `<div class="gv-banner monitor">${esc(r.note)}<pre class="gv-pre" style="margin-top:6px">${esc(r.token)}</pre></div>`;
    });
    body().querySelectorAll('[data-revoke]').forEach((b) => b.addEventListener('click', async () => {
        if (!window.confirm('Revoke this token? Pipelines using it will stop working.')) return;
        await call(`/ci-tokens/${b.dataset.revoke}`, { method: 'DELETE' });
        automation();
    }));
    const save = body().querySelector('#auSaveBudget');
    if (save) save.addEventListener('click', async () => {
        try {
            await call('/budget', { method: 'PUT', body: { monthly_usd: body().querySelector('#auBudget').value, retention_days: body().querySelector('#auRet').value } });
            toast('Budget saved.');
        } catch (e) { toast(e.message, true); }
    });
}

function scheduleDrawer(existing, template) {
    const s = existing || { name: '', frequency: 'nightly', weekday: 0, hour_utc: 1, enabled: true, run_template: template };
    const t = s.run_template || {};
    const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const b = openDrawer(existing ? `Edit schedule: ${s.name}` : 'New schedule', `<div class="ev-stack">
        <label class="gv-field">Name<input class="gv-input" id="scName" value="${esc(s.name || (t.name ? `${t.name} (scheduled)` : 'Nightly regression'))}"></label>
        <div class="ev-row"><label class="gv-field">How often<select class="gv-select" id="scFreq"><option value="nightly">Nightly</option><option value="weekly" ${s.frequency === 'weekly' ? 'selected' : ''}>Weekly</option></select></label>
            <label class="gv-field">Day<select class="gv-select" id="scDay">${days.map((d, i) => `<option value="${i}" ${i === (s.weekday || 0) ? 'selected' : ''}>${d}</option>`).join('')}</select></label>
            <label class="gv-field">Hour (UTC)<input class="gv-input" type="number" min="0" max="23" id="scHour" value="${s.hour_utc}"></label></div>
        <div class="ev-row"><label class="gv-field">Dataset<select class="gv-select" id="scDs">${datasets.map((d) => `<option value="${d.id}" ${d.id === t.dataset_id ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}</select></label>
            <label class="gv-field">Suite<select class="gv-select" id="scSuite">${suites.map((x) => `<option value="${x.id}" ${x.id === t.suite_id ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label></div>
        <div class="ev-row"><label class="gv-field">Model${modelInput('scModel', ((t.configs || [])[0] || {}).model_name || (state.meta.models[0] || {}).model || '')}</label>
            <label class="gv-field">Judge model${modelInput('scJudge', t.judge_model || '')}</label>
            <label class="gv-field">Budget (USD)<input class="gv-input" type="number" min="0" step="0.5" id="scBudget" value="${t.budget_usd ?? ''}" placeholder="No cap"></label></div>
        ${template && (template.configs || []).length > 1 ? '<p class="gv-muted">All configurations from the run form are kept; the model field above replaces the first.</p>' : ''}
        <div class="gv-actions"><button class="gv-btn primary" id="scSave">${existing ? 'Save' : 'Create schedule'}</button></div></div>`);
    b.querySelector('#scSave').addEventListener('click', async () => {
        const configs = (t.configs && t.configs.length ? JSON.parse(JSON.stringify(t.configs)) : [{}]);
        configs[0] = { ...configs[0], model_name: b.querySelector('#scModel').value.trim() };
        const run_template = { ...t, dataset_id: Number(b.querySelector('#scDs').value), suite_id: Number(b.querySelector('#scSuite').value), configs,
            judge_model: b.querySelector('#scJudge').value.trim(), budget_usd: b.querySelector('#scBudget').value || null };
        const data = { name: b.querySelector('#scName').value, frequency: b.querySelector('#scFreq').value, weekday: Number(b.querySelector('#scDay').value),
            hour_utc: Number(b.querySelector('#scHour').value), run_template };
        try {
            if (existing) await call(`/schedules/${existing.id}`, { method: 'PUT', body: data });
            else await call('/schedules', { method: 'POST', body: data });
            closeDrawer();
            toast('Schedule saved.');
            go('automation');
        } catch (e) { toast(e.message, true); }
    });
}
