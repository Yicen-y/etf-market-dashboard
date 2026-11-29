# -*- coding: utf-8 -*-
"""纳指ETF实时溢价率看板（望京博格版）· 增量更新引擎：历史全部落本地，刷新只取新增那一段。

设计原则
--------
1. 本地是真源。data/history_monthly.json、data/history_daily.json 一旦建立，
   后续刷新只按「本地最后一期 / 最后一天」之后的窗口去取数，不重取历史。
2. 幂等。同一份 incoming 重复 apply 结果不变；已存在的月份/交易日只在
   允许覆盖的窗口内被改写（当月视为临时值，次月可覆盖成定稿值）。
3. 可回滚。每次写入前把旧文件复制进 data/backup/，保留最近 KEEP_BACKUPS 份。
4. 可审计。每次合并往 data/update_log.jsonl 追加一行，记录取了多少条、
   哪些是新增、哪些被覆盖。
5. 实时快照本身也是历史。每次 apply 都把当日快照折算的溢价率写进日频库
   （标记 provisional），等 Wind 日频补到同一天再自动转正。

用法
----
    python scripts/update.py status                 # 本地覆盖情况 + 缺口
    python scripts/update.py plan                   # 生成取数计划（只取缺口）
    python scripts/update.py plan --json            # 机器可读，供 agent 解析
    python scripts/update.py plan --with-daily      # 连 Wind 日频口径一起补（默认靠快照沉淀）
    python scripts/update.py apply <incoming.json>  # 合并新增数据
    python scripts/update.py build                  # 只重出页面
    python scripts/update.py all <incoming.json>    # apply + build
    python scripts/update.py verify                 # 数据自检

incoming.json 结构（agent 取完数后按此格式落盘）：
    {
      "trade_date": "2026-11-06",
      "quotes":  {"513100.SH": {"price": 2.159, "iopv": 1.7797, "pct": -3.14,
                                "amount": 411774658, "scale": 19765601284.11,
                                "time": "2026-11-06T12:06:07"}},
      "monthly": {"513100.SH": {"2026-11": 18.23}},
      "daily":   {"513100.SH": {"2026-11-06": 17.91}}
    }
    三个键都可缺省；数值允许带百分号字符串。price/iopv 缺一不可算溢价率。
"""
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
DATA = os.path.join(BASE, "data")
BACKUP = os.path.join(DATA, "backup")
sys.path.insert(0, HERE)

from config import FUNDS, CODES, CODE_MAP, PREMIUM_CLIP  # noqa: E402

MONTHLY_FILE = "history_monthly.json"
DAILY_FILE = "history_daily.json"
QUOTES_FILE = "quotes.json"
SNAPSHOT_LOG = "snapshots.jsonl"
UPDATE_LOG = "update_log.jsonl"

MONTHLY_KEEP = 61          # 滚动保留月份数（5 年 + 当月）
DAILY_KEEP_DAYS = 420      # 日频滚动保留天数
KEEP_BACKUPS = 8           # 每个文件保留几份备份
CHUNK_MONTHLY = 6          # 单次调用最多问几只（月频 2 个月 × 6 只 = 12 行，远低于 100 行上限）
CHUNK_DAILY = 6            # 日频同理

QUOTE_INDEXES = "中文简称,最新交易日,交易时间,最新成交价,IOPV,最新净值,涨跌幅,成交额,基金规模"


# ---------------------------------------------------------------- 基础工具
def path(name):
    return os.path.join(DATA, name)


def load(name, default=None):
    p = path(name)
    if not os.path.exists(p):
        return default
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def save_atomic(name, obj, keep_backup=True):
    """先写临时文件再替换，避免中途崩溃留下半个文件；替换前备份旧版本。"""
    p = path(name)
    if keep_backup and os.path.exists(p):
        os.makedirs(BACKUP, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(p, os.path.join(BACKUP, "%s.%s" % (os.path.splitext(name)[0], ts)))
        olds = sorted(glob.glob(os.path.join(BACKUP, os.path.splitext(name)[0] + ".*")))
        for old in olds[:-KEEP_BACKUPS]:
            os.remove(old)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, p)


def append_jsonl(name, obj):
    with open(path(name), "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def num(v):
    """把 '18.23%'、'18.23'、'' 统一成 float 或 None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "").replace(",", "")
    if s in ("", "-", "--", "NaN", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def ym_of(d):
    return d.strftime("%Y-%m")


def next_month(ym, n=1):
    y, m = int(ym[:4]), int(ym[5:7])
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return "%04d-%02d" % (y, m)


def months_between(a, b):
    """闭区间 [a, b] 的所有月份。"""
    out, cur = [], a
    while cur <= b:
        out.append(cur)
        cur = next_month(cur)
    return out


def today():
    override = os.environ.get("UPDATE_ASOF")
    if override:
        return datetime.date.fromisoformat(override)
    return datetime.date.today()


def has_weekday(a, b):
    """[a, b] 之间是否有工作日；周末/长假缺口不值得调接口。"""
    d = datetime.date.fromisoformat(a)
    end = datetime.date.fromisoformat(b)
    while d <= end:
        if d.weekday() < 5:
            return True
        d += datetime.timedelta(days=1)
    return False


def in_range(v):
    if v is None:
        return False
    return PREMIUM_CLIP[0] <= v <= PREMIUM_CLIP[1]


# ---------------------------------------------------------------- 覆盖状态
def coverage():
    monthly_doc = load(MONTHLY_FILE, {"meta": {}, "series": {}})
    daily_doc = load(DAILY_FILE, {"meta": {}, "series": {}, "provisional": []})
    qu = load(QUOTES_FILE, {"meta": {}, "quotes": {}})

    monthly = monthly_doc.get("series", {})
    daily = daily_doc.get("series", {})
    provisional = set(daily_doc.get("provisional", []))

    per_fund = {}
    for code in CODES:
        ms = sorted(monthly.get(code, {}))
        ds = sorted(daily.get(code, {}))
        per_fund[code] = {
            "first_month": ms[0] if ms else None,
            "last_month": ms[-1] if ms else None,
            "month_points": len(ms),
            "last_daily": ds[-1] if ds else None,
            "daily_points": len(ds),
        }

    all_months = sorted({m for c in monthly for m in monthly[c]})
    all_days = sorted({d for c in daily for d in daily[c]})
    return {
        "per_fund": per_fund,
        "month_first": all_months[0] if all_months else None,
        "month_last": all_months[-1] if all_months else None,
        "month_points": len(all_months),
        "daily_first": all_days[0] if all_days else None,
        "daily_last": all_days[-1] if all_days else None,
        "daily_days": len(all_days),
        "provisional": sorted(provisional),
        "trade_date": qu.get("meta", {}).get("trade_date"),
        "fetched_at": qu.get("meta", {}).get("fetched_at"),
        "quotes_n": len(qu.get("quotes", {})),
        "monthly_built": monthly_doc.get("meta", {}).get("built_at"),
        "daily_built": daily_doc.get("meta", {}).get("built_at"),
    }


# ---------------------------------------------------------------- plan
def fn_name(code):
    return CODE_MAP[code]["name"]


def build_plan(asof=None, with_daily=False):
    asof = asof or today()
    cov = coverage()
    cur_month = ym_of(asof)
    last_done_month = next_month(cur_month, -1)   # 最近一个已结束的月份

    # 月频缺口：只补「已结束」的月份。当月未走完，Wind 给的也不是月末值，
    # 页面上的当月点直接用实时快照均值，不浪费调用。
    gaps = {}
    backfill = []
    for code in CODES:
        last = cov["per_fund"][code]["last_month"]
        if not last:
            backfill.append(code)
            continue
        need = []
        if last < last_done_month:
            need = months_between(next_month(last), last_done_month)
        if need:
            gaps[code] = need

    month_set = sorted({m for v in gaps.values() for m in v})
    month_from = (month_set[0] + "-01") if month_set else None
    month_to = asof.isoformat()

    # 日频缺口：默认不补（快照每天自动沉淀当日溢价率）。只有明确要 Wind 日频
    # 口径的历史时才用 --with-daily，且只补最后一个交易日之后的部分。
    last_daily = cov["daily_last"]
    daily_from = None
    if with_daily:
        if last_daily:
            nxt = datetime.date.fromisoformat(last_daily) + datetime.timedelta(days=1)
            if nxt <= asof:
                daily_from = nxt.isoformat()
        else:
            daily_from = (asof - datetime.timedelta(days=90)).isoformat()

    # 缺口里一个工作日都没有（周末/长假）就不必调接口
    if daily_from and not has_weekday(daily_from, asof.isoformat()):
        daily_from = None

    month_codes = sorted(gaps.keys())
    daily_codes = CODES if daily_from else []

    def chunk(codes, size):
        return [codes[i:i + size] for i in range(0, len(codes), size)]

    plan = {
        "as_of": asof.isoformat(),
        "quotes": {
            "needed": True,
            "tool": "mcp__wind-fund-data__get_fund_price_indicators",
            "windcode": ",".join(CODES),
            "indexes": QUOTE_INDEXES,
            "note": "18 只一次取完；溢价率自己用 最新成交价/IOPV-1 算，不要用接口的「贴水率」字段",
        },
        "monthly": {
            "needed": bool(month_codes),
            "from": month_from,
            "to": month_to,
            "months": month_set,
            "codes": month_codes,
            "chunks": chunk(month_codes, CHUNK_MONTHLY),
            "tool": "mcp__wind-fund-data__get_fund_performance",
            "backfill": backfill,
            "next_trigger": next_month(cur_month) + "-01",
        },
        "daily": {
            "needed": bool(daily_from),
            "optional": True,
            "from": daily_from,
            "to": asof.isoformat(),
            "codes": daily_codes,
            "chunks": chunk(daily_codes, CHUNK_DAILY) if daily_from else [],
            "tool": "mcp__wind-fund-data__get_fund_performance",
        },
    }
    return plan


def print_plan(plan):
    asof = plan["as_of"]
    print("=" * 66)
    print("增量取数计划   基准日 %s" % asof)
    print("=" * 66)

    q = plan["quotes"]
    print("\n[1] 实时快照  · 1 次调用")
    print("    %s" % q["tool"])
    print("    windcode = %d 只" % len(q["windcode"].split(",")))
    print("    indexes  = %s" % q["indexes"])

    m = plan["monthly"]
    if not m["needed"]:
        print("\n[2] 月频  · 无需取数")
        print("    本地已到最近一个完整月份；%s 起再补新月度数" % m["next_trigger"])
    else:
        print("\n[2] 月频  · %d 次调用（每次 %d 只）" % (len(m["chunks"]), CHUNK_MONTHLY))
        print("    窗口 %s ~ %s，共 %d 个月：%s" % (m["from"], m["to"], len(m["months"]), "、".join(m["months"])))
        for i, c in enumerate(m["chunks"], 1):
            print("    %d) %s" % (i, "、".join("%s(%s)" % (fn_name(x), x) for x in c)))
        if m["backfill"]:
            print("    ⚠ 本地无月频、需全量补库：%s" % "、".join(m["backfill"]))
        print("    问法模板：查询{a}（{code}）在 %s 至 %s 期间每月最后一个交易日的升贴水率" % (m["from"], m["to"]))

    d = plan["daily"]
    if not d["needed"]:
        print("\n[3] 日频  · 跳过（快照已自动沉淀当日溢价率，无需额外调用）")
    else:
        print("\n[3] 日频（可选） · %d 次调用（每次 %d 只）" % (len(d["chunks"]), CHUNK_DAILY))
        print("    窗口 %s ~ %s" % (d["from"], d["to"]))
        for i, c in enumerate(d["chunks"], 1):
            print("    %d) %s" % (i, "、".join("%s(%s)" % (fn_name(x), x) for x in c)))
        print("    问法模板：查询{a}（{code}）在 %s 至 %s 期间每个交易日的升贴水率" % (d["from"], d["to"]))

    calls = 1 + len(m["chunks"]) + len(d["chunks"])
    print("\n[4] 落盘 incoming.json → python scripts/update.py all data/_incoming.json")
    print("    本次预计 %d 次接口调用（此前全量建库是 20 次）" % calls)

    # 按「单次调用」估算行数，判断是否会触发接口约 100 行的返回上限
    if m["needed"]:
        rows_m = min(CHUNK_MONTHLY, len(m["codes"])) * len(m["months"])
        if rows_m > 100:
            print("\n⚠ 月频单次预计 %d 行，超过接口约 100 行上限，请把 CHUNK_MONTHLY 调小" % rows_m)
    if d["needed"]:
        days = (datetime.date.fromisoformat(d["to"]) - datetime.date.fromisoformat(d["from"])).days + 1
        rows_d = min(CHUNK_DAILY, len(d["codes"])) * days
        if rows_d > 100:
            print("⚠ 日频单次预计 %d 行（%d 只 × %d 自然日），超过 100 行上限，建议把 CHUNK_DAILY 调小" % (rows_d, min(CHUNK_DAILY, len(d["codes"])), days))
    print("")


# ---------------------------------------------------------------- status
def print_status():
    cov = coverage()
    print("=" * 66)
    print("本地历史库")
    print("=" * 66)
    print("月频  %s ~ %s   共 %d 个月   built_at %s" % (
        cov["month_first"] or "-", cov["month_last"] or "-", cov["month_points"], cov["monthly_built"] or "-"))
    print("日频  %s ~ %s   共 %d 天     built_at %s" % (
        cov["daily_first"] or "-", cov["daily_last"] or "-", cov["daily_days"], cov["daily_built"] or "-"))
    if cov["provisional"]:
        print("临时值（快照折算，待 Wind 日频转正）：%s" % "、".join(cov["provisional"][-5:]))
    print("快照  行情日 %s   抓取 %s   %d 只" % (
        cov["trade_date"] or "-", cov["fetched_at"] or "-", cov["quotes_n"]))
    print("")
    print("%-24s %-8s %-9s %-6s %-11s %-6s" % ("基金", "代码", "月频区间", "点数", "最后日频", "点数"))
    print("-" * 66)
    for code in CODES:
        f = cov["per_fund"][code]
        rng = "%s~%s" % ((f["first_month"] or "-")[2:], (f["last_month"] or "-")[2:])
        print("%-24s %-9s %-11s %-7d %-11s %-6d" % (
            fn_name(code), code, rng, f["month_points"], f["last_daily"] or "-", f["daily_points"]))
    print("-" * 66)

    plan = build_plan()
    todo = []
    if plan["monthly"]["needed"]:
        todo.append("月频 %d 个月" % len(plan["monthly"]["months"]))
    if plan["daily"]["needed"]:
        todo.append("日频 %s 起" % plan["daily"]["from"])
    print("待补：%s" % ("、".join(todo) if todo else "无（历史已到最新）"))
    print("估算调用：快照 1 次 + 月频 %d 次 + 日频 %d 次" % (
        len(plan["monthly"]["chunks"]), len(plan["daily"]["chunks"])))
    print("")


# ---------------------------------------------------------------- apply
QUOTE_COLS = {
    "Wind代码": "code", "最新成交价": "price", "IOPV": "iopv", "最新净值": "nav",
    "涨跌幅": "pct", "成交额": "amount", "基金规模": "scale",
    "交易时间": "time", "最新交易日": "trade_date",
}


def parse_mcp_quotes(doc):
    """把 Wind get_fund_price_indicators 的原始返回（columns/rows）直接转成 quotes 结构。"""
    data = doc.get("data") if isinstance(doc.get("data"), dict) else doc
    cols = [c["name"] if isinstance(c, dict) else c for c in data.get("columns", [])]
    rows = data.get("rows", [])
    quotes, trade_date = {}, None
    for raw in rows:
        rec = dict(zip(cols, raw))
        code = rec.get("Wind代码") or rec.get("code")
        if not code or code not in CODE_MAP:
            continue
        q = {}
        for src, dst in QUOTE_COLS.items():
            if src not in rec:
                continue
            if dst in ("code", "trade_date"):
                continue
            q[dst] = rec[src]
        quotes[code] = q
        td = rec.get("最新交易日")
        td = normalize_day(td) if td else None
        if td and (trade_date is None or td > trade_date):
            trade_date = td
    return {"trade_date": trade_date, "quotes": quotes}


def merge_monthly(incoming, log):
    doc = load(MONTHLY_FILE)
    series = doc["series"]
    added = overwritten = skipped = 0
    cur_month = ym_of(today())

    for code, points in (incoming.get("monthly") or {}).items():
        if code not in CODE_MAP:
            log.append("跳过未知代码 %s" % code)
            continue
        bucket = series.setdefault(code, {})
        for ym, raw in points.items():
            ym = normalize_ym(ym)
            if not ym:
                skipped += 1
                continue
            v = num(raw)
            if v is None or not in_range(v):
                skipped += 1
                continue
            if ym in bucket:
                # 只允许覆盖「当月」以及比本地最后一期更新的月份
                if ym >= cur_month or ym >= max(bucket):
                    if abs(bucket[ym] - v) > 1e-9:
                        overwritten += 1
                    bucket[ym] = v
                else:
                    skipped += 1
                continue
            bucket[ym] = v
            added += 1

    # 滚动裁剪：每只基金只留最近 MONTHLY_KEEP 个月
    for code, bucket in series.items():
        keys = sorted(bucket)
        if len(keys) > MONTHLY_KEEP:
            for k in keys[:-MONTHLY_KEEP]:
                del bucket[k]

    doc["meta"]["built_at"] = today().isoformat()
    doc["meta"]["updated_at"] = datetime.datetime.now().replace(microsecond=0).isoformat()
    save_atomic(MONTHLY_FILE, doc)
    return {"added": added, "overwritten": overwritten, "skipped": skipped}


def normalize_ym(v):
    s = str(v).strip().replace("/", "-").replace(".", "-")
    if len(s) == 6 and s.isdigit():
        return "%s-%s" % (s[:4], s[4:])
    if len(s) >= 7 and s[:4].isdigit() and s[5:7].isdigit():
        return "%s-%s" % (s[:4], s[5:7])
    return None


def normalize_day(v):
    s = str(v).strip().replace("/", "-").replace(".", "-")
    if len(s) == 8 and s.isdigit():
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:])
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return None


def merge_daily(incoming, log):
    doc = load(DAILY_FILE, {"meta": {}, "series": {}, "provisional": []})
    series = doc.setdefault("series", {})
    prov = set(doc.get("provisional", []))
    added = overwritten = skipped = 0

    for code, points in (incoming.get("daily") or {}).items():
        if code not in CODE_MAP:
            continue
        bucket = series.setdefault(code, {})
        for day, raw in points.items():
            day = normalize_day(day)
            if not day:
                skipped += 1
                continue
            v = num(raw)
            if v is None or not in_range(v):
                skipped += 1
                continue
            if day in bucket:
                if abs(bucket[day] - v) > 1e-9:
                    overwritten += 1
                bucket[day] = v
            else:
                bucket[day] = v
                added += 1
            prov.discard(day)          # Wind 日频到货，临时值转正

    cutoff = (today() - datetime.timedelta(days=DAILY_KEEP_DAYS)).isoformat()
    for code, bucket in series.items():
        for k in [k for k in bucket if k < cutoff]:
            del bucket[k]

    doc["meta"]["built_at"] = today().isoformat()
    doc["meta"]["updated_at"] = datetime.datetime.now().replace(microsecond=0).isoformat()
    doc["provisional"] = sorted(prov)
    save_atomic(DAILY_FILE, doc)
    return {"added": added, "overwritten": overwritten, "skipped": skipped}


def merge_quotes(incoming, log):
    """写快照，同时把当日溢价率沉淀进日频库（标记 provisional）。"""
    qin = incoming.get("quotes") or {}
    if not qin:
        return None

    trade_date = incoming.get("trade_date")
    old = load(QUOTES_FILE, {"meta": {}, "quotes": {}})
    # 以旧快照为底，只更新本次取到的代码；少取几只不会把其他基金的值擦掉
    quotes = dict(old.get("quotes") or {})
    for code, q in qin.items():
        if code not in CODE_MAP:
            continue
        price, iopv = num(q.get("price")), num(q.get("iopv"))
        rec = {
            "name": q.get("name") or fn_name(code),
            "price": price,
            "iopv": iopv,
            "nav": num(q.get("nav")),
            "pct": num(q.get("pct")),
            "amount": num(q.get("amount")),
            "scale": num(q.get("scale")),
            "time": q.get("time"),
        }
        if price is None and iopv is None:
            continue                      # 停牌/取空：保留旧值，不用空值覆盖
        quotes[code] = rec
        if not trade_date and q.get("trade_date"):
            trade_date = q["trade_date"]

    if not trade_date:
        trade_date = old.get("meta", {}).get("trade_date")
    if not quotes:
        return None

    doc = {
        "meta": {
            "trade_date": trade_date,
            "fetched_at": datetime.datetime.now().astimezone().replace(microsecond=0).isoformat(),
            "source": "Wind get_fund_price_indicators",
            "format": "price=最新成交价 iopv=盘中估值 nav=单位净值 scale=基金规模(元) amount=成交额(元)",
        },
        "quotes": quotes,
    }
    save_atomic(QUOTES_FILE, doc)

    # 快照归档：一行一天，全量留档
    append_jsonl(SNAPSHOT_LOG, {
        "fetched_at": doc["meta"]["fetched_at"],
        "trade_date": trade_date,
        "quotes": {c: {"price": q["price"], "iopv": q["iopv"], "pct": q["pct"]}
                   for c, q in quotes.items()},
    })

    # 当日溢价率沉淀进日频库，等 Wind 日频到货后转正
    if trade_date:
        sank = {}
        for code, q in quotes.items():
            if q["price"] and q["iopv"]:
                v = round((q["price"] / q["iopv"] - 1) * 100, 4)
                if in_range(v):
                    sank[code] = {trade_date: v}
        if sank:
            d = load(DAILY_FILE, {"meta": {}, "series": {}, "provisional": []})
            prov = set(d.get("provisional", []))
            series = d.setdefault("series", {})
            new_days = 0
            for code, points in sank.items():
                bucket = series.setdefault(code, {})
                for day, v in points.items():
                    if day not in bucket:
                        bucket[day] = v
                        new_days += 1
                        prov.add(day)
            if new_days:
                d["provisional"] = sorted(prov)
                d["meta"]["updated_at"] = datetime.datetime.now().replace(microsecond=0).isoformat()
                save_atomic(DAILY_FILE, d)

    return {"trade_date": trade_date, "n": len(quotes)}


def apply(incoming_path, do_build=True):
    if not os.path.exists(incoming_path):
        print("找不到 %s" % incoming_path)
        return 1
    with open(incoming_path, "r", encoding="utf-8") as f:
        incoming = json.load(f)

    log = []
    # 兼容直接丢 Wind 原始返回：{"data": {"columns": [...], "rows": [...]}}
    if isinstance(incoming.get("data"), dict) and "columns" in incoming["data"]:
        incoming = parse_mcp_quotes(incoming)
        log.append("识别为 Wind 原始行情返回，已自动转成 quotes")
    res_q = merge_quotes(incoming, log)
    res_m = merge_monthly(incoming, log)
    res_d = merge_daily(incoming, log)

    entry = {
        "at": datetime.datetime.now().replace(microsecond=0).isoformat(),
        "incoming": os.path.basename(incoming_path),
        "quotes": res_q,
        "monthly": res_m,
        "daily": res_d,
        "notes": log,
    }
    append_jsonl(UPDATE_LOG, entry)

    print("合并完成")
    if res_q:
        print("  快照   %s 收盘，%d 只，已归档并沉淀当日溢价率" % (res_q["trade_date"], res_q["n"]))
    else:
        print("  快照   无新增")
    print("  月频   新增 %d 点，覆盖 %d 点，跳过 %d 点" % (res_m["added"], res_m["overwritten"], res_m["skipped"]))
    print("  日频   新增 %d 点，覆盖 %d 点，跳过 %d 点" % (res_d["added"], res_d["overwritten"], res_d["skipped"]))
    if not (res_m["added"] or res_m["overwritten"] or res_d["added"] or res_d["overwritten"]):
        print("  → 历史库无新增，只更新了快照")
    for note in log:
        print("  备注   %s" % note)

    if do_build:
        print("")
        return build()
    return 0


# ---------------------------------------------------------------- build
def build():
    sys.stdout.flush()
    r = subprocess.run([sys.executable, os.path.join(HERE, "build.py")], cwd=BASE)
    return r.returncode


# ---------------------------------------------------------------- verify
def verify():
    problems = []
    warns = []
    doc = load(MONTHLY_FILE, {"series": {}})
    series = doc["series"]
    notes = (doc.get("meta") or {}).get("notes") or {}

    for code in CODES:
        bucket = series.get(code, {})
        keys = sorted(bucket)
        if not keys:
            problems.append("%s 无月频数据" % code)
            continue
        for a, b in zip(keys, keys[1:]):
            missing = months_between(next_month(a), b)[:-1]
            if not missing:
                continue
            msg = "%s 月频在 %s 与 %s 之间缺 %d 个月" % (code, a, b, len(missing))
            # 单月缺失且 meta.notes 有备案的，只记警告（Wind 本身就没数据）
            if len(missing) == 1 and code in notes:
                warns.append(msg + "（已有备案）")
            else:
                problems.append(msg)
        for ym, v in bucket.items():
            if not in_range(v):
                problems.append("%s %s 溢价率异常 %s" % (code, ym, v))
        if len(keys) > MONTHLY_KEEP:
            problems.append("%s 月频 %d 期，超过滚动窗口 %d，需要裁剪" % (code, len(keys), MONTHLY_KEEP))

    # 月频 vs 日频：同月上中旬的日频末尾不应偏离月末值太多
    daily_doc = load(DAILY_FILE, {"series": {}})
    dser = daily_doc.get("series", {})
    big = []
    for code, bucket in dser.items():
        for day, v in bucket.items():
            ym = day[:7]
            mv = series.get(code, {}).get(ym)
            if mv is None:
                continue
            if abs(v - mv) > 8:
                big.append((code, day, v, mv))

    print("月频 %d 只 / %d 个点" % (len(series), sum(len(v) for v in series.values())))
    print("日频 %d 只 / %d 个点" % (len(dser), sum(len(v) for v in dser.values())))
    if warns:
        print("提示 %d 处（不影响使用）：" % len(warns))
        for w in warns:
            print("  · %s" % w)
    if big:
        print("月频与日频偏差 > 8pp 的样本 %d 个（月初月末差异，通常正常）：" % len(big))
        for c, d, v, mv in big[:5]:
            print("  %s %s 日频 %.2f%% vs 月频 %.2f%%" % (c, d, v, mv))
    if problems:
        print("发现 %d 处问题：" % len(problems))
        for p in problems[:20]:
            print("  - %s" % p)
        return 1
    print("自检通过：无缺月、无异常值")
    return 0


# ---------------------------------------------------------------- main
def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return 0
    cmd = argv[0]

    if cmd == "status":
        print_status()
        return 0
    if cmd == "plan":
        plan = build_plan(with_daily=("--with-daily" in argv))
        if "--json" in argv:
            print(json.dumps(plan, ensure_ascii=False, indent=1))
        else:
            print_plan(plan)
        return 0
    if cmd in ("apply", "all"):
        src = argv[1] if len(argv) > 1 else os.path.join(DATA, "_incoming.json")
        return apply(src, do_build=(cmd == "all" or "--build" in argv))
    if cmd == "build":
        return build()
    if cmd == "verify":
        return verify()
    print("未知命令 %s" % cmd)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
