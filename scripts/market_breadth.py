#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场广度：全市场个股涨跌幅自己统计，不走问财。

默认直接接口法：dataquery 指数@上涨/下跌/平盘家数字段查同花顺
全A指数（48:883957），1 次调用；涨幅>5%/跌幅>5% 无直接字段，
用低用量探针补：dataquery 按「涨跌幅:前复权」降序排列后，
上涨/平盘/>5%/<-5% 等家数就是排序中的分界位置；用每页 100 条的
窗口探针二分定位 5 个分界（以上次分界为初始猜测，猜测只影响
探针次数、不影响结果正确性），通常约 5 次调用、1-2 秒，
而不是全量拉 61 页。探针异常或分界不单调时自动回退全量统计。
全量法（--full）：分页拉全部个股本地统计，股票池沪市 60/68、
深市 00/30、北交所 92 开头，剔除新三板 A0 与无数据个股。
两种方法结果一致（新三板 A0 该字段无数据，不进入有效家数）。
涨停/跌停家数仍以扶摇 REST 为准。

用法：
    python3 scripts/market_breadth.py --compact
    python3 scripts/market_breadth.py --compact --full           # 全量拉取审计
    python3 scripts/market_breadth.py --compact --wencai         # 问财口径，仅作对照
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import market_presets as mp  # noqa: E402
import ths_fuyao as tf  # noqa: E402

CN_TZ = timezone(timedelta(hours=8))
PCT_ID = "wc_2a3f713b8a963dc6800f7e11384141f9"      # 涨跌幅:前复权 (%)
SHARES_ID = "wc_0619b424d8973b3ab2fa436bd6d1e0ae"   # 总股本（全量法稳定排序键）
PCT_NAME = "涨跌幅:前复权"
PAGE_SIZE = 100  # dataquery 上限，>100 返回 param error
STATE_FILE = Path(__file__).resolve().parent.parent / "references" / "breadth_state.json"
# 直接接口：同花顺全A指数的涨跌家数字段
THS_ALL_A = "48:883957"
DIRECT_IDS = {
    "up": "wc_9fd13325f08433a5892666cb475a8427",        # 指数@上涨家数
    "down": "wc_c218e8b73be43bfeb07736a1fd13d335",      # 指数@下跌家数
    "flat": "wc_17a0a831f8583a99aef6623f845bf3cb",      # 指数@平盘家数
    "limit_up": "wc_00af01e2f4a23b7592770830e9dd3c8c",  # 指数@涨停家数
    "limit_down": "wc_00654edc7557354e9671dac72e56c527",  # 指数@跌停家数
}
DIRECT_NAMES = {
    "up": "指数@上涨家数", "down": "指数@下跌家数", "flat": "指数@平盘家数",
    "limit_up": "指数@涨停家数", "limit_down": "指数@跌停家数",
}

# 分界定义：降序排列中第一个满足谓词的位置（无数据视为 -inf，排在末尾）
BOUNDARIES = {
    "up5": lambda v: v is None or v <= 5,          # 涨幅>5% 家数
    "up": lambda v: v is None or v <= 0,           # 上涨家数
    "flat_end": lambda v: v is None or v < 0,      # 上涨+平盘
    "down5_start": lambda v: v is None or v < -5,  # 跌幅>5% 起点
    "valid": lambda v: v is None,                  # 有效家数
}
# 无缓存时的初始猜测位置占比（仅影响探针次数）
GUESS_FRAC = {"up5": 0.024, "up": 0.33, "flat_end": 0.36,
              "down5_start": 0.88, "valid": 0.915}


def _is_a_share(market: str, code: str) -> bool:
    if market == "17":
        return code[:2] in ("60", "68")
    if market == "33":
        return code[:2] in ("00", "30")
    if market == "151":
        return code[:2] == "92"
    return False


def _query(begin: int, sort_id: str, ids: list[str]) -> dict:
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            return tf.table_query(
                ids, markets=["17", "33", "151"],
                sort_id=sort_id, sort_type="desc",
                page_begin=begin, page_size=PAGE_SIZE,
            )
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt == 0:
                time.sleep(1.0)
    raise last_exc  # type: ignore[misc]


def probe_stats(names: list[str] | None = None) -> dict:
    """窗口探针二分定位分界，约 5 次调用。names 限定要定位的分界。"""
    wanted = names or list(BOUNDARIES)
    state: dict = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            state = {}
    cached_bounds = state.get("bounds") or {}

    known: dict[int, float | None] = {}
    fetched_windows: set[int] = set()
    calls = 0
    total: int | None = state.get("reported_total")
    as_of_date = None

    def fetch_many(begins: list[int]) -> None:
        nonlocal calls, total, as_of_date
        todo = []
        for b in begins:
            b = max(0, b)
            if total:
                b = min(b, max(0, total - PAGE_SIZE))
            if b not in fetched_windows and b not in todo:
                todo.append(b)
        if not todo:
            return
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(lambda b: _query(b, PCT_ID, [PCT_ID]), todo))
        for begin, r in zip(todo, results):
            calls += 1
            fetched_windows.add(begin)
            total = int(r.get("total") or total or 0)
            meta = (r.get("meta") or [{}])[0]
            as_of_date = meta.get("timestamp") or as_of_date
            for i, rec in enumerate(r.get("records") or []):
                known[begin + i] = rec.get(PCT_NAME)

    if not cached_bounds or not total:
        fetch_many([0])  # 先拿 total，再按占比猜测
    assert total, "dataquery 未返回 total"

    bounds: dict[str, list[int]] = {name: [0, total] for name in wanted}

    def narrow() -> None:
        for name in wanted:
            pred = BOUNDARIES[name]
            lo, hi = bounds[name]
            for i, v in known.items():
                if pred(v):
                    hi = min(hi, i)
                else:
                    lo = max(lo, i + 1)
            bounds[name] = [lo, hi]

    narrow()
    for round_no in range(10):
        if all(lo >= hi for lo, hi in bounds.values()):
            break
        begins = []
        for name, (lo, hi) in bounds.items():
            if lo >= hi:
                continue
            if round_no == 0 and name in cached_bounds:
                guess = int(cached_bounds[name])
            elif round_no == 0:
                guess = int(total * GUESS_FRAC[name])
            else:
                guess = (lo + hi) // 2
            begins.append(guess - PAGE_SIZE // 2)
        before = calls
        fetch_many(begins)
        narrow()
        if calls == before:
            # 猜测窗口都已探过仍未收敛：改探区间中点窗口
            fetch_many([(lo + hi) // 2 - PAGE_SIZE // 2
                        for lo, hi in bounds.values() if lo < hi])
            narrow()
    if any(lo < hi for lo, hi in bounds.values()):
        raise RuntimeError(f"探针未收敛: {bounds}")
    b = {name: lo for name, (lo, _hi) in bounds.items()}
    order = [b[n] for n in ("up5", "up", "flat_end", "down5_start", "valid") if n in b]
    if order != sorted(order) or (order and order[-1] > total):
        raise RuntimeError(f"分界不单调（盘中漂移）: {b} total={total}")
    # 合并缓存中其余分界，供下次猜测
    merged = dict(cached_bounds)
    merged.update(b)
    if set(wanted) != set(BOUNDARIES):
        return {"bounds": b, "calls": calls, "as_of_date": as_of_date,
                "reported_total": total, "_merged_bounds": merged}

    up, flat = b["up"], b["flat_end"] - b["up"]
    valid, down = b["valid"], b["valid"] - b["flat_end"]
    out = {
        "as_of": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "as_of_date": as_of_date,
        "source": "同花顺 dataquery 全市场个股涨跌幅自统计（探针定位分界）",
        "method": "probe",
        "calls": calls,
        "up": up,
        "down": down,
        "flat": flat,
        "up5": b["up5"],
        "down5": valid - b["down5_start"],
        "total": valid,
        "no_data_or_excluded": total - valid,
        "reported_total": total,
        "up_ratio_pct": round(up / valid * 100, 2) if valid else None,
        "tone": mp._tone({"up": up, "down": down, "flat": flat}) if valid else "数据不足",
    }
    _save_state(as_of_date, total, merged)
    return out


def _save_state(as_of_date, total, bounds) -> None:
    try:
        STATE_FILE.write_text(json.dumps(
            {"as_of_date": as_of_date, "reported_total": total, "bounds": bounds},
            ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def direct_stats() -> dict:
    """直接接口（同花顺全A涨跌家数，1 次调用）+ 探针补 >5%/<-5%。"""
    r = tf.table_query(list(DIRECT_IDS.values()), codes=[THS_ALL_A])
    rec = (r.get("records") or [{}])[0]
    vals = {k: rec.get(DIRECT_NAMES[k]) for k in DIRECT_IDS}
    if any(not isinstance(vals[k], (int, float)) for k in ("up", "down", "flat")):
        raise RuntimeError(f"同花顺全A涨跌家数字段无数据: {vals}")
    meta = (r.get("meta") or [{}])[0]
    probe = probe_stats(["up5", "down5_start", "valid"])
    b = probe["bounds"]
    _save_state(probe["as_of_date"], probe["reported_total"], probe["_merged_bounds"])
    up, down, flat = int(vals["up"]), int(vals["down"]), int(vals["flat"])
    total = up + down + flat
    return {
        "as_of": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "as_of_date": meta.get("timestamp"),
        "source": "同花顺全A指数(883957) 指数@上涨/下跌/平盘家数直接字段；>5%/<-5% 探针自统计",
        "method": "direct+probe",
        "calls": 1 + probe["calls"],
        "up": up,
        "down": down,
        "flat": flat,
        "up5": b["up5"],
        "down5": b["valid"] - b["down5_start"],
        "total": total,
        "limit_up_ths": vals["limit_up"],
        "limit_down_ths": vals["limit_down"],
        "up_ratio_pct": round(up / total * 100, 2) if total else None,
        "tone": mp._tone({"up": up, "down": down, "flat": flat}),
    }


def full_stats() -> dict:
    """全量分页拉取本地统计（审计/回退）。"""
    first = _query(0, SHARES_ID, [PCT_ID, SHARES_ID])
    total = int(first.get("total") or 0)
    meta = (first.get("meta") or [{}])[0]
    begins = list(range(PAGE_SIZE, total, PAGE_SIZE))
    with ThreadPoolExecutor(max_workers=8) as ex:
        pages = list(ex.map(lambda b: _query(b, SHARES_ID, [PCT_ID, SHARES_ID]), begins))
    records = (first.get("records") or []) + [
        r for p in pages for r in (p.get("records") or [])
    ]
    seen: dict[tuple[str, str], dict] = {}
    for r in records:
        seen[(r.get("market", ""), r.get("code", ""))] = r
    universe = [r for r in seen.values()
                if _is_a_share(r.get("market", ""), r.get("code", ""))]
    valid = [r.get(PCT_NAME) for r in universe
             if isinstance(r.get(PCT_NAME), (int, float))]
    up = sum(1 for v in valid if v > 0)
    down = sum(1 for v in valid if v < 0)
    flat = sum(1 for v in valid if v == 0)
    return {
        "as_of": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "as_of_date": meta.get("timestamp"),
        "source": "同花顺 dataquery 全市场个股涨跌幅自统计（沪深A股+北交所92）",
        "method": "full",
        "calls": 1 + len(begins),
        "up": up,
        "down": down,
        "flat": flat,
        "up5": sum(1 for v in valid if v > 5),
        "down5": sum(1 for v in valid if v < -5),
        "total": len(valid),
        "universe": len(universe),
        "no_data": len(universe) - len(valid),
        "excluded": len(seen) - len(universe),
        "fetched": len(seen),
        "reported_total": total,
        "up_ratio_pct": round(up / len(valid) * 100, 2) if valid else None,
        "tone": mp._tone({"up": up, "down": down, "flat": flat}) if valid else "数据不足",
    }


def wencai_stats() -> dict:
    """旧问财口径，仅作对照（--wencai）。"""
    queries = [
        ("up", "上涨的股票"), ("down", "下跌的股票"), ("flat", "平盘的股票"),
        ("up5", "涨幅大于5%的股票"), ("down5", "跌幅大于5%的股票"),
    ]
    out: dict = {
        "as_of": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "source": "同花顺问财（market_presets 广度口径，对照用）",
        "method": "wencai",
    }
    chunks_info: dict = {}
    errors: dict = {}
    for key, query in queries:
        count, chunks, err = None, [], None
        for attempt in range(2):
            try:
                r = tf.wencai_select(query, 1)
                chunks = r.get("chunks_info") or []
                count = mp._count_from_chunks(chunks)
                if count is not None:
                    break
                err = f"chunks_info 未解析出家数: {chunks}"
            except Exception as exc:  # noqa: BLE001
                err = str(exc)[:200]
            if attempt == 0:
                time.sleep(1.5)
        out[key] = count
        chunks_info[key] = chunks
        if err and count is None:
            errors[key] = err
    up, down, flat = out.get("up"), out.get("down"), out.get("flat")
    if all(isinstance(x, int) for x in (up, down, flat)):
        out["total"] = up + down + flat
        out["up_ratio_pct"] = round(up / out["total"] * 100, 2) if out["total"] else None
        out["tone"] = mp._tone({"up": up, "down": down, "flat": flat})
    else:
        out["total"] = None
        out["up_ratio_pct"] = None
        out["tone"] = "数据不足"
    out["chunks_info"] = chunks_info
    if errors:
        out["errors"] = errors
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="market_breadth.py", description="市场广度（全市场自统计）")
    parser.add_argument("--compact", action="store_true", help="单行 JSON")
    parser.add_argument("--include-5pct", action="store_true", help="兼容旧参数（现默认含涨幅>5%/跌幅>5%）")
    parser.add_argument("--full", action="store_true", help="全量分页拉取（审计）")
    parser.add_argument("--probe", action="store_true", help="纯探针自统计（不用直接字段）")
    parser.add_argument("--wencai", action="store_true", help="改用问财口径（仅对照）")
    args = parser.parse_args()
    try:
        if args.wencai:
            out = wencai_stats()
        elif args.full:
            out = full_stats()
        elif args.probe:
            out = probe_stats()
        else:
            try:
                out = direct_stats()
            except Exception as exc:  # noqa: BLE001
                try:
                    out = probe_stats()
                    out["direct_fallback"] = str(exc)[:200]
                except Exception as exc2:  # noqa: BLE001
                    out = full_stats()
                    out["probe_fallback"] = str(exc2)[:200]
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": str(exc)[:300]}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False,
                     separators=(",", ":") if args.compact else None,
                     indent=None if args.compact else 2))
    return 0 if out.get("total") else 1


if __name__ == "__main__":
    raise SystemExit(main())
