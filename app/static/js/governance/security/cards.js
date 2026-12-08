// The list of input or output guardrails for the provider being browsed.
import { $, esc, fmt } from '../common.js';
import { card, cardTokens, famStyle, family, state } from './state.js';

const STATUS = { today: ['Available', ''], extend: ['Enhanced', 'extend'], new: ['New', 'new'] };

const HINTS = {
    input: 'Run on every question before Saarthi routes it to SQL, documents, APIs or general chat. Cheap rule-based checks run first; a block stops the request before any LLM tokens are spent.',
    output: "Run on the answer, insights, result tables and exports before they reach the user, after Saarthi's numeric fact check.",
};

export function engineOn(c, familyKey) {
    const list = c.engines[familyKey] || [];
    return list.length ? list[0] : null;
}

function badgeFor(c) {
    const st = c.state;
    const fam = state.family;
    const offered = !!engineOn(c, fam);
    if (!offered) return { text: 'Not offered', style: '' };
    if (st.enabled && st.family === fam) return { text: 'Active', style: famStyle(fam), active: true };
    if (st.enabled) return { text: `Running on ${family(st.family).label}`, style: '' };
    return { text: 'Off', style: '' };
}

export function renderRows(onOpen) {
    const stageCards = state.data.cards.filter((c) => c.stage === state.stage);
    const fam = family(state.family);
    $('#sgShowing').textContent = fam.key === 'saarthi' ? 'Saarthi (built-in)' : fam.label;
    $('#sgStageHint').textContent = HINTS[state.stage];
    const countFor = (stage) => {
        const list = state.data.cards.filter((c) => c.stage === stage);
        return ` ${list.filter((c) => c.state.enabled).length} / ${list.length}`;
    };
    $('#sgCountIn').textContent = countFor('input');
    $('#sgCountOut').textContent = countFor('output');

    $('#sgRows').innerHTML = stageCards.map((c) => {
        const offered = engineOn(c, state.family);
        const badge = badgeFor(c);
        const engine = offered ? offered.engine : c.state.engine;
        const t = cardTokens(c, engine);
        const [statusText, statusCls] = STATUS[c.status] || STATUS.today;
        const selected = state.panel === 'detail' && state.selected === c.id;
        const firstSentence = `${c.why.split('. ')[0].replace(/\.$/, '')}.`;
        const engineText = offered ? offered.label
            : `Not offered here – ${c.state.enabled ? `runs on ${c.state.engine_label}` : 'off'}`;
        return `<div class="sg-row ${selected ? 'selected' : ''} ${offered ? '' : 'unavailable'}" style="${famStyle(state.family)}">
            <div class="body">
                <div class="title"><strong>${esc(c.name)}</strong>
                    <span class="gv-pill ${badge.active ? 'ok' : ''}" style="${badge.style}">${esc(badge.text)}</span>
                    ${statusCls || state.family === 'saarthi' ? `<span class="gv-pill ${statusCls}">${esc(statusText)}</span>` : ''}</div>
                <div class="what">${esc(c.what)}</div>
                <div class="why"><b>In Saarthi:</b> ${esc(firstSentence)}</div>
                <div class="facts">
                    <span>Engine: <span>${esc(engineText)}</span></span>
                    <span>Tokens: <span>${fmt(t.in)} in · ${fmt(t.out)} out${t.measured ? '' : ' (est.)'}</span></span>
                    ${c.state.action ? `<span>Action: <span>${esc((c.actions.find((a) => a[0] === c.state.action) || [0, c.state.action])[1])}</span></span>` : ''}
                </div>
            </div>
            <button type="button" class="sg-plus ${badge.active ? 'active' : ''}" data-open="${esc(c.id)}"
                aria-label="${badge.active ? 'Details for' : 'Add'} ${esc(c.name)}">${badge.active ? '✓' : '+'}</button>
        </div>`;
    }).join('');
    $('#sgRows').querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => onOpen(card(b.dataset.open).id)));
}
