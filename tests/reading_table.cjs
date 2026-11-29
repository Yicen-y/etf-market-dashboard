const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const workbench = path.join(__dirname, '../web/workbench-ui.js');
const makeRows = size => Array.from({ length: size }, (_, i) => {
  const id = i + 1;
  return `<tr><td>记录 ${id}</td><td>${size - i}%</td><td>${id % 2 ? '待核验' : '可用'}</td></tr>`;
}).join('');

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('http://reading-table.test/', route => route.fulfill({
      contentType: 'text/html',
      body: `<html lang="zh-CN"><meta charset="utf-8"><main>
        <div id="records-region"><table data-ui-table="研究记录" data-ui-disclosure="交易日明细" data-ui-page-size="20">
          <thead><tr><th>交易日</th><th data-ui-type="number">收益</th><th data-ui-status="true">核验</th></tr></thead>
          <tbody id="records-body">${makeRows(110)}</tbody>
        </table></div>
        <div id="plain-region"><table data-ui-table="摘要"><thead><tr><th>策略</th></tr></thead><tbody><tr><td>组合</td></tr></tbody></table></div>
      </main></html>`,
    }));
    await page.goto('http://reading-table.test/');
    await page.addScriptTag({ path: workbench });

    const records = page.locator('.ui-records');
    assert.equal(await records.count(), 1, 'only the marked table becomes a disclosure');
    assert.equal(await records.getAttribute('open'), null);
    assert.equal(await records.locator('.ui-data-tools').isVisible(), false);
    assert.equal(await records.locator('#records-region').isVisible(), false);
    assert.equal(await records.locator('.ui-table-pagination').isVisible(), false);
    assert.equal(await page.locator('#plain-region').isVisible(), true);
    await records.locator(':scope > summary').click();
    const shown = () => records.locator('tbody tr:not([hidden]) td:first-child').allTextContents();
    const pagination = records.locator('.ui-table-pagination');
    const prev = pagination.getByRole('button', { name: '上一页' });
    const next = pagination.getByRole('button', { name: '下一页' });
    const tools = records.locator('.ui-data-tools');
    const search = tools.getByRole('searchbox');
    assert.equal((await shown()).length, 20);
    assert.equal((await shown())[0], '记录 1');
    assert.equal(await prev.isDisabled(), true);
    assert.match(await records.locator('.ui-records-count').textContent(), /110/);
    await next.click();
    assert.equal((await shown())[0], '记录 21');
    assert.equal(await records.locator('tbody tr').count(), 110);
    await prev.click();
    assert.equal((await shown())[0], '记录 1');
    await next.click();

    await search.fill('记录 79');
    assert.deepEqual(await shown(), ['记录 79']);
    assert.equal(await prev.isDisabled(), true);
    await search.fill('不存在的记录');
    assert.equal(await records.locator('.ui-filter-empty').isVisible(), true);
    await records.locator('.ui-filter-empty').getByRole('button', { name: '清除本表筛选' }).click();
    assert.equal((await shown())[0], '记录 1');

    await next.click();
    await tools.getByRole('combobox', { name: '本表状态' }).selectOption('可用');
    assert.equal((await shown())[0], '记录 2');
    assert.equal(await prev.isDisabled(), true);
    await tools.getByRole('button', { name: '清除本表筛选' }).click();
    await next.click();
    await records.getByRole('button', { name: '按收益排序' }).click();
    assert.equal((await shown())[0], '记录 110');
    assert.equal(await prev.isDisabled(), true);
    await records.locator('tbody tr').first().locator('td').last().evaluate(cell => { cell.textContent = '新状态'; });
    await tools.getByRole('button', { name: '清除本表筛选' }).click();
    assert.equal((await shown())[0], '记录 1');
    await records.getByRole('button', { name: '按收益排序' }).click();

    await tools.locator('summary').click();
    await tools.getByRole('checkbox', { name: '收益' }).uncheck();
    assert.equal(await records.locator('thead th').nth(1).isVisible(), false);
    await page.keyboard.press('Escape');
    await next.click();
    await page.locator('#records-body').evaluate((body, html) => { body.innerHTML = html; }, makeRows(3));
    assert.deepEqual(await shown(), ['记录 3', '记录 2', '记录 1']);
    assert.equal(await records.count(), 1);
    assert.equal(await records.locator('.ui-data-tools').count(), 1);
    assert.equal(await records.locator('.ui-table-pagination').count(), 1);
    assert.equal(await records.locator('thead th').nth(1).isVisible(), false);
    assert.equal(await prev.isDisabled(), true);
    assert.equal(await next.isDisabled(), true);
    await tools.getByRole('button', { name: '清除本表筛选' }).click();
    assert.deepEqual(await shown(), ['记录 1', '记录 2', '记录 3']);

    await page.locator('#records-body').evaluate((body, html) => { body.innerHTML = html; }, makeRows(110));
    const size = pagination.getByRole('combobox', { name: '每页显示' });
    assert.deepEqual(await size.locator('option').allTextContents(), ['20', '50', '100', '全部']);
    await size.selectOption({ label: '50' });
    assert.equal((await shown()).length, 50);
    await size.selectOption({ label: '100' });
    assert.equal((await shown()).length, 100);
    await size.selectOption({ label: '全部' });
    assert.equal((await shown()).length, 110);
    assert.equal(await next.isDisabled(), true);

    await page.reload();
    await page.addScriptTag({ path: workbench });
    assert.equal(await records.getAttribute('open'), null);
    await records.locator(':scope > summary').click();
    assert.equal((await shown()).length, 20);
    assert.equal(await records.locator('thead th').nth(1).isVisible(), false);
    assert.deepEqual(errors, []);
    console.log('Reading table disclosure, full-result filters and sort, pagination and refreshed data passed');
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
