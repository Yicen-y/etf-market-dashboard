const assert=require('node:assert/strict'),{build,valid}=require('../web/flow-model.js');
const row=(d,c,v,status='PASS')=>({trade_date:d,etf_code:c,net_flow_yi:v,status});
const rows=[row('1','a',0),row('1','b',2),row('2','a',1),row('2','b',null),row('3','a',3),row('3','b',4)];
const m=build(rows,['a','b'],['1','2','3']);assert.deepEqual(m.daily,[2,null,7]);assert.deepEqual(m.cumulative,[2,null,null]);assert.deepEqual(m.per.a,[0,1,4]);assert.deepEqual(m.per.b,[2,null,null]);assert(valid(rows[0]));assert(!valid(row('1','a',2,'WARNING')));assert(!valid(row('1','a',null)));
const fresh=build(rows,['a','b'],['3']);assert.equal(fresh.cumulative[0],7);assert.equal(fresh.per.a[0]+fresh.per.b[0],7);console.log('PASS: zero, status, gap stopping, independent ETF accumulation, rebase and full precision sum');
const complete=build([row('1','a',.123456789),row('1','b',-.023456789),row('2','a',2),row('2','b',-1)],['a','b'],['1','2']);assert(Math.abs(complete.cumulative[1]-complete.per.a[1]-complete.per.b[1])<1e-12);const rebased=build(rows,['a'],['2','3']);assert.deepEqual(rebased.per.a,[1,4]);assert.equal(require('../web/flow-model.js').summary([],['a']).total,null);

// The first historical observation establishes a zero cumulative base, not a
// fabricated daily flow. It must not poison every subsequent cumulative value.
const base=(d,c)=>({...row(d,c,null,'BLOCKED'),shares_adj_wan:10000,nav_adj:4,delta_shares_wan:null,cum_flow_yi:0});
const baselineRows=[base('1','a'),base('1','b'),row('2','a',1),row('2','b',2),row('3','a',3),row('3','b',4)];
const based=build(baselineRows,['a','b'],['1','2','3']);
assert.deepEqual(based.daily,[null,3,7]);
assert.deepEqual(based.cumulative,[0,3,10], 'historical baseline must allow later valid flows to accumulate');
assert.deepEqual(based.per.a,[0,1,4]);
assert.deepEqual(based.per.b,[0,2,6]);
assert.deepEqual(based.baselineCodes,['a','b']);
assert(!valid(baselineRows[0]), 'a cumulative base is never a valid daily flow');
assert.deepEqual(build(baselineRows,['a','b'],['2','3']).cumulative,[3,10]);

const laterHistory=build([base('1','a'),row('2','a',2),base('2','b'),row('3','a',3),row('3','b',4)],['a','b'],['1','2','3']);
assert.equal(laterHistory.baselineDate,'2');
assert.deepEqual(laterHistory.daily,[null,null,7]);
assert.deepEqual(laterHistory.cumulative,[null,0,7]);
assert.deepEqual(laterHistory.per.a,[null,0,3]);
assert.deepEqual(laterHistory.per.b,[null,0,4]);
const unsafeCommonBase=build([base('1','a'),base('2','a'),base('2','b'),row('3','a',3),row('3','b',4)],['a','b'],['1','2','3']);
assert.equal(unsafeCommonBase.baselineDate,null,'a blocked noninitial row cannot become a new common baseline');
assert.deepEqual(unsafeCommonBase.cumulative,[null,null,null]);

// An actual gap, even one that resembles a zero base, still stops accumulation.
const gapRows=[...baselineRows,base('4','b'),row('4','a',1),row('5','a',1),row('5','b',2)];
const gap=build(gapRows,['a','b'],['1','2','3','4','5']);
assert.deepEqual(gap.cumulative,[0,3,10,null,null]);
assert.deepEqual(gap.per.a,[0,1,4,5,6]);
assert.deepEqual(gap.per.b,[0,2,6,null,null]);
for(const change of [{nav_adj:null},{shares_adj_wan:null},{cum_flow_yi:null},{status:'WARNING'},{delta_shares_wan:2}]){
  const invalidBase=build([{...base('1','a'),...change},row('2','a',1)],['a'],['1','2']);
  assert.deepEqual(invalidBase.cumulative,[null,null],JSON.stringify(change));
}
console.log('PASS: explicit historical baseline, daily nulls, interval rebasing and strict real-gap handling');
