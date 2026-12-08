/**
 * Data Sources > Integrations > MCP Servers
 * (templates/api_connectors/mcp_servers.html).
 *
 * Register an MCP server, test it (lists its tools), choose which tools
 * Saarthi may use, sync, edit and remove. Backend:
 * app/routes/mcp_connector_routes.py. Needs authFetch() from base.html.
 */
(function () {
    'use strict';

    const $ = (id) => document.getElementById(id);
    let servers = [];
    // Tools found by the last Test connection, for choosing before saving.
    let discovered = null;

    function escapeHtml(value) {
        const div = document.createElement('div');
        div.textContent = value == null ? '' : String(value);
        return div.innerHTML;
    }

    function setStatus(text, ok) {
        const el = $('mcpStatus');
        el.textContent = text;
        el.className = 'mcp-status ' + (ok ? 'ok' : 'err');
    }

    function clearStatus() {
        $('mcpStatus').className = 'mcp-status';
    }

    function toggleAuthFields() {
        const type = $('mcpAuthType').value;
        $('mcpTokenGroup').style.display = type === 'No Auth' ? 'none' : '';
        $('mcpHeaderGroup').style.display = type === 'API Key' ? '' : 'none';
    }

    async function api(url, options) {
        const res = await authFetch(url, options);
        let data = {};
        try { data = await res.json(); } catch { /* empty body */ }
        if (!res.ok || data.status === 'error') {
            throw new Error(data.message || data.error || `HTTP ${res.status}`);
        }
        return data;
    }

    function formPayload() {
        const payload = {
            name: $('mcpName').value.trim(),
            server_url: $('mcpUrl').value.trim(),
            auth_type: $('mcpAuthType').value,
            auth_header: $('mcpAuthHeader').value.trim(),
            auth_token: $('mcpToken').value,
            description: $('mcpDescription').value.trim(),
        };
        if ($('mcpId').value) payload.id = Number($('mcpId').value);
        if (discovered) {
            payload.enabled_tools = Array.from(document.querySelectorAll('#mcpDiscovered input:checked')).map((i) => i.value);
        }
        return payload;
    }

    function toolRow(tool, checked, attrs) {
        return `
            <label class="mcp-tool">
                <input type="checkbox" value="${escapeHtml(tool.name)}" ${checked ? 'checked' : ''} ${attrs || ''}>
                <span>
                    <span class="mcp-tool-name">${escapeHtml(tool.title || tool.name)}</span>
                    ${tool.title && tool.title !== tool.name ? ` <span class="mcp-hint">(${escapeHtml(tool.name)})</span>` : ''}
                    <div class="mcp-tool-desc">${escapeHtml(tool.description || 'No description')}</div>
                </span>
            </label>`;
    }

    function renderDiscovered(tools, enabled) {
        const box = $('mcpDiscovered');
        if (!tools) { box.innerHTML = ''; return; }
        if (!tools.length) {
            box.innerHTML = '<div class="mcp-hint">The server offers no tools.</div>';
            return;
        }
        const on = enabled ? new Set(enabled) : null;
        box.innerHTML = '<div class="mcp-hint">Tools Saarthi may use:</div>' +
            tools.map((t) => toolRow(t, on ? on.has(t.name) : true)).join('');
    }

    async function testConnection() {
        const form = $('mcpForm');
        if (!$('mcpUrl').value.trim()) { form.reportValidity(); return; }
        const btn = $('mcpTestBtn');
        btn.disabled = true;
        setStatus('Connecting...', true);
        try {
            const data = await api('/api/mcp-connectors/test', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(formPayload()),
            });
            const previous = discovered ? formPayload().enabled_tools : null;
            discovered = data.tools;
            renderDiscovered(discovered, previous);
            setStatus(data.message, true);
        } catch (err) {
            setStatus(err.message, false);
        } finally {
            btn.disabled = false;
        }
    }

    async function save() {
        const form = $('mcpForm');
        if (!form.checkValidity()) { form.reportValidity(); return; }
        const btn = $('mcpSaveBtn');
        btn.disabled = true;
        setStatus('Connecting and saving...', true);
        const payload = formPayload();
        const id = payload.id;
        delete payload.id;
        try {
            const data = await api(id ? `/api/mcp-connectors/${id}` : '/api/mcp-connectors', {
                method: id ? 'PUT' : 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            resetForm();
            setStatus(data.message, true);
            await loadServers();
        } catch (err) {
            setStatus(err.message, false);
        } finally {
            btn.disabled = false;
        }
    }

    function resetForm() {
        $('mcpForm').reset();
        $('mcpId').value = '';
        $('mcpToken').placeholder = 'Stored encrypted; never shown again';
        $('mcpFormTitle').textContent = 'Connect an MCP server';
        $('mcpSaveBtn').textContent = 'Save server';
        $('mcpCancelBtn').style.display = 'none';
        discovered = null;
        renderDiscovered(null);
        clearStatus();
        toggleAuthFields();
    }

    function startEdit(server) {
        $('mcpId').value = server.id;
        $('mcpName').value = server.name;
        $('mcpUrl').value = server.server_url;
        $('mcpAuthType').value = server.auth_type;
        $('mcpAuthHeader').value = server.auth_header || '';
        $('mcpToken').value = '';
        $('mcpToken').placeholder = server.has_token ? 'Leave blank to keep the saved token' : 'Stored encrypted; never shown again';
        $('mcpDescription').value = server.description || '';
        $('mcpFormTitle').textContent = `Edit ${server.name}`;
        $('mcpSaveBtn').textContent = 'Update server';
        $('mcpCancelBtn').style.display = '';
        discovered = server.tools || [];
        renderDiscovered(discovered, server.enabled_tools);
        clearStatus();
        toggleAuthFields();
        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    function renderServers() {
        const list = $('mcpList');
        if (!servers.length) {
            list.innerHTML = '<div class="mcp-empty">No MCP servers connected yet.</div>';
            return;
        }
        list.innerHTML = servers.map((s) => {
            const enabled = new Set(s.enabled_tools || []);
            const disabledAttr = s.can_edit ? '' : 'disabled';
            const tools = (s.tools || []).map((t) => toolRow(t, enabled.has(t.name), `data-tool-toggle="${s.id}" ${disabledAttr}`)).join('');
            const isActive = s.status === 'Active';
            return `
                <div class="mcp-server">
                    <div class="mcp-server-head">
                        <div>
                            <div class="mcp-server-name">${escapeHtml(s.name)} <span class="mcp-badge ${isActive ? 'active' : 'inactive'}">${escapeHtml(s.status)}</span></div>
                            <div class="mcp-server-meta">${escapeHtml(s.server_url)}${s.server_info && s.server_info.name ? ` · ${escapeHtml(s.server_info.name)} ${escapeHtml(s.server_info.version || '')}` : ''} · ${enabled.size} of ${(s.tools || []).length} tools on${s.last_synced_at ? ` · synced ${escapeHtml(new Date(s.last_synced_at).toLocaleString())}` : ''}</div>
                        </div>
                        ${s.can_edit ? `
                        <div class="mcp-server-actions">
                            <button type="button" class="mcp-btn small" data-action="sync" data-id="${s.id}">Sync</button>
                            <button type="button" class="mcp-btn small" data-action="status" data-id="${s.id}">${isActive ? 'Deactivate' : 'Activate'}</button>
                            <button type="button" class="mcp-btn small" data-action="edit" data-id="${s.id}">Edit</button>
                            <button type="button" class="mcp-btn small danger" data-action="delete" data-id="${s.id}">Delete</button>
                        </div>` : '<span class="mcp-hint">Shared with you</span>'}
                    </div>
                    <div class="mcp-server-desc">${escapeHtml(s.description)}</div>
                    <div class="mcp-tools">${tools || '<div class="mcp-hint">No tools.</div>'}</div>
                </div>`;
        }).join('');
    }

    async function loadServers() {
        try {
            const data = await api('/api/mcp-connectors');
            servers = data.connectors || [];
            renderServers();
        } catch (err) {
            $('mcpList').innerHTML = `<div class="mcp-empty">Could not load MCP servers: ${escapeHtml(err.message)}</div>`;
        }
    }

    async function patchServer(id, body) {
        const data = await api(`/api/mcp-connectors/${id}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        servers = servers.map((s) => (s.id === data.connector.id ? { ...s, ...data.connector } : s));
        renderServers();
    }

    async function onListClick(e) {
        const btn = e.target.closest('[data-action]');
        if (!btn) return;
        const id = Number(btn.dataset.id);
        const server = servers.find((s) => s.id === id);
        if (!server) return;
        try {
            if (btn.dataset.action === 'edit') {
                startEdit(server);
            } else if (btn.dataset.action === 'status') {
                await patchServer(id, { status: server.status === 'Active' ? 'Inactive' : 'Active' });
            } else if (btn.dataset.action === 'sync') {
                btn.disabled = true;
                btn.textContent = 'Syncing...';
                await api(`/api/mcp-connectors/${id}/sync`, { method: 'POST' });
                await loadServers();
            } else if (btn.dataset.action === 'delete') {
                if (!confirm(`Remove the MCP server "${server.name}"? Saarthi stops using its tools at once.`)) return;
                await api(`/api/mcp-connectors/${id}`, { method: 'DELETE' });
                await loadServers();
            }
        } catch (err) {
            alert(err.message);
            await loadServers();
        }
    }

    async function onListChange(e) {
        const box = e.target.closest('[data-tool-toggle]');
        if (!box) return;
        const id = Number(box.dataset.toolToggle);
        const checked = Array.from(document.querySelectorAll(`[data-tool-toggle="${id}"]:checked`)).map((i) => i.value);
        try {
            await patchServer(id, { enabled_tools: checked });
        } catch (err) {
            alert('Could not change the tools: ' + err.message);
            await loadServers();
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        $('mcpAuthType').addEventListener('change', toggleAuthFields);
        $('mcpTestBtn').addEventListener('click', testConnection);
        $('mcpSaveBtn').addEventListener('click', save);
        $('mcpCancelBtn').addEventListener('click', resetForm);
        $('mcpList').addEventListener('click', onListClick);
        $('mcpList').addEventListener('change', onListChange);
        toggleAuthFields();
        loadServers();
    });
})();
