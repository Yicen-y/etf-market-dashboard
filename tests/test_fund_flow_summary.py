"""Daily fund-flow totals must respect the selected ETF universe."""

import json
from pathlib import Path
import re
import subprocess

import pytest


@pytest.mark.parametrize("rows, expected", [
    ([{"etf_code": "A", "status": "PASS", "net_flow_yi": 2},
      {"etf_code": "B", "status": "PASS", "net_flow_yi": -1}],
     {"total": 1, "knownSubtotal": None, "validCount": 2, "status": "PASS"}),
    ([{"etf_code": "A", "status": "PASS", "net_flow_yi": 2}],
     {"total": None, "knownSubtotal": 2, "validCount": 1, "status": "INCOMPLETE"}),
    ([{"etf_code": "A", "status": "PASS", "net_flow_yi": 2},
      {"etf_code": "B", "status": "BLOCKED", "net_flow_yi": 8}],
     {"total": None, "knownSubtotal": 2, "validCount": 1, "status": "INCOMPLETE"}),
    ([{"etf_code": "A", "status": "PASS", "net_flow_yi": None},
      {"etf_code": "B", "status": "PASS", "net_flow_yi": 1}],
     {"total": None, "knownSubtotal": 1, "validCount": 1, "status": "INCOMPLETE"}),
    ([], {"total": None, "knownSubtotal": None, "validCount": 0, "status": "INCOMPLETE"}),
])
def test_daily_total_requires_every_selected_etf(rows, expected):
    harness = "const {summary}=require('./web/flow-model.js');" + f"\nconsole.log(JSON.stringify(summary({json.dumps(rows)}, ['A','B'])));"
    result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == expected


def test_incomplete_total_is_labelled_as_subtotal_in_page():
    script = Path("web/fund-flow.js").read_text(encoding="utf-8")
    assert '已知成员小计' in script
    assert "flowSummary.total" in script
    assert "flowSummary.knownSubtotal" in script
