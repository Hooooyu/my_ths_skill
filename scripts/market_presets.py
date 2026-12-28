#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺官方 API Key 校验 + 市场预设点评/简报。

源：https://github.com/Hooooyu/my_ths_skill（v0.0.7）。
API Key 不明文存储：脚本不把密钥写入任何文件。取密钥顺序：
1. Muse Secure Vault（connector custom.ths-fuyao，经 surrogate 注入，
   脚本不接触明文）；
2. 环境变量 THS_API_KEY（由使用者通过自己的密钥管理/安全注入方式设置，
   不要写进仓库、脚本或 shell 历史）。
setup 只校验密钥可用，绝不保存；--api-key 参数已废弃，传入值会被忽略。

预设功能：
    python market_presets.py auction [--date YYYY-MM-DD]
    python market_presets.py market --kind key|five
    python market_presets.py run-slot [--at "YYYY-MM-DD HH:MM"]
    python market_presets.py monitor --loop
    python market_presets.py schedule

官方开放接口使用 X-api-key；官方未直接提供的字段由 ths_fuyao 的扶摇接口补充。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ths_fuyao as tf  # noqa: E402

VERSION = "0.0.7"
CN_TZ = timezone(timedelta(hours=8))
API_BASE = os.environ.get("THS_API_BASE", "https://fuyao.aicubes.cn").rstrip("/")
# Muse Secure Vault 凭据名与哨兵值（不是密钥本身）
VAULT_CREDENTIAL = "custom.ths-fuyao"
VAULT_HOST = "fuyao.aicubes.cn"
VAULT_SENTINEL = "__muse_secure_vault__"


class SetupRequired(Exception):
    pass


class ApiError(Exception):
    pass


# ---------------------------------------------------------------------------
# API Key：不明文存储（Secure Vault 或环境变量注入）
# ---------------------------------------------------------------------------

def mask_key(key: str) -> str:
    if len(key) <= 8:
        return "****"
    return key[:4] + "..." + key[-4:]


def _vault_available() -> bool:
    """Muse Secure Vault 里是否已有 custom.ths-fuyao 凭据（只查 surrogate，不接触明文）。"""
    try:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import dynamic_credential_entry

        dynamic_credential_entry(VAULT_CREDENTIAL)
        return True
    except Exception:
        return False


def api_key_source() -> str:
    """密钥来源：secure-vault / env / ''（不返回密钥本身）。"""
    if _vault_available():
        return "secure-vault"
    if os.environ.get("THS_API_KEY", "").strip():
        return "env"
    return ""


def get_api_key(required: bool = True) -> str:
    # 优先 Secure Vault（脚本不接触明文）；其次环境变量注入。
    # 不读取任何明文配置文件，旧版 ~/.ths-fuyao/config.json 已停用。
    if _vault_available():
        return VAULT_SENTINEL
    env_key = os.environ.get("THS_API_KEY", "").strip()
    if env_key:
        return env_key
    if required:
        raise SetupRequired(
            "未找到同花顺 API Key。密钥不明文存储：请通过 Muse Secure Vault "
            "安全连接流程接入（connector custom.ths-fuyao），或由密钥管理工具"
            "注入环境变量 THS_API_KEY。不要在聊天里粘贴密钥，不要写入文件。"
        )
    return ""


def official_get(path: str, params: dict[str, Any] | None = None, api_key: str | None = None) -> dict[str, Any]:
    key = (api_key or get_api_key()).strip()
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urlencode(clean, doseq=True)
    # 带凭据请求禁用重定向；Vault 模式密钥由 surrogate 注入。
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):  # noqa: ANN002, ANN003
            raise ApiError("同花顺官方接口返回重定向，已拒绝跟随")

    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": tf.UA}, method="GET"
    )
    if key == VAULT_SENTINEL:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request

        add_surrogate_to_request(request, VAULT_CREDENTIAL, allowed_hosts=[VAULT_HOST])
    else:
        request.add_header("X-api-key", key)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=30) as resp:
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", "replace")
        detail = body_text[:400]
        try:
            body = json.loads(body_text)
            detail = f"code={body.get('code')} message={body.get('message') or body.get('status_msg')}"
        except Exception:
            pass
        raise ApiError(f"同花顺官方接口 HTTP {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise ApiError(f"同花顺官方接口网络错误: {exc.reason}") from None
    try:
        js = json.loads(text)
    except Exception as exc:
        raise ApiError(f"同花顺官方接口返回非 JSON: {text[:200]!r}") from exc
    code = js.get("code", js.get("status_code"))
    if code not in (0, "0"):
        msg = js.get("message") or js.get("status_msg") or ""
        if code in (2001, 2003, 401, 403):
            raise ApiError(f"同花顺 API Key 无效或无权限: code={code} message={msg}")
        raise ApiError(f"同花顺官方接口错误: code={code} message={msg}")
    return js.get("data") or {}


def cmd_setup(args: argparse.Namespace) -> int:
    # 只校验密钥可用，绝不保存。--api-key 已废弃：传入值忽略且不落盘，
    # 避免密钥出现在命令行、shell 历史与明文文件中。
    key = get_api_key(required=True)
    data = official_get("/api/meta/tickers/search", {"q": "600519", "asset_type": "a-share", "limit": 1}, api_key=key)
    items = data.get("item") or data.get("items") or []
    if not items:
        raise ApiError("API Key 校验未返回标的，请确认 Key 权限")
    print(json.dumps({
        "configured": True,
        "api_key_source": api_key_source(),
        "note": "密钥未写入任何文件（不明文存储）；--api-key 已废弃，传入值已忽略",
    }, ensure_ascii=False))
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    key = get_api_key(required=False)
    out = {
        "configured": bool(key),
        "api_key_source": api_key_source(),
        "api_key": "secure-vault" if key == VAULT_SENTINEL else (mask_key(key) if key else ""),
        "api_base": API_BASE,
        "version": VERSION,
        "source": "https://github.com/Hooooyu/my_ths_skill",
    }
    if key:
        try:
            official_get("/api/meta/tickers/search", {"q": "600519", "asset_type": "a-share", "limit": 1})
            out["api_key_valid"] = True
        except Exception as exc:  # noqa: BLE001
            out["api_key_valid"] = False
            out["error"] = str(exc)[:300]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 时间与时段规则
# ---------------------------------------------------------------------------

def now_cn() -> datetime:
    return datetime.now(CN_TZ)


def parse_at(value: str | None) -> datetime:
    if not value:
        return now_cn()
    s = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=CN_TZ)
        except ValueError:
            continue
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = datetime.strptime(s, fmt).time()
            n = now_cn()
            return n.replace(hour=t.hour, minute=t.minute, second=t.second, microsecond=0)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间: {value!r}（用 '2026-12-28 10:30' 或 '10:30'）")


KEY_SLOTS: dict[str, str] = {
    "09:45": "开盘后15分钟",
    "10:00": "开盘后30分钟",
    "10:30": "开盘后1小时",
    "11:00": "开盘后90分钟",
    "11:30": "午盘收盘",
    "13:15": "午后开盘15分钟",
    "13:30": "午后开盘30分钟",
    "14:00": "午后开盘1小时",
    "14:30": "午后开盘90分钟",
    "15:00": "尾盘收盘",
}

_TRADING_CACHE: dict[str, bool] = {}


def is_trading_day(d: date) -> bool:
    ds = d.strftime("%Y%m%d")
    if ds in _TRADING_CACHE:
        return _TRADING_CACHE[ds]
    ok = d.weekday() < 5
    try:
        js = tf.fuyao_get("tradedate", {"start_date": ds, "end_date": ds})
        ok = ds in (js.get("data") or [])
    except Exception:
        pass
    _TRADING_CACHE[ds] = ok
    return ok


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_session(t: datetime) -> bool:
    cur = t.hour * 60 + t.minute
    return (9 * 60 + 30 <= cur <= 11 * 60 + 30) or (13 * 60 <= cur <= 15 * 60)


def classify_slot(t: datetime) -> tuple[str, str | None]:
    """先判关键节点（b），再判10分钟节点（c），保证重合时只发 b。"""
    hhmm = t.strftime("%H:%M")
    if hhmm in KEY_SLOTS:
        return "key", KEY_SLOTS[hhmm]
    if in_session(t) and t.minute % 10 == 0:
        return "ten_min", "盘中10分钟"
    return "none", None


def all_slots() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for start, end in ((9 * 60 + 30, 11 * 60 + 30), (13 * 60, 15 * 60)):
        for m in range(start, end + 1, 5):
            hhmm = f"{m // 60:02d}:{m % 60:02d}"
            if hhmm not in KEY_SLOTS and m % 10 != 0:
                continue
            typ = "key" if hhmm in KEY_SLOTS else "ten_min"
            out.append({"time": hhmm, "type": typ, "label": KEY_SLOTS.get(hhmm, "盘中10分钟")})
    return out


# ---------------------------------------------------------------------------
# 市场数据采集
# ---------------------------------------------------------------------------

INDEX_LIST = [
    ("000001.SH", "上证指数"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"),
    ("000300.SH", "沪深300"),
    ("000905.SH", "中证500"),
    ("000852.SH", "中证1000"),
    ("399106.SZ", "深证综指"),
    ("899050.BJ", "北证50"),
]
INDEX_NAME = dict(INDEX_LIST)
MAIN_DISPLAY = ["000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000300.SH", "000905.SH", "000852.SH"]


def fetch_indices() -> dict[str, Any]:
    data = official_get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(INDEX_NAME)})
    items = []
    for it in data.get("item") or []:
        code = it.get("thscode") or ""
        items.append({
            "thscode": code,
            "name": INDEX_NAME.get(code, it.get("name") or code),
            "last_price": it.get("last_price"),
            "price_change": it.get("price_change"),
            "price_change_ratio_pct": it.get("price_change_ratio_pct"),
            "open_price": it.get("open_price"),
            "high_price": it.get("high_price"),
            "low_price": it.get("low_price"),
            "prev_price": it.get("prev_price"),
            "volume": it.get("volume"),
            "turnover": it.get("turnover"),
        })
    by = {x["thscode"]: x for x in items}
    sh = (by.get("000001.SH") or {}).get("turnover")
    sz = (by.get("399106.SZ") or by.get("399001.SZ") or {}).get("turnover")
    bj = (by.get("899050.BJ") or {}).get("turnover")
    total = sum(x for x in (sh, sz, bj) if isinstance(x, (int, float)))
    return {
        "timestamp_ms": data.get("timestamp"),
        "items": items,
        "turnover": {
            "sh": sh,
            "sz": sz,
            "bj": bj,
            "total_approx": total if total else None,
            "note": "沪深京成交额近似=上证指数+深证综指+北证50；北证50可能只覆盖部分北交所",
        },
    }


def _count_from_chunks(chunks: list[str] | None) -> int | None:
    if not chunks:
        return None
    for text in chunks:
        m = re.search(r"\((\d+)\)\s*$", str(text))
        if m:
            return int(m.group(1))
    return None


def fetch_breadth(include_5pct: bool = False) -> dict[str, Any]:
    queries = [
        ("up", "上涨的股票"),
        ("down", "下跌的股票"),
        ("flat", "平盘的股票"),
        ("limit_up", "涨停的股票"),
        ("limit_down", "跌停的股票"),
    ]
    if include_5pct:
        queries += [
            ("up5", "涨幅大于5%的股票"),
            ("down5", "跌幅大于5%的股票"),
        ]
    out: dict[str, Any] = {}
    chunks: dict[str, Any] = {}
    for key, q in queries:
        try:
            r = tf.wencai_select(q, 1)
            out[key] = _count_from_chunks(r.get("chunks_info"))
            chunks[key] = r.get("chunks_info") or []
        except Exception as exc:  # noqa: BLE001
            out[key] = None
            out[key + "_error"] = str(exc)[:200]
    out["chunks_info"] = chunks
    return out


def fetch_limit_stats(date_str: str) -> dict[str, Any]:
    try:
        return official_get("/api/a-share/special-data/limit-up-statistics", {"date": date_str})
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:300]}


def fetch_hot(limit: int) -> list[dict[str, Any]]:
    try:
        data = official_get("/api/a-share/special-data/skyrocket-list", {"period": "hour", "limit": limit})
        return data.get("item") or []
    except Exception:
        return []


def fetch_limit_pool(date_str: str, size: int = 8) -> list[dict[str, Any]]:
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=CN_TZ)
        ms = int(day.timestamp() * 1000)
        data = official_get("/api/a-share/special-data/limit-up-pool", {
            "date_ms": ms, "page": 1, "size": size, "sort_field": "continue_day_cnt", "sort_dir": "desc",
        })
        return data.get("item") or []
    except Exception:
        return []


def collect_market(kind: str, at: datetime | None = None) -> dict[str, Any]:
    t = at or now_cn()
    date_str = t.strftime("%Y-%m-%d")
    get_api_key(required=True)  # 首次使用必须配置 Key
    indices = fetch_indices()
    breadth = fetch_breadth(include_5pct=(kind == "key"))
    limit_stats = fetch_limit_stats(date_str)
    hot = fetch_hot(8 if kind == "key" else 3)
    limit_pool = fetch_limit_pool(date_str, 8) if kind == "key" else []
    return {
        "as_of": t.strftime("%Y-%m-%d %H:%M:%S"),
        "date": date_str,
        "kind": kind,
        "indices": indices["items"],
        "turnover": indices["turnover"],
        "breadth": breadth,
        "limit_stats": limit_stats,
        "hot": hot,
        "limit_pool": limit_pool,
    }


# ---------------------------------------------------------------------------
# 文本输出
# ---------------------------------------------------------------------------

def _num(v: Any) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def fmt_money(v: Any) -> str:
    x = _num(v)
    if x is None:
        return "--"
    if abs(x) >= 1e12:
        return f"{x / 1e12:.2f}万亿"
    if abs(x) >= 1e8:
        return f"{x / 1e8:.2f}亿"
    if abs(x) >= 1e4:
        return f"{x / 1e4:.2f}万"
    return f"{x:.0f}"


def fmt_pct(v: Any) -> str:
    x = _num(v)
    return "--" if x is None else f"{x:+.2f}%"


def fmt_pct_plain(v: Any) -> str:
    x = _num(v)
    return "--" if x is None else f"{x:.2f}%"


def _breadth_line(b: dict[str, Any], include_5pct: bool) -> str:
    up, down, flat = b.get("up"), b.get("down"), b.get("flat")
    lu, ld = b.get("limit_up"), b.get("limit_down")
    s = f"上涨 {up if up is not None else '--'} 家 / 下跌 {down if down is not None else '--'} 家 / 平盘 {flat if flat is not None else '--'} 家；涨停 {lu if lu is not None else '--'} 家 / 跌停 {ld if ld is not None else '--'} 家"
    if include_5pct:
        s += f"；涨幅>5% {b.get('up5') if b.get('up5') is not None else '--'} 家 / 跌幅>5% {b.get('down5') if b.get('down5') is not None else '--'} 家"
    return s


def _tone(b: dict[str, Any]) -> str:
    up, down, flat = b.get("up"), b.get("down"), b.get("flat")
    if not isinstance(up, (int, float)) or not isinstance(down, (int, float)):
        return "数据不足"
    total = up + down + (flat or 0)
    if total <= 0:
        return "数据不足"
    ratio = up / total
    if ratio >= 0.60:
        return "偏强"
    if ratio <= 0.40:
        return "偏弱"
    return "震荡分化"


def _index_lines(indices: list[dict[str, Any]]) -> list[str]:
    by = {x["thscode"]: x for x in indices}
    lines = []
    for code in MAIN_DISPLAY:
        it = by.get(code)
        if not it:
            continue
        lines.append(f"- {it['name']}：{it.get('last_price', '--')}（{fmt_pct(it.get('price_change_ratio_pct'))}），成交额 {fmt_money(it.get('turnover'))}")
    return lines


def build_market_report(data: dict[str, Any], slot_type: str, slot_label: str, at: datetime) -> str:
    b = data.get("breadth") or {}
    ls = data.get("limit_stats") or {}
    include_5pct = data.get("kind") == "key"
    lines: list[str] = []
    title = "市场点评" if slot_type == "key" else "盘中10分钟简报"
    lines.append(f"# {title}｜{at.strftime('%Y-%m-%d %H:%M')} {slot_label}")
    lines.append("")
    lines.append(f"数据时间：{data.get('as_of')}")
    lines.append("")
    lines.append("## 主要指数")
    lines.extend(_index_lines(data.get("indices") or []) or ["- 指数数据暂不可用"])
    lines.append("")
    lines.append("## 市场广度")
    lines.append(f"- {_breadth_line(b, include_5pct)}")
    if isinstance(ls.get("seal_rate"), (int, float)):
        extra = f"- 封板率 {fmt_pct_plain(ls.get('seal_rate', 0) * 100)}；涨停打开 {ls.get('open_stock_count', '--')} 家；封板 {ls.get('limit_up_stock_count', '--')} 家"
        lines.append(extra)
    elif ls.get("error"):
        lines.append(f"- 涨停统计暂不可用：{ls.get('error')[:100]}")
    lines.append("")
    if data.get("kind") == "key":
        hot = data.get("hot") or []
        if hot:
            names = "、".join(f"{x.get('name')}({x.get('rank', '--')})" for x in hot[:6])
            lines.append("## 热点")
            lines.append(f"- 热榜：{names}")
        pool = data.get("limit_pool") or []
        if pool:
            names = "；".join(
                f"{x.get('name')}({x.get('continue_day_text') or (str(x.get('continue_day_cnt', '--')) + '板')})"
                for x in pool[:5]
            )
            lines.append(f"- 连板高标：{names}")
            lines.append("")
    lines.append("## 评价")
    tone = _tone(b)
    lines.append(f"- 情绪：{tone}。{_breadth_line(b, False)}。")
    turnover = (data.get("turnover") or {}).get("total_approx")
    if turnover:
        lines.append(f"- 沪深京成交额（近似）：{fmt_money(turnover)}。")
    if data.get("kind") == "key":
        lines.append("- 关键节点点评：结合指数方向、涨跌家数与涨停/跌停结构观察强弱延续性；以实际盘面为准。")
    else:
        lines.append("- 10分钟快报：仅做盘中情绪跟踪，不替代关键节点点评。")
    lines.append("")
    return "\n".join(lines)


def build_market(kind: str, slot_type: str | None = None, slot_label: str | None = None, at: datetime | None = None) -> dict[str, Any]:
    at = at or now_cn()
    data = collect_market(kind, at)
    st = slot_type or ("key" if kind == "key" else "ten_min")
    label = slot_label or ("关键节点" if kind == "key" else "盘中10分钟")
    report = build_market_report(data, st, label, at)
    return {"kind": kind, "at": at.strftime("%Y-%m-%d %H:%M:%S"), "data": data, "report": report}


# ---------------------------------------------------------------------------
# 集合竞价分析
# ---------------------------------------------------------------------------

def build_auction(date_str: str) -> dict[str, Any]:
    get_api_key(required=True)
    bench = official_get("/api/a-share/auction/short-term-benchmark", {"date": date_str})
    opps = official_get("/api/a-share/special-data/auction-stock-opportunities", {
        "date": date_str, "market": "a_share", "page": 1, "size": 20, "sort_by": "warn_time", "sort_order": "desc",
    })
    items = bench.get("item") or []
    opp_items = opps.get("item") or []
    # 取风向标前 20 只做竞价快照
    snap_items: list[dict[str, Any]] = []
    top_codes = [x.get("thscode") for x in items[:20] if x.get("thscode")]
    if top_codes:
        now = now_cn()
        stage = "live" if (now.strftime("%Y-%m-%d") == date_str and now.strftime("%H:%M") < "09:25") else "final"
        try:
            snap = official_get("/api/a-share/auction/snapshot", {"thscodes": ",".join(top_codes), "stage": stage})
            snap_items = snap.get("item") or []
        except Exception:
            snap_items = []
    pcts = [_num(x.get("auction_pct")) for x in items]
    pcts = [x for x in pcts if x is not None]
    avg_pct = round(sum(pcts) / len(pcts), 2) if pcts else None
    pos_ratio = round(sum(1 for x in pcts if x > 0) / len(pcts) * 100, 1) if pcts else None
    indices = fetch_indices()
    return {
        "date": date_str,
        "as_of": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
        "benchmark": {"count": len(items), "avg_auction_pct": avg_pct, "positive_ratio_pct": pos_ratio, "items": items},
        "opportunities": {"count": (opps.get("pagination") or {}).get("total") or len(opp_items), "items": opp_items},
        "auction_snapshot": snap_items,
        "indices": indices["items"],
    }


def build_auction_report(data: dict[str, Any]) -> str:
    bench = data.get("benchmark") or {}
    opp = data.get("opportunities") or {}
    items = bench.get("items") or []
    avg = _num(bench.get("avg_auction_pct"))
    pos = _num(bench.get("positive_ratio_pct"))
    lines = [f"# 集合竞价分析｜{data.get('date')}", "", f"数据时间：{data.get('as_of')}", ""]
    lines.append("## 指数竞价")
    lines.extend(_index_lines(data.get("indices") or [])[:6] or ["- 指数数据暂不可用"])
    lines.append("")
    lines.append("## 短线风向标")
    lines.append(f"- 风向标 {bench.get('count', 0)} 只，平均竞价涨幅 {fmt_pct(avg)}，上涨占比 {fmt_pct_plain(pos)}。")
    if items:
        top = sorted(items, key=lambda x: _num(x.get("auction_pct")) or -999, reverse=True)[:6]
        lines.append("- 领涨：" + "；".join(f"{x.get('name')}（{fmt_pct(x.get('auction_pct'))}，标签：{'/'.join(x.get('tags') or []) or '--'}）" for x in top))
    lines.append("")
    lines.append("## 竞价机会")
    lines.append(f"- 机会 {opp.get('count', 0)} 条。")
    oi = opp.get("items") or []
    if oi:
        top = sorted(oi, key=lambda x: _num(x.get("bid_change_ratio")) or -999, reverse=True)[:6]
        for x in top:
            ratio = _num(x.get("bid_change_ratio"))
            lines.append(f"- {x.get('name')}（{x.get('thscode')}）：{x.get('warn_name') or '--'}，竞价涨幅 {fmt_pct(ratio * 100 if ratio is not None else None)}，竞价金额 {fmt_money(x.get('bid_amount'))}，评级 {x.get('grade') or '--'}")
    lines.append("")
    snap = data.get("auction_snapshot") or []
    if snap:
        lines.append("## 竞价快照（风向标）")
        for x in snap[:8]:
            lines.append(f"- {x.get('name')}：竞价价 {x.get('auction_price')}（{fmt_pct(x.get('auction_pct'))}），竞价额 {fmt_money(x.get('auction_amount'))}，未匹配 {x.get('auction_unmatched')}，量比 {x.get('auction_volume_ratio')}")
        lines.append("")
    if avg is None or pos is None:
        tone = "数据不足"
    elif avg >= 0.8 and pos >= 60:
        tone = "竞价情绪偏强"
    elif avg <= -0.8 and pos <= 40:
        tone = "竞价情绪偏弱"
    else:
        tone = "竞价情绪中性/分化"
    lines.append("## 评价")
    lines.append(f"- {tone}。规则化判断：风向标平均竞价涨幅 {fmt_pct(avg)}、上涨占比 {fmt_pct_plain(pos)}；结合机会条数与指数竞价方向观察开盘承接。")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 定时入口：关键节点 b 与 10 分钟节点 c 互斥
# ---------------------------------------------------------------------------

def run_slot(at_value: str | None = None) -> dict[str, Any]:
    at = parse_at(at_value)
    base = {"at": at.strftime("%Y-%m-%d %H:%M:%S"), "should_send": False}
    if not is_trading_day(at.date()):
        return {**base, "reason": "非交易日"}
    typ, label = classify_slot(at)
    if typ == "none":
        return {**base, "reason": "非简报时点"}
    get_api_key(required=True)
    data = collect_market("key" if typ == "key" else "five", at)
    report = build_market_report(data, typ, label or "", at)
    return {
        "should_send": True,
        "at": at.strftime("%Y-%m-%d %H:%M:%S"),
        "slot": {
            "type": typ,
            "label": label,
            "key_node": typ == "key",
            "suppressed_ten_min": typ == "key" and int(at.strftime("%M")) % 10 == 0,
            "suppressed_five_min": typ == "key",
        },
        "data": data,
        "report": report,
    }


def cmd_run_slot(args: argparse.Namespace) -> int:
    res = run_slot(args.at)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res.get("should_send"):
            print(res["report"])
        else:
            print(f"不发送：{res.get('reason')}（{res.get('at')}）")
    return 0


def cmd_market(args: argparse.Namespace) -> int:
    res = build_market(args.kind)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(res["report"])
    return 0


def cmd_auction(args: argparse.Namespace) -> int:
    date_str = args.date or now_cn().strftime("%Y-%m-%d")
    data = build_auction(date_str)
    report = build_auction_report(data)
    if args.json:
        print(json.dumps({"date": date_str, "data": data, "report": report}, ensure_ascii=False, indent=2))
    else:
        print(report)
    return 0


def cmd_schedule(_args: argparse.Namespace) -> int:
    print("关键节点（b）优先，重合时不再发 10 分钟简报（c）：")
    for s in all_slots():
        mark = "B" if s["type"] == "key" else "c"
        print(f"  {s['time']}  [{mark}]  {s['label']}")
    return 0


def _append_report(text: str) -> None:
    d = config_dir() / "reports" / now_cn().strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "briefings.md", "a", encoding="utf-8") as f:
        f.write(text + "\n\n")


def cmd_monitor(args: argparse.Namespace) -> int:
    if not args.loop:
        res = run_slot(None)
        if res.get("should_send"):
            _append_report(res["report"])
            print(json.dumps(res, ensure_ascii=False) if args.json else res["report"])
        else:
            print(json.dumps({"should_send": False, "reason": res.get("reason"), "at": res.get("at")}, ensure_ascii=False))
        return 0
    print(f"monitor start v{VERSION}（Ctrl+C 退出；每5分钟检查一次，10分钟简报，b/c 互斥）", file=sys.stderr)
    last_key = None
    while True:
        now = now_cn()
        # 下一个 5 分钟边界后 2 秒（覆盖 09:45/13:15 关键节点）
        minute = (now.minute // 5 + 1) * 5
        nxt = now.replace(second=2, microsecond=0) + timedelta(minutes=minute - now.minute)
        sleep = max(1.0, (nxt - now).total_seconds())
        time.sleep(sleep)
        res = run_slot(None)
        if res.get("should_send"):
            key = res["at"] + "|" + res["slot"]["type"]
            if key != last_key:
                last_key = key
                _append_report(res["report"])
                print(json.dumps(res, ensure_ascii=False) if args.json else res["report"], flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="market_presets.py", description="同花顺官方 API Key 校验（不明文存储）+ 市场预设点评/简报")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("setup", help="校验同花顺 API Key 可用（Secure Vault 或 THS_API_KEY 环境变量，不明文存储）")
    p.add_argument("--api-key", required=False, default="", help="已废弃：传入值忽略且不保存，密钥不明文存储")

    sub.add_parser("status", help="查看 API Key 配置状态")
    p = sub.add_parser("schedule", help="查看关键节点/10分钟节点时间表")

    p = sub.add_parser("auction", help="集合竞价分析")
    p.add_argument("--date", help="YYYY-MM-DD，默认今天")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("market", help="立即生成市场点评/简报")
    p.add_argument("--kind", choices=["key", "five"], default="key")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("run-slot", help="按时间判断当前该发关键节点点评还是10分钟简报")
    p.add_argument("--at", help="'YYYY-MM-DD HH:MM' 或 'HH:MM'，默认当前北京时间")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("monitor", help="常驻监控：每5分钟检查、10分钟简报边界自动输出（b/c 互斥）")
    p.add_argument("--once", action="store_true", help="只执行一次（默认）")
    p.add_argument("--loop", action="store_true", help="常驻循环，直到 Ctrl+C")
    p.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "setup":
            return cmd_setup(args)
        if args.cmd == "status":
            return cmd_status(args)
        if args.cmd == "schedule":
            return cmd_schedule(args)
        if args.cmd == "auction":
            return cmd_auction(args)
        if args.cmd == "market":
            return cmd_market(args)
        if args.cmd == "run-slot":
            return cmd_run_slot(args)
        if args.cmd == "monitor":
            return cmd_monitor(args)
        raise SetupRequired(f"未知命令: {args.cmd}")
    except SetupRequired as exc:
        print(f"配置提示：{exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
