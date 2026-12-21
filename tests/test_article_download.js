const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');

test('公众号网址下载可以独立完成、再次启动和取消', async () => {
    const elements = {};
    const getElementById = id => elements[id] ??= { style: {}, replaceChildren() {} };
    const url = 'https://mp.weixin.qq.com/s/demo';
    getElementById('url-input').value = url;
    let tick;
    let cancelled = false;
    const articles = {
        async downloadByUrl(urls) {
            assert.deepEqual([...urls], [url]);
            return { task_id: 'article' };
        },
        async downloadStatus(id) {
            assert.equal(id, 'article');
            return { status: cancelled ? 'cancelled' : 'completed', completed: cancelled ? 0 : 1, total: 1 };
        },
        async cancelDownload(id) {
            assert.equal(id, 'article');
            cancelled = true;
        },
    };
    const source = readFileSync(require.resolve('../frontend/js/components/download.js'), 'utf8');
    const page = vm.runInNewContext(source + '\nDownloadPage', {
        document: { getElementById },
        setInterval(fn) { tick = fn; return 1; },
        clearInterval() {},
        Toast: { success() {}, info() {}, error: assert.fail },
        API: { articles },
    });
    for (const cancel of [false, true]) {
        await page.startDownload();
        assert.equal(elements['btn-url-download'].disabled, true);
        if (cancel) await page.cancelDownload();
        await tick();
        assert.equal(elements['url-download-badge'].textContent, cancel ? '已停止' : '已完成');
        assert.equal(elements['btn-url-download'].disabled, false);
    }
});
