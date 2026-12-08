// Renders a guardrail's settings form from its params schema, and reads it back.
import { $$, esc } from '../common.js';

function pattern(row, i) {
    return `<div class="rule" data-rule="${i}">
        <input class="gv-input" data-k="name" placeholder="Name" value="${esc(row.name || '')}" aria-label="Rule name">
        <input class="gv-input gv-mono" data-k="pattern" placeholder="Regular expression" value="${esc(row.pattern || '')}" aria-label="Pattern">
        ${'replacement' in row || row._kind === 'regex'
        ? `<input class="gv-input" data-k="replacement" placeholder="Replace with" value="${esc(row.replacement == null ? '' : row.replacement)}" aria-label="Replacement">`
        : `<select class="gv-select" data-k="action" aria-label="Action">${['mask', 'block', 'allow'].map((a) => `<option ${row.action === a ? 'selected' : ''}>${a}</option>`).join('')}</select>`}
        <button type="button" class="gv-btn small danger" data-remove aria-label="Remove rule">✕</button>
    </div>`;
}

function field(p, value, ctx) {
    const id = `sgp_${p.key}`;
    switch (p.type) {
    case 'bool':
        return `<label class="gv-check"><input type="checkbox" id="${id}" data-param="${p.key}" ${value ? 'checked' : ''}> ${esc(p.label)}</label>`;
    case 'number':
        return `<label class="gv-field" for="${id}">${esc(p.label)}<input class="gv-input" type="number" id="${id}" data-param="${p.key}" value="${esc(value)}" ${p.min != null ? `min="${p.min}"` : ''} ${p.max != null ? `max="${p.max}"` : ''}></label>`;
    case 'select':
        return `<label class="gv-field" for="${id}">${esc(p.label)}<select class="gv-select" id="${id}" data-param="${p.key}">${p.options.map((o) => `<option value="${esc(o[0])}" ${String(value) === o[0] ? 'selected' : ''}>${esc(o[1])}</option>`).join('')}</select></label>`;
    case 'model':
        return `<label class="gv-field" for="${id}">${esc(p.label)}<select class="gv-select" id="${id}" data-param="${p.key}">
            <option value="">The model being asked</option>${(ctx.models || []).map((m) => `<option ${m === value ? 'selected' : ''}>${esc(m)}</option>`).join('')}
            ${value && !(ctx.models || []).includes(value) ? `<option selected>${esc(value)}</option>` : ''}</select></label>`;
    case 'list':
        return `<label class="gv-field" for="${id}">${esc(p.label)}<textarea class="gv-textarea" id="${id}" data-param="${p.key}" data-type="list">${esc((value || []).join('\n'))}</textarea></label>`;
    case 'flags':
        return `<fieldset class="gv-field" style="border:none;padding:0;margin:0"><legend style="padding:0;margin-bottom:4px">${esc(p.label)}</legend>
            <div style="display:flex;gap:14px;flex-wrap:wrap">${p.options.map((o) => `<label class="gv-check"><input type="checkbox" data-param="${p.key}" data-flag="${esc(o[0])}" ${value && value[o[0]] ? 'checked' : ''}> ${esc(o[1])}</label>`).join('')}</div></fieldset>`;
    case 'pii_entities':
        return `<fieldset class="gv-field" style="border:none;padding:0;margin:0"><legend style="padding:0;margin-bottom:6px">${esc(p.label)}</legend>
            <div class="sg-entities">${Object.entries(value || {}).map(([k, v]) => `
                <label class="gv-check"><input type="checkbox" data-entity="${esc(k)}" ${v.enabled ? 'checked' : ''}> ${esc((ctx.piiTypes || {})[k] || k)}</label>
                <select class="gv-select" data-entity-action="${esc(k)}" aria-label="Action for ${esc((ctx.piiTypes || {})[k] || k)}">${['mask', 'block', 'allow'].map((a) => `<option ${v.action === a ? 'selected' : ''}>${a}</option>`).join('')}</select>`).join('')}
            </div></fieldset>`;
    case 'pii_patterns':
    case 'regex_rules': {
        const kind = p.type === 'regex_rules' ? 'regex' : 'pii';
        const rows = (value || []).map((r) => ({ ...r, _kind: kind }));
        return `<fieldset class="gv-field" style="border:none;padding:0;margin:0" data-rules="${p.key}" data-kind="${kind}"><legend style="padding:0;margin-bottom:6px">${esc(p.label)}</legend>
            <div class="sg-rules">${rows.map(pattern).join('')}</div>
            <button type="button" class="gv-btn small" data-add-rule style="margin-top:6px;align-self:flex-start">Add rule</button></fieldset>`;
    }
    default:
        return `<label class="gv-field" for="${id}">${esc(p.label)}<input class="gv-input" id="${id}" data-param="${p.key}" value="${esc(value == null ? '' : value)}"></label>`;
    }
}

export function renderParams(c, ctx) {
    if (!c.params.length) return '';
    return `<div style="display:flex;flex-direction:column;gap:10px">${c.params.map((p) => field(p, c.state.params[p.key], ctx)).join('')}</div>`;
}

export function wireParams(root) {
    root.addEventListener('click', (ev) => {
        const add = ev.target.closest('[data-add-rule]');
        if (add) {
            const set = add.closest('[data-rules]');
            const list = set.querySelector('.sg-rules');
            const row = set.dataset.kind === 'regex' ? { name: '', pattern: '', replacement: '', _kind: 'regex' } : { name: '', pattern: '', action: 'mask' };
            list.insertAdjacentHTML('beforeend', pattern(row, list.children.length));
        }
        const remove = ev.target.closest('[data-remove]');
        if (remove) remove.closest('.rule').remove();
    });
}

export function readParams(root, c) {
    const out = {};
    c.params.forEach((p) => {
        if (p.type === 'pii_entities') {
            const entities = {};
            $$('[data-entity]', root).forEach((el) => {
                const key = el.dataset.entity;
                entities[key] = { enabled: el.checked, action: root.querySelector(`[data-entity-action="${key}"]`).value };
            });
            out[p.key] = entities;
        } else if (p.type === 'pii_patterns' || p.type === 'regex_rules') {
            const set = root.querySelector(`[data-rules="${p.key}"]`);
            out[p.key] = $$('.rule', set).map((r) => {
                const row = {};
                $$('[data-k]', r).forEach((el) => { row[el.dataset.k] = el.value; });
                return row;
            }).filter((r) => (r.name || '').trim() || (r.pattern || '').trim());
        } else if (p.type === 'flags') {
            const flags = {};
            $$(`[data-param="${p.key}"][data-flag]`, root).forEach((el) => { flags[el.dataset.flag] = el.checked; });
            out[p.key] = flags;
        } else {
            const el = root.querySelector(`[data-param="${p.key}"]`);
            if (!el) return;
            if (p.type === 'bool') out[p.key] = el.checked;
            else if (p.type === 'number') out[p.key] = Number(el.value);
            else out[p.key] = el.value;
        }
    });
    return out;
}
