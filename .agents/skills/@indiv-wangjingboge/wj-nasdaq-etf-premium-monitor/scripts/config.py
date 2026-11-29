# -*- coding: utf-8 -*-
"""基金池配置：跟踪纳指100 / 标普500 / 纳指科技 / 纳指生物的境内 QDII ETF。

数据来源与口径（2026-11 实测确认）：
- 实时：Wind get_fund_price_indicators，溢价率 = 最新成交价 / IOPV - 1
- 历史：Wind get_fund_performance，升贴水率字段 = 收盘价 / 当日单位净值 - 1
  * 注意：快照接口里的「贴水率」字段口径不明（513500 实算 10.7% 而字段值 5.95），
    不可用；必须自己用 IOPV 算。
"""

# 大类 -> 显示名
SECTORS = {
    "NDX100": "纳指100",
    "SP500": "标普500",
    "NDX_TECH": "纳指科技",
    "NDX_BIO": "纳指生物",
}

# 基金池：代码、简称、大类、是否主力（主力建长历史）
FUNDS = [
    # ---- 纳斯达克100 ----
    {"code": "513100.SH", "name": "纳指ETF国泰", "sector": "NDX100", "core": True},
    {"code": "159941.SZ", "name": "纳指ETF广发", "sector": "NDX100", "core": True},
    {"code": "159632.SZ", "name": "纳指ETF华安", "sector": "NDX100", "core": True},
    {"code": "513300.SH", "name": "纳指ETF华夏", "sector": "NDX100", "core": True},
    {"code": "513110.SH", "name": "纳指ETF华泰柏瑞", "sector": "NDX100", "core": False},
    {"code": "513390.SH", "name": "纳指ETF博时", "sector": "NDX100", "core": False},
    {"code": "159501.SZ", "name": "纳指ETF嘉实", "sector": "NDX100", "core": False},
    {"code": "159513.SZ", "name": "纳指ETF大成", "sector": "NDX100", "core": False},
    {"code": "159696.SZ", "name": "纳指ETF易方达", "sector": "NDX100", "core": False},
    {"code": "159660.SZ", "name": "纳指ETF汇添富", "sector": "NDX100", "core": False},
    {"code": "159659.SZ", "name": "纳指ETF招商", "sector": "NDX100", "core": False},
    {"code": "513870.SH", "name": "纳指ETF富国", "sector": "NDX100", "core": False},
    # ---- 标普500 ----
    {"code": "513500.SH", "name": "标普500ETF博时", "sector": "SP500", "core": True},
    {"code": "513650.SH", "name": "标普500ETF南方", "sector": "SP500", "core": True},
    {"code": "159612.SZ", "name": "标普500ETF国泰", "sector": "SP500", "core": True},
    {"code": "159655.SZ", "name": "标普500ETF华夏", "sector": "SP500", "core": False},
    # ---- 主题 ----
    {"code": "159509.SZ", "name": "纳指科技ETF景顺", "sector": "NDX_TECH", "core": True},
    {"code": "513290.SH", "name": "纳指生物科技ETF汇添富", "sector": "NDX_BIO", "core": True},
]

CODES = [f["code"] for f in FUNDS]
CODE_MAP = {f["code"]: f for f in FUNDS}

# 历史窗口
HIST_YEARS = 5
DAILY_TAIL_DAYS = 60      # 近 N 个交易日日频，用于「查某一天」
MONTHLY_EVERY = 1         # 月频全量

# 异常值处理：份额折算/拆分会让当日溢价率失真
PREMIUM_CLIP = (-50.0, 80.0)
