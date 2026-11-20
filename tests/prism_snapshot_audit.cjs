const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');
const definition = source.match(/^function buildConfiguredPrismRows\(\)\{[^\n]+\}/m);
if (!definition) throw Error('configured prism builder missing');
const snapshot = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const fields = ['ratio', 'ratioMa242', 'ratioUpper242', 'ratioLower242',
  'return40Spread', 'return40Ma242', 'rsi14', 'rsiMa242'];
const summary = [];
for (const strategy of snapshot.strategies) {
  const published = snapshot.strategyMetrics[strategy.id];
  const context = {
    indexDataset: snapshot, window: { activeDashboard: strategy.id },
    benchmark: { value: published[0].tradeDate },
    resolveBenchmarkDate: (selected) => selected,
    prismDisplayRows: rows => rows.filter(row => row.tradeDate <= snapshot.latestTradeDate),
    indexLabel: code => code,
    calculateConfiguredRows: () => { throw Error('frontend recalculation forbidden'); }
  };
  const build = vm.runInNewContext(`(${definition[0]})`, context);
  const displayed = build().rows;
  if (displayed.length !== published.length) throw Error(`${strategy.id}: row count mismatch`);
  let checked = 0;
  for (let index = 0; index < published.length; index++) {
    const left = displayed[index], right = published[index];
    if (left.tradeDate !== right.tradeDate) throw Error(`${strategy.id}: date mismatch`);
    for (const field of fields) {
      if ((left[field] == null) !== (right[field] == null)) {
        throw Error(`${strategy.id}: null mismatch ${field} ${right.tradeDate}`);
      }
      if (right[field] != null && Math.abs(left[field] - right[field]) > 1e-10) {
        throw Error(`${strategy.id}: value mismatch ${field} ${right.tradeDate}`);
      }
      checked++;
    }
  }
  const first = Object.fromEntries(fields.map(field => [field,
    published.find(row => row[field] != null)?.tradeDate || null]));
  summary.push({ id: strategy.id, rows: published.length, checked,
    first_date: published[0].tradeDate, last_date: published.at(-1).tradeDate,
    first_valid: first });
}
process.stdout.write(JSON.stringify(summary));
