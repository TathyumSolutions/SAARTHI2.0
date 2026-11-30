/**
 * Chain of Thought persistence.
 *
 * The Chain of Thought panel lives outside the chat container, and only the
 * chat container's innerHTML is saved as chat history - so a reopened chat
 * used to lose its reasoning. Instead, when an answer finishes, a copy of
 * the panel is stored inside that answer's message as an inert <template>
 * (not rendered, not matched by document.querySelector), which the existing
 * history save then persists along with the rest of the chat.
 *
 * On restore, the panel shows the reasoning of the latest answer, and each
 * answer carries a "Chain of Thought" link to bring its own back.
 *
 * Exposed as `window.SaarthiThoughtChain`.
 */
(function () {
    'use strict';

    const SNAPSHOT_CLASS = 'cot-snapshot';
    const VIEW_BTN_CLASS = 'cot-view-btn';
    const ACTIVE_CLASS = 'cot-active';

    function panel() {
        return document.querySelector('.thought-chain');
    }

    function addViewButton(messageNode) {
        const header = messageNode.querySelector('.message-header');
        if (!header || header.querySelector('.' + VIEW_BTN_CLASS)) return;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = VIEW_BTN_CLASS;
        btn.title = 'Show the Chain of Thought for this answer';
        btn.textContent = '🧠 Chain of Thought';
        btn.style.cssText =
            'margin-left:auto; background:none; border:1px solid #334155; border-radius:6px; ' +
            'color:#60A5FA; font-size:11px; padding:2px 8px; cursor:pointer;';
        header.appendChild(btn);
    }

    /** Copy the current panel into `messageNode` so it is saved with the chat. */
    function snapshot(messageNode) {
        const chain = panel();
        if (!messageNode || !chain || !chain.innerHTML.trim()) return;

        let tpl = messageNode.querySelector('template.' + SNAPSHOT_CLASS);
        if (!tpl) {
            tpl = document.createElement('template');
            tpl.className = SNAPSHOT_CLASS;
            messageNode.appendChild(tpl);
        }
        tpl.innerHTML = chain.innerHTML;
        // Live-step ids are looked up by id while a query streams; the
        // stored copy must not keep them.
        tpl.content.querySelectorAll('[id]').forEach((el) => el.removeAttribute('id'));

        addViewButton(messageNode);
        markActive(messageNode);
    }

    function markActive(messageNode) {
        const container = messageNode && messageNode.parentElement;
        if (!container) return;
        container.querySelectorAll('.' + VIEW_BTN_CLASS).forEach((b) => {
            const isActive = b.closest('.message') === messageNode;
            b.classList.toggle(ACTIVE_CLASS, isActive);
            b.style.background = isActive ? 'rgba(96, 165, 250, 0.15)' : 'none';
        });
    }

    /** Show the stored Chain of Thought of `messageNode` in the panel. */
    function showFor(messageNode) {
        const chain = panel();
        const tpl = messageNode && messageNode.querySelector('template.' + SNAPSHOT_CLASS);
        if (!chain || !tpl) return false;
        chain.innerHTML = tpl.innerHTML;
        chain.scrollTop = 0;
        markActive(messageNode);
        return true;
    }

    /**
     * After saved chat HTML is put back into `container`, show the latest
     * answer's reasoning - or clear the panel, so it never shows the
     * reasoning of a different chat.
     */
    function restore(container) {
        const chain = panel();
        if (!chain || !container) return;
        const snapshots = container.querySelectorAll('template.' + SNAPSHOT_CLASS);
        if (snapshots.length) {
            showFor(snapshots[snapshots.length - 1].closest('.message'));
        } else {
            chain.innerHTML = '';
        }
    }

    // Delegated so buttons restored from saved chat history keep working.
    document.addEventListener('click', function (e) {
        const btn = e.target.closest('.' + VIEW_BTN_CLASS);
        if (btn) showFor(btn.closest('.message'));
    });

    window.SaarthiThoughtChain = { snapshot, showFor, restore };
})();
