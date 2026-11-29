from pathlib import Path
import json
import subprocess

from fastapi.testclient import TestClient

from server import app


def test_fund_flow_page_has_historical_views_and_member_tracks():
    html = (Path("web") / "fund-flow.html").read_text(encoding="utf-8")
    assert "history-chart" in html
    assert "detail-flow" in html
    assert "detail-shares" in html
    for mode in ("daily", "cumulative", "members", "atlas"):
        assert f'data-mode="{mode}"' in html
    assert "估算净申赎" in html
    assert "data-dashboard-navigation" in html
    assert 'src="navigation.js' in html
    navigation = (Path("web") / "navigation.js").read_text(encoding="utf-8")
    assert 'data-sidebar-toggle="rotation-items"' in navigation
    assert 'data-sidebar-toggle="dividend-items"' in navigation
    assert "fund-flow-link" in navigation
    assert 'id="preset"' in html
    assert "估算净申赎" in html
    assert "返回ETF看板" not in html
    assert "fund-flow.js?v=" in html
    assert "A股ETF看板 · P0" not in html


def test_daily_flow_uses_complete_portfolio_signed_values():
    harness = """
const {build}=require('./web/flow-model.js');
const row=(d,c,v,status='PASS')=>({trade_date:d,etf_code:c,net_flow_yi:v,status});
const rows=[row('1','a',2),row('1','b',-3),row('2','a',4),row('2','b',1),row('3','a',0),row('3','b',0),row('4','a',2)];
console.log(JSON.stringify(build(rows,['a','b'],['1','2','3','4']).daily));
"""
    result = subprocess.run(['node','-e',harness],capture_output=True,text=True,check=True)
    assert json.loads(result.stdout)==[-1,5,0,None]


def test_workflow_uses_explicitly_simulated_sample():
    sample = Path("data/samples/fund_flow_demo.csv").read_text(encoding="utf-8")
    assert "SIMULATED ONLY" in sample


def test_server_has_fund_flow_routes():
    paths = {route.path for route in app.routes}
    assert "/api/fund-flow/health" in paths
    assert "/api/fund-flow/sync" in paths
