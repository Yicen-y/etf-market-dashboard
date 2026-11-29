from datetime import datetime
from zoneinfo import ZoneInfo
import sqlite3

from .daily_verified import _complete_day_cutoff
from .data_center import _expected_mainland_date
from .industry_total_return_sync import INDICES
from .snapshot import read_manifest, read_dataset
from .config import PRODUCTS, INDEXES
from .fund_flow.config import ETF_UNIVERSE
from .fund_flow.services.flows import CALC_VERSION

SCOPES = {
    "rotation": {"industry_total_return", "wind_all_a"},
    "premium": {"nasdaq_premium"},
    "anchor": {"index_prices", "nikkei225_anchor", "wind_all_a"},
    "strength": {"industry_strength"},
    "market": {"index_prices", "etf_prices"},
    "indices": {"index_prices"},
}
SCOPES["overview"] = set.union(*SCOPES.values()) | {"etf_shares_flow"}


def target_date(root):
    return _expected_mainland_date(root) or _complete_day_cutoff(datetime.now(ZoneInfo("Asia/Shanghai")))


def verified_flow_codes(database, day):
    if not database.is_file():
        return set()
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        try:
            rows = db.execute("""SELECT etf_code FROM fund_flow_etf_daily_metrics
                WHERE trade_date=? AND calc_version=? AND status='PASS'""", (day, CALC_VERSION))
            ready = {r[0] for r in rows}
            # SZSE's T-evening size is provisional until its T+1 morning
            # revision. No final-publication marker exists in this adapter;
            # retain the short overlap fetch instead of treating PASS (or a
            # midnight fetch timestamp) as evidence that revisions are done.
            return {code for code in ready if not code.endswith('.SZ')}
        except sqlite3.OperationalError:
            return set()


def current_inputs(database, root, target, selected):
    """Only reuse the most recent outcome and the currently effective data."""
    fresh = {}
    sw = set()
    iso = f"{target[:4]}-{target[4:6]}-{target[6:]}"
    if not database.is_file():
        return fresh, sw
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        def codes(sql, day):
            try:
                return {r[0] for r in db.execute(sql, (day,))}
            except sqlite3.OperationalError:
                return set()
        if "industry_strength" in selected:
            sw = codes("SELECT index_code FROM sw2021_admitted_daily WHERE trade_date=?", iso)
        if not (root / "jobs.db").is_file():
            return fresh, sw
        with sqlite3.connect((root / "jobs.db").resolve().as_uri() + "?mode=ro", uri=True) as jobs:
            jobs.row_factory = sqlite3.Row
            for key in selected:
                try:
                    row = jobs.execute("SELECT * FROM job_dataset_results WHERE dataset_id=? ORDER BY recorded_at DESC,rowid DESC LIMIT 1", (key,)).fetchone()
                except sqlite3.OperationalError:
                    break
                if not row or row["state"] not in {"PUBLISHED","UPDATED","NO_NEW_ROWS"} or row["verification_status"] != "PASS" or (row["latest_date"] or "").replace("-","") != target:
                    continue
                if key in {"etf_prices","index_prices"}:
                    try:
                        manifest = read_manifest(root)
                        if (manifest["snapshot_id"] != row["version"] or manifest.get("status") != "published"
                            or manifest.get("quality_gate_report", {}).get(key.split("_")[0]+"_gate") != "PASS"):
                            continue
                        kind = key.split("_")[0]
                        payload = read_dataset(root, manifest, kind)
                        latest = payload["records"][-1]
                        members = PRODUCTS if kind == "etf" else INDEXES
                        values = latest["prices" if kind == "etf" else "values"]
                        if latest["tradeDate"] != target or any(not values.get(code) for code in members):
                            continue
                    except (ValueError,OSError,KeyError,IndexError,TypeError):
                        continue
                elif key == "industry_total_return":
                    if not {x[0] for x in INDICES} <= codes("SELECT index_code FROM industry_total_return_prices WHERE trade_date=?",target):
                        continue
                elif key == "wind_all_a":
                    if "881001.WI" not in codes("SELECT wind_code FROM wind_index_daily_prices WHERE verification_status='PASS' AND trade_date=?",iso):
                        continue
                elif key == "etf_shares_flow":
                    if not set(ETF_UNIVERSE) <= verified_flow_codes(database, iso):
                        continue
                else:
                    continue
                fresh[key] = dict(dict(row), state="NO_NEW_ROWS", fetch_status="SKIPPED",
                                  publication_status="UNCHANGED", reason_code="ALREADY_VERIFIED",
                                  records_added=0, records_revised=0, duration_ms=0)
    return fresh, sw
