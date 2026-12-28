#!/usr/bin/env python3
"""美股风向标：同花顺扶摇美股市场(185/186)个股隔夜涨跌幅。

美股指数（道指/标普/纳指/费半）扶摇不返回记录，指数部分由外部来源补充；
本组件只取风向标个股。代码格式 market:CODE，185/186 分别对应美股市场分组，
未知分组时两个都试。
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ths_fuyao as tf
from market_breadth import PCT_ID

WATCH = [("NVDA","英伟达"),("AAPL","苹果"),("MSFT","微软"),("TSLA","特斯拉"),
         ("AMD","AMD"),("TSM","台积电ADR"),("AVGO","博通"),("META","Meta"),
         ("AMZN","亚马逊"),("GOOGL","谷歌"),("MU","美光"),("SMCI","超微电脑")]
PCT_KEYS = ("美股@涨跌幅:前复权", "涨跌幅:前复权")

def us_watch():
    codes = [f"{m}:{c}" for m in ("185","186") for c,_ in WATCH]
    r = tf.table_query([PCT_ID], codes=codes, page_size=100)
    found = {}
    for rec in r.get("records") or []:
        v = next((rec[k] for k in PCT_KEYS if rec.get(k) is not None), None)
        if v is not None and rec["code"] not in found:
            found[rec["code"]] = round(v, 2)
    return {"watchlist": [{"code": c, "name": n, "pct_change": found.get(c)}
                          for c, n in WATCH],
            "note": "同花顺扶摇美股个股涨跌幅（最近一个美股交易日）；美股指数扶摇不返回，需外部来源"}

def main():
    ap = argparse.ArgumentParser(description="美股风向标隔夜涨跌")
    ap.add_argument("--compact", action="store_true")
    a = ap.parse_args()
    print(json.dumps(us_watch(), ensure_ascii=False,
                     separators=(",", ":") if a.compact else None,
                     indent=None if a.compact else 2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
