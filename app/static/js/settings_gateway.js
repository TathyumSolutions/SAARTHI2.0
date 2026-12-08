/**
 * Settings > Saarthi Gateway (templates/settings/_gateway.html).
 *
 * Turns the Gateway on/off, creates and revokes API keys, and shows the
 * REST API and MCP connection details with copy-ready snippets. Backend:
 * app/routes/gateway_routes.py. Needs authFetch() from base.html.
 */
(function () {
    'use strict';

    const KEY_PLACEHOLDER = 'sg_YOUR_API_KEY';
    const QUESTION = 'Show revenue by region for last quarter';

    const state = {
        enabled: false,
        keys: [],
        restBase: '',
        mcpUrl: '',
        // The key created on this visit, if any: dropped into the snippets
        // so they can be copied ready to run. Never stored anywhere.
        newSecret: null,
        restSnippet: 'curl',
        mcpSnippet: 'claude_code',
    };

    const $ = (id) => document.getElementById(id);

    function escapeHtml(value) {
        const div = document.createElement('div');
        div.textContent = value == null ? '' : String(value);
        return div.innerHTML;
    }

    function formatDate(iso) {
        return iso ? new Date(iso).toLocaleString() : '—';
    }

    function showMessage(el, text, ok) {
        el.textContent = text;
        el.style.color = ok ? 'var(--accent-green)' : 'var(--status-error)';
        if (ok) setTimeout(() => { if (el.textContent === text) el.textContent = ''; }, 3000);
    }

    async function readError(res) {
        try {
            const data = await res.json();
            return data.error || data.message || `HTTP ${res.status}`;
        } catch {
            return `HTTP ${res.status}`;
        }
    }

    // ---------- load / render ----------

    async function load() {
        try {
            const res = await authFetch('/api/gateway');
            if (!res.ok) throw new Error(await readError(res));
            const data = await res.json();
            state.enabled = !!data.enabled;
            state.keys = data.keys || [];
            state.restBase = data.rest_base_url || '';
            state.mcpUrl = data.mcp_url || '';
            render();
        } catch (err) {
            $('gwKeysList').innerHTML = `<div class="ds-empty">Could not load Saarthi Gateway settings: ${escapeHtml(err.message)}</div>`;
        }
    }

    function render() {
        $('gwEnabled').checked = state.enabled;
        $('gwOffNote').classList.toggle('show', !state.enabled);
        $('gwRestBase').textContent = state.restBase;
        $('gwMcpUrl').textContent = state.mcpUrl;
        renderKeys();
        renderRestSnippet();
        renderMcpSnippet();
    }

    function renderKeys() {
        const list = $('gwKeysList');
        if (!state.keys.length) {
            list.innerHTML = '<div class="ds-empty">No keys yet. Create one above to connect another system.</div>';
            return;
        }
        const rows = state.keys.map((k) => `
            <tr>
                <td>${escapeHtml(k.name)}</td>
                <td><code>${escapeHtml(k.key_prefix)}…</code></td>
                <td>${escapeHtml((k.scopes || []).join(', '))}</td>
                <td>${escapeHtml(formatDate(k.last_used_at))}${k.last_used_channel ? ` <span class="gw-scope-hint">(${escapeHtml(k.last_used_channel)})</span>` : ''}</td>
                <td>${k.expires_at ? escapeHtml(formatDate(k.expires_at)) : 'Never'}</td>
                <td><span class="gw-badge gw-badge-${escapeHtml(k.status)}">${escapeHtml(k.status)}</span></td>
                <td>${k.status === 'revoked' ? '' : `<button type="button" class="btn btn-danger" data-gw-revoke="${k.id}">Revoke</button>`}</td>
            </tr>`).join('');
        list.innerHTML = `
            <table class="gw-table">
                <thead><tr><th>Name</th><th>Key</th><th>Scopes</th><th>Last used</th><th>Expires</th><th>Status</th><th></th></tr></thead>
                <tbody>${rows}</tbody>
            </table>`;
    }

    // ---------- snippets ----------

    function currentKey() {
        return state.newSecret || KEY_PLACEHOLDER;
    }

    function renderRestSnippet() {
        const base = state.restBase;
        const key = currentKey();
        const snippets = {
            curl: [
                `curl -X POST "${base}/chat" \\`,
                `  -H "Authorization: Bearer ${key}" \\`,
                '  -H "Content-Type: application/json" \\',
                `  -d '{"query": "${QUESTION}"}'`,
            ].join('\n'),
            python: [
                'import requests',
                '',
                `BASE_URL = "${base}"`,
                `HEADERS = {"Authorization": "Bearer ${key}"}`,
                '',
                'answer = requests.post(f"{BASE_URL}/chat", headers=HEADERS,',
                `                       json={"query": "${QUESTION}"}, timeout=300).json()`,
                'print(answer["answer"])',
                '',
                '# Every row behind the answer (when it has two or more)',
                'if answer.get("result_id"):',
                '    rows = requests.get(f"{BASE_URL}/results/{answer[\'result_id\']}/rows",',
                '                        headers=HEADERS, params={"limit": 1000}, timeout=60).json()',
                '    print(rows["row_count"], "rows:", rows["columns"])',
            ].join('\n'),
            powershell: [
                `$headers = @{ Authorization = "Bearer ${key}" }`,
                `$body = @{ query = "${QUESTION}" } | ConvertTo-Json`,
                `$answer = Invoke-RestMethod -Method Post -Uri "${base}/chat" -Headers $headers -ContentType "application/json" -Body $body`,
                '$answer.answer',
            ].join('\n'),
        };
        $('gwRestSnippet').textContent = snippets[state.restSnippet];
    }

    function renderMcpSnippet() {
        const url = state.mcpUrl;
        const key = currentKey();
        const json = (obj) => JSON.stringify(obj, null, 2);
        const snippets = {
            claude_code: {
                note: 'Run in a terminal:',
                text: `claude mcp add --transport http saarthi ${url} --header "Authorization: Bearer ${key}"`,
            },
            vscode: {
                note: 'Add to .vscode/mcp.json in your workspace. VS Code asks for the key once and stores it securely.',
                text: json({
                    inputs: [{ type: 'promptString', id: 'saarthi-key', description: 'Saarthi Gateway API key', password: true }],
                    servers: {
                        saarthi: { type: 'http', url: url, headers: { Authorization: 'Bearer ${input:saarthi-key}' } },
                    },
                }),
            },
            cursor: {
                note: 'Add to ~/.cursor/mcp.json (all projects) or .cursor/mcp.json (one project):',
                text: json({ mcpServers: { saarthi: { url: url, headers: { Authorization: `Bearer ${key}` } } } }),
            },
            claude_desktop: {
                note: 'Claude Desktop runs local servers from its config file, so this uses the open-source mcp-remote bridge (needs Node.js). Add to claude_desktop_config.json, then restart Claude Desktop:',
                text: json({
                    mcpServers: {
                        saarthi: {
                            command: 'npx',
                            args: ['-y', 'mcp-remote', url, '--header', 'Authorization:${SAARTHI_AUTH}'],
                            env: { SAARTHI_AUTH: `Bearer ${key}` },
                        },
                    },
                }),
            },
        };
        const chosen = snippets[state.mcpSnippet];
        $('gwMcpSnippetNote').textContent = chosen.note;
        $('gwMcpSnippet').textContent = chosen.text;
    }

    // ---------- actions ----------

    async function setEnabled(enabled) {
        const toggle = $('gwEnabled');
        toggle.disabled = true;
        try {
            const res = await authFetch('/api/gateway/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ enabled }),
            });
            if (!res.ok) throw new Error(await readError(res));
            state.enabled = (await res.json()).enabled;
        } catch (err) {
            alert('Could not change Saarthi Gateway: ' + err.message);
        } finally {
            toggle.disabled = false;
            render();
        }
    }

    async function createKey() {
        const msg = $('gwKeyMsg');
        const name = $('gwKeyName').value.trim();
        const scopes = Array.from(document.querySelectorAll('#gwKeyScopes input:checked')).map((i) => i.value);
        if (!name) { showMessage(msg, 'Give the key a name.', false); return; }
        if (!scopes.length) { showMessage(msg, 'Choose at least one thing the key may do.', false); return; }

        const btn = $('gwCreateKeyBtn');
        btn.disabled = true;
        try {
            const expiry = $('gwKeyExpiry').value;
            const res = await authFetch('/api/gateway/keys', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, scopes, expires_in_days: expiry ? Number(expiry) : null }),
            });
            if (!res.ok) throw new Error(await readError(res));
            const data = await res.json();
            state.newSecret = data.secret;
            $('gwSecretValue').textContent = data.secret;
            $('gwSecretBox').classList.add('show');
            $('gwKeyName').value = '';
            showMessage(msg, state.enabled ? '✓ Key created' : '✓ Key created — turn the Gateway on to use it', true);
            await load();
        } catch (err) {
            showMessage(msg, '✗ ' + err.message, false);
        } finally {
            btn.disabled = false;
        }
    }

    async function revokeKey(id) {
        const key = state.keys.find((k) => String(k.id) === String(id));
        if (!confirm(`Revoke "${key ? key.name : 'this key'}"? Systems using it stop working at once. This can't be undone.`)) return;
        try {
            const res = await authFetch(`/api/gateway/keys/${encodeURIComponent(id)}`, { method: 'DELETE' });
            if (!res.ok) throw new Error(await readError(res));
            await load();
        } catch (err) {
            alert('Could not revoke the key: ' + err.message);
        }
    }

    async function copyFrom(elementId, button) {
        const text = $(elementId).textContent;
        try {
            await navigator.clipboard.writeText(text);
            const original = button.textContent;
            button.textContent = 'Copied';
            setTimeout(() => { button.textContent = original; }, 1500);
        } catch {
            // Clipboard blocked (e.g. plain http): select the text instead.
            const range = document.createRange();
            range.selectNodeContents($(elementId));
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        }
    }

    function activateTab(name) {
        document.querySelectorAll('#gateway .gw-tab').forEach((t) => t.classList.toggle('active', t.dataset.gwTab === name));
        document.querySelectorAll('#gateway .gw-panel').forEach((p) => p.classList.toggle('active', p.dataset.gwPanel === name));
    }

    function bindSnippetTabs(containerId, stateKey, renderFn) {
        $(containerId).addEventListener('click', (e) => {
            const btn = e.target.closest('[data-snippet]');
            if (!btn) return;
            $(containerId).querySelectorAll('[data-snippet]').forEach((b) => b.classList.toggle('active', b === btn));
            state[stateKey] = btn.dataset.snippet;
            renderFn();
        });
    }

    function openFromHash() {
        if (window.location.hash !== '#gateway') return;
        const header = document.querySelector('#gateway .settings-main-header');
        if (header && header.classList.contains('collapsed')) toggleMainSection(header);
        document.getElementById('gateway').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('gateway')) return;
        $('gwEnabled').addEventListener('change', (e) => setEnabled(e.target.checked));
        $('gwCreateKeyBtn').addEventListener('click', createKey);
        $('gwKeysList').addEventListener('click', (e) => {
            const btn = e.target.closest('[data-gw-revoke]');
            if (btn) revokeKey(btn.dataset.gwRevoke);
        });
        document.querySelectorAll('#gateway .gw-tab').forEach((t) => t.addEventListener('click', () => activateTab(t.dataset.gwTab)));
        document.querySelectorAll('#gateway [data-gw-copy]').forEach((b) => b.addEventListener('click', () => copyFrom(b.dataset.gwCopy, b)));
        bindSnippetTabs('gwRestSnippetTabs', 'restSnippet', renderRestSnippet);
        bindSnippetTabs('gwMcpSnippetTabs', 'mcpSnippet', renderMcpSnippet);
        load();
        openFromHash();
        window.addEventListener('hashchange', openFromHash);
    });
})();
