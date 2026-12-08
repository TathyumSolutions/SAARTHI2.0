// Provider cards, the active-pipeline strip and the legend.
import { $, esc, fmt } from '../common.js';
import { famStyle, familyTokens, state, visibleFamilies } from './state.js';

function statusOf(fam) {
    if (fam.default) return { text: 'Default', cls: 'ok' };
    if (fam.connected) return { text: 'Connected', cls: 'ok' };
    if (fam.engines.some((e) => e.configured)) return { text: 'Not enabled', cls: '' };
    return { text: 'Not connected', cls: '' };
}

export function renderProviders(onPick, onAdd) {
    const box = $('#sgProviders');
    const html = visibleFamilies().map((fam) => {
        const t = familyTokens(fam.key);
        const st = statusOf(fam);
        const pressed = state.family === fam.key;
        return `<button type="button" class="sg-provider" data-family="${esc(fam.key)}" aria-pressed="${pressed}" style="${famStyle(fam.key)}">
            <span class="row"><span class="name">${esc(fam.label)}</span>
                <span class="gv-pill ${st.cls}">${esc(st.text)}</span></span>
            <span class="gv-muted">${esc(fam.description)}</span>
            <span class="meta"><span>${t.count} active</span><span>${fmt(t.in)} in · ${fmt(t.out)} out tokens / question</span></span>
        </button>`;
    }).join('');
    box.innerHTML = `${html}<button type="button" class="sg-provider add" id="sgAddProvider">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--accent-green)" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
        New guardrail provider</button>`;
    box.querySelectorAll('[data-family]').forEach((b) => b.addEventListener('click', () => onPick(b.dataset.family)));
    $('#sgAddProvider').addEventListener('click', onAdd);
}

function chip(c) {
    const label = c.name.replace(/^Detect /, '');
    return `<span class="sg-chip" style="${famStyle(c.state.family)}" title="${esc(c.state.engine_label)}">${esc(label)}</span>`;
}

export function renderPipeline() {
    const cards = state.data.cards.filter((c) => c.state.enabled);
    const input = cards.filter((c) => c.stage === 'input').map(chip).join('') || '<span class="gv-muted">no input checks</span>';
    const output = cards.filter((c) => c.stage === 'output').map(chip).join('') || '<span class="gv-muted">no output checks</span>';
    const arrow = '<span class="sg-arrow" aria-hidden="true">→</span>';
    $('#sgPipeline').innerHTML = `<span class="sg-node">Question</span>${arrow}${input}${arrow}
        <span class="sg-node llm">SQL / documents / API + LLM</span>${arrow}${output}${arrow}<span class="sg-node">Answer</span>`;
    const all = familyTokens(null);
    $('#sgLegend').innerHTML = visibleFamilies().map((f) => `<span><span class="sg-dot" style="${famStyle(f.key)}"></span>${esc(f.label)}</span>`).join('')
        + `<span style="margin-left:auto">Guardrail tokens per question: <strong>${fmt(all.in)}</strong> input · <strong>${fmt(all.out)}</strong> output</span>`;
    const usage = state.data.usage || {};
    $('#sgUsageNote').textContent = usage.questions
        ? `Measured over ${fmt(usage.questions)} question(s) in the last ${usage.days} days; checks with no history show typical estimates`
        : 'No guarded questions yet: token figures are typical estimates until Saarthi has measured them';
}
