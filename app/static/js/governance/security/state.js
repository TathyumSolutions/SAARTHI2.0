// Page state for Governance > Security Guardrails, and the figures derived from it.

export const FAMILY_STYLE = {
    saarthi: { color: '#4EC9B0', bg: '#1F3A35' },
    aws: { color: '#F0A24A', bg: '#3D2E1A' },
    azure: { color: '#6CB4F5', bg: '#1C3047' },
    gcp: { color: '#C9A7F0', bg: '#33284A' },
    openai: { color: '#9AD07A', bg: '#26361D' },
    llama: { color: '#F5A3C7', bg: '#45263A' },
};

export const state = {
    data: null,          // GET /api/guardrails/cards
    family: 'saarthi',   // provider family being browsed
    stage: 'input',
    selected: null,      // card id in the panel
    panel: 'empty',      // empty | detail | provider
    providers: null,     // GET /api/guardrails/providers (for the provider form)
    schemas: null,       // provider connection forms
    models: [],          // judge models
};

export function famStyle(key) {
    const s = FAMILY_STYLE[key] || FAMILY_STYLE.saarthi;
    return `--fam-color:${s.color};--fam-bg:${s.bg}`;
}

export function family(key) {
    return (state.data.families || []).find((f) => f.key === key);
}

export function card(id) {
    return (state.data.cards || []).find((c) => c.id === id);
}

/** Families shown as provider cards: Saarthi, AWS, Azure, GCP, plus any other that is configured. */
export function visibleFamilies() {
    return state.data.families.filter((f) => ['saarthi', 'aws', 'azure', 'gcp'].includes(f.key)
        || f.engines.some((e) => e.configured));
}

// Typical text sizes when nothing has been measured yet (tokens).
const TYPICAL = { input: 60, output: 420, documents: 1200, judgePrompt: 450, judgeReply: 60 };

/**
 * Tokens one check costs per question: measured from usage when this tenant
 * has history for that check and engine, otherwise a typical estimate.
 * Returns {in, out, measured}.
 */
export function cardTokens(c, engine) {
    const usage = state.data.usage || {};
    if (usage.questions > 0) {
        const rows = (usage.checks || []).filter((u) => c.usage.some(([check, stage]) => u.check === check && u.stage === stage)
            && (!engine || u.engine === engine));
        if (rows.length) {
            return {
                in: rows.reduce((a, r) => a + r.per_question_in, 0),
                out: rows.reduce((a, r) => a + r.per_question_out, 0),
                latency: Math.round(rows.reduce((a, r) => a + r.avg_latency_ms, 0) / rows.length),
                measured: true,
            };
        }
    }
    const base = TYPICAL[c.stage];
    if (engine === 'builtin_llm') return { in: base + TYPICAL.judgePrompt, out: TYPICAL.judgeReply, latency: null, measured: false };
    if (c.id === 'in_injection' && c.state.params && c.state.params.untrusted_content) {
        return { in: base + TYPICAL.documents, out: 0, latency: null, measured: false };
    }
    return { in: base, out: 0, latency: null, measured: false };
}

/** Tokens per question for every active card on `familyKey` (or all when null). */
export function familyTokens(familyKey) {
    let tin = 0; let tout = 0; let count = 0;
    state.data.cards.forEach((c) => {
        if (!c.state.enabled || (familyKey && c.state.family !== familyKey)) return;
        const t = cardTokens(c, c.state.engine);
        tin += t.in; tout += t.out; count += 1;
    });
    return { in: Math.round(tin), out: Math.round(tout), count };
}
