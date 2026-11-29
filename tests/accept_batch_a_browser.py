"""Read-only browser acceptance for all configured prisms on a snapshot copy."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("ratio", "ratioMa242", "ratioUpper242", "ratioLower242",
          "return40Spread", "return40Ma242", "rsi14", "rsiMa242")


def copy_snapshot(target: Path) -> dict:
    source = ROOT / "data"
    manifest = json.loads((source / "current_manifest.json").read_text(encoding="utf-8"))
    (target / "current_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for relative in manifest["files"].values():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, destination)
    with sqlite3.connect((source / "etf_market.db").as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(target / "etf_market.db") as copy:
            original.backup(copy)
    return manifest


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="etf-batch-a-browser-") as directory:
        target = Path(directory)
        manifest = copy_snapshot(target)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env={**os.environ, "ETF_DATA_DIR": str(target), "PYTHONDONTWRITEBYTECODE": "1"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        try:
            for _ in range(150):
                try:
                    urlopen(base + "/api/live", timeout=1).close()
                    break
                except OSError:
                    if process.poll() is not None:
                        raise RuntimeError("isolated API exited")
                    time.sleep(.1)
            else:
                raise RuntimeError("isolated API did not start")
            with sync_playwright() as playwright:
                chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
                browser = playwright.chromium.launch(executable_path=str(chrome) if chrome.exists() else None,
                                                     headless=True)
                index = json.loads((target / manifest["files"]["index"]).read_text(encoding="utf-8"))
                findings = []
                for strategy in index["strategies"]:
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"{base}/web/index.html?strategy={strategy['id']}", wait_until="domcontentloaded")
                    page.wait_for_function("arg => prismInteraction.rows.length>0 && window.activeDashboard===arg",
                                           arg=strategy["id"], timeout=45000)
                    observed = page.evaluate("""() => ({
                      rows: prismInteraction.rows,
                      dates: prismInteraction.dates,
                      chartDates: [charts.prismMain,charts.ratio,charts.spread,charts.rsi]
                        .map(chart=>chart.getOption().xAxis[0].data)
                    })""")
                    published = index["strategyMetrics"][strategy["id"]]
                    assert len(observed["rows"]) == len(published), strategy["id"]
                    assert observed["dates"] == [row["tradeDate"] for row in published]
                    assert all(dates == observed["dates"] for dates in observed["chartDates"])
                    for actual, expected in zip(observed["rows"], published):
                        for field in FIELDS:
                            assert (actual.get(field) is None) == (expected.get(field) is None)
                            if expected.get(field) is not None:
                                assert abs(actual[field] - expected[field]) <= 1e-10
                    page.locator('[data-prism-range="6m"]').click()
                    assert page.evaluate("prismInteraction.rangeKey") == "6m"
                    assert page.evaluate("prismInteraction.viewStart") > 0
                    cutoff = published[len(published) // 2]["tradeDate"]
                    page.locator("#end-date").fill(f"{cutoff[:4]}-{cutoff[4:6]}-{cutoff[6:]}")
                    page.locator("#end-date").dispatch_event("change")
                    page.wait_for_function("arg => prismInteraction.dates.at(-1)===arg", arg=cutoff)
                    if strategy["id"] == index["strategies"][0]["id"]:
                        page.locator('[data-strategy="growth-value-300"]').click()
                        page.wait_for_function("window.activeDashboard==='growth-value-300' && "
                                               "prismInteraction.rows.length>0")
                        switched = page.evaluate("prismInteraction.rows.map(row=>row.tradeDate)")
                        expected_switch = [row["tradeDate"] for row in
                                           index["strategyMetrics"]["growth-value-300"]
                                           if row["tradeDate"] <= cutoff]
                        assert switched == expected_switch
                    assert not errors, (strategy["id"], errors)
                    findings.append({"strategy": strategy["id"], "rows": len(published),
                                     "first": published[0]["tradeDate"], "last": published[-1]["tradeDate"]})
                    page.close()
                browser.close()
                print(json.dumps({"snapshot_id": manifest["snapshot_id"], "strategies": findings,
                                  "checked_fields": sum(row["rows"] for row in findings) * len(FIELDS)},
                                 ensure_ascii=False))
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
