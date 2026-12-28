#!/usr/bin/env python3
"""同花顺概念板块强弱榜：885/886 概念指数涨跌幅 + 主力资金流向。

dataquery market=48 全量排序后过滤概念指数（885/886 开头，共 390 个），
名称经官方 REST /api/meta/tickers/search 解析并缓存到 references/concept_name_cache.json。
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ths_fuyao as tf
import market_presets as mp
from market_breadth import PCT_ID
from flow_top import MAIN_ID

PCT_NAME = "指数@涨跌幅:前复权"
MAIN_NAME = "指数@主力资金流向"
CACHE = Path(__file__).resolve().parent.parent / "references" / "concept_name_cache.json"

def _names(codes):
    cache = {}
    if CACHE.exists():
        try: cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception: cache = {}
    changed = False
    for code in codes:
        if code in cache: continue
        try:
            resp = mp.official_get("/api/meta/tickers/search", {"q": code})
            hit = next((i for i in (resp.get("item") or [])
                        if i.get("ticker") == code and i.get("asset_type") == "a-share-index"), None)
            if hit and hit.get("name"):
                cache[code] = hit["name"]; changed = True
        except Exception:
            pass
    if changed:
        try: CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception: pass
    return cache

def concept_top(size=10):
    recs, total = [], None
    begin = 0
    while total is None or begin < total:
        r = tf.table_query([PCT_ID, MAIN_ID], markets=["48"], sort_id=PCT_ID,
                           sort_type="desc", page_begin=begin, page_size=100)
        total = int(r.get("total") or 0)
        recs += r.get("records") or []
        begin += 100
        if not r.get("records"): break
    concept = [x for x in recs if x["code"][:3] in ("885", "886")
               and x.get(PCT_NAME) is not None]
    concept.sort(key=lambda x: x[PCT_NAME], reverse=True)
    top, bottom = concept[:size], concept[-size:][::-1]
    names = _names([x["code"] for x in top + bottom])
    def shape(rows):
        return [{"code": x["code"], "name": names.get(x["code"]),
                 "pct_change": round(x[PCT_NAME], 2),
                 "main_net_inflow": x.get(MAIN_NAME)} for x in rows]
    return {"concept_total": len(concept),
            "concept_up": sum(1 for x in concept if x[PCT_NAME] > 0),
            "top": shape(top), "bottom": shape(bottom),
            "note": "同花顺概念指数(885/886)涨跌幅排序；主力资金流向为指数口径"}

def main():
    ap = argparse.ArgumentParser(description="概念板块强弱榜")
    ap.add_argument("--size", type=int, default=10)
    ap.add_argument("--compact", action="store_true")
    a = ap.parse_args()
    print(json.dumps(concept_top(a.size), ensure_ascii=False,
                     separators=(",", ":") if a.compact else None,
                     indent=None if a.compact else 2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
