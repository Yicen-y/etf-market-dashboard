const assert=require('node:assert/strict'),{availability}=require('../web/flow-model.js');
const rows=[{etf_code:'159919.SZ',trade_date:'2026-11-26',net_flow_yi:0,status:'PASS',shares_adj_wan:100,nav_adj:4}];
const sources={'159919.SZ':{latestShareDate:'2026-11-26',latestNavDate:'2026-11-27'}};
assert.equal(availability(rows,['159919.SZ'],'2026-11-27',sources)['159919.SZ'].state,'SHARES_PENDING');
assert.equal(availability(rows,['159919.SZ'],'2026-11-27',sources)['159919.SZ'].latestAvailableDate,'2026-11-26');
assert.equal(availability(rows,['159919.SZ'],'2026-11-26',sources)['159919.SZ'].state,'CURRENT');
const missingNav=[...rows,{etf_code:'159919.SZ',trade_date:'2026-11-27',shares_adj_wan:110,nav_adj:null,net_flow_yi:null,status:'BLOCKED'}];
assert.equal(availability(missingNav,['159919.SZ'],'2026-11-27',{})['159919.SZ'].state,'NAV_PENDING');
// An interior hole is not a latest-disclosure delay, and a future value is not carried backward.
assert.equal(availability(rows,['159919.SZ'],'2026-11-25',sources)['159919.SZ'].state,'MISSING_RECORD');
assert.equal(availability(rows,['159919.SZ'],'2026-11-25',sources)['159919.SZ'].latestAvailableDate,null);
assert.equal(rows[0].net_flow_yi,0);
console.log('PASS: share delay, NAV delay, interior gap, no forward/backward filling, valid zero');
