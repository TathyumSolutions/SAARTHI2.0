/**
 * Chat chart persistence.
 *
 * Chat history is saved as the chat container's innerHTML, but a <canvas>
 * serialises as an empty tag - the pixels Chart.js drew are not part of the
 * markup. To survive save/restore, each chart canvas carries its own Chart.js
 * config as JSON in a `data-chart-config` attribute, and `rehydrate()` redraws
 * every such canvas after saved HTML is put back into the page.
 *
 * Exposed as `window.SaarthiCharts` so both base.html (Recents) and index.html
 * (live answers, page-load restore) share one drawing path.
 */
(function () {
    'use strict';

    const CONFIG_ATTR = 'data-chart-config';
    const LEGACY_ID_PREFIX = 'chart-';

    // Labels arrive shortened for readability; show the untruncated name
    // (full_labels) in the tooltip. Functions can't be stored as JSON, so this
    // is re-attached every time a chart is drawn.
    function withFullLabelTooltip(cfg) {
        if (!Array.isArray(cfg.full_labels)) return cfg;
        cfg.options = cfg.options || {};
        cfg.options.plugins = cfg.options.plugins || {};
        cfg.options.plugins.tooltip = Object.assign({}, cfg.options.plugins.tooltip, {
            callbacks: {
                title: (items) => items.length
                    ? (cfg.full_labels[items[0].dataIndex] ?? items[0].label)
                    : ''
            }
        });
        return cfg;
    }

    function draw(canvasEl, cfg) {
        if (typeof Chart === 'undefined' || !canvasEl.isConnected) return;
        const existing = Chart.getChart(canvasEl);
        if (existing) existing.destroy();
        new Chart(canvasEl.getContext('2d'), withFullLabelTooltip(cfg));
    }

    /**
     * Store `cfg` on the canvas (synchronously, so a history save made right
     * after this call already includes it) and draw it on the next frame,
     * once layout has settled.
     */
    function mount(canvasEl, cfg) {
        if (!canvasEl || !cfg) return;
        // Snapshot before Chart.js touches the object.
        const json = JSON.stringify(cfg);
        canvasEl.setAttribute(CONFIG_ATTR, json);
        requestAnimationFrame(() => draw(canvasEl, JSON.parse(json)));
    }

    function showUnavailable(canvasEl) {
        const box = canvasEl.parentElement;
        if (!box) return;
        box.style.height = 'auto';
        box.innerHTML =
            '<div class="chart-unavailable" style="padding:24px; text-align:center; ' +
            'color:#94a3b8; font-size:13px; font-style:italic;">' +
            'Chart unavailable for this older conversation - re-run the question to see it again.' +
            '</div>';
    }

    /**
     * Redraw every saved chart inside `container` (defaults to the whole page).
     * Call after any `innerHTML = savedHistory` restore.
     */
    function rehydrate(container) {
        const root = container || document;
        root.querySelectorAll('canvas').forEach((canvasEl) => {
            const json = canvasEl.getAttribute(CONFIG_ATTR);
            if (json) {
                let cfg;
                try {
                    cfg = JSON.parse(json);
                } catch (err) {
                    console.error('Saved chart config is unreadable:', err);
                    showUnavailable(canvasEl);
                    return;
                }
                requestAnimationFrame(() => draw(canvasEl, cfg));
            } else if (canvasEl.closest('.sv-pane')) {
                // Drawn by the visual pane - redrawn by SaarthiVisuals below.
            } else if (canvasEl.id && canvasEl.id.startsWith(LEGACY_ID_PREFIX)) {
                // Saved before configs were persisted - nothing to redraw from.
                showUnavailable(canvasEl);
            }
        });
        // Interactive visual panes (tabs, slicers) saved with the chat.
        if (window.SaarthiVisuals && typeof window.SaarthiVisuals.rehydrate === 'function') {
            window.SaarthiVisuals.rehydrate(root === document ? document : root);
        }
    }

    window.SaarthiCharts = { mount, rehydrate };
})();
