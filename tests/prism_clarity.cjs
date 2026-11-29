const {chromium} = require('playwright');
const assert = require('node:assert/strict');

const baseUrl = process.env.ETF_TEST_URL || 'http://127.0.0.1:8001';

async function checkClarity(page) {
  await page.waitForFunction(() => [...document.querySelectorAll('.pw-charts .chart')].every(node => {
    const chart = echarts.getInstanceByDom(node);
    return chart?.getOption().legend[0].textStyle.fontSize >= 12 && Math.abs(chart.getWidth() - node.clientWidth) < 2;
  }));
  const charts = await page.locator('.pw-charts .chart').evaluateAll(nodes => nodes.map(node => {
    const option = echarts.getInstanceByDom(node).getOption();
    const canvas = [...node.querySelectorAll('canvas')];
    const svg = node.querySelector('svg');
    const style = getComputedStyle(node);
    return {
      id: node.id,
      hasDrawing: Boolean(svg || canvas.length),
      rasterIsSharp: canvas.every(layer => layer.width / layer.getBoundingClientRect().width >= devicePixelRatio - .02),
      vectorFits: !svg || Math.abs(svg.getBoundingClientRect().width - node.getBoundingClientRect().width) < 2,
      filter: style.filter,
      opacity: style.opacity,
      axisFont: option.xAxis[0].axisLabel.fontSize,
      shaded: option.series.some(series => series.type !== 'line' || series.markArea?.data?.length || series.areaStyle?.opacity > 0),
      data: option.series.map(series => [series.name, series.data.length, series.data[0], series.data.at(-1)]),
    };
  }));
  assert.equal(charts.length, 3);
  for (const chart of charts) {
    assert(chart.hasDrawing && chart.rasterIsSharp && chart.vectorFits, JSON.stringify(chart));
    assert.equal(chart.filter, 'none');
    assert.equal(chart.opacity, '1');
    assert(chart.axisFont >= 12);
    assert.equal(chart.shaded, false, `${chart.id} has a filled overlay`);
  }
  return charts.map(chart => chart.data);
}

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}, deviceScaleFactor: 1});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const cdp = await page.context().newCDPSession(page);
    for (const route of ['industry-rotation.html', 'index.html?strategy=prism', 'index.html?strategy=dividend-hs300']) {
      await cdp.send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
      await page.goto(`${baseUrl}/web/${route}`, {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('.pw-headline');
      const originalData = await checkClarity(page);
      // Change pixel density after initialization, reproducing the former blurred-canvas bug.
      for (const density of [1.25, 1.5, 2]) {
        await cdp.send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: density, mobile: false});
        await page.evaluate(() => window.dispatchEvent(new Event('resize')));
        assert.deepEqual(await checkClarity(page), originalData);
      }
      const plot = page.locator('.pw-charts .chart').first();
      await plot.scrollIntoViewIfNeeded();
      const target = await plot.evaluate(node => {
        const chart = echarts.getInstanceByDom(node);
        const dates = chart.getOption().xAxis[0].data;
        const index = Math.floor(dates.length / 2);
        const rect = node.getBoundingClientRect();
        return {x: rect.left + chart.convertToPixel({xAxisIndex: 0}, index), y: rect.top + node.clientHeight / 2,
          date: String(dates[index]).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3')};
      });
      await page.mouse.click(target.x, target.y);
      await page.waitForFunction(date => document.querySelector('.pw-slider-date').textContent === date, target.date);
      await page.locator('.pw-slider button').click();
      await page.locator('.pw-cumulative summary').click();
      await page.waitForFunction(() => {
        const node = document.querySelector('.pw-cumulative .chart');
        const chart = echarts.getInstanceByDom(node);
        return chart && Math.abs(chart.getWidth() - node.clientWidth) < 2;
      });
      await cdp.send('Emulation.setDeviceMetricsOverride', {width: 390, height: 1000, deviceScaleFactor: 2, mobile: false});
      await page.evaluate(() => window.dispatchEvent(new Event('resize')));
      await checkClarity(page);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      console.log(`PASS ${route}: clarity at changed pixel densities, unshaded plots, curve selection, cumulative chart and mobile layout`);
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
