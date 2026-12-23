/**
 * 系统设置页面组件
 */
const SettingsPage = {
    settings: {},
    cookiePollTimer: null,
    rssIntervalSchedules: [],

    render() {
        let startOptions = '';
        for (let i = 0; i <= 23; i++) {
            startOptions += `<option value="${i}">${i} 点</option>`;
        }
        let endOptions = '';
        for (let i = 0; i <= 24; i++) {
            endOptions += `<option value="${i}">${i} 点</option>`;
        }
        let minuteOptions = '';
        for (let i = 0; i <= 59; i++) {
            const label = String(i).padStart(2, '0');
            minuteOptions += `<option value="${i}">${label} 分</option>`;
        }

        return `
            <div class="page-header">
                <h2 class="page-title">系统设置</h2>
                <p class="page-description">配置文章抓取、并发下载选项及文件存储目录</p>
            </div>

            <div class="grid grid-2" style="gap: var(--spacing-lg);">
                <!-- 下载配置 -->
                <div class="card">
                    <div class="card-header">
                        <h3 class="card-title">📥 下载与存储配置</h3>
                    </div>
                    <div class="card-body" style="padding: 0 var(--spacing-md) var(--spacing-md);">
                        <div class="form-group">
                            <label class="form-label" for="setting-download-dir">存储目录</label>
                            <input type="text" class="form-input" id="setting-download-dir" placeholder="请输入绝对路径..." />
                            <div class="form-hint">下载的文章、图片和视频将保存在该目录下</div>
                        </div>

                        <div class="form-group">
                            <label class="form-label" for="setting-concurrent">并发下载数 (图片/媒体)</label>
                            <input type="number" class="form-input" id="setting-concurrent" min="1" max="10" />
                            <div class="form-hint">并发下载静态资源的线程数，建议设为 1-3，过高可能被微信限制</div>
                        </div>

                        <div class="form-group" style="margin-top: var(--spacing-md);">
                            <label class="form-label">公众号文章下载类型</label>
                            <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 16px;">
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-html" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>离线 HTML (.html)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-images" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>文章图片 (media/)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-markdown" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>Markdown (.md)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-data-json" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>结构化数据 (data.json)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-pdf" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>PDF 文档 (.pdf)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-videos" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>文章音视频 (media/)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-text" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>纯文本 (content.txt)</span>
                                </label>
                                <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                    <input type="checkbox" id="setting-save-raw-html" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                    <span>原始 HTML (_raw.html)</span>
                                </label>
                            </div>
                            <div class="form-hint">以上输出类型均可按需勾选配置；默认开启：离线 HTML、文章图片、Markdown、结构化数据 (data.json)，其余按需开启（metadata.json 始终保留用于历史索引与 RSS）。</div>
                        </div>
                    </div>
                </div>

                <!-- 抓取配置 -->
                <div class="card">
                    <div class="card-header">
                        <h3 class="card-title">⚙️ 抓取与防封配置</h3>
                    </div>
                    <div class="card-body" style="padding: 0 var(--spacing-md) var(--spacing-md);">
                        <div class="form-group">
                            <label class="form-label" for="setting-delay">请求延迟间隔 (秒)</label>
                            <div style="display: flex; align-items: center; gap: 12px;">
                                <input type="range" id="setting-delay-range" min="0.2" max="5.0" step="0.1" style="flex: 1; accent-color: var(--primary);" oninput="document.getElementById('setting-delay').value = this.value" />
                                <input type="number" class="form-input" id="setting-delay" min="0.2" max="5.0" step="0.1" style="width: 80px;" oninput="document.getElementById('setting-delay-range').value = this.value" />
                            </div>
                            <div class="form-hint" style="color: var(--badge-warning-color);">频率过高极易导致微信号被封禁！建议设置 1.0 秒以上</div>
                        </div>

                        <div class="form-group">
                            <label class="form-label" for="setting-page-size">单页拉取数量</label>
                            <input type="number" class="form-input" id="setting-page-size" min="1" max="20" />
                            <div class="form-hint">每次请求微信服务器拉取的文章条数（建议 5-10 条）</div>
                        </div>

                        <div class="form-group">
                            <label class="form-label" for="setting-max-articles">批量拉取最大上限</label>
                            <input type="number" class="form-input" id="setting-max-articles" min="10" max="500" />
                            <div class="form-hint">一次批量拉取公众号文章的最大数量上限</div>
                        </div>

                        <div class="form-group">
                            <label class="form-label" for="setting-max-retries">最大重试次数</label>
                            <input type="number" class="form-input" id="setting-max-retries" min="0" max="10" />
                            <div class="form-hint">请求失败或超时后的自动重试次数</div>
                        </div>
                    </div>
                </div>

                <!-- 微信读书中转服务配置 -->
                <div class="card">
                    <div class="card-header">
                        <h3 class="card-title">📖 微信读书中转服务配置</h3>
                    </div>
                    <div class="card-body" style="padding: 0 var(--spacing-md) var(--spacing-md);">
                        <div class="form-group" style="margin-top: var(--spacing-md);">
                            <label class="form-label" for="setting-weread-url">中转服务地址 (weread_platform_url)</label>
                            <input type="text" class="form-input" id="setting-weread-url" placeholder="https://weread.111965.xyz" />
                            <div class="form-hint">默认为公共中转站。如遇频繁限流或超时，可自建 we-mp-rss 并在填入私有服务地址（如 http://IP:8080）。</div>
                        </div>
                    </div>
                </div>

                <!-- RSS 订阅配置 -->
                <div class="card">
                    <div class="card-header">
                        <h3 class="card-title">📡 RSS 订阅时间段配置</h3>
                    </div>
                    <div class="card-body" style="padding: 0 var(--spacing-md) var(--spacing-md);">
                        <!-- 时间配置 — 控制整体自动抓取，始终可见 -->
                        <div style="display: flex; gap: 16px; margin-top: var(--spacing-md);">
                            <div class="form-group" style="flex: 1;">
                                <label class="form-label" for="setting-rss-start-hour">开始时间</label>
                                <div style="display: flex; gap: 8px;">
                                    <select class="form-input" id="setting-rss-start-hour" style="min-width: 0;">
                                        ${startOptions}
                                    </select>
                                    <select class="form-input" id="setting-rss-start-minute" style="min-width: 0;">
                                        ${minuteOptions}
                                    </select>
                                </div>
                                <div class="form-hint">自动采集开始时间，支持分钟</div>
                            </div>
                            <div class="form-group" style="flex: 1;">
                                <label class="form-label" for="setting-rss-end-hour">结束时间</label>
                                <div style="display: flex; gap: 8px;">
                                    <select class="form-input" id="setting-rss-end-hour" style="min-width: 0;" onchange="SettingsPage.syncRssEndMinute()">
                                        ${endOptions}
                                    </select>
                                    <select class="form-input" id="setting-rss-end-minute" style="min-width: 0;">
                                        ${minuteOptions}
                                    </select>
                                </div>
                                <div class="form-hint">自动采集结束时间，24 点仅支持 00 分</div>
                            </div>
                        </div>
                        <div class="form-hint" style="margin-top: 8px;">默认 00:00 到 24:00 整天采集，只有在设置的时间范围内才会执行 RSS 自动采集</div>

                        <hr style="border: 0; border-top: 1px solid var(--border-color); margin: var(--spacing-md) 0;" />

                        <!-- 全局分时间段抓取间隔配置 -->
                        <div class="form-group">
                            <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                <input type="checkbox" id="setting-rss-schedules-enabled" onchange="SettingsPage.toggleRssSchedules()" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                <span>启用全局分时间段抓取间隔</span>
                            </label>
                            <div class="form-hint">对未单独配置分时段的订阅生效，可实现白天/工作时段快速抓取、夜间低频抓取（支持跨午夜如 22:00-08:00）</div>
                        </div>
                        <div id="setting-rss-schedules-panel" class="collapsible-panel">
                            <div class="collapsible-inner">
                                <div style="margin-top: 10px; padding: 12px; border: 1px solid var(--border-color); border-radius: var(--radius-md); background: var(--bg-glass);">
                                    <div style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px;">
                                        <span style="font-size: 0.8rem; color: var(--text-muted);">快捷模板：</span>
                                        <button type="button" class="btn btn-secondary btn-sm" style="padding: 3px 8px; font-size: 0.75rem;" onclick="SettingsPage.applyRssSchedulePreset('day_night')">白天快 / 夜间慢</button>
                                        <button type="button" class="btn btn-secondary btn-sm" style="padding: 3px 8px; font-size: 0.75rem;" onclick="SettingsPage.applyRssSchedulePreset('work_hours')">上班时段快速</button>
                                    </div>
                                    <div id="setting-rss-schedule-rows" style="display: flex; flex-direction: column; gap: 8px;"></div>
                                    <div style="margin-top: 10px;">
                                        <button type="button" class="btn btn-secondary btn-sm" onclick="SettingsPage.addRssScheduleRow()">+ 添加时间段</button>
                                    </div>
                                </div>
                            </div>
                        </div>

                        <hr style="border: 0; border-top: 1px solid var(--border-color); margin: var(--spacing-md) 0;" />

                        <!-- 上传开关 + 上传配置 — 仅控制上传行为 -->
                        <div class="form-group">
                            <label class="form-checkbox-label" style="display: flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;">
                                <input type="checkbox" id="setting-rss-upload-enabled" onchange="SettingsPage.toggleRssUpload()" style="width: 18px; height: 18px; accent-color: var(--primary);" />
                                <span>RSS 新文章上传到服务器</span>
                            </label>
                            <div class="form-hint">开启后自动抓取下载成功时上传新文章到指定接口</div>
                        </div>
                        <div id="setting-rss-upload-panel" class="collapsible-panel">
                            <div class="collapsible-inner">
                                <div class="form-group" style="margin-top: var(--spacing-md);">
                                    <label class="form-label" for="setting-device-id">设备 ID (deviceId)</label>
                                    <input type="text" class="form-input" id="setting-device-id" placeholder="请输入设备 ID..." />
                                    <div class="form-hint">RSS 上传接口 payload 中的 deviceId 配置</div>
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="setting-rss-upload-url">上传接口地址</label>
                                    <input type="url" class="form-input" id="setting-rss-upload-url" placeholder="https://example.com/api/data/gzhAdd" />
                                    <div class="form-hint">接口接收 articles 与 deviceId；正文 content 会以 base64 字符串上传</div>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- RSS Feed 输出服务与外部访问配置 -->
                <div class="card">
                    <div class="card-header"><h3 class="card-title">文章内容缓存</h3></div>
                    <div class="card-body">
                        <button class="btn btn-secondary btn-sm" onclick="SettingsPage.cacheJobs('all')">补全历史缓存</button>
                        <button class="btn btn-secondary btn-sm" onclick="SettingsPage.cacheJobs('retry')">重试失败任务</button>
                        <br><span id="content-cache-stats">正在统计…</span>
                        <button class="btn btn-secondary btn-sm" onclick="SettingsPage.contentCache('images')">清理图片缓存</button>
                        <button class="btn btn-secondary btn-sm" onclick="SettingsPage.contentCache('all')">清理全部内容缓存</button>
                        <div class="form-hint">阅读和下载共享正文及图片，长期保留。清理不会删除下载文件、历史或文章列表。</div>
                    </div>
                    <div class="card-header">
                        <h3 class="card-title">🌐 RSS Feed 订阅服务与公网安全</h3>
                    </div>
                    <div class="card-body" style="padding: 0 var(--spacing-md) var(--spacing-md);">
                        <div class="form-group" style="margin-top: var(--spacing-md);">
                            <label>自动缓存范围<select class="form-input" id="setting-auto_cache_scope">
                                <option value="new">仅新增文章</option><option value="latest">最近 N 篇</option><option value="all">全部已收录文章</option>
                            </select></label>
                            <label>最近文章数<input class="form-input" type="number" min="1" max="10000" id="setting-auto_cache_limit"></label>
                            <label>RSS 内容输出<select class="form-input" id="setting-content_output">
                                <option value="full">已缓存文章输出全文</option><option value="summary">仅摘要</option>
                            </select></label>
                            <label>RSS 主链接<select class="form-input" id="setting-article_link_mode">
                                <option value="original">微信原文</option><option value="proxy">本地阅读页</option>
                            </select></label>
                            <label>RSS 输出数量（0 不限）<input class="form-input" type="number" min="0" max="500" id="setting-max_items"></label>
                            <label class="form-checkbox-label"><input type="checkbox" id="setting-auto_download">定时采集时同时生成正式下载文件</label>
                            <label class="form-checkbox-label" for="setting-rss-include-cached">
                                <input type="checkbox" id="setting-rss-include-cached" checked>
                                <span>收录已缓存但未下载的文章</span>
                            </label>
                            <div class="form-hint">仅输出已开启自动订阅的公众号。封面取自文章列表，音视频仅代理转发。</div>
                        </div>
                        <div class="form-group" style="margin-top: var(--spacing-md);">
                            <label class="form-label" for="setting-rss-base-url">对外基准地址 (RSS_BASE_URL)</label>
                            <input type="url" class="form-input" id="setting-rss-base-url" placeholder="例如：https://rss.example.com （反代后的外部域名，留空则自动跟随当前访问地址）" />
                            <div class="form-hint">当使用 Lucky / Nginx 反向代理时，请填写外部访问的完整协议与域名。配置后，RSS 订阅地址和本地阅读链接将使用此基准地址。</div>
                        </div>
                        <div class="form-group" style="margin-top: var(--spacing-md);">
                            <label class="form-label" for="setting-rss-token">RSS 订阅安全令牌 (RSS_TOKEN)</label>
                            <input type="text" class="form-input" id="setting-rss-token" placeholder="自定义安全令牌密钥（留空则公开可读）" />
                            <div class="form-hint">设置后，RSS 订阅接口必须附加 ?token=xxx 才能拉取内容。前端复制订阅链接时会自动携带该令牌。</div>
                        </div>
                    </div>
                </div>
            </div>

            ${typeof AdminUsers !== 'undefined' ? AdminUsers.renderCard() : ''}

            <div class="card" style="margin-top: var(--spacing-lg);">
                <div class="card-body" style="display: flex; justify-content: space-between; align-items: center;">
                    <div style="color: var(--text-muted); font-size: 0.88rem;">
                        💡 修改后的配置将在下一次抓取/下载任务中生效。
                    </div>
                    <div class="btn-group">
                        <button class="btn btn-secondary" onclick="SettingsPage.resetDefaults()">恢复默认</button>
                        <button class="btn btn-primary" onclick="SettingsPage.saveSettings()">💾 保存设置</button>
                    </div>
                </div>
            </div>
        `;
    },

    async init() {
        await this.loadSettings();
        if (typeof AdminUsers !== 'undefined' && AdminUsers.visible()) {
            AdminUsers.init();
        }
    },

    /** SPA 路由复用缓存页时调用，重新从后端拉取最新设置 */
    async onShow() {
        await this.loadSettings();
        if (typeof AdminUsers !== 'undefined' && AdminUsers.visible()) {
            AdminUsers.init();
        }
    },

    destroy() {
        if (this.cookiePollTimer) {
            clearInterval(this.cookiePollTimer);
            this.cookiePollTimer = null;
        }
    },

    async cacheJobs(action, fakeid = '') {
        if (action === 'all' && !confirm('补全已订阅的历史图文？大量文章会占用网络和磁盘空间。')) return;
        const result = await API.post('/api/articles/content-cache/jobs', {action, fakeid});
        Toast.success('等待缓存 ' + result.waiting + ' 篇');
        this.contentCache();
    },

    async contentCache(scope = '') {
        const stats = document.getElementById('content-cache-stats');
        const label = scope === 'images' ? '图片' : '全部图文';
        if (!stats || (scope && !confirm('确定清理' + label + '缓存？已下载的文件将保留。'))) return;
        const mb = bytes => (bytes / 1048576).toFixed(2) + ' MB';
        try {
            const result = await API.request('/api/articles/content-cache' + (scope ? '?scope=' + scope : ''),
                {method: scope ? 'DELETE' : 'GET'});
            stats.textContent = '正文 ' + result.count + ' 篇（' + mb(result.bytes) + '） · 图片 ' +
                result.images + ' 张（' + mb(result.image_bytes) + '） · 合计 ' + mb(result.bytes + result.image_bytes) +
                ' · 图文完整 ' + result.complete + ' 篇 · 待补齐 ' + result.partial + ' 篇 · 等待 ' + result.waiting + ' 篇 · 失败 ' + result.failed + ' 篇 ';
        } catch {
            stats.textContent = '无法读取内容缓存信息';
        }
    },

    async loadSettings() {
        this.contentCache();
        try {
            const data = await API.settings.get();
            this.settings = data;
            this.populateUI(data);
        } catch (err) {
            Toast.error('加载系统配置失败');
        }
    },

    populateUI(data) {
        const dirInput = document.getElementById('setting-download-dir');
        const concurrentInput = document.getElementById('setting-concurrent');
        const saveHtmlCheck = document.getElementById('setting-save-html');
        const saveImagesCheck = document.getElementById('setting-save-images');
        const saveVideosCheck = document.getElementById('setting-save-videos');
        const saveMarkdownCheck = document.getElementById('setting-save-markdown');
        const savePdfCheck = document.getElementById('setting-save-pdf');
        const saveTextCheck = document.getElementById('setting-save-text');
        const saveRawHtmlCheck = document.getElementById('setting-save-raw-html');
        const saveDataJsonCheck = document.getElementById('setting-save-data-json');
        const delayRange = document.getElementById('setting-delay-range');
        const delayInput = document.getElementById('setting-delay');
        const pageSizeInput = document.getElementById('setting-page-size');
        const maxArticlesInput = document.getElementById('setting-max-articles');
        const maxRetriesInput = document.getElementById('setting-max-retries');
        const wereadUrlInput = document.getElementById('setting-weread-url');
        const deviceIdInput = document.getElementById('setting-device-id');
        const rssStartHour = document.getElementById('setting-rss-start-hour');
        const rssStartMinute = document.getElementById('setting-rss-start-minute');
        const rssEndHour = document.getElementById('setting-rss-end-hour');
        const rssEndMinute = document.getElementById('setting-rss-end-minute');
        const rssSchedulesEnabled = document.getElementById('setting-rss-schedules-enabled');
        const rssUploadEnabled = document.getElementById('setting-rss-upload-enabled');
        const rssUploadUrl = document.getElementById('setting-rss-upload-url');
        const rssBaseUrl = document.getElementById('setting-rss-base-url');
        const rssToken = document.getElementById('setting-rss-token');
        
        if (dirInput) dirInput.value = data.download_dir || '';
        if (concurrentInput) concurrentInput.value = data.concurrent_downloads || 1;
        if (saveHtmlCheck) saveHtmlCheck.checked = data.save_html !== false;
        if (saveImagesCheck) saveImagesCheck.checked = data.auto_save_images !== false;
        if (saveMarkdownCheck) saveMarkdownCheck.checked = data.save_markdown !== false;
        if (savePdfCheck) savePdfCheck.checked = data.save_pdf === true;
        if (saveVideosCheck) saveVideosCheck.checked = data.auto_save_videos === true;
        if (saveTextCheck) saveTextCheck.checked = data.save_text === true;
        if (saveRawHtmlCheck) saveRawHtmlCheck.checked = data.save_raw_html === true;
        if (saveDataJsonCheck) saveDataJsonCheck.checked = data.save_data_json !== false;
        if (delayInput) delayInput.value = data.request_delay || 0.8;
        if (delayRange) delayRange.value = data.request_delay || 0.8;
        if (pageSizeInput) pageSizeInput.value = data.page_size || 10;
        if (maxArticlesInput) maxArticlesInput.value = data.max_articles || 50;
        if (maxRetriesInput) maxRetriesInput.value = data.max_retries || 3;
        if (wereadUrlInput) wereadUrlInput.value = data.weread_platform_url || 'https://weread.111965.xyz';
        if (deviceIdInput) deviceIdInput.value = data.device_id || '公众号_caiji100';
        if (rssStartHour) rssStartHour.value = data.rss_start_hour !== undefined ? data.rss_start_hour : 0;
        if (rssStartMinute) rssStartMinute.value = data.rss_start_minute !== undefined ? data.rss_start_minute : 0;
        if (rssEndHour) rssEndHour.value = data.rss_end_hour !== undefined ? data.rss_end_hour : 24;
        if (rssEndMinute) rssEndMinute.value = data.rss_end_minute !== undefined ? data.rss_end_minute : 0;
        this.rssIntervalSchedules = Array.isArray(data.rss_interval_schedules)
            ? data.rss_interval_schedules.map(r => ({
                start: r.start || '08:00',
                end: r.end === '24:00' ? '00:00' : (r.end || '22:00'),
                interval_minutes: parseInt(r.interval_minutes, 10) || 60,
            }))
            : [];
        if (rssSchedulesEnabled) rssSchedulesEnabled.checked = !!data.rss_interval_schedules_enabled;
        if (rssUploadEnabled) rssUploadEnabled.checked = data.rss_upload_enabled !== undefined ? !!data.rss_upload_enabled : false;
        if (rssUploadUrl) rssUploadUrl.value = data.rss_upload_url || '';
        document.getElementById('setting-auto_cache_scope').value = data.rss_auto_cache_scope ?? 'new';
        document.getElementById('setting-auto_cache_limit').value = data.rss_auto_cache_limit ?? 50;
        document.getElementById('setting-content_output').value = data.rss_content_output ?? 'full';
        document.getElementById('setting-article_link_mode').value = data.rss_article_link_mode ?? 'original';
        document.getElementById('setting-max_items').value = data.rss_max_items ?? 50;
        document.getElementById('setting-auto_download').checked = data.rss_auto_download ?? false;
        const includeCached = document.getElementById('setting-rss-include-cached');
        if (includeCached) includeCached.checked = data.rss_include_cached !== false;
        if (rssBaseUrl) rssBaseUrl.value = data.rss_base_url || '';
        if (rssToken) rssToken.value = data.rss_token || '';
        
        this.renderRssScheduleRows();
        this.toggleRssSchedules(true);
        this.toggleRssUpload(true);
        this.syncRssEndMinute();
    },

    formatRssIntervalOption(minutes) {
        const m = Math.max(1, parseInt(minutes, 10) || 60);
        const jitter = Math.max(1, Math.round(m * 0.25));
        const min = Math.max(1, m - jitter);
        const max = m + jitter;
        const fmtDur = (v) => {
            if (v < 60) return `${v} 分钟`;
            const h = v / 60;
            return `${Number.isInteger(h) ? h : Number(h.toFixed(1))} 小时`;
        };
        const range = max <= 180 ? `约 ${min}-${max} 分钟随机` : `约 ${fmtDur(min)} - ${fmtDur(max)} 随机`;
        const prefix = m <= 15 ? '⚡ ' : '';
        return `${prefix}每 ${fmtDur(m)} (${range})`;
    },

    syncRssSchedulesFromDom() {
        const container = document.getElementById('setting-rss-schedule-rows');
        if (!container) return;
        const rows = container.querySelectorAll('.setting-rss-schedule-row');
        if (!rows.length) return;
        this.rssIntervalSchedules = Array.from(rows).map(row => ({
            start: row.querySelector('.setting-rss-rule-start')?.value || '08:00',
            end: row.querySelector('.setting-rss-rule-end')?.value || '22:00',
            interval_minutes: parseInt(row.querySelector('.setting-rss-rule-interval')?.value, 10) || 60,
        }));
    },

    renderRssScheduleRows() {
        const container = document.getElementById('setting-rss-schedule-rows');
        if (!container) return;
        if (!this.rssIntervalSchedules.length) {
            container.innerHTML = '<div style="font-size: 0.8rem; color: var(--text-muted);">暂无时间段，点击下方添加或使用快捷模板</div>';
            return;
        }
        const baseOptions = [5, 10, 15, 30, 60, 120, 180, 240, 360, 720, 1440];
        container.innerHTML = this.rssIntervalSchedules.map((rule, idx) => {
            const val = parseInt(rule.interval_minutes, 10) || 60;
            const opts = (baseOptions.includes(val) ? baseOptions : [...baseOptions, val].sort((a, b) => a - b))
                .map(m => `<option value="${m}" ${m === val ? 'selected' : ''}>${this.formatRssIntervalOption(m)}</option>`)
                .join('');
            const startVal = String(rule.start || '08:00').replace(/"/g, '&quot;');
            const endVal = String(rule.end || '22:00').replace(/"/g, '&quot;');
            return `
                <div class="setting-rss-schedule-row" style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                    <input type="time" class="form-input setting-rss-rule-start" value="${startVal}" style="width: 112px; padding: 4px 8px; font-size: 0.84rem;" />
                    <span style="color: var(--text-muted); font-size: 0.84rem;">至</span>
                    <input type="time" class="form-input setting-rss-rule-end" value="${endVal}" style="width: 112px; padding: 4px 8px; font-size: 0.84rem;" />
                    <select class="form-input setting-rss-rule-interval" style="flex: 1; min-width: 165px; padding: 4px 8px; font-size: 0.84rem;">
                        ${opts}
                    </select>
                    <button type="button" class="btn btn-secondary btn-sm" style="padding: 4px 8px; font-size: 0.78rem;" onclick="SettingsPage.removeRssScheduleRow(${idx})" title="删除该时间段">✕</button>
                </div>
            `;
        }).join('');
    },

    _setCollapsibleOpen(panel, open, immediate = false) {
        if (!panel) return;
        if (immediate) {
            panel.classList.add('no-transition');
            panel.classList.toggle('is-open', !!open);
            void panel.offsetHeight;
            panel.classList.remove('no-transition');
        } else {
            panel.classList.toggle('is-open', !!open);
        }
    },

    toggleRssSchedules(immediate = false) {
        const enabledEl = document.getElementById('setting-rss-schedules-enabled');
        const panel = document.getElementById('setting-rss-schedules-panel');
        if (!panel) return;
        const checked = !!(enabledEl && enabledEl.checked);
        if (checked && this.rssIntervalSchedules.length === 0) {
            this.rssIntervalSchedules = [
                { start: '08:00', end: '22:00', interval_minutes: 15 },
                { start: '22:00', end: '08:00', interval_minutes: 120 },
            ];
            this.renderRssScheduleRows();
        }
        this._setCollapsibleOpen(panel, checked, immediate);
    },

    addRssScheduleRow() {
        this.syncRssSchedulesFromDom();
        if (this.rssIntervalSchedules.length >= 12) {
            Toast.warning('最多支持配置 12 个时间段');
            return;
        }
        this.rssIntervalSchedules.push({ start: '08:00', end: '22:00', interval_minutes: 30 });
        this.renderRssScheduleRows();
    },

    removeRssScheduleRow(idx) {
        this.syncRssSchedulesFromDom();
        if (idx >= 0 && idx < this.rssIntervalSchedules.length) {
            this.rssIntervalSchedules.splice(idx, 1);
            this.renderRssScheduleRows();
        }
    },

    applyRssSchedulePreset(type) {
        if (type === 'work_hours') {
            this.rssIntervalSchedules = [
                { start: '09:00', end: '18:00', interval_minutes: 10 },
                { start: '18:00', end: '09:00', interval_minutes: 120 },
            ];
        } else {
            this.rssIntervalSchedules = [
                { start: '08:00', end: '22:00', interval_minutes: 15 },
                { start: '22:00', end: '08:00', interval_minutes: 120 },
            ];
        }
        this.renderRssScheduleRows();
    },

    collectRssSchedules() {
        this.syncRssSchedulesFromDom();
        return this.rssIntervalSchedules.map(r => ({
            start: r.start,
            end: r.end,
            interval_minutes: Math.max(1, parseInt(r.interval_minutes, 10) || 60),
        }));
    },


    toggleRssUpload(immediate = false) {
        const rssUploadEnabled = document.getElementById('setting-rss-upload-enabled');
        const panel = document.getElementById('setting-rss-upload-panel');
        if (!panel) return;
        this._setCollapsibleOpen(panel, !!(rssUploadEnabled && rssUploadEnabled.checked), immediate);
    },


    syncRssEndMinute() {
        const rssEndHour = document.getElementById('setting-rss-end-hour');
        const rssEndMinute = document.getElementById('setting-rss-end-minute');
        if (!rssEndHour || !rssEndMinute) return;

        if (parseInt(rssEndHour.value) === 24) {
            rssEndMinute.value = '0';
            rssEndMinute.disabled = true;
        } else {
            rssEndMinute.disabled = false;
        }
    },



    async saveSettings() {
        const dirInput = document.getElementById('setting-download-dir');
        const concurrentInput = document.getElementById('setting-concurrent');
        const saveHtmlCheck = document.getElementById('setting-save-html');
        const saveImagesCheck = document.getElementById('setting-save-images');
        const saveVideosCheck = document.getElementById('setting-save-videos');
        const saveMarkdownCheck = document.getElementById('setting-save-markdown');
        const savePdfCheck = document.getElementById('setting-save-pdf');
        const saveTextCheck = document.getElementById('setting-save-text');
        const saveRawHtmlCheck = document.getElementById('setting-save-raw-html');
        const saveDataJsonCheck = document.getElementById('setting-save-data-json');
        const delayInput = document.getElementById('setting-delay');
        const pageSizeInput = document.getElementById('setting-page-size');
        const maxArticlesInput = document.getElementById('setting-max-articles');
        const maxRetriesInput = document.getElementById('setting-max-retries');
        const wereadUrlInput = document.getElementById('setting-weread-url');
        const deviceIdInput = document.getElementById('setting-device-id');
        const rssStartHour = document.getElementById('setting-rss-start-hour');
        const rssStartMinute = document.getElementById('setting-rss-start-minute');
        const rssEndHour = document.getElementById('setting-rss-end-hour');
        const rssEndMinute = document.getElementById('setting-rss-end-minute');
        const rssSchedulesEnabled = document.getElementById('setting-rss-schedules-enabled');
        const rssUploadEnabled = document.getElementById('setting-rss-upload-enabled');
        const rssUploadUrl = document.getElementById('setting-rss-upload-url');
        const rssBaseUrl = document.getElementById('setting-rss-base-url');
        const rssToken = document.getElementById('setting-rss-token');
        

        const request_delay = parseFloat(delayInput.value);
        if (isNaN(request_delay) || request_delay < 0.1) {
            Toast.warning('延迟时间输入不合法，最小为 0.1 秒');
            return;
        }

        const collectedSchedules = this.collectRssSchedules();
        if (rssSchedulesEnabled && rssSchedulesEnabled.checked) {
            if (!collectedSchedules.length) {
                Toast.warning('请至少保留一条分时间段规则，或关闭全局分时间段开关');
                return;
            }
            if (collectedSchedules.some(r => !r.start || !r.end || r.start === r.end)) {
                Toast.warning('请确保每条分时间段的开始和结束时间完整且不相同');
                return;
            }
        }

        const hasAnyFormat = [
            saveHtmlCheck,
            saveImagesCheck,
            saveMarkdownCheck,
            savePdfCheck,
            saveVideosCheck,
            saveTextCheck,
            saveRawHtmlCheck,
            saveDataJsonCheck,
        ].some(el => el && el.checked);
        if (!hasAnyFormat) {
            Toast.warning('请至少选择一种公众号下载类型');
            return;
        }

        const settings = {
            ...this.settings,
            download_dir: dirInput.value.trim(),
            concurrent_downloads: parseInt(concurrentInput.value) || 1,
            save_html: saveHtmlCheck ? saveHtmlCheck.checked : true,
            auto_save_images: saveImagesCheck ? saveImagesCheck.checked : true,
            auto_save_videos: saveVideosCheck ? saveVideosCheck.checked : false,
            save_markdown: saveMarkdownCheck ? saveMarkdownCheck.checked : true,
            save_pdf: savePdfCheck ? savePdfCheck.checked : false,
            save_text: saveTextCheck ? saveTextCheck.checked : false,
            save_raw_html: saveRawHtmlCheck ? saveRawHtmlCheck.checked : false,
            save_data_json: saveDataJsonCheck ? saveDataJsonCheck.checked : true,
            request_delay: request_delay,
            page_size: parseInt(pageSizeInput.value) || 10,
            max_articles: parseInt(maxArticlesInput.value) || 50,
            max_retries: parseInt(maxRetriesInput.value) || 3,
            weread_platform_url: (wereadUrlInput ? wereadUrlInput.value.trim() : '') || 'https://weread.111965.xyz',
            device_id: deviceIdInput ? (deviceIdInput.value.trim() || '公众号_caiji100') : '公众号_caiji100',
            rss_start_hour: rssStartHour ? parseInt(rssStartHour.value) : 0,
            rss_start_minute: rssStartMinute ? parseInt(rssStartMinute.value) : 0,
            rss_end_hour: rssEndHour ? parseInt(rssEndHour.value) : 24,
            rss_end_minute: rssEndMinute && !rssEndMinute.disabled ? parseInt(rssEndMinute.value) : 0,
            rss_interval_schedules_enabled: rssSchedulesEnabled ? rssSchedulesEnabled.checked : false,
            rss_interval_schedules: collectedSchedules,
            rss_upload_enabled: rssUploadEnabled ? rssUploadEnabled.checked : false,
            rss_upload_url: rssUploadUrl ? rssUploadUrl.value.trim() : '',
            rss_auto_cache_scope: document.getElementById('setting-auto_cache_scope').value,
            rss_auto_cache_limit: Number(document.getElementById('setting-auto_cache_limit').value),
            rss_content_output: document.getElementById('setting-content_output').value,
            rss_article_link_mode: document.getElementById('setting-article_link_mode').value,
            rss_max_items: Number(document.getElementById('setting-max_items').value),
            rss_auto_download: document.getElementById('setting-auto_download').checked,
            rss_include_cached: document.getElementById('setting-rss-include-cached')?.checked !== false,
            rss_base_url: rssBaseUrl ? rssBaseUrl.value.trim() : '',
            rss_token: rssToken ? rssToken.value.trim() : '',
        };

        try {
            await API.settings.save(settings);
            Toast.success('设置已保存');
            this.settings = settings;
        } catch (err) {
            // Error handled by API wrapper
        }
    },



    async resetDefaults() {
        Modal.confirm('恢复默认设置', '确定要将所有配置项恢复为系统默认吗？', async () => {
            const defaults = {
                download_dir: '',
                page_size: 10,
                max_articles: 50,
                max_retries: 3,
                request_delay: 0.8,
                concurrent_downloads: 1,
                save_html: true,
                auto_save_images: true,
                save_markdown: true,
                save_pdf: false,
                auto_save_videos: false,
                save_text: false,
                save_raw_html: false,
                save_data_json: true,
                device_id: '公众号_caiji100',
                rss_start_hour: 0,
                rss_start_minute: 0,
                rss_end_hour: 24,
                rss_end_minute: 0,
                rss_interval_schedules_enabled: false,
                rss_interval_schedules: [],
                rss_upload_enabled: false,
                rss_upload_url: '',
                rss_auto_cache_scope: 'new',
                rss_auto_cache_limit: 50,
                rss_content_output: 'full',
                rss_article_link_mode: 'original',
                rss_max_items: 50,
                rss_auto_download: false,
                rss_include_cached: true,
                rss_base_url: '',
                rss_token: '',
            };
            try {
                await API.settings.save(defaults);
                Toast.success('设置已重置为默认值');
                await this.loadSettings();
            } catch (err) {
                // error handled
            }
        });
    },
};
