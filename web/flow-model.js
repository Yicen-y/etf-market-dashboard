/* Pure display aggregation. Only PASS + finite net_flow_yi is an effective flow. */
(function(root){
 const valid=r=>r?.status==='PASS'&&typeof r.net_flow_yi==='number'&&Number.isFinite(r.net_flow_yi);
 const finite=v=>typeof v==='number'&&Number.isFinite(v);
 // The API explicitly marks its first historical observation as a zero
 // cumulative base. Its daily flow remains unavailable without a previous day.
 const historicalBase=r=>r?.status==='BLOCKED'&&r.cum_flow_yi===0&&r.net_flow_yi===null&&r.delta_shares_wan===null&&finite(r.shares_adj_wan)&&r.shares_adj_wan>=0&&finite(r.nav_adj)&&r.nav_adj>0;
 function summary(rows,codes){const byCode=new Map(rows.map(r=>[r.etf_code,r])),effective=codes.map(c=>byCode.get(c)).filter(valid),subtotal=effective.reduce((s,r)=>s+r.net_flow_yi,0),complete=codes.length>0&&effective.length===codes.length;return{total:complete?subtotal:null,knownSubtotal:!complete&&effective.length?subtotal:null,validCount:effective.length,status:complete?'PASS':'INCOMPLETE'};}
 function availability(rows,codes,day,sources={}){
  const result=Object.fromEntries(codes.map(code=>[code,{state:'MISSING_RECORD',latestAvailableDate:null,latestShareDate:sources[code]?.latestShareDate||null,latestNavDate:sources[code]?.latestNavDate||null}]));
  const current={};
  for(const row of rows){
   const item=result[row.etf_code];if(!item)continue;
   if(row.trade_date===day)current[row.etf_code]=row;
   if(row.trade_date<=day&&valid(row)&&(!item.latestAvailableDate||row.trade_date>item.latestAvailableDate))item.latestAvailableDate=row.trade_date;
  }
  for(const code of codes){const item=result[code],row=current[code];
   if(valid(row))item.state='CURRENT';
   else if((row&&!finite(row.shares_adj_wan))||(item.latestShareDate&&item.latestShareDate<day))item.state='SHARES_PENDING';
   else if((row&&!finite(row.nav_adj))||(item.latestNavDate&&item.latestNavDate<day&&item.latestShareDate>=day))item.state='NAV_PENDING';
   else if(row)item.state='CALCULATION_UNAVAILABLE';
  }
  return result;
 }
 function build(rows,codes,days){
  const lookup=new Map(rows.map(r=>[r.trade_date+'|'+r.etf_code,r]));
  const firstDates=new Map();
  for(const r of rows)if(!firstDates.has(r.etf_code)||r.trade_date<firstDates.get(r.etf_code))firstDates.set(r.etf_code,r.trade_date);
  const commonStart=codes.length&&codes.every(c=>firstDates.has(c))?codes.map(c=>firstDates.get(c)).sort().at(-1):null;
  const baselineCodes=codes.filter(c=>firstDates.get(c)===commonStart&&historicalBase(lookup.get(commonStart+'|'+c)));
  // A later-listed ETF sets the common base for the selected combination.
  // Dates before that base remain unavailable; no member is filled with zero.
  const baselineDate=baselineCodes.length&&days.includes(commonStart)&&codes.every(c=>valid(lookup.get(commonStart+'|'+c))||baselineCodes.includes(c))?commonStart:null;
  const per=Object.fromEntries(codes.map(c=>[c,[]])),daily=[],cumulative=[];let sum=0,complete=true;
  const sums=Object.fromEntries(codes.map(c=>[c,0])),alive=Object.fromEntries(codes.map(c=>[c,true]));
  for(const day of days){
   let total=0,count=0;
   for(const code of codes){
    const r=lookup.get(day+'|'+code),effective=valid(r);
    if(effective){total+=r.net_flow_yi;count++;}
    if(baselineDate&&day<=baselineDate){per[code].push(day===baselineDate?0:null);continue;}
    if(!effective)alive[code]=false;
    if(alive[code]&&effective)sums[code]+=r.net_flow_yi;
    per[code].push(alive[code]?sums[code]:null);
   }
   daily.push(count===codes.length&&count?total:null);
   if(baselineDate&&day<=baselineDate){cumulative.push(day===baselineDate?0:null);continue;}
   if(count!==codes.length)complete=false;
   if(complete)sum+=total;
   cumulative.push(complete?sum:null);
  }
  return{lookup,per,daily,cumulative,baselineCodes:baselineDate?baselineCodes:[],baselineDate};
 }
 const api={valid,build,summary,availability};if(typeof module!=='undefined')module.exports=api;else root.FlowModel=api;
})(typeof window!=='undefined'?window:globalThis);
