#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资金流向补充：同花顺口径全市场个股主力净流入/净流出 Top N。

主力资金流向与特大单净额来自 ths_fuyao.py dataquery；股票名称与涨跌幅
走同花顺官方 REST（market_presets.official_get，密钥不明文存储：
Secure Vault 或 THS_API_KEY 环境变量），名称带本地缓存
references/name_cache.json。补名/涨跌幅失败时只给代码与金额。

用法：python3 flow_top.py [--size 5] [--compact]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ths_fuyao import table_query  # noqa: E402
import market_presets as mp  # noqa: E402

MAIN_ID = "wc_e18a57bee52135c5bc93ec777fee6940"   # 主力资金流向
SUPER_ID = "wc_8278f1fc4a56377fbaebcd672ae017f2"  # 特大单净额
NAME_CACHE = Path(__file__).resolve().parent.parent / "references" / "name_cache.json"


def _top(sort_type: str, size: int) -> dict:
    return table_query([MAIN_ID, SUPER_ID], markets=["17", "33"],
                       sort_id=MAIN_ID, sort_type=sort_type, page_size=size)


def _official_get(path: str, params: dict) -> dict:
    """官方 REST，返回 data 部分。"""
    return mp.official_get(path, params)


def _names(records: list[dict]) -> dict[str, str]:
    cache: dict[str, str] = {}
    if NAME_CACHE.exists():
        try:
            cache = json.loads(NAME_CACHE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}
    changed = False
    for r in records:
        code = r["code"]
        if code in cache:
            continue
        try:
            resp = _official_get("/api/meta/tickers/search", {"q": code})
            items = resp.get("item") or []
            hit = next((i for i in items if i.get("ticker") == code
                        and i.get("asset_type") == "a-share"), None)
            if hit and hit.get("name"):
                cache[code] = hit["name"]
                changed = True
        except Exception:  # noqa: BLE001
            pass
    if changed:
        try:
            NAME_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    return cache


def _pcts(records: list[dict]) -> dict[str, float]:
    try:
        thscodes = ",".join(r["thscode"] for r in records if r.get("thscode"))
        resp = _official_get("/api/a-share/prices/snapshot", {"thscodes": thscodes})
        items = resp.get("item") or []
        return {i["ticker"]: i.get("price_change_ratio_pct") for i in items}
    except Exception:  # noqa: BLE001
        return {}


def flow_top(size: int = 5) -> dict:
    inflow = _top("desc", size)
    outflow = _top("asc", size)
    records = (inflow.get("records") or []) + (outflow.get("records") or [])
    names = _names(records)
    pcts = _pcts(records)

    def shape(recs: list[dict]) -> list[dict]:
        return [{
            "code": r["code"],
            "thscode": r.get("thscode"),
            "name": names.get(r["code"], ""),
            "pct_change": pcts.get(r["code"]),
            "main_net_inflow": r.get("主力资金流向"),
            "super_large_net_inflow": r.get("特大单净额"),
        } for r in recs]

    meta = (inflow.get("meta") or [{}])[0]
    return {
        "as_of_date": meta.get("timestamp"),
        "top_inflow": shape(inflow.get("records") or []),
        "top_outflow": shape(outflow.get("records") or []),
        "total_stocks": inflow.get("total"),
        "unit": "元",
        "source": "同花顺扶摇 dataquery 主力资金流向/特大单净额；名称与涨跌幅为官方 REST",
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="flow_top.py", description="个股主力资金净流入/净流出 Top N（同花顺口径）")
    parser.add_argument("--size", type=int, default=5)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    try:
        result = flow_top(max(1, args.size))
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False) if args.compact
          else json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
