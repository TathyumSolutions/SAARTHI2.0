/**
 * Saarthi visual pane - ECharts option builders, one per view kind.
 *
 * Readability rules applied everywhere:
 *  - one measure per chart (never two y-scales); the pane toggles measures
 *  - additive measures (sums, counts) start at zero; averages/rates may not
 *  - colour follows the entity (North is always the same blue), never rank;
 *    at most 8 colours, the rest fold into a grey "Others"
 *  - legend for 2+ series; values in full in the tooltip, compact on axes
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});
    const F = () => SV.format;
    const E = () => SV.engine;

    // Validated categorical palette (dark-surface steps), fixed order.
    const PALETTE = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
    const OTHERS_COLOR = '#6b7280';
    const SEQUENTIAL = ['#14294a', '#1757ac', '#2370cd', '#338ced', '#6aabf1', '#b6d5f8'];
    // Chart chrome per app theme (js/theme.js). THEME reads the theme that is
    // current when a chart option is built, so new charts match the page.
    const THEMES = {
        dark: {
            text: '#E2E8F0', muted: '#94A3B8', grid: 'rgba(255,255,255,0.08)', axis: 'rgba(255,255,255,0.18)',
            surface: '#1E1E1E', tooltipBg: '#111827', tooltipBorder: '#374151',
        },
        light: {
            text: '#1F2937', muted: '#64748B', grid: 'rgba(15,23,42,0.08)', axis: 'rgba(15,23,42,0.22)',
            surface: '#FFFFFF', tooltipBg: '#FFFFFF', tooltipBorder: '#D5D9E0',
        },
    };
    const currentTheme = () => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark');
    const THEME = new Proxy({}, { get: (_, key) => THEMES[currentTheme()][key] });
    const MAX_LABEL = 22;
    const MAX_HEATMAP_ROWS = 25;
    const MAX_HEATMAP_COLS = 14;

    function short(text) {
        const s = String(text);
        return s.length <= MAX_LABEL ? s : s.slice(0, MAX_LABEL - 1) + '…';
    }

    function additive(col) {
        return col && (col.aggregation === 'sum' || col.aggregation === 'count') && !col.has_negative;
    }

    function valueAxis(col, units, extra) {
        return Object.assign({
            type: 'value',
            scale: !additive(col),
            axisLabel: { color: THEME.muted, formatter: (v) => F().formatValue(v, col, { compact: true, units }) },
            splitLine: { lineStyle: { color: THEME.grid } },
            axisLine: { show: false },
        }, extra || {});
    }

    function categoryAxis(labels, extra) {
        return Object.assign({
            type: 'category',
            data: labels,
            axisLabel: { color: THEME.muted, hideOverlap: true },
            axisLine: { lineStyle: { color: THEME.axis } },
            axisTick: { show: false },
        }, extra || {});
    }

    function base(extra) {
        return Object.assign({
            backgroundColor: 'transparent',
            animationDuration: 300,
            textStyle: { fontFamily: 'Inter, Segoe UI, system-ui, sans-serif', color: THEME.text },
            tooltip: {
                backgroundColor: THEME.tooltipBg, borderColor: THEME.tooltipBorder,
                textStyle: { color: THEME.text, fontSize: 12 }, confine: true,
            },
        }, extra || {});
    }

    function legend(show) {
        return {
            show, type: 'scroll', top: 0, right: 8, itemWidth: 12, itemHeight: 12, icon: 'roundRect',
            textStyle: { color: THEME.text, fontSize: 12 },
            pageTextStyle: { color: THEME.muted }, pageIconColor: THEME.muted,
        };
    }

    function marker(color) {
        return `<span style="display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;background:${color}"></span>`;
    }

    function tooltipRows(title, rows) {
        const esc = F().esc;
        return `<div style="font-weight:600;margin-bottom:4px">${esc(title)}</div>` + rows.map((r) =>
            `<div style="display:flex;justify-content:space-between;gap:16px">` +
            `<span>${r.color ? marker(r.color) : ''}${esc(r.name)}</span><b>${esc(r.value)}</b></div>`).join('');
    }

    /** Series values ranked on the *filtered* data, capped at maxSeries
     *  (top maxSeries-1 + Others when there are more). */
    function seriesValues(records, field, measure, agg, maxSeries) {
        const r = E().ranked(records, field, measure, agg, null);
        const all = r.items.map((g) => g.key);
        if (all.length <= maxSeries) return { keep: all, others: false };
        return { keep: all.slice(0, maxSeries - 1), others: true };
    }

    // ---------------- Trend ----------------
    function trend(ctx) {
        const { view, records, prep, measure, measureCol: col, units, colorFor } = ctx;
        const agg = col.aggregation;
        const keys = Array.from(new Set(records.map((r) => r.t).filter(Boolean))).sort();
        if (!keys.length) return null;
        const periods = F().periodsBetween(keys[0], keys[keys.length - 1], prep.bucket);
        const multiYear = periods[0].slice(0, 4) !== periods[periods.length - 1].slice(0, 4);
        const labels = periods.map((p) => F().periodTick(p, prep.bucket, multiYear || periods.length <= 8));
        const asBars = view.chart === 'bar' || periods.length <= 4;

        let seriesDefs = [];
        if (view.series) {
            const sv = seriesValues(records, view.series, measure, agg, ctx.maxSeries);
            const keep = new Set(sv.keep);
            const grouped = E().group(records, [view.series, '__time__'], measure);
            const byKey = new Map();
            grouped.forEach((g) => byKey.set(g.keys[0] + '\u0001' + g.keys[1], g.acc));
            seriesDefs = sv.keep.map((name) => ({
                name, color: colorFor(view.series, name),
                data: periods.map((p) => { const a = byKey.get(name + '\u0001' + p); return a ? E().finish(a, agg) : null; }),
            }));
            if (sv.others) {
                const rest = records.filter((r) => !keep.has(r.d[view.series]));
                const g = E().group(rest, ['__time__'], measure);
                seriesDefs.push({
                    name: E().OTHERS, color: OTHERS_COLOR,
                    data: periods.map((p) => { const a = (g.get(p) || {}).acc; return a ? E().finish(a, agg) : null; }),
                });
            }
        } else {
            const g = E().group(records, ['__time__'], measure);
            seriesDefs = [{
                name: col.label, color: PALETTE[0],
                data: periods.map((p) => { const a = (g.get(p) || {}).acc; return a ? E().finish(a, agg) : null; }),
            }];
        }
        const many = seriesDefs.length > 1;
        // Shade a first/last period the data only partly covers (see the
        // coverage note) so its dip isn't read as a real fall.
        const cov = ctx.bundle.coverage || {};
        const partial = [cov.partial_first, cov.partial_last].filter((k) => k && periods.includes(k));
        const markArea = partial.length ? {
            silent: true,
            itemStyle: { color: 'rgba(250, 204, 21, 0.08)' },
            label: { show: true, position: 'insideTop', color: THEME.muted, fontSize: 11 },
            data: partial.map((k) => {
                const l = labels[periods.indexOf(k)];
                return [{ name: 'Partial', xAxis: l }, { xAxis: l }];
            }),
        } : null;
        const option = base({
            legend: legend(many),
            grid: { left: 8, right: asBars ? 16 : 36, top: many ? 36 : 16, bottom: 8, containLabel: true },
            xAxis: categoryAxis(labels, { boundaryGap: asBars }),
            yAxis: valueAxis(col, units, asBars ? { scale: false } : {}),
            tooltip: Object.assign(base().tooltip, {
                trigger: 'axis',
                axisPointer: { type: asBars ? 'shadow' : 'line', lineStyle: { color: THEME.axis } },
                formatter: (items) => {
                    const idx = items.length ? items[0].dataIndex : 0;
                    const rows = items.filter((it) => it.value !== null && it.value !== undefined)
                        .sort((a, b) => b.value - a.value)
                        .map((it) => ({ name: it.seriesName, color: it.color, value: F().formatValue(it.value, col, { units }) }));
                    return tooltipRows(F().periodLabel(periods[idx], prep.bucket), rows.length ? rows : [{ name: 'No data', value: '' }]);
                },
            }),
            series: seriesDefs.map((s, si) => Object.assign(si === 0 && markArea ? { markArea } : {}, asBars ? {
                type: 'bar', name: s.name, data: s.data, barMaxWidth: 28, barGap: '12%',
                itemStyle: { color: s.color, borderRadius: [4, 4, 0, 0] },
                emphasis: { focus: 'series' },
            } : {
                type: 'line', name: s.name, data: s.data, connectNulls: false,
                symbol: 'circle', symbolSize: 8, showSymbol: periods.length <= 24,
                lineStyle: { width: 2, color: s.color }, itemStyle: { color: s.color, borderColor: THEME.surface, borderWidth: 2 },
                emphasis: { focus: 'series' },
            })),
        });
        return {
            option, height: 340,
            click: (p) => {
                const out = [];
                if (view.series && p.seriesName && p.seriesName !== E().OTHERS && p.seriesName !== col.label) {
                    out.push({ column: view.series, value: p.seriesName });
                }
                if (periods[p.dataIndex]) out.push({ period: periods[p.dataIndex] });
                return out;
            },
        };
    }

    // ---------------- Ranking ----------------
    function ranking(ctx) {
        const { view, records, measure, measureCol: col, units, topN } = ctx;
        const r = E().ranked(records, view.x, measure, col.aggregation, topN);
        if (!r.items.length) return null;
        const items = r.items;
        const option = base({
            grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
            xAxis: valueAxis(col, units, { scale: false }),
            yAxis: categoryAxis(items.map((g) => short(g.key)), { inverse: true, axisLabel: { color: THEME.text } }),
            tooltip: Object.assign(base().tooltip, {
                trigger: 'item',
                formatter: (p) => tooltipRows(items[p.dataIndex].key, [{ name: col.label, value: F().formatValue(p.value, col, { units }) }]),
            }),
            series: [{
                type: 'bar', data: items.map((g) => g.value), barMaxWidth: 26,
                itemStyle: { color: PALETTE[0], borderRadius: [0, 4, 4, 0] },
                label: { show: true, position: 'right', color: THEME.muted, fontSize: 11,
                    formatter: (p) => F().formatValue(p.value, col, { compact: true, units }) },
                emphasis: { itemStyle: { color: '#6aabf1' } },
            }],
        });
        return {
            option, height: Math.max(220, items.length * 34 + 40),
            meta: { shown: items.length, total: r.total, cut: true },
            click: (p) => [{ column: view.x, value: items[p.dataIndex].key }],
        };
    }

    // ---------------- Heatmap ----------------
    function heatmap(ctx) {
        const { view, records, prep, bundle, measure, measureCol: col, units } = ctx;
        const agg = col.aggregation;
        const colIsTime = view.cols === bundle.time;
        const colField = colIsTime ? '__time__' : view.cols;
        const rowRank = E().ranked(records, view.rows, measure, agg, null).items;
        const rowKeys = rowRank.slice(0, MAX_HEATMAP_ROWS).map((g) => g.key);
        let colKeys;
        if (colIsTime) {
            const keys = Array.from(new Set(records.map((r) => r.t).filter(Boolean))).sort();
            if (!keys.length) return null;
            colKeys = F().periodsBetween(keys[0], keys[keys.length - 1], prep.bucket).slice(-MAX_HEATMAP_COLS * 3);
        } else {
            colKeys = E().ranked(records, view.cols, measure, agg, null).items.slice(0, MAX_HEATMAP_COLS).map((g) => g.key);
        }
        if (!rowKeys.length || !colKeys.length) return null;
        const rowIdx = new Map(rowKeys.map((k, i) => [k, i]));
        const colIdx = new Map(colKeys.map((k, i) => [k, i]));
        const cells = [];
        let lo = Infinity, hi = -Infinity;
        E().group(records, [view.rows, colField], measure).forEach((g) => {
            const ri = rowIdx.get(g.keys[0]), ci = colIdx.get(g.keys[1]);
            if (ri === undefined || ci === undefined) return;
            const v = E().finish(g.acc, agg);
            if (v === null) return;
            lo = Math.min(lo, v); hi = Math.max(hi, v);
            cells.push([ci, ri, v]);
        });
        if (!cells.length) return null;
        // Dark text on the light end of the ramp, white on the dark end.
        const mid = lo + (hi - lo) * 0.62;
        const cellData = cells.map((v) => ({ value: v, label: { color: v[2] >= mid && hi > lo ? '#0b1220' : '#ffffff' } }));
        const multiYear = colIsTime && colKeys[0].slice(0, 4) !== colKeys[colKeys.length - 1].slice(0, 4);
        const colLabels = colKeys.map((k) => colIsTime ? F().periodTick(k, prep.bucket, multiYear || colKeys.length <= 8) : short(k));
        const showLabels = rowKeys.length * colKeys.length <= 140;
        const option = base({
            grid: { left: 8, right: 16, top: 8, bottom: 56, containLabel: true },
            xAxis: categoryAxis(colLabels, { position: 'top', splitArea: { show: false }, axisLabel: { color: THEME.text, interval: 0, hideOverlap: true } }),
            yAxis: categoryAxis(rowKeys.map(short), { inverse: true, axisLabel: { color: THEME.text } }),
            visualMap: {
                min: lo === hi ? 0 : lo, max: hi, calculable: false, orient: 'horizontal', left: 'center', bottom: 0,
                itemWidth: 12, itemHeight: 160, inRange: { color: SEQUENTIAL },
                textStyle: { color: THEME.muted },
                formatter: (v) => F().formatValue(v, col, { compact: true, units }),
            },
            tooltip: Object.assign(base().tooltip, {
                trigger: 'item',
                formatter: (p) => {
                    const [ci, ri, v] = p.value;
                    const colName = colIsTime ? F().periodLabel(colKeys[ci], prep.bucket) : colKeys[ci];
                    return tooltipRows(`${rowKeys[ri]} · ${colName}`, [{ name: col.label, value: F().formatValue(v, col, { units }) }]);
                },
            }),
            series: [{
                type: 'heatmap', data: cellData,
                itemStyle: { borderColor: THEME.surface, borderWidth: 2, borderRadius: 3 },
                label: {
                    show: showLabels, fontSize: 11, fontWeight: 600,
                    formatter: (p) => F().formatValue(p.value[2], col, { compact: true, units }),
                },
                emphasis: { itemStyle: { borderColor: '#fff', borderWidth: 1 } },
            }],
        });
        const notes = [];
        if (rowRank.length > rowKeys.length) notes.push(`Showing the top ${rowKeys.length} of ${rowRank.length} ${(ctx.cols[view.rows] || {}).label || view.rows} values.`);
        return {
            option, height: Math.max(260, rowKeys.length * 32 + 110),
            meta: { notes },
            click: (p) => {
                const [ci, ri] = p.value;
                const out = [{ column: view.rows, value: rowKeys[ri] }];
                out.push(colIsTime ? { period: colKeys[ci] } : { column: view.cols, value: colKeys[ci] });
                return out;
            },
        };
    }

    // ---------------- Stacked bar ----------------
    function stacked(ctx) {
        const { view, records, measure, measureCol: col, units, topN, colorFor } = ctx;
        const agg = col.aggregation;
        const r = E().ranked(records, view.x, measure, agg, topN);
        if (!r.items.length) return null;
        const cats = r.items.map((g) => g.key);
        const catIdx = new Map(cats.map((k, i) => [k, i]));
        const sv = seriesValues(records, view.series, measure, agg, ctx.maxSeries);
        const keep = new Set(sv.keep);
        const names = sv.keep.concat(sv.others ? [E().OTHERS] : []);
        const data = new Map(names.map((n) => [n, cats.map(() => null)]));
        const accs = new Map();
        records.forEach((rec) => {
            const ci = catIdx.get(rec.d[view.x]);
            if (ci === undefined) return;
            const s = keep.has(rec.d[view.series]) ? rec.d[view.series] : E().OTHERS;
            const id = s + '\u0001' + ci;
            if (!accs.has(id)) accs.set(id, { s, ci, acc: E().newAcc() });
            E().add(accs.get(id).acc, measure === E().RECORDS ? 1 : rec.m[measure]);
        });
        accs.forEach(({ s, ci, acc }) => { if (data.has(s)) data.get(s)[ci] = E().finish(acc, agg); });
        const option = base({
            legend: legend(names.length > 1),
            grid: { left: 8, right: 24, top: names.length > 1 ? 36 : 8, bottom: 8, containLabel: true },
            xAxis: valueAxis(col, units, { scale: false }),
            yAxis: categoryAxis(cats.map(short), { inverse: true, axisLabel: { color: THEME.text } }),
            tooltip: Object.assign(base().tooltip, {
                trigger: 'axis', axisPointer: { type: 'shadow' },
                formatter: (items) => {
                    const idx = items.length ? items[0].dataIndex : 0;
                    return tooltipRows(cats[idx], items.filter((it) => it.value !== null && it.value !== undefined)
                        .map((it) => ({ name: it.seriesName, color: it.color, value: F().formatValue(it.value, col, { units }) })));
                },
            }),
            series: names.map((n) => ({
                type: 'bar', name: n, stack: 'total', data: data.get(n), barMaxWidth: 26,
                itemStyle: { color: n === E().OTHERS ? OTHERS_COLOR : colorFor(view.series, n), borderColor: THEME.surface, borderWidth: 1 },
                emphasis: { focus: 'series' },
            })),
        });
        return {
            option, height: Math.max(220, cats.length * 34 + 60),
            meta: { shown: cats.length, total: r.total, cut: true },
            click: (p) => {
                const out = [{ column: view.x, value: cats[p.dataIndex] }];
                if (p.seriesName && p.seriesName !== E().OTHERS) out.push({ column: view.series, value: p.seriesName });
                return out;
            },
        };
    }

    // ---------------- Donut ----------------
    function donut(ctx) {
        const { view, records, measure, measureCol: col, units, colorFor } = ctx;
        const r = E().ranked(records, view.x, measure, col.aggregation, 6);
        const slices = r.items.map((g) => ({ name: g.key, value: g.value, itemStyle: { color: colorFor(view.x, g.key) } }));
        if (r.others) slices.push({ name: E().OTHERS, value: r.others.value, itemStyle: { color: OTHERS_COLOR } });
        const positive = slices.filter((s) => s.value > 0);
        if (!positive.length) return null;
        const option = base({
            legend: Object.assign(legend(true), { orient: 'vertical', top: 'middle', right: 8 }),
            tooltip: Object.assign(base().tooltip, {
                trigger: 'item',
                formatter: (p) => tooltipRows(p.name, [
                    { name: col.label, value: F().formatValue(p.value, col, { units }) },
                    { name: 'Share', value: `${p.percent}%` },
                ]),
            }),
            series: [{
                type: 'pie', radius: ['45%', '72%'], center: ['40%', '52%'], data: positive,
                itemStyle: { borderColor: THEME.surface, borderWidth: 2, borderRadius: 4 },
                label: { color: THEME.text, formatter: (p) => `${short(p.name)}\n${p.percent}%`, fontSize: 11 },
                labelLine: { lineStyle: { color: THEME.axis } },
            }],
        });
        return {
            option, height: 320,
            click: (p) => (p.name && p.name !== E().OTHERS ? [{ column: view.x, value: p.name }] : []),
        };
    }

    // ---------------- Scatter ----------------
    function scatter(ctx) {
        const { view, records, cols, units } = ctx;
        const xc = cols[view.x_measure], yc = cols[view.y_measure];
        let points;
        if (view.label) {
            const gx = E().group(records, [view.label], view.x_measure);
            const gy = E().group(records, [view.label], view.y_measure);
            points = [];
            gx.forEach((g, id) => {
                const x = E().finish(g.acc, xc.aggregation);
                const y = gy.get(id) ? E().finish(gy.get(id).acc, yc.aggregation) : null;
                if (x !== null && y !== null) points.push({ name: g.keys[0], value: [x, y] });
            });
        } else {
            points = records.filter((r) => r.m[view.x_measure] !== null && r.m[view.y_measure] !== null)
                .map((r) => ({ name: `Row ${r.i + 1}`, value: [r.m[view.x_measure], r.m[view.y_measure]] }));
        }
        if (!points.length) return null;
        const option = base({
            grid: { left: 8, right: 24, top: 40, bottom: 28, containLabel: true },
            xAxis: valueAxis(xc, units, { name: xc.label, nameLocation: 'middle', nameGap: 28, nameTextStyle: { color: THEME.muted } }),
            yAxis: valueAxis(yc, units, { name: yc.label, nameTextStyle: { color: THEME.muted, align: 'left' } }),
            tooltip: Object.assign(base().tooltip, {
                trigger: 'item',
                formatter: (p) => tooltipRows(p.name, [
                    { name: xc.label, value: F().formatValue(p.value[0], xc, { units }) },
                    { name: yc.label, value: F().formatValue(p.value[1], yc, { units }) },
                ]),
            }),
            series: [{
                type: 'scatter', data: points, symbolSize: 11,
                itemStyle: { color: PALETTE[0], borderColor: THEME.surface, borderWidth: 2, opacity: 0.9 },
                emphasis: { itemStyle: { color: '#6aabf1' } },
            }],
        });
        return {
            option, height: 340,
            click: (p) => (view.label ? [{ column: view.label, value: p.name }] : []),
        };
    }

    const BUILDERS = { line: trend, bar: trend, hbar: ranking, heatmap, stacked_bar: stacked, donut, scatter };

    function build(ctx) {
        const fn = BUILDERS[ctx.view.chart];
        if (!fn) return null;
        // A trend view is drawn as line or bars depending on period count.
        if (ctx.view.kind === 'trend') return trend(ctx);
        return fn(ctx);
    }

    /** Stable entity -> colour maps, from the unfiltered data. */
    function colorMaps(prep, bundle) {
        const maps = {};
        const measure = bundle.default_measure;
        const col = prep.cols[measure] || { aggregation: 'count' };
        (bundle.dimensions || []).forEach((d) => {
            const ranked = E().ranked(prep.records, d, measure, col.aggregation, null).items.map((g) => g.key);
            const map = new Map();
            ranked.forEach((k, i) => map.set(k, i < PALETTE.length ? PALETTE[i] : OTHERS_COLOR));
            maps[d] = map;
        });
        return (dim, value) => (maps[dim] && maps[dim].get(value)) || OTHERS_COLOR;
    }

    SV.charts = { build, colorMaps, PALETTE, THEME };
})();
