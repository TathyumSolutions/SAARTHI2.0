/**
 * Saarthi visual pane - the Data tab: a sortable, paged grid of the filtered
 * rows, or a pivot (rows x columns, one measure, with totals).
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});
    const F = () => SV.format;
    const E = () => SV.engine;

    const PAGE_SIZE = 25;
    const MAX_PIVOT_ROWS = 200;
    const MAX_PIVOT_COLS = 24;

    function renderData(host, ctx, ui) {
        const { store } = ctx;
        const mode = store.state.tableMode;
        host.innerHTML = `
            <div class="sv-table-tools">
                <div class="sv-seg" role="group" aria-label="Table layout">
                    <button type="button" data-sv-mode="grid" class="${mode === 'grid' ? 'is-on' : ''}" aria-pressed="${mode === 'grid'}">Rows</button>
                    <button type="button" data-sv-mode="pivot" class="${mode === 'pivot' ? 'is-on' : ''}" aria-pressed="${mode === 'pivot'}">Pivot</button>
                </div>
                <div class="sv-pivot-pickers"></div>
            </div>
            <div class="sv-table-body"></div>`;
        host.querySelectorAll('[data-sv-mode]').forEach((b) => b.addEventListener('click', () => {
            store.set({ tableMode: b.dataset.svMode }, 'table');
        }));
        const body = host.querySelector('.sv-table-body');
        if (mode === 'pivot') renderPivot(body, host.querySelector('.sv-pivot-pickers'), ctx);
        else renderGrid(body, ctx, ui);
    }

    // ---------------- grid ----------------
    function renderGrid(body, ctx, ui) {
        const { records, bundle, cols, units, totalRows } = ctx;
        const columns = (bundle.columns || []).filter((c) => c.name !== E().RECORDS && !c.virtual);
        const sort = ui.sort || { col: null, dir: 1 };
        let rows = records;
        if (sort.col) {
            const c = cols[sort.col];
            const numeric = c && c.role === 'measure';
            const timeKey = c && c.role === 'time';
            rows = records.slice().sort((a, b) => {
                let va = a.row[sort.col], vb = b.row[sort.col];
                if (numeric) { va = F().toNumber(va); vb = F().toNumber(vb); }
                if (timeKey) { va = a.t; vb = b.t; }
                if (va === null || va === undefined) return 1;
                if (vb === null || vb === undefined) return -1;
                return (va > vb ? 1 : va < vb ? -1 : 0) * sort.dir;
            });
        }
        const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
        const page = Math.min(ui.page || 0, pages - 1);
        const slice = rows.slice(page * PAGE_SIZE, page * PAGE_SIZE + PAGE_SIZE);
        const esc = F().esc;
        const head = columns.map((c) => {
            const arrow = sort.col === c.name ? (sort.dir > 0 ? ' ▲' : ' ▼') : '';
            const aria = sort.col === c.name ? (sort.dir > 0 ? 'ascending' : 'descending') : 'none';
            return `<th scope="col" aria-sort="${aria}" class="${c.role === 'measure' ? 'num' : ''}"><button type="button" data-sv-sort="${esc(c.name)}">${esc(c.label)}${arrow}</button></th>`;
        }).join('');
        const bodyHtml = slice.map((r) => `<tr>${columns.map((c) =>
            `<td class="${c.role === 'measure' ? 'num' : ''}">${esc(F().formatCell(r.row[c.name], c, units))}</td>`).join('')}</tr>`).join('');
        const from = rows.length ? page * PAGE_SIZE + 1 : 0;
        const to = Math.min(rows.length, (page + 1) * PAGE_SIZE);
        const filteredNote = rows.length !== totalRows ? ` (filtered from ${totalRows.toLocaleString()})` : '';
        body.innerHTML = `
            <div class="sv-grid-wrap"><table class="sv-grid"><thead><tr>${head}</tr></thead><tbody>${bodyHtml ||
                `<tr><td colspan="${columns.length}" class="sv-empty-cell">No rows match the filters.</td></tr>`}</tbody></table></div>
            <div class="sv-pager">
                <span>Rows ${from.toLocaleString()}–${to.toLocaleString()} of ${rows.length.toLocaleString()}${filteredNote}</span>
                <span class="sv-pager-btns">
                    <button type="button" data-sv-page="-1" ${page === 0 ? 'disabled' : ''} aria-label="Previous page">‹</button>
                    <span>${page + 1} / ${pages}</span>
                    <button type="button" data-sv-page="1" ${page >= pages - 1 ? 'disabled' : ''} aria-label="Next page">›</button>
                </span>
            </div>`;
        body.querySelectorAll('[data-sv-sort]').forEach((b) => b.addEventListener('click', () => {
            const col = b.dataset.svSort;
            ui.sort = { col, dir: sort.col === col ? -sort.dir : (cols[col] && cols[col].role === 'measure' ? -1 : 1) };
            ui.page = 0;
            renderGrid(body, ctx, ui);
        }));
        body.querySelectorAll('[data-sv-page]').forEach((b) => b.addEventListener('click', () => {
            ui.page = page + Number(b.dataset.svPage);
            renderGrid(body, ctx, ui);
        }));
    }

    // ---------------- pivot ----------------
    function pivotConfig(ctx) {
        const { store, bundle, view } = ctx;
        const def = view.pivot || {};
        return store.state.pivot || {
            rows: (def.rows && def.rows.length ? def.rows : (bundle.dimensions || []).slice(0, 1)),
            cols: def.cols || null,
        };
    }

    function renderPivot(body, pickers, ctx) {
        const { store, bundle, cols, records, measure, measureCol: mcol, units, prep } = ctx;
        const esc = F().esc;
        const cfg = pivotConfig(ctx);
        const dims = bundle.dimensions || [];
        const fields = dims.concat(bundle.time ? [bundle.time] : []);
        const option = (val, selected, label) => `<option value="${esc(val)}" ${selected ? 'selected' : ''}>${esc(label)}</option>`;
        const labelOf = (c) => (cols[c] || {}).label || c;
        const row1 = cfg.rows[0] || '';
        const row2 = cfg.rows[1] || '';
        pickers.innerHTML = `
            <label>Rows <select data-sv-pivot="r1">${fields.map((f) => option(f, f === row1, labelOf(f))).join('')}</select></label>
            <label>then <select data-sv-pivot="r2">${option('', !row2, '—')}${fields.filter((f) => f !== row1).map((f) => option(f, f === row2, labelOf(f))).join('')}</select></label>
            <label>Columns <select data-sv-pivot="c">${option('', !cfg.cols, '—')}${fields.filter((f) => f !== row1 && f !== row2).map((f) => option(f, f === cfg.cols, labelOf(f))).join('')}</select></label>`;
        pickers.querySelectorAll('select').forEach((s) => s.addEventListener('change', () => {
            const r1 = pickers.querySelector('[data-sv-pivot="r1"]').value;
            let r2 = pickers.querySelector('[data-sv-pivot="r2"]').value;
            let c = pickers.querySelector('[data-sv-pivot="c"]').value;
            if (r2 === r1) r2 = '';
            if (c === r1 || c === r2) c = '';
            store.set({ pivot: { rows: [r1, r2].filter(Boolean), cols: c || null } }, 'table');
        }));

        const fieldKey = (f) => (f === bundle.time ? '__time__' : f);
        const fmtKey = (f, k) => (f === bundle.time ? F().periodLabel(k, prep.bucket) : k);
        const rowFields = cfg.rows.filter(Boolean);
        if (!rowFields.length) { body.innerHTML = '<div class="sv-empty">Choose a field for rows.</div>'; return; }
        const agg = mcol.aggregation;
        const rowGroups = Array.from(E().group(records, rowFields.map(fieldKey), measure).values())
            .map((g) => ({ keys: g.keys, total: E().finish(g.acc, agg) }))
            .sort((a, b) => (b.total || 0) - (a.total || 0));
        // Keep outer groups together, ordered by their own totals.
        if (rowFields.length > 1) {
            const outer = new Map(Array.from(E().group(records, [fieldKey(rowFields[0])], measure).values())
                .map((g) => [g.keys[0], E().finish(g.acc, agg) || 0]));
            rowGroups.sort((a, b) => (a.keys[0] === b.keys[0]
                ? (b.total || 0) - (a.total || 0)
                : (outer.get(b.keys[0]) - outer.get(a.keys[0])) || String(a.keys[0]).localeCompare(String(b.keys[0]))));
        }
        if (rowFields[0] === bundle.time && rowFields.length === 1) rowGroups.sort((a, b) => (a.keys[0] > b.keys[0] ? 1 : -1));

        let colKeys = [];
        if (cfg.cols) {
            if (cfg.cols === bundle.time) colKeys = Array.from(new Set(records.map((r) => r.t).filter(Boolean))).sort();
            else colKeys = E().ranked(records, cfg.cols, measure, agg, null).items.map((g) => g.key);
            colKeys = colKeys.slice(0, MAX_PIVOT_COLS);
        }
        const cells = cfg.cols ? E().group(records, rowFields.map(fieldKey).concat([fieldKey(cfg.cols)]), measure) : null;
        const colTotals = cfg.cols ? E().group(records, [fieldKey(cfg.cols)], measure) : null;
        const fmt = (v) => esc(F().formatValue(v, mcol, { units }));
        const shown = rowGroups.slice(0, MAX_PIVOT_ROWS);

        const headCells = rowFields.map((f) => `<th scope="col">${esc(labelOf(f))}</th>`).join('') +
            colKeys.map((k) => `<th scope="col" class="num">${esc(fmtKey(cfg.cols, k))}</th>`).join('') +
            `<th scope="col" class="num sv-total">${cfg.cols ? 'Total' : esc(mcol.label)}</th>`;
        let prevOuter = null;
        const bodyRows = shown.map((g) => {
            const rowHead = g.keys.map((k, i) => {
                const text = i === 0 && rowFields.length > 1 && k === prevOuter ? '' : fmtKey(rowFields[i], k);
                return `<th scope="row">${esc(text)}</th>`;
            }).join('');
            prevOuter = g.keys[0];
            const mid = colKeys.map((k) => {
                const c = cells.get(g.keys.concat([k]).join('\u0001'));
                return `<td class="num">${c ? fmt(E().finish(c.acc, agg)) : ''}</td>`;
            }).join('');
            return `<tr>${rowHead}${mid}<td class="num sv-total">${fmt(g.total)}</td></tr>`;
        }).join('');
        const grand = E().total(records, measure, agg);
        const foot = `<tr class="sv-total-row"><th scope="row" colspan="${rowFields.length}">Total</th>${colKeys.map((k) => {
            const c = colTotals.get(k);
            return `<td class="num">${c ? fmt(E().finish(c.acc, agg)) : ''}</td>`;
        }).join('')}<td class="num sv-total">${fmt(grand)}</td></tr>`;
        const notes = [];
        if (rowGroups.length > shown.length) notes.push(`Showing ${shown.length} of ${rowGroups.length} rows.`);
        if (agg === 'avg') notes.push(`${mcol.label} is an average, so totals are averages of the underlying rows.`);
        body.innerHTML = `
            <div class="sv-grid-wrap"><table class="sv-grid sv-pivot"><thead><tr>${headCells}</tr></thead>
            <tbody>${bodyRows}</tbody><tfoot>${foot}</tfoot></table></div>
            ${notes.length ? `<div class="sv-pager"><span>${esc(notes.join(' '))}</span></div>` : ''}`;
    }

    SV.table = { renderData };
})();
