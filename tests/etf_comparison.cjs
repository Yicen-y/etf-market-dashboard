const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('web/app.js', 'utf8');
const start = source.indexOf('function buildSeries(');
const end = source.indexOf('\nfunction line(', start);
const build = vm.runInNewContext(`(${source.slice(start, end)})`, {
  PRODUCTS: {'512530': {}, '562310': {}, '510330': {}},
  isoToKey: value => value.replaceAll('-', ''),
  resolveBenchmarkDate: (selected, rows) => rows.filter(row => row.tradeDate <= selected.replaceAll('-', '')).at(-1).tradeDate,
  keyToIso: value => `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6)}`
});
const row = (tradeDate, a, b, c) => ({tradeDate, prices: {'512530': a, '562310': b, '510330': c}});
const records = [
  row('20200102', 2, null, 4), row('20200103', 2.2, null, 4.4),
  row('20220909', 3, 5, 6), row('20220912', 3.3, 5.5, 6.6),
  row('20220913', 3.6, null, 7.2), row('20220914', 3.9, 6.5, 7.8)
];
const result = (rows, start, end, mode) => JSON.parse(JSON.stringify(build(rows, start, end, mode)));
const original = JSON.stringify(records);
let view = result(records, '2020-01-02', '2022-09-14');
assert.equal(view.actual, '20220909');
assert.equal(view.end, '20220914');
assert.deepEqual(view.limitingCodes, ['562310']);
assert.equal(view.aligned, true);
assert.equal(view.rows.find(item => item.tradeDate === '20220913').returns['562310'], null);
assert.equal(view.rows.find(item => item.tradeDate === '20220913').difference, null);
assert.equal(view.rows[0].portfolio5050, 0);
assert(Math.abs(view.returns['562310'] - .3) < 1e-12);
assert.equal(JSON.stringify(records), original);

view = result(records, '2022-09-13', '2022-09-14');
assert.equal(view.actual, '20220912');
view = result(records, '2020-01-02', '2022-09-13');
assert.equal(view.end, '20220912');
assert.throws(() => build(records, '2020-01-02', '2021-12-31'), /2022-09-09/);
assert.throws(() => build(records, '2022-09-14', '2022-09-09'), /结束日期/);

view = result(records, '2020-01-02', '2022-09-14', 'individual');
assert.equal(view.aligned, false);
assert.equal(view.coverage['512530'].baseDate, '20200102');
assert.equal(view.coverage['562310'].baseDate, '20220909');
assert.equal(view.coverage['510330'].baseDate, '20200102');
assert.equal(view.rows[0].returns['562310'], null);
assert(view.rows.every(item => item.difference === null && item.portfolio5050 === null));
assert(Math.abs(view.returns['512530'] - .95) < 1e-12);
assert(Math.abs(view.returns['562310'] - .3) < 1e-12);
view = result(records, '2020-01-02', '2020-01-03', 'individual');
assert.equal(view.coverage['562310'].baseDate, null);
assert.equal(view.returns['562310'], null);
assert(Math.abs(view.returns['512530'] - .1) < 1e-12);
view = result(records, '2022-09-09', '2022-09-13', 'individual');
assert.equal(view.coverage['562310'].endDate, '20220912');
assert.equal(view.aligned, false);
assert(Math.abs(view.returns['562310'] - .1) < 1e-12);
assert(view.rows.every(item => item.difference === null && item.portfolio5050 === null));

const invalid = [row('20200102', 1, 0, 1), row('20200103', 2, -1, 2),
  row('20200106', 3, Infinity, 3), row('20200107', 4, 4, 4)];
assert.equal(result(invalid, '2020-01-01', '2020-01-07').actual, '20200107');
assert.equal(result([...records].reverse(), '2020-01-02', '2022-09-14').actual, '20220909');
assert.throws(() => build([], '2020-01-02', '2022-09-14'), /有效价格/);
assert.throws(() => build(records.slice(0, 2), '2020-01-02', '2022-09-14'), /共同有效价格/);
assert.throws(() => build(records, '', '2022-09-14'), /日期/);
console.log('PASS common dates, individual histories, missing/invalid prices, endpoints, empty ranges and input preservation');
