/*
 * Files page: bringing files in from a ZIP folder or SharePoint.
 *
 * Both sources only *import* - every extracted/downloaded file becomes its
 * own row in the Uploaded Files table with status "Uploaded". Process (per
 * row, or "Process All Pending") then detects each file's real type on the
 * server and runs the RAG engine (documents) or the spreadsheet engine
 * (Excel/CSV).
 *
 * Depends on authFetch (base.html) and window.SaarthiFiles (the page's
 * inline script: reload, showAlert, escapeHtml, formatFileSize).
 */
(function () {
    'use strict';

    const files = () => window.SaarthiFiles;
    const esc = (v) => files().escapeHtml(v);

    // ------------------------------------------------------------------
    // Source tabs
    // ------------------------------------------------------------------
    const PANELS = { local: 'panelLocal', zip: 'panelZip', sharepoint: 'panelSharePoint' };
    let sharePointLoaded = false;

    function selectSource(source) {
        document.querySelectorAll('.source-tab').forEach((tab) => {
            tab.classList.toggle('selected', tab.dataset.source === source);
        });
        Object.entries(PANELS).forEach(([key, id]) => {
            const panel = document.getElementById(id);
            if (panel) panel.classList.toggle('active', key === source);
        });
        if (source === 'sharepoint' && !sharePointLoaded) {
            sharePointLoaded = true;
            SharePoint.refreshStatus();
        }
    }

    function renderReport(el, data) {
        const imported = (data.files || []).length;
        const skipped = data.skipped || [];
        let html = '';
        if (imported) {
            html += '<div style="color: var(--accent-green);">✅ ' + imported +
                ' file(s) added to Uploaded Files below - press Process (or Process All Pending) to index them.</div>';
        }
        if (data.error) {
            html += '<div style="color: #ff6b6b;">❌ ' + esc(data.error) + '</div>';
        }
        if (skipped.length) {
            html += '<div style="color: var(--accent-orange); margin-top: 6px;">Skipped ' + skipped.length + ':</div><ul>' +
                skipped.map((s) => '<li>' + esc(s.name) + ' - ' + esc(s.reason) + '</li>').join('') + '</ul>';
        }
        el.innerHTML = html;
    }

    // ------------------------------------------------------------------
    // ZIP folder
    // ------------------------------------------------------------------
    const Zip = {
        selected: [],

        init() {
            const area = document.getElementById('zipArea');
            const input = document.getElementById('zipInput');
            if (!area || !input) return;

            area.addEventListener('click', () => input.click());
            input.addEventListener('change', (e) => this.select(Array.from(e.target.files)));
            area.addEventListener('dragover', (e) => { e.preventDefault(); area.classList.add('dragover'); });
            area.addEventListener('dragleave', (e) => { e.preventDefault(); area.classList.remove('dragover'); });
            area.addEventListener('drop', (e) => {
                e.preventDefault();
                area.classList.remove('dragover');
                this.select(Array.from(e.dataTransfer.files));
            });
            document.getElementById('zipClearBtn').addEventListener('click', (e) => {
                e.preventDefault();
                input.value = '';
                this.select([]);
            });
            document.getElementById('zipUploadBtn').addEventListener('click', (e) => {
                e.preventDefault();
                this.upload();
            });
        },

        select(list) {
            const zips = list.filter((f) => f.name.toLowerCase().endsWith('.zip'));
            if (zips.length < list.length) {
                files().showAlert('error', 'Only .zip files can be added here.');
            }
            this.selected = zips;
            const area = document.getElementById('zipArea');
            if (zips.length) {
                const names = zips.map((f) => f.name).join(', ');
                area.innerHTML = '<div class="upload-icon">✓</div>' +
                    '<div class="upload-text">' + zips.length + ' ZIP file(s) selected</div>' +
                    '<div class="upload-subtext">' + esc(names.length > 80 ? names.substring(0, 80) + '...' : names) + '</div>';
            } else {
                area.innerHTML = '<div class="upload-icon">🗜️</div>' +
                    '<div class="upload-text">Drag &amp; drop .zip files here or click to browse</div>' +
                    '<div class="upload-subtext">Supported inside: documents, images, audio, video, email, Excel &amp; CSV - max 100MB per archive</div>';
            }
        },

        async upload() {
            if (!this.selected.length) {
                files().showAlert('error', 'Select a ZIP file first.');
                return;
            }
            const btn = document.getElementById('zipUploadBtn');
            const report = document.getElementById('zipReport');
            const form = new FormData();
            this.selected.forEach((f) => form.append('files', f));
            const description = document.getElementById('zipDescription').value.trim();
            if (description) form.append('description', description);

            btn.disabled = true;
            btn.textContent = 'Extracting...';
            report.innerHTML = '<span class="muted">⌛ Uploading and extracting...</span>';
            try {
                const res = await authFetch('/api/upload/zip', { method: 'POST', body: form });
                const data = res.status === 413
                    ? { error: 'The upload is larger than the 100MB limit.' }
                    : await res.json();
                renderReport(report, data);
                if ((data.files || []).length) {
                    this.select([]);
                    document.getElementById('zipInput').value = '';
                    document.getElementById('zipDescription').value = '';
                    files().reload();
                }
            } catch (e) {
                report.innerHTML = '<span style="color: #ff6b6b;">❌ Upload failed - could not reach the server.</span>';
            } finally {
                btn.disabled = false;
                btn.textContent = 'Upload & Extract';
            }
        }
    };

    // ------------------------------------------------------------------
    // SharePoint
    // ------------------------------------------------------------------
    const SharePoint = {
        site: null,          // { id, name }
        driveId: null,
        path: [],            // [{ id, name }] folders below the library root
        items: [],           // current folder's items
        selected: new Map(), // item id -> name (current library only)
        popupTimer: null,

        init() {
            document.getElementById('spSignInBtn').addEventListener('click', (e) => { e.preventDefault(); this.signIn(); });
            document.getElementById('spSiteSearchBtn').addEventListener('click', (e) => { e.preventDefault(); this.searchSites(); });
            document.getElementById('spSiteSearch').addEventListener('keydown', (e) => {
                if (e.key === 'Enter') { e.preventDefault(); this.searchSites(); }
            });
            document.getElementById('spDriveSelect').addEventListener('change', (e) => this.openDrive(e.target.value));
            document.getElementById('spSelectAllBtn').addEventListener('click', (e) => { e.preventDefault(); this.selectAllInFolder(); });
            document.getElementById('spImportBtn').addEventListener('click', (e) => { e.preventDefault(); this.importSelected(); });

            // The sign-in popup reports back here (same origin only).
            window.addEventListener('message', (event) => {
                if (event.origin !== window.location.origin) return;
                const msg = event.data || {};
                if (msg.type !== 'saarthi-sharepoint-auth') return;
                files().showAlert(msg.ok ? 'success' : 'error', msg.message || '');
                this.refreshStatus();
            });
        },

        async api(url, options) {
            const res = await authFetch(url, options);
            let data = {};
            try { data = await res.json(); } catch (e) { /* non-JSON error page */ }
            if (res.status === 401 && data.code === 'auth_required') {
                this.showState({ configured: true, connected: false });
                throw new Error(data.error || 'Please sign in to SharePoint again.');
            }
            if (!res.ok) throw new Error(data.error || ('Request failed (HTTP ' + res.status + ')'));
            return data;
        },

        async refreshStatus() {
            try {
                this.showState(await this.api('/api/sharepoint/status'));
            } catch (e) {
                files().showAlert('error', e.message);
            }
        },

        showState(state) {
            const show = (id, on) => { document.getElementById(id).style.display = on ? '' : 'none'; };
            const account = document.getElementById('spAccount');
            show('spNotConfigured', !state.configured);
            show('spSignedOut', state.configured && !state.connected);
            show('spSignedIn', state.configured && state.connected);
            if (!state.configured) {
                document.getElementById('spNotConfigured').textContent =
                    'SharePoint sign-in is not set up on this server yet. An administrator needs to register an app in ' +
                    'Microsoft Entra ID and set SHAREPOINT_CLIENT_ID, SHAREPOINT_CLIENT_SECRET and SHAREPOINT_TENANT_ID.';
            }
            if (state.connected) {
                account.innerHTML = 'Signed in as <strong>' + esc(state.account_name || state.account_username || 'Microsoft account') +
                    '</strong> · <a href="#" id="spSignOutLink" style="color: var(--primary-blue);">Sign out</a>';
                document.getElementById('spSignOutLink').addEventListener('click', (e) => { e.preventDefault(); this.signOut(); });
                if (!this.site) this.searchSites();
            } else {
                account.textContent = '';
            }
        },

        async signIn() {
            // Open the popup synchronously (inside the click) so it is not
            // blocked, then point it at Microsoft once the URL is known.
            const popup = window.open('about:blank', 'saarthi-sharepoint-signin', 'width=520,height=680');
            try {
                const data = await this.api('/api/sharepoint/auth-url', { method: 'POST' });
                if (popup) {
                    popup.location.href = data.auth_url;
                    this.watchPopup(popup);
                } else {
                    window.location.href = data.auth_url;
                }
            } catch (e) {
                if (popup) popup.close();
                files().showAlert('error', e.message);
            }
        },

        // Fallback for when the popup can't postMessage back (e.g. the
        // opener link was cut during the Microsoft sign-in): re-check the
        // status once the popup is closed.
        watchPopup(popup) {
            clearInterval(this.popupTimer);
            this.popupTimer = setInterval(() => {
                if (popup.closed) {
                    clearInterval(this.popupTimer);
                    this.refreshStatus();
                }
            }, 1000);
        },

        async signOut() {
            try {
                await this.api('/api/sharepoint/logout', { method: 'POST' });
            } catch (e) { /* signed out either way */ }
            this.site = null;
            this.driveId = null;
            this.path = [];
            this.selected.clear();
            this.refreshStatus();
        },

        setList(html) {
            document.getElementById('spList').innerHTML = html;
        },

        message(text) {
            return '<div class="sp-item"><span class="muted">' + esc(text) + '</span></div>';
        },

        async searchSites() {
            const q = document.getElementById('spSiteSearch').value.trim();
            this.site = null;
            this.driveId = null;
            this.path = [];
            this.selected.clear();
            this.updateSelection();
            this.resetDrives('Select a site first');
            document.getElementById('spBreadcrumb').textContent = '';
            this.setList(this.message('Searching sites...'));
            try {
                const data = await this.api('/api/sharepoint/sites?q=' + encodeURIComponent(q));
                const sites = data.sites || [];
                if (!sites.length) {
                    this.setList(this.message('No sites found' + (q ? ' for "' + q + '"' : '') + '.'));
                    return;
                }
                this.setList(sites.map((s, i) =>
                    '<div class="sp-item site" data-index="' + i + '">🌐 <span class="sp-name">' + esc(s.name) +
                    '</span><span class="sp-meta">' + esc(s.web_url || '') + '</span></div>').join(''));
                document.querySelectorAll('#spList .sp-item.site').forEach((row) => {
                    row.addEventListener('click', () => this.openSite(sites[Number(row.dataset.index)]));
                });
            } catch (e) {
                this.setList(this.message(e.message));
            }
        },

        resetDrives(placeholder) {
            const select = document.getElementById('spDriveSelect');
            select.innerHTML = '<option value="">' + esc(placeholder) + '</option>';
            select.disabled = true;
        },

        async openSite(site) {
            this.site = site;
            this.resetDrives('Loading libraries...');
            this.setList(this.message('Choose a document library above.'));
            document.getElementById('spBreadcrumb').innerHTML = '<strong>' + esc(site.name) + '</strong>';
            try {
                const data = await this.api('/api/sharepoint/sites/' + encodeURIComponent(site.id) + '/drives');
                const drives = data.drives || [];
                const select = document.getElementById('spDriveSelect');
                if (!drives.length) {
                    this.resetDrives('No document libraries');
                    return;
                }
                select.innerHTML = '<option value="">Select a library</option>' +
                    drives.map((d) => '<option value="' + esc(d.id) + '">' + esc(d.name) + '</option>').join('');
                select.disabled = false;
                if (drives.length === 1) {
                    select.value = drives[0].id;
                    this.openDrive(drives[0].id);
                }
            } catch (e) {
                this.resetDrives('Could not load libraries');
                this.setList(this.message(e.message));
            }
        },

        openDrive(driveId) {
            this.driveId = driveId || null;
            this.path = [];
            this.selected.clear();
            this.updateSelection();
            if (this.driveId) this.loadFolder();
        },

        renderBreadcrumb() {
            const crumb = document.getElementById('spBreadcrumb');
            const select = document.getElementById('spDriveSelect');
            const library = select.options[select.selectedIndex] ? select.options[select.selectedIndex].text : 'Library';
            const parts = ['<strong>' + esc(this.site ? this.site.name : '') + '</strong>', '<a data-depth="0">' + esc(library) + '</a>']
                .concat(this.path.map((p, i) => '<a data-depth="' + (i + 1) + '">' + esc(p.name) + '</a>'));
            crumb.innerHTML = parts.join(' / ');
            crumb.querySelectorAll('a').forEach((a) => {
                a.addEventListener('click', () => {
                    this.path = this.path.slice(0, Number(a.dataset.depth));
                    this.loadFolder();
                });
            });
        },

        async loadFolder() {
            this.renderBreadcrumb();
            this.setList(this.message('Loading...'));
            const folder = this.path.length ? this.path[this.path.length - 1].id : '';
            try {
                const data = await this.api('/api/sharepoint/drives/' + encodeURIComponent(this.driveId) +
                    '/children' + (folder ? '?item=' + encodeURIComponent(folder) : ''));
                this.items = data.items || [];
                this.renderItems();
            } catch (e) {
                this.setList(this.message(e.message));
            }
        },

        renderItems() {
            if (!this.items.length) {
                this.setList(this.message('This folder is empty.'));
                return;
            }
            this.setList(this.items.map((item, i) => {
                if (item.is_folder) {
                    return '<div class="sp-item folder" data-index="' + i + '">📁 <span class="sp-name">' + esc(item.name) +
                        '</span><span class="sp-meta">' + (item.child_count != null ? item.child_count + ' item(s)' : '') + '</span></div>';
                }
                const checked = this.selected.has(item.id) ? ' checked' : '';
                const disabled = item.supported ? '' : ' disabled';
                const title = item.supported ? '' : ' title="Unsupported type or larger than 100MB"';
                return '<label class="sp-item' + (item.supported ? '' : ' disabled') + '"' + title + '>' +
                    '<input type="checkbox" data-index="' + i + '"' + checked + disabled + '> ' +
                    this.icon(item.name) + ' <span class="sp-name">' + esc(item.name) + '</span>' +
                    '<span class="sp-meta">' + (item.size != null ? files().formatFileSize(item.size) : '') + '</span></label>';
            }).join(''));

            document.querySelectorAll('#spList .sp-item.folder').forEach((row) => {
                row.addEventListener('click', () => {
                    const item = this.items[Number(row.dataset.index)];
                    this.path.push({ id: item.id, name: item.name });
                    this.loadFolder();
                });
            });
            document.querySelectorAll('#spList input[type="checkbox"]').forEach((box) => {
                box.addEventListener('change', () => {
                    const item = this.items[Number(box.dataset.index)];
                    if (box.checked) this.selected.set(item.id, item.name);
                    else this.selected.delete(item.id);
                    this.updateSelection();
                });
            });
        },

        icon(name) {
            const ext = (name.split('.').pop() || '').toLowerCase();
            return ['xlsx', 'xls', 'csv'].includes(ext) ? '📊' : '📄';
        },

        selectAllInFolder() {
            this.items.filter((i) => !i.is_folder && i.supported).forEach((i) => this.selected.set(i.id, i.name));
            this.renderItems();
            this.updateSelection();
        },

        updateSelection() {
            const n = this.selected.size;
            document.getElementById('spSelectionCount').textContent = n + ' file' + (n === 1 ? '' : 's') + ' selected';
            document.getElementById('spImportBtn').disabled = n === 0;
        },

        async importSelected() {
            if (!this.selected.size || !this.driveId) return;
            const btn = document.getElementById('spImportBtn');
            const report = document.getElementById('spReport');
            btn.disabled = true;
            btn.textContent = 'Importing...';
            report.innerHTML = '<span class="muted">⌛ Downloading ' + this.selected.size + ' file(s) from SharePoint...</span>';
            try {
                const res = await authFetch('/api/sharepoint/import', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        drive_id: this.driveId,
                        item_ids: Array.from(this.selected.keys()),
                        description: document.getElementById('spDescription').value.trim()
                    })
                });
                const data = await res.json();
                if (res.status === 401 && data.code === 'auth_required') {
                    this.showState({ configured: true, connected: false });
                }
                renderReport(report, data);
                if ((data.files || []).length) {
                    this.selected.clear();
                    this.renderItems();
                    document.getElementById('spDescription').value = '';
                    files().reload();
                }
            } catch (e) {
                report.innerHTML = '<span style="color: #ff6b6b;">❌ Import failed - could not reach the server.</span>';
            } finally {
                btn.textContent = 'Import Selected';
                this.updateSelection();
            }
        }
    };

    function init() {
        if (!window.SaarthiFiles) return;
        document.querySelectorAll('.source-tab').forEach((tab) => {
            tab.addEventListener('click', () => selectSource(tab.dataset.source));
        });
        Zip.init();
        SharePoint.init();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
