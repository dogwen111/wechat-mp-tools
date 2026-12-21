/**
 * API 调用封装
 * 统一处理请求、错误和 loading 状态
 */
const API = {
    baseUrl: '',

    async request(url, options = {}) {
        const { method = 'GET', body = null, showError = true, handleAuth = true } = options;

        const fetchOptions = {
            method,
            headers: { 'Content-Type': 'application/json' },
        };

        if (body) {
            fetchOptions.body = JSON.stringify(body);
        }

        try {
            const resp = await fetch(`${this.baseUrl}${url}`, fetchOptions);
            const text = await resp.text();
            let data = {};
            let isJson = true;
            try {
                data = JSON.parse(text);
            } catch (jsonErr) {
                isJson = false;
                data = { error: `服务响应解析失败 (HTTP ${resp.status})` };
            }

            if (!resp.ok || !isJson) {
                const errMsg = data.error || data.message || `HTTP ${resp.status}`;
                if (resp.status === 401 && data && data.code === 'AUTH_REQUIRED') {
                    if (handleAuth && window.AdminAuth && typeof AdminAuth.onUnauthorized === 'function') {
                        AdminAuth.onUnauthorized(errMsg);
                    } else if (handleAuth && showError) {
                        Toast.error(errMsg);
                    }
                    const authErr = new Error(errMsg);
                    authErr.code = 'AUTH_REQUIRED';
                    authErr.status = 401;
                    authErr.data = data;
                    throw authErr;
                }
                if (resp.status === 403 && data && data.code === 'PASSWORD_CHANGE_REQUIRED') {
                    if (handleAuth && window.AdminAuth) {
                        AdminAuth.mustChangePassword = true;
                        if (typeof AdminAuth.openDefaultPasswordGuide === 'function') {
                            AdminAuth.openDefaultPasswordGuide();
                        }
                    } else if (showError) {
                        Toast.error(errMsg);
                    }
                    const pwdErr = new Error(errMsg);
                    pwdErr.code = 'PASSWORD_CHANGE_REQUIRED';
                    pwdErr.status = 403;
                    pwdErr.data = data;
                    throw pwdErr;
                }
                if (data && (data.need_verify || data.waterwall)) {
                    if (window.WaterWall && typeof WaterWall.handleDetection === 'function') {
                        WaterWall.handleDetection(data.waterwall || data);
                    }
                }
                if (showError) Toast.error(errMsg);
                // 保留结构化错误码，便于调用方区分「未登录」「风控」等可引导的场景
                const error = new Error(errMsg);
                error.code = data.code || '';
                error.status = resp.status;
                error.data = data;
                throw error;
            }

            if (data && (data.need_verify || (data.waterwall && data.waterwall.active))) {
                if (window.WaterWall && typeof WaterWall.handleDetection === 'function') {
                    WaterWall.handleDetection(data.waterwall || data);
                }
            }

            return data;
        } catch (err) {
            if (err.name === 'TypeError' && err.message.includes('fetch')) {
                if (showError) Toast.error('网络连接失败，请检查服务是否运行');
            }
            throw err;
        }
    },

    get(url, opts) {
        return this.request(url, { method: 'GET', ...opts });
    },

    post(url, body, opts) {
        return this.request(url, { method: 'POST', body, ...opts });
    },

    put(url, body, opts) {
        return this.request(url, { method: 'PUT', body, ...opts });
    },

    delete(url, opts) {
        return this.request(url, { method: 'DELETE', ...opts });
    },

    // ── Admin Auth API（管理面板登录，非平台扫码登录） ──
    admin: {
        me() { return API.get('/api/admin/me', { showError: false, handleAuth: false }); },
        login(username, password) {
            return API.post('/api/admin/login', { username, password }, { showError: false, handleAuth: false });
        },
        logout() { return API.post('/api/admin/logout', {}, { showError: false, handleAuth: false }); },
        changePassword(oldPassword, newPassword) {
            return API.post('/api/admin/password', { old_password: oldPassword, new_password: newPassword }, { showError: false });
        },
        revokeSessions() { return API.post('/api/admin/sessions/revoke', {}, { showError: false }); },
        listUsers() { return API.get('/api/admin/users'); },
        addUser(username, password, role) {
            return API.post('/api/admin/users', { username, password, role });
        },
        updateUser(username, patch, opts = {}) {
            return API.request(`/api/admin/users/${encodeURIComponent(username)}`, { method: 'PATCH', body: patch, ...opts });
        },
        deleteUser(username) {
            return API.delete(`/api/admin/users/${encodeURIComponent(username)}`);
        },
        audit(limit = 100) { return API.get(`/api/admin/audit?limit=${limit}`); },
    },

    // ── Auth API ──────────────────────────────────────
    auth: {
        status() { return API.get('/api/auth/status', { showError: false }); },
        login() { return API.post('/api/auth/login'); },
        logout() { return API.post('/api/auth/logout'); },
        cancel() { return API.post('/api/auth/cancel'); },
        checkCredentials() { return API.get('/api/auth/check-credentials', { showError: false }); },
    },

    // ── Account Pool API ─────────────────────────────
    accountPool: {
        list()                     { return API.get('/api/account-pool'); },
        summary()                  { return API.get('/api/account-pool/summary', { showError: false }); },
        remove(id)                 { return API.delete(`/api/account-pool/${id}`); },
        events()                   { return API.get('/api/account-pool/events', { showError: false }); },
        getAutoRefreshConfig()     { return API.get('/api/account-pool/auto-refresh-config', { showError: false }); },
        toggleAutoRefresh(enabled) { return API.post('/api/account-pool/auto-refresh-toggle', { enabled }); },
        syncManual()               { return API.post('/api/account-pool/sync-manual'); },
    },

    // ── Accounts API ─────────────────────────────────
    accounts: {
        list() { return API.get('/api/accounts'); },
        search(keyword) { return API.post('/api/accounts/search', { keyword }); },
        add(account) { return API.post('/api/accounts', account); },
        remove(fakeid) { return API.delete(`/api/accounts/${fakeid}`); },
        update(fakeid, data) { return API.put(`/api/accounts/${fakeid}`, data); },
        rssSubscribe(fakeid, intervalOrPayload = 60) {
            const payload = (intervalOrPayload && typeof intervalOrPayload === 'object')
                ? intervalOrPayload
                : { interval_minutes: intervalOrPayload };
            return API.post(`/api/accounts/${fakeid}/rss-subscribe`, payload);
        },
        rssUnsubscribe(fakeid) {
            return API.delete(`/api/accounts/${fakeid}/rss-subscribe`);
        },
        rssSubscriptions() { return API.get('/api/accounts/rss-subscriptions'); },
        rssForceUpload(fakeid) { return API.post(`/api/accounts/${fakeid}/rss-force-upload`); },
        rssUploadLog(account, limit = 30) {
            const qs = new URLSearchParams({ limit });
            if (account) qs.set('account', account);
            return API.get(`/api/accounts/rss-upload-log?${qs.toString()}`);
        },
    },

    // ── Articles API ─────────────────────────────────
    articles: {
        list(fakeid, begin = 0, count = 100, keyword = '', refresh = false, accountName = '') {
            const params = new URLSearchParams({ begin, count, keyword });
            if (refresh) params.set('refresh', '1');
            if (accountName) params.set('name', accountName);
            return API.get(`/api/articles/list/${fakeid}?${params}`);
        },
        download(articles, accountName, fakeid) {
            return API.post('/api/articles/download', { articles, account_name: accountName, fakeid });
        },
        downloadRange(payload) {
            return API.post('/api/articles/download-range', payload);
        },
        collectLatest(payload) {
            return API.post('/api/articles/collect-latest', payload);
        },
        collectAll(payload = {}) {
            return API.post('/api/articles/collect-all', payload);
        },
        cancelDownload(taskId) {
            return API.post(`/api/articles/download-cancel/${taskId}`);
        },
        downloadByUrl(urls) {
            return API.post('/api/articles/download-url', { urls });
        },
        downloadStatus(taskId) {
            return API.get(`/api/articles/download-status/${taskId}`, { showError: false });
        },
        history(limit = 50) {
            return API.get(`/api/articles/history?limit=${limit}`);
        },
        clearHistory() {
            return API.delete('/api/articles/history');
        },
        deleteHistory(index) {
            return API.delete(`/api/articles/history/${index}`);
        },
        openFolder(account = '') { return API.post('/api/articles/open-folder', { account }); },
        openFile(path, type = null) { return API.post('/api/articles/open-file', { path, type }); },
        openParent(path) { return API.post('/api/articles/open-parent', { path }); },
    },

    // ── Proxy API ────────────────────────────────────
    proxy: {
        getConfig() { return API.get('/api/proxy/config'); },
        saveConfig(config) { return API.post('/api/proxy/config', config); },
        test(config) { return API.post('/api/proxy/test', config); },
        getPool() { return API.get('/api/proxy/pool'); },
        addToPool(proxy) { return API.post('/api/proxy/pool', proxy); },
        removeFromPool(index) { return API.delete(`/api/proxy/pool/${index}`); },
    },

    // ── Settings API ─────────────────────────────────
    settings: {
        get() { return API.get('/api/settings'); },
        save(settings) { return API.post('/api/settings', settings); },
    },

    // ── Version Update API ──────────────────────────────
    version: {
        check()         { return API.get('/api/version/check', { showError: false }); },
        download(url)   { return API.post('/api/version/download', { url }); },
        install()       { return API.post('/api/version/install', {}, { showError: false }); },
        progress()      { return API.get('/api/version/download-progress', { showError: false }); },
        openFolder()    { return API.post('/api/version/open-update-folder'); },
    },

};
