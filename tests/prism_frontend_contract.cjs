const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');
const definition = source.match(/^function buildConfiguredPrismRows\(\)\{[^\n]+\}/m);
if (!definition) throw Error('buildConfiguredPrismRows definition missing');
const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const result = {};
for (const strategy of payload.strategies) {
  const context = {
    indexDataset: {
      strategies: payload.strategies,
      strategyMetrics: payload.strategyMetrics,
      records: payload.rawRecords,
      latestTradeDate: payload.endDate,
      strategyInputStatus: {}
    },
    window: { activeDashboard: strategy.id },
    benchmark: { value: payload.benchmarkDate },
    resolveBenchmarkDate: (selected, rows) => {
      const found = rows.filter(row => row.tradeDate <= selected).at(-1);
      if (!found) throw Error('no benchmark date');
      return found.tradeDate;
    },
    prismDisplayRows: rows => rows.filter(row => row.tradeDate <= payload.endDate),
    indexLabel: code => code,
    calculateConfiguredRows: () => { throw Error('frontend recalculation is forbidden'); }
  };
  const build = vm.runInNewContext(`(${definition[0]})`, context);
  try {
    result[strategy.id] = build();
  } catch (error) {
    result[strategy.id] = { error: String(error.message) };
  }
}
process.stdout.write(JSON.stringify(result));
