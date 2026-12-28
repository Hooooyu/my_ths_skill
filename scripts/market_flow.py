#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""大盘资金流（同花顺口径）。

指数主力资金流向/特大单净额来自 ths_fuyao.py dataquery。沪市指数须用
同花顺内部代码（上证 16:1A0001、科创50 16:1B0688），深市用 32:399001 /
32:399006。沪深300（16:1B0300）该字段为 null，如实返回。
两市合计为上证指数 + 深证成指近似口径。指数点位/成交额另走官方
REST snapshot（/api/a-share/prices/snapshot）。

用法：python3 market_flow.py [--compact]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ths_fuyao import table_query  # noqa: E402

MAIN_ID = "wc_e18a57bee52135c5bc93ec777fee6940"
SUPER_ID = "wc_8278f1fc4a56377fbaebcd672ae017f2"
FLOW_ID = "wc_9595b076dbc23e7fb9fea67a5c7338ae"

INDICES = [
    ("16:1A0001", "上证指数"),
    ("32:399001", "深证成指"),
    ("32:399006", "创业板指"),
    ("16:1B0300", "沪深300"),
    ("16:1B0688", "科创50"),
]


def market_flow() -> dict:
    resp = table_query([MAIN_ID, SUPER_ID, FLOW_ID],
                       codes=[c for c, _ in INDICES])
    by_code = {r["code"]: r for r in resp.get("records") or []}
    indices = []
    for spec, name in INDICES:
        code = spec.split(":")[1]
        r = by_code.get(code, {})
        indices.append({
            "name": name,
            "ths_spec": spec,
            "main_net_inflow": r.get("指数@主力资金流向"),
            "super_large_net_inflow": r.get("指数@特大单净额"),
            "fund_flow": r.get("指数@资金流向"),
        })
    sh, sz = indices[0], indices[1]
    combined = None
    if sh["main_net_inflow"] is not None and sz["main_net_inflow"] is not None:
        combined = {
            "main_net_inflow": sh["main_net_inflow"] + sz["main_net_inflow"],
            "super_large_net_inflow": (sh["super_large_net_inflow"] or 0)
                                      + (sz["super_large_net_inflow"] or 0),
            "note": "上证指数+深证成指近似口径",
        }
    meta = (resp.get("meta") or [{}])[0]
    return {
        "as_of_date": meta.get("timestamp"),
        "indices": indices,
        "sh_sz_combined": combined,
        "unit": "元",
        "source": "同花顺扶摇 dataquery 指数@主力资金流向/特大单净额（同花顺口径）",
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="market_flow.py", description="大盘指数主力资金流（同花顺口径）")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    try:
        result = market_flow()
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False) if args.compact
          else json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
