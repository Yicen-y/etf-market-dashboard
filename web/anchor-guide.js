(() => {
  const infoDialog = document.getElementById('anchor-chart-info');
  const infoCopy = document.getElementById('anchor-chart-info-copy');
  const guideDialog=document.getElementById('anchor-guide-dialog');
  document.getElementById('anchor-guide-button').addEventListener('click',async()=>{try{const guide=await (await fetch('strategy-guides.json?v=20261121-windalla1')).json();const g=guide.anchor;const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));document.getElementById('anchor-guide-content').innerHTML=`<p>${esc(g.intro)}</p>${g.sections.map(section=>`<section><h3>${esc(section.title)}</h3>${section.type==='table'?`<table><thead><tr>${section.headers.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${section.rows.map(row=>`<tr>${row.map(x=>`<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</tbody></table>`:section.type==='formulas'?section.items.map(x=>`<div class="anchor-guide-formula"><div class="anchor-guide-formula-label">${esc(x.label)}</div><div>${esc(x.formula)}</div><p>${esc(x.note||'')}</p></div>`).join(''):section.type==='uses'?section.items.map(x=>`<p><b>${esc(x.number)}｜${esc(x.tag)}｜${esc(x.title)}</b><br>${esc(x.text)}</p>`).join(''):section.items?`<ul>${section.items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:`<p>${esc(section.text)}</p>`}</section>`).join('')}`;guideDialog.showModal();if(window.MathJax?.startup?.promise)await window.MathJax.startup.promise;if(window.MathJax?.typesetPromise)await window.MathJax.typesetPromise([document.getElementById('anchor-guide-content')])}catch(error){document.getElementById('anchor-guide-content').textContent=`策略说明加载失败：${error.message}`;guideDialog.showModal()}});
  const explanations = [
    '指数点位显示所选全收益指数的每日收盘点位。长期均线按上方选择的均线周期计算；上轨和下轨分别是均线加上轨偏离比例、减去下轨偏离比例。它们是观察区间的参考线，不代表估值或买卖建议。',
    '相对均线偏离率 =（指数点位 ÷ 长期均线 − 1）× 100%。正值表示指数高于均线，负值表示低于均线。虚线标出上、下轨对应的偏离阈值。',
    '90日 RSI 根据最近90个交易日的平均上涨幅度和平均下跌幅度计算，用于观察近期涨跌动能。图中的参考线是本策略的观察阈值，不应单独视为买卖信号。'
  ];
  function showChartInfo(index) {
    const windAllA = document.querySelector('.anchor-view-button.active')?.dataset.view === '881001.WI';
    infoCopy.textContent = windAllA && index === 0
      ? '万得全A显示本地 Wind MCP 881001.WI 指数点位，原始响应未自证收益口径。长期均线按所选周期计算；上轨和下轨是可调整的观察范围，不能作为买卖建议。'
      : explanations[index];
    infoDialog.showModal();
  }
  document.querySelectorAll('[data-anchor-help]').forEach(button => button.addEventListener('click', () => showChartInfo(Number(button.dataset.anchorHelp))));

})();