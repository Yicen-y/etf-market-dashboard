const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const web = path.join(__dirname, '..', 'web');
const source = fs.readFileSync(path.join(web, 'dashboard-update.js'), 'utf8');

for (const [page, datasets] of [
  ['industry-rotation.html', 'industry_total_return,wind_all_a'],
  ['anchor.html', 'index_prices,wind_all_a,nikkei225_anchor'],
]) {
  test(`${page} exposes the shared incremental update`, () => {
    const html = fs.readFileSync(path.join(web, page), 'utf8');
    assert.ok(html.includes(`data-dashboard-update="${datasets}"`));
    assert.ok(html.includes('data-dashboard-update-status'));
    assert.ok(html.includes('dashboard-update.js'));
  });
}

test('premium page reloads calculated skill snapshots instead of updating legacy candidates', () => {
  const html = fs.readFileSync(path.join(web, 'nasdaq-premium.html'), 'utf8');
  const script = fs.readFileSync(path.join(web, 'nasdaq-premium.js'), 'utf8');
  assert.ok(html.includes('id="btnRefresh"'));
  assert.ok(script.includes('/api/nasdaq-premium/dashboard'));
  assert.ok(!html.includes('data-dashboard-update="nasdaq_premium"'));
});

function mount({job, storedJob = null, datasets = 'nasdaq_premium'}) {
  const listeners = {};
  const button = {dataset: {dashboardUpdate: datasets}, disabled: false,
    addEventListener(name, listener) { listeners[name] = listener; }};
  const status = {hidden: true, dataset: {}, textContent: ''};
  const storage = new Map(storedJob ? [['overview-update-job', storedJob]] : []);
  const requests = [];
  const events = [];
  const context = {
    document: {querySelector(selector) {
      return selector === '[data-dashboard-update]' ? button : status;
    }},
    sessionStorage: {
      getItem(key) { return storage.get(key) || null; },
      setItem(key, value) { storage.set(key, value); },
      removeItem(key) { storage.delete(key); },
    },
    async fetch(url, options) {
      requests.push({url, options});
      return {ok: true, async json() {
        return options.method === 'POST' ? {job_id: 'job-1'} : job;
      }};
    },
    window: {dispatchEvent(event) { events.push(event.type); }},
    Event: class { constructor(type) { this.type = type; } },
    setTimeout() {}, clearTimeout() {}, encodeURIComponent,
  };
  vm.runInNewContext(source, context);
  return {button, status, listeners, storage, requests, events};
}

test('button starts the existing overview job and reloads the view after its dataset succeeds', async () => {
  const view = mount({job: {state: 'SUCCEEDED', datasets: [
    {dataset_id: 'nasdaq_premium', label: '纳指100 ETF 溢价率', state: 'PUBLISHED'},
  ]}});
  await view.listeners.click();
  assert.equal(view.requests[0].url, '/api/jobs/overview-update?scope=premium');
  assert.equal(view.requests[0].options.method, 'POST');
  assert.equal(view.requests[1].url, '/api/jobs/job-1/details');
  assert.equal(view.status.dataset.state, 'ready');
  assert.deepEqual(view.events, ['dashboard-data-updated']);
  assert.equal(view.storage.size, 0);
});

test('a partial job reports missing page data instead of success', async () => {
  const view = mount({job: {state: 'PARTIAL', datasets: [
    {dataset_id: 'industry_total_return', label: '行业全收益指数', state: 'PUBLISHED'},
    {dataset_id: 'wind_all_a', label: '万得全A', state: 'FAILED', reason_code: 'UPSTREAM_TIMEOUT'},
  ]}, datasets: 'industry_total_return,wind_all_a'});
  await view.listeners.click();
  assert.equal(view.status.dataset.state, 'warning');
  assert.match(view.status.textContent, /万得全A：未完成/);
  assert.match(view.status.textContent, /UPSTREAM_TIMEOUT/);
});

test('a partly published Wind series shows the rows actually added', async () => {
  const view = mount({job: {state: 'PARTIAL', datasets: [
    {dataset_id: 'wind_all_a', label: '万得全A', state: 'PARTIAL',
      records_added: 2, reason_code: 'UPSTREAM_TRAILING_UNAVAILABLE'},
  ]}, datasets: 'wind_all_a'});
  await view.listeners.click();
  assert.equal(view.status.dataset.state, 'warning');
  assert.match(view.status.textContent, /已更新 2 条，仍有待补日期/);
  assert.match(view.status.textContent, /Wind 尚未返回最近交易日/);
});
