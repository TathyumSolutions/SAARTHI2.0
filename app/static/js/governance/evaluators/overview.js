// Overview: latest pass rate per suite with its trend, scores by stage, most
// failing evaluators, judge agreement, this month's spend and recent runs.
import { esc, fmt, money, pct, toast, when } from '../common.js';
import { call, emit, runPill, scoreBar, sparkline, stageName } from './state.js';

let root;

export function init(el) { root = el; load(); }
export function show() { load(); }

async function load() {
    root.innerHTML = '<div class="gv-muted">Loading…</div>';
    let d;
    try { d = await call('/overview'); } catch (e) { root.innerHTML = `<div class="gv-empty">${esc(e.message)}</div>`; return; }
    if (!d.run_count) { root.innerHTML = empty(); wireEmpty(); return; }
    const spend = d.spend;
    const latest = d.suites[0];
    root.innerHTML = `
        <div class="gv-kpis">
            <div class="gv-kpi"><div class="ev-kpi-label">Latest pass rate</div><div class="ev-kpi-value">${latest ? pct(latest.pass_rate) : '–'}</div>
                <div class="ev-kpi-note">${latest ? esc(latest.name) : 'No finished run yet'}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Runs</div><div class="ev-kpi-value">${fmt(d.run_count)}</div>
                <div class="ev-kpi-note">kept for ${fmt(spend.retention_days)} days</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Evaluation spend this month</div><div class="ev-kpi-value">${money(spend.month_usd)}</div>
                <div class="ev-kpi-note">${spend.monthly_budget_usd != null ? `of ${money(spend.monthly_budget_usd)} budget` : 'no monthly budget set'}</div></div>
            <div class="gv-kpi"><div class="ev-kpi-label">Calibrated judges</div><div class="ev-kpi-value">${fmt(d.judges.length)}</div>
                <div class="ev-kpi-note">agreement with human labels</div></div>
        </div>
        <section class="gv-section"><h3>Suites</h3>
            ${d.suites.length ? `<div class="ev-cols2">${d.suites.map(suiteCard).join('')}</div>` : '<div class="gv-empty">No finished runs yet.</div>'}
        </section>
        <div class="ev-cols2">
            <section class="gv-card"><h3 class="ev-card-title">Scores by stage <span class="gv-muted">latest run #${d.latest_run_id ?? '–'}</span></h3>
                ${d.stage_scores.length ? d.stage_scores.map((s) => `<div class="ev-barrow"><span>${esc(s.name)}</span>${scoreBar(s.score)}<span class="gv-muted">${pct(s.score)}</span></div>`).join('') : '<div class="gv-muted">No scores yet.</div>'}
            </section>
            <section class="gv-card"><h3 class="ev-card-title">Most failing evaluators</h3>
                ${d.failing_evaluators.length ? `<table class="gv-table"><thead><tr><th>Evaluator</th><th>Stage</th><th>Pass rate</th></tr></thead><tbody>
                ${d.failing_evaluators.map((e) => `<tr><td>${esc(e.name)}</td><td>${esc(stageName(e.stage))}</td><td>${pct(e.pass_rate)}</td></tr>`).join('')}</tbody></table>` : '<div class="gv-muted">Every evaluator passed in the latest run.</div>'}
            </section>
        </div>
        <div class="ev-cols2" style="margin-top:16px">
            <section class="gv-card"><h3 class="ev-card-title">Judge agreement <span class="gv-muted">Cohen's kappa vs. people</span></h3>
                ${d.judges.length ? `<table class="gv-table"><thead><tr><th>LLM evaluator</th><th>Kappa</th><th>Accuracy</th><th>Rows</th><th>Measured</th></tr></thead><tbody>
                ${d.judges.map((j) => `<tr><td>${esc(j.name)}</td><td>${j.kappa != null ? j.kappa.toFixed(2) : '–'}</td><td>${pct(j.accuracy)}</td><td>${fmt(j.rows)}</td><td>${when(j.measured_at)}</td></tr>`).join('')}</tbody></table>`
        : '<div class="gv-muted">No LLM evaluator has been calibrated. Upload a calibration dataset and use Calibrate on the Evaluators tab to see how far each judge agrees with your reviewers.</div>'}
            </section>
            <section class="gv-card"><h3 class="ev-card-title">Recent runs</h3>
                <table class="gv-table"><thead><tr><th>Run</th><th>Status</th><th>Pass rate</th><th>Cost</th><th>Started</th></tr></thead><tbody>
                ${d.recent_runs.map((r) => `<tr class="clickable" data-run="${r.id}"><td>#${r.id} ${esc(r.name)}</td><td>${runPill(r.status)}</td><td>${pct(r.pass_rate)}</td><td>${money(r.spent_usd)}</td><td>${when(r.created_at)}</td></tr>`).join('')}</tbody></table>
            </section>
        </div>`;
    root.querySelectorAll('[data-run]').forEach((tr) => tr.addEventListener('click', () => emit('navigate', { tab: 'runs', run: Number(tr.dataset.run) })));
}

function suiteCard(s) {
    const delta = s.delta == null ? '' : `<span class="${s.delta >= 0 ? 'ev-up' : 'ev-down'}">${s.delta >= 0 ? '▲' : '▼'} ${pct(Math.abs(s.delta), 1)}</span>`;
    return `<div class="gv-card"><div class="ev-card-title"><span>${esc(s.name)}</span>${s.passed ? '<span class="gv-pill pass">Passing</span>' : '<span class="gv-pill fail">Not passing</span>'}</div>
        <div class="ev-row" style="justify-content:space-between;align-items:center">
            <div><div class="ev-kpi-value">${pct(s.pass_rate)}</div><div class="ev-kpi-note">${delta} latest run #${s.latest_run_id}</div></div>
            ${sparkline(s.trend.map((t) => t.pass_rate))}
        </div></div>`;
}

function empty() {
    return `<div class="gv-card ev-placeholder">
        <h3 class="ev-card-title">Get started</h3>
        <ol class="gv-muted" style="line-height:1.8;margin:0 0 12px;padding-left:18px">
            <li><strong>Simulator</strong>: ask one question and watch every stage, with scores, before you build anything.</li>
            <li><strong>Datasets</strong>: upload test questions with expected routes, tables, results or answers, or import them from the question bank or Query Logs.</li>
            <li><strong>Suites</strong>: pick the evaluators to apply per stage. "Saarthi core" is a ready-made starting point.</li>
            <li><strong>Runs</strong>: run a dataset against a suite for up to four model configurations, then compare runs.</li>
        </ol>
        <div class="gv-actions"><button class="gv-btn primary" id="evStartSuite">Create the "Saarthi core" suite</button>
            <button class="gv-btn" id="evGoSim">Open the simulator</button></div></div>`;
}

function wireEmpty() {
    root.querySelector('#evGoSim').addEventListener('click', () => emit('navigate', { tab: 'simulator' }));
    root.querySelector('#evStartSuite').addEventListener('click', async () => {
        try {
            const { suite } = await call('/suites/default');
            await call('/suites', { method: 'POST', body: suite });
            toast('Suite "Saarthi core" created.');
            emit('navigate', { tab: 'suites' });
        } catch (e) { toast(e.message, true); }
    });
}
